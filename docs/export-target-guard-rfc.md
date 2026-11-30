# Export target guard: refuse to replace an existing authority document

Status: DESIGN PROPOSAL, v3. Nothing is implemented by this document. It is based on source review of `main` at `65da4f353b0375bd6430f46430867198e9683175` (`65da4f3`). No route, test or writer was executed. v1 (`e57d828`) and v2 (`4250ee9`) were reviewed; v3 folds every revision item and changes no other decision. The **S3P3P7 PERSISTENCE SAFETY HOLD remains in force**.

## 0. Changes in v3

1. **Open errors and flags.** `NotADirectoryError` means the target is absent, so the delivered write-failure text is unchanged. `ENXIO` / `EOPNOTSUPP` from `open` (a Unix socket) is resolved by `lstat` to the not-regular text. `O_CLOEXEC` and `O_NOCTTY` join the flags (3.2), and step 2 and the matrix are reconciled (3.2, 6.2).
2. **Casefold on macOS.** `os.path.normcase` is an identity function in `posixpath`, so the delivered case test is false on macOS and v2's conditional fold never ran there. The name backstop folds unconditionally and states the harmless over-refusal on case-sensitive filesystems (3.4), with a test that exercises the branch (8).
3. **Future-schema correction.** A declared `0.12` is rejected at `/schema_version` even with no new field, so all future-version documents at non-canonical names are replaceable; the only loadable no-new-field case is a newer document that omits `schema_version` (2.3). A 0.12 no-unknown-field fixture is added (8).
4. **Reads and bytes.** Step 7 loops reads to EOF or cap plus one; the over-cap prefix is the 16 header bytes plus up to 4096 more; `parse_manifest_source` takes bytes and decodes internally (3.2).
5. **New-path publish and race test.** A link error is resolved by comparing the output inode with the staging inode, and an unresolved error refuses without claiming nothing was written (4.3). Matrix rows are qualified for the link-unsupported fallback, and the appeared-entry test uses a module-local publish hook that really runs `os.link` (3.6, 8).
6. **Compatibility list.** Section 6.1 adds the appeared-entry row 8, the over-16 MiB or member-unresolvable workspace, and the parent `ENOTDIR` / `ENAMETOOLONG` / `EACCES` moves, and is now stated as exhaustive (6.1).
7. **Tests.** Everyday SQLite re-export with `--force`, both over-cap first-byte rows, a 16-byte read assertion, the casefold branch, an unreadable target, a hard link to authority, a corrupt `rungraph.json.bak`, and both 0.12 documents (8).
8. **Wording and anchors.** Section 3.5 says damaged, the value-free claim excludes row 10, the Windows flag term is explained, the `_publish` comparison is qualified, the case test is no longer the trigger, whitespace is JSON's four bytes, and every cited line is corrected (3.2, 3.4, 5, 7, Appendix A).

Carried forward unchanged: the problem, the shared classifier, the single refusal-text family, exit 2, and the non-goals.

## 1. Problem and scope

The delivered authority decision is that JSON manifests and workspace documents are canonical and SQLite is a derived, disposable shadow (`docs/sqlite-authority-boundary-and-cutover-rfc.md:7`). The export routes do not enforce that boundary on their output path:

```text
runevidence db-export A --output B/runevidence.json --force
rungraph db-export A --output B/rungraph.json --force
```

`A` is a valid input, `B` is an unrelated authority document, and the command replaces `B` with cache bytes, prints success and exits 0. There is no backup, no writer lock and no content comparison on this path.

The cause is visible in source. The manifest route refuses a symlink (`src/runevidence/db_export.py:52-53`), the loaded input (`:54-55`) and an existing output without `--force` (`:56-57`), then stages and replaces (`:58-63`, `:146`). The workspace route refuses a symlink, the loaded document and every loaded member manifest (`src/runevidence/workspace_db.py:83-89`), then stages and replaces (`:97-102`, `:141`). An unrelated authority document at `--output` is none of those inputs, so `--force` authorizes its destruction.

The delivered SQLite surface guard covers only inputs of the running command. The gap is a missing output classification, not a missed input path.

In scope: both export routes, one shared target guard, the fixed texts in 5, the ordering in 4, the documentation in 7 and the tests in 8. Out of scope: every other command, the cache schema, the export format, the document formats and all other writers.

Facts and inference are separated. Route registrations, code paths, texts and bounds are read from source. "Authority" is a policy definition in 2.1, not a runtime proof.

## 2. Authority documents

### 2.1 Definition

An **authority document** is bytes that one of the project's own strict readers accepts:

- **Manifest.** `parse_manifest_source` (`src/runevidence/manifest.py:406-452`) must accept. It decodes with `_unique_object`, `_nonfinite_constant` and `_finite_float` (`:412-417`), resolves the non-finite markers (`:417`), then calls `validate_manifest` (`:321-347`), which dispatches 0.4 through 0.11 and otherwise uses the base `Manifest` (`extra="forbid"`, `src/runevidence/models.py:490`). The non-finite rule is not "reject all": a marker is permitted exactly at `results[<int>]["value"]` and rejected at every other path (`src/runevidence/manifest.py:254-277`). Accepted content covers 0.1 through 0.11; a document declaring `0.12` or later is rejected at `/schema_version` (2.3).
- **Workspace.** The strict decode plus `Workspace.model_validate` from `load_workspace` must accept (`src/runevidence/workspace.py:421-437`): `json.loads` with `_no_duplicate_keys` and `_no_constants` (`:431-433`), then `Workspace.model_validate` (`:434-435`, model at `:222-231`, `extra="forbid"` at `:83-84`). The classifier deliberately stops before the 16 MiB admission test and before `_resolve_members`, so size and member folders on disk are irrelevant.

Canonical names are `runevidence.json` (`src/runevidence/models.py:95`) and `rungraph.json` (`src/runevidence/workspace.py:26`). `init --force` writes `runevidence.json.bak`, `.bak.2`, `.bak.3` and so on, never deleting them (`src/runevidence/models.py:96-115`); the guard applies the same generation grammar to `rungraph.json`.

The class is content based, so a renamed document is protected. A canonical name is protected even when the content is damaged, which is the name backstop in 3.4. An existing SQLite cache is not authority: every cache this project writes starts with the SQLite header, and no document writer emits it.

### 2.2 Current sequence

| Step | Manifest route | Workspace route |
| --- | --- | --- |
| 1 | symlink refusal (`db_export.py:52-53`) | symlink, document, member refusals (`workspace_db.py:83-89`) |
| 2 | loaded-input refusal (`:54-55`) | same, inside step 1 |
| 3 | existing file without `--force` (`:56-57`) | existing file without `--force` (`:95-96`) |
| 4 | parent `mkdir`, sibling staging (`:58-63`) | parent `mkdir`, sibling staging (`:97-102`) |
| 5 | fsync then `os.replace` (`:146`) | fsync then `os.replace` (`:141`) |

No directory fsync, backup or lock exists on either route. `os.replace` is atomic for the directory entry but has no content predicate: it replaces whatever entry is at the path at that instant.

### 2.3 Future-schema limitation

`validate_manifest` (`src/runevidence/manifest.py:321-347`) dispatches only `0.4` through `0.11`. Every other `schema_version` value falls through to the base `Manifest`, whose field is `Literal["0.1", "0.2", "0.3"]` with a `0.1` default (`src/runevidence/models.py:2207`, comment at `:42`). A future-version document is therefore rejected at `/schema_version` even when it carries no new field, so `parse_manifest_source` raises `ManifestLoadError` and a non-canonical document is classified non-authority and replaced under `--force`. All future-version documents at non-canonical names are replaceable. The only no-new-field case the base model can accept is a newer document that omits `schema_version`, because omission defaults to `0.1`; that document is loadable and is protected. The canonical-name backstop protects any future document at a canonical name or generation, whatever it declares. This is a stated false negative of content classification, not a guard defect: the guard can only trust the readers in this checkout.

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

1. **Open as given.** `flags = O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_BINARY | O_CLOEXEC | O_NOCTTY`, where each optional flag is `getattr(os, "O_NOFOLLOW", 0)` and so on, and the two error names are read as `getattr(errno, "ENXIO", None)` and `getattr(errno, "EOPNOTSUPP", None)`. `O_CLOEXEC` keeps the descriptor out of child processes and `O_NOCTTY` stops a terminal target from becoming controlling. Outcomes: `FileNotFoundError` means no entry, so return `existed=False` without classifying and let the caller stage and publish; `NotADirectoryError` means a parent component is a file, so also return `existed=False` and let the delivered `mkdir` / staging path raise its existing write failure, row 11; `ENXIO` or `EOPNOTSUPP` (a Unix socket refused by `open`) triggers `os.lstat(output)` and a not-regular classification, row 5, with row 7 only when `lstat` cannot show a non-regular entry; any other `OSError` raises the unreadable text. `Path.resolve()` is never called, so a symlink loop in a parent component surfaces as `OSError(ELOOP)`, never as the pre-3.13 `RuntimeError("Symlink loop from ...")`. On Windows `O_NOFOLLOW` is absent and its term is 0, so the open follows a link; the delivered final-component `islink` check runs first, and a link that appears later is seen at the recheck as a type change, row 9.
2. **Type check.** `info = os.fstat(fd)`; require `stat.S_ISREG(info.st_mode)`. A directory, FIFO or device that opens raises the not-regular text. `O_NONBLOCK` makes a FIFO open return at once instead of blocking for a writer, which is the v1 hang. A Unix socket is the step 1 case, not this one. `fstat` is authoritative because it describes the opened object, not the path.
3. **Identity.** Record `existed=True` and `(info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)` from this `fstat`, before any read (4.3).
4. **Name backstop.** If `_is_authority_name(output.name)` holds (3.4), raise the authority text without reading. This precedes the header test, so a canonical name is refused whatever its bytes.
5. **Header.** Read the first 16 bytes into the buffer, looping short reads until 16 bytes or EOF. `b"SQLite format 3\x00"` means a cache: close and classify non-authority, at any size. This is the only check that runs before a large read.
6. **Over cap.** If `info.st_size > MAX_AUTHORITY_BYTES`, read up to `PREFIX_BYTES = 4096` more bytes from the same descriptor, so the prefix is the 16 header bytes plus at most 4096 (4128 total), and classify on that prefix alone. Whitespace means JSON's four bytes, `0x20`, `0x09`, `0x0A` and `0x0D`. No non-whitespace byte means inconclusive and therefore authority; a first non-whitespace byte of `{` means authority; any other first non-whitespace byte means non-authority. If the prefix read reaches EOF while `fstat` reported a larger size, re-read `fstat`: when the new size is at most the cap, continue step 7 from the current offset with the bytes already read.
7. **Under cap.** Read on from the same descriptor in a loop until `os.read` returns `b""` or the total reaches `MAX_AUTHORITY_BYTES + 1`; a short read is never treated as the whole file. If the total exceeds the cap, apply the step 6 first-byte rule to those bytes. Otherwise close and call `parse_manifest_source(output, data)` with the bytes: the helper takes bytes and decodes UTF-8 internally (`src/runevidence/manifest.py:406-417`), so the guard does not pre-decode. Success means authority.
8. **Workspace.** On manifest failure, run `json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constants)` and `Workspace.model_validate(raw)`, both imported from `src/runevidence/workspace.py`, with no `_resolve_members` and no `MAX_WORKSPACE_BYTES` admission test. Success means authority.
9. **Failure class.** Only `ManifestLoadError`, `WorkspaceError`, `ValueError` and `RecursionError` mean "not a loadable document"; `WorkspaceError` and pydantic's `ValidationError` are `ValueError` subclasses, and the workspace strict decode raises `UnicodeDecodeError` / `JSONDecodeError`, also `ValueError`. `MemoryError` and every other exception mean authority (fail closed). The classifier deliberately does not copy `load_workspace`'s blanket `except Exception` (`src/runevidence/workspace.py:436-437`), which would turn an allocation failure into "invalid document".

The descriptor is closed in a `finally` on every path, including the over-cap and name-backstop returns.

### 3.3 The cap

`MAX_AUTHORITY_BYTES = 128 * 1024 * 1024` equals the delivered TensorBoard per-file read cap (`src/runevidence/checks/files.py:314`), so it adds no new size vocabulary. It bounds **bytes read from the target**, not peak memory: UTF-8 decode plus `json.loads` plus pydantic validation can hold several times the document size, and a 128 MiB document can therefore exhaust the process. That is admitted. If allocation fails, `MemoryError` is caught by step 9 and the file is refused as authority. The cap never converts an unread authority candidate into a replacement: an over-cap file is either non-authority by its first byte or refused.

Manifests have no reader bound (`parse_manifest_source` reads what it is given), so a document above the cap is real; the cap only decides when the guard stops proving non-authority.

### 3.4 Name backstop

`_is_authority_name(name)`:

1. Casefold unconditionally, then strip trailing `" "` and `"."`, which Windows ignores in a final component and which the guard applies on every platform for consistency. The fold does not depend on the platform: `os.path.normcase` is an identity function in `posixpath`, so the delivered `_is_case_insensitive()` test (`src/runevidence/workspace.py:60-61`) is false on macOS, whose default APFS is case-insensitive, and v2's conditional fold never ran there.
2. Compare with each canonical name, casefolded the same way.
3. Accept the same generation grammar as `_BACKUP_RE` (`src/runevidence/models.py:99-108`): `BASE`, `BASE.bak`, `BASE.bak.N` for `N` a positive integer with no leading zero. `backup_generation` covers only `runevidence.json`; the guard uses one shared helper for both bases and a test asserts the two agree for `runevidence.json`.

The unconditional fold has one cost on a case-sensitive filesystem: `RUNEVIDENCE.JSON` and `runevidence.json.` are distinct names that would not collide with the canonical path, yet they now get the authority text. The refusal is harmless: no bytes are written or lost, and the same bytes under a canonical name would be refused anyway. Accepting that over-refusal buys one backstop that behaves identically on case-sensitive Linux, case-insensitive macOS and Windows, instead of one that silently disappears on macOS. `_is_case_insensitive()` remains where member resolution uses it (`src/runevidence/workspace.py:390`); the guard does not call it.

Remaining spelling residuals, all of which still run the content path: an 8.3 short alias (`RUNEVI~1.JSO`), an NFD spelling on a filesystem that stores or returns NFD, and a compatibility-normalized spelling. The backstop folds case and trailing dots and spaces only; it does not fold NFD into NFC or apply NFKC. For those spellings a loaded document is still caught by steps 7 and 8; only a damaged document under such a spelling escapes the backstop and is replaceable.

### 3.5 False positives and negatives

False positives (refused, exit 2, nothing written): a fixture, test vector or archived copy under any name; a cache or other file at a canonical name or generation; a case-distinct or trailing-dot spelling on a case-sensitive filesystem (3.4); a non-authority file above the cap that starts with `{` or is all whitespace. None can lose data.

False negatives (still replaceable): a corrupt document at a non-canonical name, including a hard link to one (6.1, 8); a future-schema document at a non-canonical name (2.3); a damaged document under a spelling residual (3.4); a document swapped in after the recheck (4.3, narrowed but not closed).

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
def _publish_new(staging: Path, output: Path, identity: TargetIdentity) -> None:
def _before_publish_new() -> None:  # module-local no-op injection point

class PublishUncertain(ValueError):  # carries row 11's constant only

def _is_authority_name(name: str) -> bool:
def _classify_authority(fd: int, info: os.stat_result) -> bool:
```

The guard returns a record for `existed=False` and for a classified regular file, and raises for rows 5 through 7. There is no "verdict" flag a caller could ignore: the only way past the guard is a normal return. `_classify_authority` is the read-and-parse half (steps 5 through 9), separated so the new-path test can patch it to raise and prove it is not called. `_publish_new` is the exclusive publish half (4.3), and `_before_publish_new` is the module-local hook the appeared-entry test uses after the recheck. Both export functions call the guard in place of their `lexists` test and hand the record to the publish step: `existed=False` goes to `_publish_new`, and `existed=True` goes to `_recheck_target` then `os.replace`.

## 4. Order, precedence and the race

### 4.1 Insertion point

The guard call replaces the `lexists` read and returns the identity record:

- Manifest: after `src/runevidence/db_export.py:54-55`, before `:56-57`, so the function becomes symlink, input, **guard**, exists-without-force, staging, publish.
- Workspace: after `_refuse_export_target(...)` (`src/runevidence/workspace_db.py:83-89`), before `:95`.

It runs before `output.parent.mkdir` (`db_export.py:58`, `workspace_db.py:97`) and before staging is created (`:59`, `:98`). On refusal no parent is created when it was missing, no staging file exists and no byte at the target is touched.

### 4.2 Precedence

1. **Symlink.** The existing final-component check runs first and keeps its text. On POSIX a symlink that appears later is refused by the `O_NOFOLLOW` open (unreadable text). On Windows `O_NOFOLLOW` is 0, so that link is followed and its target classified; a non-authority target is then seen as a type change at the recheck (row 9). Both are races, not the delivered check.
2. **Loaded input.** The loaded input is authority by definition, so the input guard runs first and keeps `over the input manifest`, `over the input workspace document` and `over an input member manifest`.
3. **Type before name.** A directory named `runevidence.json` gets the not-regular text, because it cannot be a document.
4. **Name before content.** A canonical name is refused without a read; the matrix therefore gives the authority text to a canonical name even when the bytes are SQLite.
5. **Unreadable before the generic refusal.** The guard opens before the no-force check, so an unreadable existing target gets the unreadable text with or without `--force`.
6. **Authority before the generic refusal.** Without `--force` an authority target prints the authority text, not `<path> already exists; use --force to replace it`, because `--force` cannot authorize it.
7. **A new path is unaffected.** `FileNotFoundError` returns `existed=False` and the export proceeds as today, creating parents.
8. **An existing non-authority file is unchanged in outcome.** Replaced with `--force`, generic refusal without.

Parent-path failures are decided at the same open: a parent component that is a file (`ENOTDIR`) is treated as absent, so the delivered `mkdir` failure still prints row 11; `EACCES`, `ENAMETOOLONG` and a parent `ELOOP` raise at the open and become row 7 before any staging exists.

### 4.3 The race, narrowed

The guard classifies one object and publish replaces a path entry later. The guard therefore records `(st_dev, st_ino, st_size, st_mtime_ns)` from the classification `fstat`, or `existed=False`, and `_recheck_target(output, identity)` runs immediately before publish:

| Observation at recheck | Meaning | Outcome |
| --- | --- | --- |
| `existed=False`, `lstat` raises `FileNotFoundError` or `NotADirectoryError` | still new, or the parent is still not a directory | `_publish_new` |
| `existed=False`, `lstat` succeeds | appeared | appeared text |
| `existed=True`, `lstat` raises `FileNotFoundError` | vanished | changed text |
| `existed=True`, not `S_ISREG` | replaced by another type | changed text |
| `existed=True`, `(dev, ino, size, mtime_ns)` differs | replaced or edited | changed text |
| `existed=True`, tuple equal | unchanged | `os.replace` |

`os.lstat`, not `os.stat`, so a link is seen as a link. This recheck is O(1): one `lstat` and four integer comparisons, no read and no parse. For `existed=False`, `NotADirectoryError` joins `FileNotFoundError` as "no entry": both describe the same absent target under a parent that is not a directory, and the pre-staging `ENOTDIR` case never reaches this recheck because `mkdir` fails first. Any other `lstat` error on a new path is row 9, because absence can no longer be proved. v1 rejected the recheck because it would "double the read and validation cost"; that premise is false and is withdrawn. The residual is a write that preserves inode, size and nanosecond mtime inside one timestamp tick, which no path-based check can see.

**New path publish.** `_publish_new` is shaped like `db_import._publish` (`src/runevidence/db_import.py:353-359`) but is not identical: `_publish` maps every non-`FileExistsError` to `db-import: could not write the destination.`, while `_publish_new` adds the identity comparison and the fallback below. It runs in order:

1. Re-run the absence recheck, then call the module-local no-op `_before_publish_new()`.
2. `os.link(staging, output)`.
3. On `FileExistsError` or any other `OSError`, compare `os.stat(output)` with the staging `fstat`: the same `(st_dev, st_ino)` means the link took effect before the error was raised, so return success and let the route's existing `finally` unlink staging, which is now a second name of the published inode.
4. No identity match and `FileExistsError`: the appeared text (row 8). Nothing of ours is at the path, because a matching entry would have matched the staging inode.
5. No identity match and an errno in `{EPERM, EOPNOTSUPP, EXDEV}`: the link-unsupported fallback re-runs the absence recheck and then calls `os.replace`. The recheck-then-replace window returns, and an entry created inside it is overwritten; the fallback is recorded, not hidden. A recheck failure is row 8 and a replace failure is row 11.
6. No identity match and any other errno: row 11, whose text makes no claim about what reached the disk. This path raises a module-local `PublishUncertain` (a `ValueError` subclass carrying only row 11's constant); `src/runevidence/cli.py:600-601` handles it before its generic `ValueError` branch and prints row 11 without the `Nothing was written.` suffix (`:616`), so the combined output does not assert something the guard cannot prove. `src/runevidence/rungraph_cli.py:563-564` needs no change because `_error` prints only the envelope. Every other row keeps the delivered suffix.

A successful publish is still not a durability claim and does not touch the hold.

## 5. Refusal texts

All export texts live in `src/runevidence/db_export.py`; `workspace_db.py` imports them, as it already imports `FORMAT`. Rows 1 through 9 and row 11 are fixed and value-free: they interpolate no path, name, size, hash or content, and exit 2 through the handlers in `src/runevidence/cli.py:591-617` and `src/runevidence/rungraph_cli.py:552-567`. Row 10 keeps its delivered `<path>` interpolation.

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
| 11 | staging, link, replace or fsync failed | `db-export: the cache could not be written.` | both | unchanged text |

Rows 8 and 9 mirror the import texts (`src/runevidence/db_import.py:54-59`) without reusing the `db-import` prefix. No existing text changes and no flag is added; the only code change touching a delivered text is the one conditional suffix described in 4.3.6. Row 11 is the only text used where the guard cannot prove the disk is unchanged, namely a new-path link that failed after the recheck without a staging-identity match; its text is unchanged. The generic row 10 keeps its path interpolation, which is the delivered carve-out for this refusal.

## 6. Compatibility and matrix

### 6.1 Deliberate behavior changes

1. **An existing unreadable target is now refused.** Today `--force` replaces a mode-000 cache because the route never opens it; now the guard opens it, `EACCES` yields row 7, and the bytes survive. With no `--force` the same target also moves from the generic text to row 7.
2. **A no-force existing target pays a bounded read and parse.** Today the route answers from `lexists`; now it opens, type-checks, possibly reads up to 128 MiB and parses before printing the generic refusal. The cost exists only for an existing target, and it is what makes row 6 precede row 10.
3. **A directory, FIFO or other special file gets row 5, not "fails at staging".** The refusal is now a target-type decision before staging, so no `.NAME.tmp-PID` file is attempted. A Unix socket gets row 5 through the `ENXIO` / `EOPNOTSUPP` and `lstat` path in 3.2.1.
4. **Windows directory targets** reach row 7 instead of row 5, because `os.open` refuses to open a directory on Windows; the outcome is still a fixed-text refusal with no write.
5. **A cache at a canonical name is now refused.** It was replaceable with `--force`; the name backstop makes it row 6, as it does for a SQLite file at a `.bak` generation. The unconditional fold also refuses a case-distinct or trailing-dot spelling on a case-sensitive filesystem (3.4). This is the admitted false positive in 3.5.
6. **An overwrite of an existing non-authority file now rechecks identity before `os.replace`.** Normal single-process behavior is unchanged; a concurrent edit is refused with row 9 instead of overwritten.
7. **A new-path export no longer overwrites an entry that appears after classification.** Today `os.replace` replaces that entry silently; now the recheck and `os.link` produce row 8, and the appeared bytes survive.
8. **A workspace document over 16 MiB, or with a member path that cannot resolve, is now authority.** The classifier stops before the size admission and before `_resolve_members`, so a document `load_workspace` would refuse for size or member resolution is row 6; today `--force` replaces it.
9. **The three parent-path errors are now selected before staging.** `ENOTDIR` selects row 11 through the absent path, so its delivered write-failure text is unchanged; `ENAMETOOLONG` and `EACCES` select row 7; a parent `ELOOP` is the same row 7 move. Today all three reach the generic write failure after `mkdir` or staging.

The list is exhaustive: every user-visible difference from `main` on these two routes is one of these nine items.

### 6.2 Matrix

Rows are exhaustive for the stated entry types; anything else reaches the existing write-error mapping.

| Existing target | `--force` absent | `--force` present |
| --- | --- | --- |
| No entry (new path) | created via `os.link`; on a link-unsupported filesystem, via recheck-then-`os.replace`, which reopens a window | same |
| Loadable manifest, any name | row 6 | row 6 |
| Loadable workspace document, any name | row 6 | row 6 |
| Workspace over 16 MiB, or a member path that cannot resolve | row 6 | row 6 |
| Canonical name or generation, readable, any bytes, including SQLite | row 6 | row 6 |
| Non-loading JSON or non-JSON under the cap, non-canonical | row 10 (after the read) | replaced |
| SQLite header, non-canonical, any size, including an ordinary re-export | row 10 | replaced |
| Over cap, first non-whitespace byte `{` | row 6 | row 6 |
| Over cap, all JSON whitespace | row 6 | row 6 |
| Over cap, first non-whitespace byte not `{` | row 10 | replaced |
| Symlink, final component | row 1 | row 1 |
| Loaded input or member, including a hard link | row 2, 3 or 4 | row 2, 3 or 4 |
| Hard link to an unrelated authority document | row 6 | row 6 |
| Directory | row 5 (row 7 on Windows) | same |
| POSIX FIFO | row 5 | row 5 |
| Unix socket (`open` raises `ENXIO` / `EOPNOTSUPP`) | row 5 | row 5 |
| Character or block device | row 5 | row 5 |
| Unreadable: `EACCES`, `ENAMETOOLONG`, `ELOOP`, parent loop | row 7 | row 7 |
| Parent component is a file (`ENOTDIR`) | row 11 via the absent path | row 11 via the absent path |
| Declared future-schema non-canonical manifest, including 0.12 with no new field | row 10 | replaced |
| Corrupt non-canonical file, including a hard link to one | row 10 | replaced |
| Entry appeared during a new-path export | row 8 | row 8 |
| Entry vanished or changed identity during export | row 9 | row 9 |
| New-path link failed and the entry is not the staging inode | row 11, with no "nothing was written" claim | same |

## 7. Documentation and delivered-doc amendments

Runtime docs:

- `src/runevidence/cli.py:4197,4200`: route help states the authority, type and unreadable refusals; `--force` help narrows to "replace an existing non-authority file". `:591-592` docstring gains one sentence and exit 2.
- `src/runevidence/rungraph_cli.py:831,834`: the same narrowing, plus a one-line docstring on the handler at `:552`.
- `README.md:384,437`: each `db-export` row states that a new path is created, that an existing authority document, non-regular target or unreadable target is refused, and that `JSON remains the authority`.
- `docs/rungraph-workspace.md:128-132`: the bullet currently names the workspace-document, member and symlink refusals, three of the four delivered rows (1 through 4). It gains the authority, non-regular and unreadable refusals and states that `--force` replaces only a readable, non-authority regular file.

The README rows and the guide bullet also state the no-force cost: an existing target is opened and may be read and parsed before the generic `already exists` refusal, so the guard can place the authority refusal first. That cost is the visible price of 4.2.6 and is documented where users read the command, not only here.

Delivered docs whose refusal set is currently closed:

- `docs/sqlite-authority-boundary-and-cutover-rfc.md:119,123`: append to both cache-builder rows "It also refuses an output that is an authority document or cannot be ruled out as one, an output that is not a regular file, and an output that cannot be read", pointing at section 5 here as the single text list.
- `docs/sqlite-surface-reconciliation-rfc.md:225-233`: add rows 5 through 10 after line 230, with row 10 keeping its delivered path interpolation and marked as the carve-out; restate the `db-export` write row so an open-time `OSError` maps to row 7 while staging, link, replace and fsync failures map to row 11; replace the directory/FIFO implication that they fail at staging.
- Both docs gain one append-only dated note naming this RFC, the closed set and the preserved CLI pair. The earlier citation (`sqlite-authority-boundary-and-cutover-rfc.md:1-5`) is corrected to `:7`, and the `:119` / `:123` citation is exact.

Pins: the `cli.py` help edit changes its bytes, so `CLI_HASH` (`tests/test_experimental_cli_parser_contract.py:233-237`) is recomputed as an LF/CRLF pair. The current pair `d59e726e9f325a35b9c4c6ecc3ecceda42b77194d18a0a05b82f55b166a6194d` (LF) and `e2eba4c7d2a4d78222c6641dab19f15bbb99b34fb2a39a928c4f1da9dcd89082` (CRLF) is preserved: it is added as `HISTORICAL_40_ROUTE_PRE_EXPORT_TARGET_CLI_HASH` and joined to the `historical` union expression at `:307-314`, the same pair is added to the current-pin disjointness assertion at `:360-366`, and the pair is recorded in the dated note that each of the two delivered docs gains. Both places therefore name history, never a current pin. `rungraph_cli.py` is not pinned. If the help wording changes again, the pair moves in the same edit.

## 8. Tests

All cases live in `tests/test_db_export.py` and `tests/test_workspace_db.py`. Every document fixture uses a **non-canonical** name (`payload.json`, `other.document`, `alias.sqlite`) so the name backstop does not short-circuit the content path; one canonical-name case is kept per kind for the backstop itself. Every refusal asserts the exact text, exit 2, unchanged bytes at the target and no `.NAME.tmp-*` left. The table has 29 rows: rows 1 through 28 are new or extended, and row 29 names the delivered cases that must not change.

| Case | Route | Expectation |
| --- | --- | --- |
| Unrelated loadable manifest at `--output` | both, with and without `--force` | row 6, bytes unchanged |
| Unrelated loadable workspace document | both, with and without `--force` | row 6, bytes unchanged |
| Legacy non-finite manifest with `NaN`, `Infinity` and `-Infinity` at `results[*].value`, non-canonical | runevidence | row 6; proves the real token rule |
| Manifest with `NaN` outside `results[*].value`, non-canonical | runevidence | replaced; proves the rule is path-specific |
| Workspace over 16 MiB with member folders absent | rungraph | row 6; proves no admission limit |
| Workspace with a member path that cannot resolve | rungraph | row 6; proves no `_resolve_members` |
| `runevidence.json.bak`, `.bak.2`, `rungraph.json.bak`, `.bak.3`, corrupt bytes | both | row 6 |
| Hard link to an unrelated authority document | both | row 6; original inode `nlink` and bytes unchanged |
| Hard link to a corrupt non-canonical file | both | replaced; the other link keeps the corrupt bytes (pins the 3.5 false negative) |
| Directory | both | row 5; directory still exists and is empty of staging files |
| POSIX FIFO (`os.mkfifo`, skipped on Windows) | both | row 5; run in a child process with a 30 s timeout to prove no hang |
| Unix socket (POSIX only) | both | row 5; exercises the `ENXIO` / `EOPNOTSUPP` and `lstat` branch |
| Over-cap file of 200 spaces, cap monkeypatched to 64 | both | row 6 (all-whitespace is inconclusive) |
| Over-cap file of 200 bytes starting `{` | both | row 6 (first-byte rule, not a parse) |
| Over-cap file of 200 bytes starting `[` | both | replaced; row 10 without `--force` |
| Non-canonical SQLite cache, everyday re-export with `--force` | both | replaced; without `--force` row 10 |
| Non-canonical SQLite header, `os.read` spy | both | at most 16 bytes read; kills a header test moved after a full read |
| Unreadable target (`chmod 000`, skipped as root) | both | row 7 with and without `--force` |
| Symlink loop parent (`loop -> loop`, target `loop/x.json`) | both | row 7, no traceback |
| Damaged `RUNEVIDENCE.JSON` (casefold branch) | both | row 6; kills a fold conditional on `_is_case_insensitive()` on POSIX |
| Canonical name with a trailing dot (POSIX only) | both | row 6; pins the admitted over-refusal |
| Unknown-schema `0.12` manifest with an unknown field, non-canonical | runevidence | replaced (pins 2.3) |
| `0.12` manifest with no unknown field, non-canonical | runevidence | replaced; `schema_version` alone rejects it |
| SQLite cache at a canonical name | both | row 6 (pins 6.1.5) |
| New path, missing parent, classifier patched to raise | both | exit 0, parent created, patched classifier never called |
| Identity change injected at the recheck | both | row 9; original bytes unchanged |
| Entry appeared for a new path (hook patched after the recheck) | both | row 8; `os.link` ran, the `FileExistsError` branch fired, appeared bytes survive |
| New-path link error with a non-staging entry | both | row 11; text mode contains no `Nothing was written.` |
| Loaded input, member, symlink, hard link | both | existing tests unchanged: `test_db_export.py:44-89`, `test_workspace_db.py:439-497` |

The identity-change test wraps `_recheck_target`, so the injection lands exactly at the documented instant. The appeared-entry test patches the module-local `_before_publish_new()` to create the entry after the recheck, so the real `os.link` runs and raises `FileExistsError`; patching `_publish_new` itself would skip that branch. Patching `db_export.os.replace` instead mutates the process-global `os` module that `workspace_db`, `db_import` and every other caller share; the patch is allowed only when no other test's file work can run concurrently, because monkeypatch restores it at teardown but not during the test. The design keeps the publish primitive patchable but does not require that patch.

## 9. Verification plan

1. Focused: the two test files under the repository's capped command form.
2. Full suite on Python 3.12: `PYTHONPATH=src:packages/runevidence-tensorboard/src .venv/bin/python -m pytest -q`.
3. Full suite on Python 3.10 with pydantic 2.6, the recorded minimum.
4. Mutation probes, each failing a named test: remove the guard; move it before the input guard; move it after the existence check; drop `O_NONBLOCK`; drop the `S_ISREG` check; map `ENXIO` to unreadable; accept SQLite after a manifest parse; read the header after the full file; flip the over-cap branch to allow; treat all-whitespace as non-authority; remove the `.bak` grammar; make the fold conditional again; skip the recheck; skip the staging-identity comparison; use `os.replace` for a new path; assert `Nothing was written.` on the ambiguous row; change a text.
5. CLI pin refresh and both historical-union assertions.
6. Docs-contract test after the README and guide edits.
7. Packaging is not re-run; no dependency changes.

## 10. Decisions requested

1. Admit the target guard on both `db-export` routes with the eleven texts in 5 and exit 2.
2. Adopt the open/type/identity guard in 3.2 and 4.3, including the link publish, the staging-identity comparison, the named fallback and the one suppressed text-mode suffix.
3. Accept 2.3, 3.4 and 3.5 as the false-positive and false-negative set.
4. Confirm 6.1 as the exhaustive behavior change list and 7 as the full documentation scope.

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
- One append-only dated note after the table points at section 5 of this RFC as the closed text list and records the preserved CLI pair `d59e726e...` / `e2eba4c7...`. The set is no longer the four delivered rows (1 through 4); it is the eleven rows in 5.

`docs/sqlite-surface-reconciliation-rfc.md`, export table after `:230`: insert six rows, rows 5 through 10 verbatim from 5, for the non-regular target, the authority target, the unreadable target, the appeared entry, the changed entry and the path-bearing generic no-force text. That brings the table to the same eleven rows as section 5; section 8's suite is 29 cases. Split the current write row at `:231`: an open-time `OSError` maps to row 7, while staging, link, replace and fsync failures map to row 11. Replace any wording that implies a directory or FIFO fails at staging. The symlink row keeps its "file, missing path or itself" wording, and the route does not echo exception text for any row in 5 because every text is a fixed constant; the `runevidence` handler's `str(exc)` branch (`src/runevidence/cli.py:601`) therefore never receives a path from this guard.
