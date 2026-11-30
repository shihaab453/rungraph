# Export target guard: refuse to replace an existing authority document

Status: DESIGN PROPOSAL, v2. Nothing is implemented by this document. It is based on source review of `main` at `65da4f353b0375bd6430f46430867198e9683175` (`65da4f3`). No route, test or writer was executed. v1 (`e57d828`) was reviewed with two rejects and two accepts-with-limitations; v2 folds all eight revision items and changes no other decision. The **S3P3P7 PERSISTENCE SAFETY HOLD remains in force**.

## 0. Changes in v2

1. **One open, type checked.** The target is opened as given, never resolved, with `O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_BINARY` (each flag via `getattr(os, ..., 0)`), then `fstat` and `S_ISREG` (3.2). This closes the FIFO-swap hang and makes a directory or special file a target type. No `Path.resolve()` runs, so a parent symlink loop is an `OSError`, not a `RuntimeError`.
2. **Detection order and cap.** The first 16 bytes decide the SQLite case before any large read. An over-cap file is judged from a short prefix, with all-whitespace treated as inconclusive and refused (3.2, 3.3). The cap bounds bytes read, not peak decode memory. `MemoryError` and every unexpected exception during classification mean authority.
3. **Real loader semantics.** Authority is `parse_manifest_source` accepting the bytes, so NaN, Infinity and -Infinity are accepted at `results[*].value` and rejected elsewhere; and the workspace strict decode plus `Workspace.model_validate`. The newer-schema non-canonical false negative is stated (2.3).
4. **Name backstop.** Both canonical names and their `.bak` / `.bak.N` generations, casefolded with trailing dots and spaces removed on case-insensitive filesystems (3.4). 8.3 aliases and non-NFC spellings are named residuals.
5. **Race.** A constant-time identity recheck against `fstat` values immediately before publish, an exclusive `os.link` for a new path, and a named fallback for link-unsupported filesystems (4.3). v1's "doubles read and validation cost" premise is withdrawn as false.
6. **Compatibility and matrix.** Six deliberate behavior changes are listed and every matrix row is restated (6).
7. **Tests.** Both document kinds use non-canonical names so the content path runs, plus the full fixture set in 8, including the injected identity change.
8. **Docs and appendix.** The two delivered docs that close the export-refusal set are amended, all export texts live in one table (5), the preserved CLI pair joins the historical union, and the anchor and FIFO language is corrected (7).

Carried forward unchanged: the problem, the shared classifier, the single refusal text family, exit 2, and the non-goals.

## 1. Problem and scope

The delivered authority decision is that JSON manifests and workspace documents are canonical and SQLite is a derived, disposable shadow (`docs/sqlite-authority-boundary-and-cutover-rfc.md:5`). The export routes do not enforce that boundary on their output path:

```text
runevidence db-export A --output B/runevidence.json --force
rungraph db-export A --output B/rungraph.json --force
```

`A` is a valid input, `B` is an unrelated authority document, and the command replaces `B` with cache bytes, prints success and exits 0. There is no backup, no writer lock and no content comparison on this path.

The cause is visible in source. The manifest route refuses a symlink (`src/runevidence/db_export.py:52-53`), the loaded input (`:54-55`) and an existing output without `--force` (`:56-57`), then stages and replaces (`:58-63`, `:144-146`). The workspace route refuses a symlink, the loaded document and every loaded member manifest (`src/runevidence/workspace_db.py:83-89`), then stages and replaces (`:97-102`, `:139-141`). An unrelated authority document at `--output` is none of those inputs, so `--force` authorizes its destruction.

The delivered SQLite surface guard covers only inputs of the running command. The gap is a missing output classification, not a missed input path.

In scope: both export routes, one shared target guard, the fixed texts in 5, the ordering in 4, the documentation in 7 and the tests in 8. Out of scope: every other command, the cache schema, the export format, the document formats and all other writers.

Facts and inference are separated. Route registrations, code paths, texts and bounds are read from source. "Authority" is a policy definition in 2.1, not a runtime proof.

## 2. Authority documents

### 2.1 Definition

An **authority document** is bytes that one of the project's own strict readers accepts:

- **Manifest.** `parse_manifest_source` (`src/runevidence/manifest.py:406-452`) must accept. It decodes with `_unique_object`, `_nonfinite_constant` and `_finite_float` (`:412-417`), resolves the non-finite markers (`:417`), then calls `validate_manifest` (`:321-371`), which dispatches 0.4 through 0.11 and otherwise uses the base `Manifest` (`extra="forbid"`, `src/runevidence/models.py:490`). The non-finite rule is not "reject all": a marker is permitted exactly at `results[<int>]["value"]` and rejected at every other path (`src/runevidence/manifest.py:254-277`). An accepted document covers schema versions 0.1 through 0.11.
- **Workspace.** The strict decode plus `Workspace.model_validate` from `load_workspace` must accept (`src/runevidence/workspace.py:421-437`): `json.loads` with `_no_duplicate_keys` and `_no_constants` (`:430-434`), then `Workspace.model_validate` (`:435-437`, model at `:222-231`, `extra="forbid"` at `:83-84`). The classifier deliberately stops before `_resolve_members`, so member folders on disk are irrelevant.

Canonical names are `runevidence.json` (`src/runevidence/models.py:95`) and `rungraph.json` (`src/runevidence/workspace.py:26`). `init --force` writes `runevidence.json.bak`, `.bak.2`, `.bak.3` and so on, never deleting them (`src/runevidence/models.py:96-115`); the guard applies the same generation grammar to `rungraph.json`.

The class is content based, so a renamed document is protected. A canonical name is protected even when the content is damaged, which is the name backstop in 3.4. An existing SQLite cache is not authority: every cache this project writes starts with the SQLite header, and no document writer emits it.

### 2.2 Current sequence

| Step | Manifest route | Workspace route |
| --- | --- | --- |
| 1 | symlink refusal (`db_export.py:52-53`) | symlink, document, member refusals (`workspace_db.py:83-89`) |
| 2 | loaded-input refusal (`:54-55`) | same, inside step 1 |
| 3 | existing file without `--force` (`:56-57`) | existing file without `--force` (`:95-96`) |
| 4 | parent `mkdir`, sibling staging (`:58-63`) | parent `mkdir`, sibling staging (`:97-102`) |
| 5 | fsync then `os.replace` (`:144-146`) | fsync then `os.replace` (`:139-141`) |

No directory fsync, backup or lock exists on either route. `os.replace` is atomic for the directory entry but has no content predicate: it replaces whatever entry is at the path at that instant.

### 2.3 Unknown-schema limitation

`validate_manifest` has no "unknown version" branch. A document from a newer checkout, say a `0.12` manifest with a new field, validates against the base `Manifest`, whose `extra="forbid"` rejects the unknown field, so `parse_manifest_source` raises `ManifestLoadError`. At a non-canonical name that document is classified non-authority and `--force` replaces it. This is a stated false negative, not a bug in the guard: the guard can only trust the readers in this checkout. A `0.12` document that happens to use no new field still validates and is protected. The name backstop protects a newer-schema document at a canonical name.

## 3. Detection

### 3.1 Options

| Option | What it reads | Catches | Misses | Main risk |
| --- | --- | --- | --- | --- |
| A. Strict load under a byte cap | A bounded read of the existing output, parsed with the real loaders | Any loadable document at any name | A loadable document above the cap, unless the over-cap branch fails closed; a corrupt document at a non-canonical name | False positives on fixtures; decode memory above the cap |
| B. Canonical basename plus load | The basename, then A for other names | Canonical names even when corrupt, plus renamed valid documents | A corrupt renamed document | Needs both clauses |
| C. Cheap signature only | A prefix | Obvious cases at near-zero cost | Any document whose shape differs in key order, whitespace or field set | A signature is not validation |

**Recommendation: A, preceded by the name backstop from B, with the SQLite-header and JSON-prefix tests from C used only as impossibility checks.** A guard that opened the path twice would be two different objects; a guard that resolved the path would fail on a loop and compare the wrong entry. Both are rejected in 3.2.

### 3.2 The rule

One private guard in `src/runevidence/db_export.py`, called by both routes (`workspace_db.py:18` already imports from that module), after the route's existing input and symlink guards:

1. **Open as given.** `fd = os.open(output, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_BINARY)`, where each optional flag is `getattr(os, "O_NOFOLLOW", 0)` and so on. `FileNotFoundError` means no entry: return `existed=False` and skip to the publish step. Any other `OSError` raises the unreadable text. `Path.resolve()` is never called, so a symlink loop in a parent component surfaces as `OSError(ELOOP)`, never as the pre-3.13 `RuntimeError("Symlink loop from ...")`.
2. **Type check.** `info = os.fstat(fd)`; require `stat.S_ISREG(info.st_mode)`. A directory, FIFO, socket or device raises the not-regular text. `O_NONBLOCK` makes a FIFO open return at once instead of blocking for a writer, which is the v1 hang. `fstat` is authoritative because it describes the opened object, not the path.
3. **Identity.** Record `existed=True` and `(info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)` from this `fstat`, before any read (4.3).
4. **Name backstop.** If `_is_authority_name(output.name)` holds (3.4), raise the authority text without reading. This precedes the header test, so a canonical name is refused whatever its bytes.
5. **Header.** Read the first 16 bytes with `os.read(fd, 16)`. `b"SQLite format 3\x00"` means a cache: close and classify non-authority, at any size. This is the only check that runs before a large read.
6. **Over cap.** If `info.st_size > MAX_AUTHORITY_BYTES`, read at most `PREFIX_BYTES = 4096` more bytes from the same descriptor and classify on that prefix alone: no non-whitespace byte means inconclusive and therefore authority; a first non-whitespace byte of `{` means authority; any other first non-whitespace byte means non-authority. A short read is re-checked with `fstat`; if the size is now under the cap, fall through to step 7 with the bytes already read plus the remainder.
7. **Under cap.** Read on from the same descriptor up to `MAX_AUTHORITY_BYTES + 1` total. If the total exceeds the cap, apply the step 6 prefix rule to those bytes. Otherwise close, decode as UTF-8, and run `parse_manifest_source(output, data)` (`src/runevidence/manifest.py:406-452`). Success means authority.
8. **Workspace.** On manifest failure, run `json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constants)` and `Workspace.model_validate(raw)`, both imported from `src/runevidence/workspace.py`, with no `_resolve_members` and no `MAX_WORKSPACE_BYTES` admission test. Success means authority.
9. **Failure class.** Only `ManifestLoadError`, `WorkspaceError`, `ValueError` and `RecursionError` mean "not a loadable document"; `WorkspaceError` and pydantic's `ValidationError` are `ValueError` subclasses, and the workspace strict decode raises `UnicodeDecodeError` / `JSONDecodeError`, also `ValueError`. `MemoryError` and every other exception mean authority (fail closed). The classifier deliberately does not copy `load_workspace`'s blanket `except Exception` (`src/runevidence/workspace.py:436-437`), which would turn an allocation failure into "invalid document".

The descriptor is closed in a `finally` on every path, including the over-cap and name-backstop returns.

### 3.3 The cap

`MAX_AUTHORITY_BYTES = 128 * 1024 * 1024` equals the delivered TensorBoard per-file read cap (`src/runevidence/checks/files.py:314`), so it adds no new size vocabulary. It bounds **bytes read from the target**, not peak memory: UTF-8 decode plus `json.loads` plus pydantic validation can hold several times the document size, and a 128 MiB document can therefore exhaust the process. That is admitted. If allocation fails, `MemoryError` is caught by step 9 and the file is refused as authority. The cap never converts an unread authority candidate into a replacement: an over-cap file is either non-authority by its first byte or refused.

Manifests have no reader bound (`parse_manifest_source` reads what it is given), so a document above the cap is real; the cap only decides when the guard stops proving non-authority.

### 3.4 Name backstop

`_is_authority_name(name)`:

1. If the platform is case-insensitive (`os.path.normcase("A") == os.path.normcase("a")`, the test `src/runevidence/workspace.py:60-61` uses), casefold and strip trailing `" "` and `"."`, which Windows ignores in a final component.
2. Compare with each canonical name.
3. Accept the same generation grammar as `_BACKUP_RE` (`src/runevidence/models.py:99-108`): `BASE`, `BASE.bak`, `BASE.bak.N` for `N` a positive integer with no leading zero. `backup_generation` covers only `runevidence.json`; the guard uses one shared helper for both bases and a test asserts the two agree for `runevidence.json`.

Remaining spelling residuals, all of which still run the content path: an 8.3 short alias (`RUNEVI~1.JSO`), an NFD spelling on a filesystem that stores or returns NFD, and a compatibility-normalized spelling. The backstop folds case and ASCII trailing dots and spaces only; it does not fold NFD into NFC or apply NFKC. For those spellings a valid document is still caught by steps 7 and 8; only a damaged document under such a spelling escapes the backstop and is replaceable.

### 3.5 False positives and negatives

False positives (refused, exit 2, nothing written): a valid fixture, test vector or archived copy under any name; a cache or other file at a canonical name or generation; a non-authority file above the cap that starts with `{` or is all whitespace. None can lose data.

False negatives (still replaceable): a corrupt document at a non-canonical name, including a hard link to one (6.1, 8); an unknown-schema document at a non-canonical name (2.3); a valid document under a spelling residual (3.4); a document swapped in after the recheck (4.3, narrowed but not closed).

### 3.6 Guard shape

```python
@dataclass(frozen=True)
class TargetIdentity:
    existed: bool
    device: int | None = None
    inode: int | None = None
    size: int | None = None
    mtime_ns: int | None = None

def _guard_export_target(output: Path) -> TargetIdentity:  # raises rows 5-7
def _recheck_target(output: Path, identity: TargetIdentity) -> None:  # raises rows 8-9
def _is_authority_name(name: str) -> bool:
def _classify_authority(fd: int, info: os.stat_result) -> bool:
```

The guard returns a record for `existed=False` and for a classified regular file, and raises for rows 5 through 7. There is no "verdict" flag a caller could ignore: the only way past the guard is a normal return. `_classify_authority` is the read-and-parse half (steps 5 through 9), separated so the new-path test can patch it to raise and prove it is not called. Both export functions call the guard in place of their `lexists` test and hand the record to the publish step.

## 4. Order, precedence and the race

### 4.1 Insertion point

The guard call replaces the `lexists` read and returns the identity record:

- Manifest: after `src/runevidence/db_export.py:54-55`, before `:56-57`, so the function becomes symlink, input, **guard**, exists-without-force, staging, publish.
- Workspace: after `_refuse_export_target(...)` (`src/runevidence/workspace_db.py:83-89`), before `:95`.

It runs before `output.parent.mkdir` (`db_export.py:58`, `workspace_db.py:97`) and before staging is created (`:59`, `:98`). On refusal no parent is created when it was missing, no staging file exists and no byte at the target is touched.

### 4.2 Precedence

1. **Symlink.** The existing final-component check runs first and keeps its text. A symlink that appears later is refused by the `O_NOFOLLOW` open (unreadable text), which is a race, not the delivered check.
2. **Loaded input.** The loaded input is authority by definition, so the input guard runs first and keeps `over the input manifest`, `over the input workspace document` and `over an input member manifest`.
3. **Type before name.** A directory named `runevidence.json` gets the not-regular text, because it cannot be a document.
4. **Name before content.** A canonical name is refused without a read; the matrix therefore gives the authority text to a canonical name even when the bytes are SQLite.
5. **Unreadable before the generic refusal.** The guard opens before the no-force check, so an unreadable existing target gets the unreadable text with or without `--force`.
6. **Authority before the generic refusal.** Without `--force` an authority target prints the authority text, not `<path> already exists; use --force to replace it`, because `--force` cannot authorize it.
7. **A new path is unaffected.** `FileNotFoundError` returns `existed=False` and the export proceeds as today, creating parents.
8. **An existing non-authority file is unchanged in outcome.** Replaced with `--force`, generic refusal without.

### 4.3 The race, narrowed

The guard classifies one object and publish replaces a path entry later. The guard therefore records `(st_dev, st_ino, st_size, st_mtime_ns)` from the classification `fstat`, or `existed=False`, and `_recheck_target(output, identity)` runs immediately before publish:

| Observation at recheck | Meaning | Outcome |
| --- | --- | --- |
| `existed=False`, `lstat` raises `FileNotFoundError` | still new | publish with `os.link` |
| `existed=False`, `lstat` succeeds | appeared | appeared text |
| `existed=True`, `lstat` raises `FileNotFoundError` | vanished | changed text |
| `existed=True`, not `S_ISREG` | replaced by another type | changed text |
| `existed=True`, `(dev, ino, size, mtime_ns)` differs | replaced or edited | changed text |
| `existed=True`, tuple equal | unchanged | `os.replace` |

`os.lstat`, not `os.stat`, so a link is seen as a link. This recheck is O(1): one `lstat` and four integer comparisons, no read and no parse. v1 rejected it because it would "double the read and validation cost"; that premise is false and is withdrawn. The residual is a write that preserves inode, size and nanosecond mtime inside one timestamp tick, which no path-based check can see.

**New path publish** uses `os.link(staging, output)`, exactly as `db_import._publish` (`src/runevidence/db_import.py:353-359`): `FileExistsError` means appeared; the route's existing `finally` unlinks staging afterwards. `os.link` is the only exclusive publish available on both platforms without `RENAME_NOREPLACE`. **Named residual: link-unsupported filesystems.** On `OSError` other than `FileExistsError` (EPERM on some network and FUSE mounts, `EOPNOTSUPP`, EXDEV), the fallback re-runs the absence recheck and then calls `os.replace`; the exclusive guarantee is lost, and an entry created between that recheck and the replace is overwritten. The fallback is recorded, not hidden.

A successful publish is still not a durability claim and does not touch the hold.

## 5. Refusal texts

All export texts live in `src/runevidence/db_export.py`; `workspace_db.py` imports them, as it already imports `FORMAT`. Every text is fixed and value-free, interpolates no path, name, size, hash or content, and exits 2 through the handlers in `src/runevidence/cli.py:591-617` and `src/runevidence/rungraph_cli.py:552-567`.

| # | Condition | Text | Route | Status |
| --- | --- | --- | --- | --- |
| 1 | final component is a symlink | `db-export: refusing to write the cache to a symlink.` | both | unchanged |
| 2 | target is the loaded manifest | `db-export: refusing to write the cache over the input manifest.` | runevidence | unchanged |
| 3 | target is the loaded workspace document | `db-export: refusing to write the cache over the input workspace document.` | rungraph | unchanged |
| 4 | target is a loaded member manifest | `db-export: refusing to write the cache over an input member manifest.` | rungraph | unchanged |
| 5 | target exists and is not a regular file | `db-export: refusing to write the cache to a target that is not a regular file.` | both | new |
| 6 | target is, or is name- or content-classified as, authority | `db-export: refusing to replace an existing authority document.` | both | new |
| 7 | target cannot be opened for reading | `db-export: refusing to replace an output that cannot be read.` | both | new |
| 8 | entry appeared after a new-path classification | `db-export: the output path appeared after the export started; nothing was written.` | both | new |
| 9 | entry vanished, changed type or changed identity | `db-export: the output target changed before replacement; nothing was replaced.` | both | new |
| 10 | existing non-authority file without `--force` | `<path> already exists; use --force to replace it` | both | unchanged |
| 11 | staging, link, replace or fsync failed | `db-export: the cache could not be written.` | both | unchanged |

Rows 8 and 9 mirror the import texts (`src/runevidence/db_import.py:54-59`) without reusing the `db-import` prefix. No existing text, order or code changes; no flag is added. The generic row 10 keeps its path interpolation, which is the delivered carve-out for this refusal.

## 6. Compatibility and matrix

### 6.1 Deliberate behavior changes

1. **An existing unreadable target is now refused.** Today `--force` replaces a mode-000 cache because the route never opens it; now the guard opens it, `EACCES` yields row 7, and the bytes survive. With no `--force` the same target also moves from the generic text to row 7.
2. **A no-force existing target pays a bounded read and parse.** Today the route answers from `lexists`; now it opens, type-checks, possibly reads up to 128 MiB and parses before printing the generic refusal. The cost exists only for an existing target, and it is what makes row 6 precede row 10.
3. **A directory, FIFO or other special file gets row 5, not "fails at staging".** The refusal is now a target-type decision before staging, so no `.NAME.tmp-PID` file is attempted.
4. **Windows directory targets** reach row 7 instead of row 5, because `os.open` refuses to open a directory on Windows; the outcome is still a fixed-text refusal with no write.
5. **A cache at a canonical name is now refused.** It was replaceable with `--force`; the name backstop makes it row 6. The same holds for a SQLite file at a `.bak` generation. This is the admitted false positive in 3.5.
6. **An overwrite of an existing non-authority file now rechecks identity before `os.replace`.** Normal single-process behavior is unchanged; a concurrent edit is refused with row 9 instead of overwritten.

### 6.2 Matrix

Rows are exhaustive for the stated entry types; anything else reaches the existing write-error mapping.

| Existing target | `--force` absent | `--force` present |
| --- | --- | --- |
| No entry (new path) | created, via `os.link` | created, via `os.link` |
| Loadable manifest, any name | row 6 | row 6 |
| Loadable workspace document, any name | row 6 | row 6 |
| Canonical name or generation, readable, any bytes, including SQLite | row 6 | row 6 |
| Non-loading JSON or non-JSON under the cap, non-canonical | row 10 (after the read) | replaced |
| SQLite header, non-canonical, any size | row 10 | replaced |
| Over cap, first non-whitespace byte `{` | row 6 | row 6 |
| Over cap, all whitespace | row 6 | row 6 |
| Over cap, first non-whitespace byte not `{` | row 10 | replaced |
| Symlink, final component | row 1 | row 1 |
| Loaded input or member, including a hard link | row 2, 3 or 4 | row 2, 3 or 4 |
| Hard link to an unrelated authority document | row 6 | row 6 |
| Directory | row 5 (row 7 on Windows) | same |
| POSIX FIFO | row 5 | row 5 |
| Socket, character or block device | row 5 | row 5 |
| Unreadable: `EACCES`, `ELOOP`, parent loop | row 7 | row 7 |
| Unknown-schema non-canonical manifest | row 10 | replaced |
| Corrupt non-canonical file, including a hard link to one | row 10 | replaced |
| Entry appeared during a new-path export | row 8 | row 8 |
| Entry vanished or changed identity during export | row 9 | row 9 |

## 7. Documentation and delivered-doc amendments

Runtime docs:

- `src/runevidence/cli.py:4197,4200`: route help states the authority, type and unreadable refusals; `--force` help narrows to "replace an existing non-authority file". `:591-592` docstring gains one sentence and exit 2.
- `src/runevidence/rungraph_cli.py:831,833`: the same narrowing, plus a one-line docstring on the handler at `:552`.
- `README.md:384,437`: each `db-export` row states that a new path is created, that an existing authority document, non-regular target or unreadable target is refused, and that `JSON remains the authority`.
- `docs/rungraph-workspace.md:128-133`: the bullet names all four export refusals and states that `--force` replaces only a readable, non-authority regular file.

The README rows and the guide bullet also state the no-force cost: an existing target is opened and may be read and parsed before the generic `already exists` refusal, so the guard can place the authority refusal first. That cost is the visible price of 4.2.6 and is documented where users read the command, not only here.

Delivered docs whose refusal set is currently closed:

- `docs/sqlite-authority-boundary-and-cutover-rfc.md:119,123`: append to both cache-builder rows "It also refuses an output that is an authority document or cannot be ruled out as one, an output that is not a regular file, and an output that cannot be read", pointing at section 5 here as the single text list.
- `docs/sqlite-surface-reconciliation-rfc.md:223-231`: add rows 5 through 9 verbatim; restate the `db-export` write row so an open-time `OSError` maps to row 7 while staging, link, replace and fsync failures map to row 11; replace the directory/FIFO implication that they fail at staging.
- Both docs gain one append-only dated note naming this RFC, the closed set and the preserved CLI pair. v1's stale anchors (`sqlite-authority-boundary-and-cutover-rfc.md:1-5`) are corrected to `:5`, and the `:119/:123` citation is exact.

Pins: the `cli.py` help edit changes its bytes, so `CLI_HASH` (`tests/test_experimental_cli_parser_contract.py:233-237`) is recomputed as an LF/CRLF pair. The current pair `d59e726e9f325a35b9c4c6ecc3ecceda42b77194d18a0a05b82f55b166a6194d` (LF) and `e2eba4c7d2a4d78222c6641dab19f15bbb99b34fb2a39a928c4f1da9dcd89082` (CRLF) is preserved: it is added as `HISTORICAL_40_ROUTE_PRE_EXPORT_TARGET_CLI_HASH` and joined to the `historical` union expression at `:307-310`, and the same pair is recorded in the dated note that each of the two delivered docs gains. Both places therefore name history, never a current pin. `rungraph_cli.py` is not pinned. If the help wording changes again, the pair moves in the same edit.

## 8. Tests

All cases live in `tests/test_db_export.py` and `tests/test_workspace_db.py`. Every document fixture uses a **non-canonical** name (`payload.json`, `other.document`, `alias.sqlite`) so the name backstop does not short-circuit the content path; one canonical-name case is kept per kind for the backstop itself. Every refusal asserts the exact text, exit 2, unchanged bytes at the target and no `.NAME.tmp-*` left.

| Case | Route | Expectation |
| --- | --- | --- |
| Unrelated loadable manifest at `--output` | both, with and without `--force` | row 6, bytes unchanged |
| Unrelated loadable workspace document | both, with and without `--force` | row 6, bytes unchanged |
| Legacy non-finite manifest with `NaN`, `Infinity` and `-Infinity` at `results[*].value`, non-canonical | runevidence | row 6; proves the real token rule |
| Manifest with `NaN` outside `results[*].value`, non-canonical | runevidence | replaced; proves the rule is path-specific |
| Workspace over 16 MiB with member folders absent | rungraph | row 6; proves no admission limit and no `_resolve_members` |
| `runevidence.json.bak`, `.bak.2`, `rungraph.json.bak`, `.bak.3`, corrupt bytes | both | row 6 |
| Hard link to an unrelated authority document | both | row 6; original inode `nlink` and bytes unchanged |
| Hard link to a corrupt non-canonical file | both | replaced; the other link keeps the corrupt bytes (pins the 3.5 false negative) |
| Directory | both | row 5; directory still exists and is empty of staging files |
| POSIX FIFO (`os.mkfifo`, skipped on Windows) | both | row 5; run in a child process with a 30 s timeout to prove no hang |
| Over-cap file of 200 spaces, cap monkeypatched to 64 | both | row 6 (all-whitespace is inconclusive) |
| Unreadable target (`chmod 000`, skipped as root) | both | row 7 with and without `--force` |
| Symlink loop parent (`loop -> loop`, target `loop/x.json`) | both | row 7, no traceback |
| Unknown-schema `0.12` manifest with an unknown field, non-canonical | runevidence | replaced (pins 2.3) |
| SQLite cache at a canonical name | both | row 6 (pins 6.1.5) |
| New path, missing parent, classifier patched to raise | both | exit 0, parent created, patched classifier never called |
| Identity change injected at the recheck | both | row 9; original bytes unchanged |
| Entry appeared for a new path | both | row 8; the appeared bytes survive |
| Loaded input, member, symlink, hard link | both | existing tests unchanged: `test_db_export.py:44-89`, `test_workspace_db.py:439-497` |

The race tests wrap the module-local `_recheck_target`, not the publish primitive, so the injection lands exactly at the documented instant. Patching `db_export.os.replace` instead mutates the process-global `os` module that `workspace_db`, `db_import` and every other caller share; monkeypatch restores it at teardown, and such a patch must not run alongside another test's file work. The design keeps the publish primitive patchable but does not require it.

## 9. Verification plan

1. Focused: the two test files under the repository's capped command form.
2. Full suite on Python 3.12: `PYTHONPATH=src:packages/runevidence-tensorboard/src .venv/bin/python -m pytest -q`.
3. Full suite on Python 3.10 with pydantic 2.6, the recorded minimum.
4. Mutation probes, each failing a named test: remove the guard; move it before the input guard; move it after the existence check; drop `O_NONBLOCK`; drop the `S_ISREG` check; accept SQLite after a manifest parse; flip the over-cap branch to allow; treat all-whitespace as non-authority; remove the `.bak` grammar; drop `casefold`; skip the recheck; use `os.replace` for a new path; change a text.
5. CLI pin refresh and the historical union assertion.
6. Docs-contract test after the README and guide edits.
7. Packaging is not re-run; no dependency changes.

## 10. Decisions requested

1. Admit the target guard on both `db-export` routes with the eleven texts in 5 and exit 2.
2. Adopt the open/type/identity guard in 3.2 and 4.3, including the link publish and its named fallback.
3. Accept 2.3, 3.4 and 3.5 as the false-positive and false-negative set.
4. Confirm 6.1 as the exact behavior change list and 7 as the full documentation scope.

No implementation may start until this decision is recorded.

## 11. Non-goals

- No change to SQLite authority, the hold, the cutover decision, the shadow policy or any persistence gate.
- No change to `db-import`, the import provenance guard, the backup protocol or the writer lock.
- No change to the cache schema, export format, meta rows, manifest format or workspace format.
- No backup of the replaced output, no directory fsync, no lock and no atomic check-and-replace claim.
- No protection for parent symlinks, for a write that preserves inode, size and nanosecond mtime, or for writers other than these two export functions.
- No new flag and no new exit code; the generic no-force text is unchanged for non-authority regular files.

## Appendix A. Exact delivered-doc rows

`docs/sqlite-authority-boundary-and-cutover-rfc.md`, cache-builder rows:

- `:119` gains, after the symlink clause: "It also refuses an output that is, or cannot be ruled out as, an authority document, an output that is not a regular file, and an output that cannot be read."
- `:123` gains the same clause after the workspace and member clauses.
- One append-only dated note after the table points at section 5 of this RFC as the closed text list and records the preserved CLI pair `d59e726e...` / `e2eba4c7...`. The set is no longer the four delivered rows alone; it is the eleven rows in 5.

`docs/sqlite-surface-reconciliation-rfc.md`, export table after `:226`: insert five rows, verbatim from 5, for the non-regular target, the authority target, the unreadable target, the appeared entry and the changed entry. Split the current write row at `:231`: an open-time `OSError` maps to row 7, while staging, link, replace and fsync failures map to row 11. Replace any wording that implies a directory or FIFO fails at staging. The symlink row keeps its "file, missing path or itself" wording, and the route does not echo exception text for any row in 5 because every text is a fixed constant; the `runevidence` handler's `str(exc)` branch (`src/runevidence/cli.py:601`) therefore never receives a path from this guard.
