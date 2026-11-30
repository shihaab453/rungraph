# Export target guard: refuse to replace an existing authority document

Status: DESIGN PROPOSAL, v15. Nothing is implemented by this document. It is based on source review of `main` at `65da4f353b0375bd6430f46430867198e9683175` (`65da4f3`). No route, test or writer was executed. v1 (`e57d828`), v2 (`4250ee9`), v3 (`8e726b8`), v4 (`46df4a4`), v5 (`90f41a0`), v6 (`6da4c50`), v7 (`c378b44`), v8 (`52338ce`), v9 (`edd6400`), v10 (`de4d8ad`), v11 (`fcfcf7b`), v12 (`3f11444`), v13 (`1bbe5fe`) and v14 (`6aa1d9e`) were reviewed; v15 folds every revision item and changes no other decision. The **S3P3P7 PERSISTENCE SAFETY HOLD remains in force**.

## 0. Changes in v15

Items 1 through 3 are new in this version. Items 4 through 9 carry v14 decisions; item 8 gained the socket cases and item 9 the wording corrections named there.

1. **The socket follow-up is total (new).** In 3.2.1 the `ENXIO` / `EOPNOTSUPP` follow-up stat runs through the `_lstat(output)` seam and every outcome is defined: a non-regular entry is row 5; `FileNotFoundError` is absence, so the run stages and the recheck decides; a regular entry means the socket was replaced while it was being inspected, and there is no descriptor to classify the replacement, so it is row 7 with no write; and any other result or `lstat` failure is row 7. The matrix keeps the gone row and adds the regular-replacement row. 3.2.1, 6.2.
2. **Tests for the socket follow-up (new).** An `ENXIO` / `EOPNOTSUPP` open with nothing on disk exits 0 with the cache published; the same injection with an unrelated entry at the recheck is row 8; and a socket replaced by a regular file before the follow-up is row 7 with no write. The suite is 105 new or extended cases in 8 and Appendix A, and a third path-scoped `os.open` wrapper is permitted for the injection. 8, Appendix A.
3. **A late `ENOTDIR` on a new path is row 12 (new).** 6.1.10's `ENOTDIR` sentence is qualified to the open, and a first-recheck or post-link `ENOTDIR` on a new path is row 12 where `main` prints row 11; it is added to the exhaustive list as 6.1.18. 4.3, 6.1.10, 6.1.18.
4. **A first-recheck `NotADirectoryError` is absence, not row 12 (carried).** For a new path, both `FileNotFoundError` and `NotADirectoryError` at the first pre-publish absence recheck proceed to the link attempt, exactly as the recheck table says, and the generic lookup row excludes that case as well as the raised-link case. A test patches the first recheck to raise, restores the parent before `_link`, and requires a verified link and exit 0. 4.3 and 6.2.
5. **A non-`EEXIST` link failure whose post-link check raises `NotADirectoryError` takes the absent branch and the second recheck (carried).** At that second recheck a different entry is row 12 and `_replace` is never called, while a strong or weak match is exit 0; continued absence, including a second `NotADirectoryError`, is the only path to the fallback replace. The matrix row and a call-count test say so, `EEXIST` is described as proving an entry was at the path during the call, not that it never existed, and a second-recheck match after a raised link is exit 0 for both errno classes.
6. **The directory cells say `openable directory` (carried).** An openable directory is row 5; an unopenable directory, including every directory on Windows or one refused at the open, takes row 7 at the open even at a canonical name, never row 6, because the open and type check precede the name test. 3.4, 3.5, 4.2.3, 6.1.2, 6.1.6 and the matrix.
7. **Compatibility gains the deleted-before-no-force case (carried).** A target that exists at the guard open and is deleted before the no-force check is refused with row 10 where `main`'s later `lexists` would create, and no bytes are lost. 6.1.17.
8. **Tests and probes (carried; the socket cases are new).** Standalone cases cover a device whose `open` is refused (row 7), a vanished existing target at the recheck (row 9), a POSIX final-component symlink created between `islink` and the open (row 7), the first-recheck `NotADirectoryError` and the non-`EEXIST` and `EEXIST` second-recheck cases, including a match there, and the three socket-follow-up cases. The row 7 unchanged-entry assertion is scoped to cases that observed a target, the first-recheck test counts one `_link` and no `_replace`, the returned-link case proves `_replace` is never called, the vanished-target no-`--force` half unlinks the file after the guard open, and the `mkdir` and staging anchors are `db_export.py:58`/`:59` and `workspace_db.py:97`/`:98`.
9. **Minors (carried, extended).** The zero-identifier rows name a size or mtime difference as the mismatch, so a zero alone is never one; the Windows-only note covers the linked-target variants only, while the canonical-directory case runs on both platforms; suffix cells name the runevidence text route; the matrix's gone-socket row says the new-path rows decide and its mixed `lstat` exclusion row names only the two excluded error classes; the `EEXIST` second-recheck row states the still-absent fallback outcome; the `EEXIST` match case carries the same three-lookup and zero-replace count as the `EIO` case; the returned-link probe explanation says the mutant exits 0 on the published entry and trips the two-call count; Appendix A's open-time mapping carries the socket follow-up; and the test count and Appendix A stay in sync.

Carried forward unchanged: the problem, the shared classifier, the single refusal-text family, exit 2, the twelve rows, and the non-goals.

## 1. Problem and scope

The delivered authority decision is that JSON manifests and workspace documents are canonical and SQLite is a derived, disposable shadow (`docs/sqlite-authority-boundary-and-cutover-rfc.md:7`, recorded at `:187`). The export routes do not enforce that boundary on their output path:

```text
runevidence db-export A --output B/runevidence.json --force
rungraph db-export A --output B/rungraph.json --force
```

`A` is a valid input, `B` is an unrelated authority document, and the command replaces `B` with cache bytes, prints success and exits 0. There is no backup, no writer lock and no content comparison on this path.

The cause is visible in source. The manifest route refuses a symlink (`src/runevidence/db_export.py:52-53`), the loaded input (`:54-55`) and an existing output without `--force` (`:56-57`), then stages and replaces (`:59`, `:145-146`). The workspace route refuses a symlink, the loaded document and every loaded member manifest (`src/runevidence/workspace_db.py:82-89`), then stages and replaces (`:98`, `:140-141`). An unrelated authority document at `--output` is none of those inputs, so `--force` authorizes its destruction.

The delivered SQLite surface guard covers only inputs of the running command. The gap is a missing output classification, not a missed input path.

In scope: both export routes, one shared target guard, the fixed texts in 5, the ordering in 4, the documentation in 7 and the tests in 8. Out of scope: every other command, the cache schema, the export format, the document formats and all other writers.

Facts and inference are separated. Route registrations, code paths, texts and bounds are read from source. "Authority" is a policy definition in 2.1, not a runtime proof.

## 2. Authority documents

### 2.1 Definition

An **authority document** is bytes that one of the project's own strict readers accepts:

- **Manifest.** `parse_manifest_source` (`src/runevidence/manifest.py:406-452`) must accept. It decodes with `_unique_object`, `_nonfinite_constant` and `_finite_float` (`:412-417`), resolves the non-finite markers (`:417`), then calls `validate_manifest` (`:321-347`), which dispatches 0.4 through 0.11 and otherwise uses the base `Manifest` (`extra="forbid"`, `src/runevidence/models.py:487-490`). The non-finite rule is not "reject all": a marker is permitted exactly at `results[<int>]["value"]` and rejected at every other path (`src/runevidence/manifest.py:254-276`). Accepted content covers 0.1 through 0.11; a document declaring `0.12` or later is rejected at `/schema_version` (2.3).
- **Workspace.** The strict decode plus `Workspace.model_validate` from `load_workspace` must accept (`src/runevidence/workspace.py:421-437`): `json.loads` with `_no_duplicate_keys` and `_no_constants` (`:431-433`), then `Workspace.model_validate` (`:434-435`, model at `:222-264`, `extra="forbid"` at `:83-84`). The classifier deliberately stops before the 16 MiB admission test and before `_resolve_members`, so size and member folders on disk are irrelevant.

Canonical names are `runevidence.json` (`src/runevidence/models.py:95`) and `rungraph.json` (`src/runevidence/workspace.py:26`). `init --force` writes `runevidence.json.bak`, `.bak.2`, `.bak.3` and so on, never deleting them (`src/runevidence/cli.py:3847-3877`); the name grammar and its reservation are in `src/runevidence/models.py:96-115`. The guard applies the same generation grammar to `rungraph.json`.

The class is content based, so a renamed document is protected. An existing readable regular file at a canonical name is protected even when the content is damaged, which is the name backstop in 3.4. An existing SQLite cache is not authority by content: every cache this project writes starts with the SQLite header, no document writer emits it, and a file carrying that header is non-authority whatever its name or origin. The header test classifies the bytes; it is not a claim about who wrote the file.

### 2.2 Current sequence

| Step | Manifest route | Workspace route |
| --- | --- | --- |
| 1 | symlink refusal (`db_export.py:52-53`) | symlink, document, member refusals (`workspace_db.py:82-89`) |
| 2 | loaded-input refusal (`:54-55`) | same, inside step 1 |
| 3 | existing file without `--force` (`:56-57`) | existing file without `--force` (`:95-96`) |
| 4 | parent `mkdir` (`:58`), sibling staging (`:59`) | parent `mkdir` (`:97`), sibling staging (`:98`) |
| 5 | fsync then `os.replace` (`:145-146`) | fsync then `os.replace` (`:140-141`) |

No directory fsync, backup or lock exists on either route. `os.replace` is atomic for the directory entry but has no content predicate: it replaces whatever entry is at the path at that instant.

### 2.3 Future-schema limitation

`validate_manifest` (`src/runevidence/manifest.py:321-347`) dispatches only `0.4` through `0.11`. Every other `schema_version` value falls through to the base `Manifest`, whose field is `Literal["0.1", "0.2", "0.3"]` with a `0.1` default (`src/runevidence/models.py:2207`, comment at `:42`). A future document is therefore rejected at `/schema_version` even when it carries no new field, so `parse_manifest_source` raises `ManifestLoadError` and a non-canonical document is classified non-authority and replaced under `--force`. That replaceability is stated for **under-cap** documents: above the cap the step 6 first-byte rule still decides, so a future-schema document that starts with `{` or is all JSON whitespace is row 6. The only no-new-field case the base model can accept is a document that omits `schema_version`, because omission defaults to `0.1`; that document is loadable and is protected. The canonical-name backstop protects any future document at a canonical name or generation, whatever it declares. This is a stated false negative of content classification, not a guard defect: the guard can only trust the readers in this checkout.

A workspace document has the same limitation at `/version`. `Workspace.version` is `Literal["0.1"]` with no default (`src/runevidence/workspace.py:224`), so a document declaring `"0.2"` is rejected by `Workspace.model_validate` even when every other field is valid, and a non-canonical one is replaceable under `--force`. Unlike the manifest's omitted `schema_version`, an omitted workspace `version` is also rejected, because the field has no default. Both canonical-name cases remain protected by the backstop, and both are under-cap cases: an over-cap workspace-looking file still follows the first-byte rule in 3.2.6.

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

1. **Open as given.** `flags = O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_BINARY | O_CLOEXEC | O_NOCTTY`, where each optional flag is `getattr(os, "O_NOFOLLOW", 0)` and so on, and the two error names are read as `getattr(errno, "ENXIO", None)` and `getattr(errno, "EOPNOTSUPP", None)`. On POSIX `O_CLOEXEC` keeps the descriptor out of child processes and `O_NONBLOCK` makes a FIFO open return at once; on Windows `O_NOFOLLOW` and `O_CLOEXEC` are both absent, their terms are 0, and descriptors are already non-inheritable, so neither term does anything there. `O_NOCTTY` stops a terminal target from becoming controlling where the flag exists. Outcomes: `FileNotFoundError` means no entry, so return `existed=False` without classifying and let the caller stage and publish; `NotADirectoryError` means a parent component is a file, so also return `existed=False` and let the delivered `mkdir` / staging path raise its existing write failure, row 11; `ENXIO` or `EOPNOTSUPP` (a Unix socket refused by `open`) triggers the follow-up `_lstat(output)`, and every result is decided: a non-regular entry is row 5; `FileNotFoundError` means the entry is gone, so return `existed=False` and let staging and the new-path recheck decide exactly as for the open's `FileNotFoundError`; a regular entry means the socket was replaced while it was being inspected, and with no descriptor there is no object to type or classify, so it is row 7 and nothing is written, because re-opening would be a second object, which 3.1 rejects; and any other result, or any `lstat` failure, is row 7. Any other `OSError` from the open raises the unreadable text. A character or block device can open and is then caught by step 2; a device whose `open` is refused with `EACCES` or `EPERM` takes the unreadable text, row 7, not row 5, because its type was never observed. `Path.resolve()` is never called, so a symlink loop in a parent component surfaces as `OSError(ELOOP)`, never as the pre-3.13 `RuntimeError("Symlink loop from ...")`. On Windows `O_NOFOLLOW` is absent, so the open follows a link that appears after the delivered final-component `islink` check, and the target decides the row in the order of these steps: a dangling link makes `open` raise `FileNotFoundError`, so the run takes the new-path branch and the pre-publish recheck sees the entry, row 8; a link to a directory or to an unreadable target raises row 7; a link at a canonical name or `.bak` generation that resolves to a readable regular file is row 6 under both flag settings through the step 4 backstop, whatever its bytes; a link at a canonical name or `.bak` generation whose target is a readable non-regular file (device or pipe) is row 5 at the type step, before the name backstop; a link at a non-canonical name to a readable non-authority regular file is an existing target, row 9 with `--force` and row 10 without; a link at a non-canonical name to an authority document is row 6 by content. The backstop reads the output path's own name, not the link target's, and replacing a link entry never touches the file it points at.
2. **Type check.** `info = os.fstat(fd)`; require `stat.S_ISREG(info.st_mode)`. A directory, FIFO or device that opens raises the not-regular text. The `O_NONBLOCK` term in step 1 is what prevents the v1 FIFO hang. A Unix socket is the step 1 case, not this one. `fstat` is authoritative because it describes the opened object, not the path.
3. **Identity.** Record `existed=True` and `(info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)` from this `fstat`, before any read (4.3). The same four-field shape is used for `staging_identity`, whose strong and weak match rules are defined in 4.3. The later comparison never ignores a known difference: a nonzero `st_dev` or `st_ino` that differs on the two sides is a mismatch even when the other identifier is zero.
4. **Name backstop.** If `_is_authority_name(output.name)` holds (3.4), raise the authority text without reading. This precedes the header test, so a readable regular file at an existing canonical name is refused whatever its bytes.
5. **Header.** Read the first 16 bytes into the buffer, looping short reads until 16 bytes or EOF. `b"SQLite format 3\x00"` means a cache: classify non-authority, at any size. This is the only check that runs before a large read.
6. **Over cap.** If `info.st_size > MAX_AUTHORITY_BYTES`, read up to `PREFIX_BYTES = 4096` more bytes from the same descriptor, so the prefix is the 16 header bytes plus at most 4096, 4112 in total, and classify on that prefix alone. Whitespace means JSON's four bytes, `0x20`, `0x09`, `0x0A` and `0x0D`. No non-whitespace byte means inconclusive and therefore authority; a first non-whitespace byte of `{` means authority; any other first non-whitespace byte means non-authority. If the prefix read reaches EOF while `fstat` reported a larger size, re-read `fstat`: when the new size is at most the cap, continue step 7 from the current offset with the bytes already read.
7. **Under cap.** Read on from the same descriptor in a loop through the `_read` seam until `_read` returns `b""` or the total reaches `MAX_AUTHORITY_BYTES + 1`; a short read is never treated as the whole file, and a reader that returns one byte per call must still reach EOF and classify the full document. If the total exceeds the cap, apply the step 6 first-byte rule to those bytes. Otherwise call `parse_manifest_source(output, data)` with the bytes: the helper takes bytes and decodes UTF-8 internally (`src/runevidence/manifest.py:406-417`), so the guard does not pre-decode. Success means authority.
8. **Workspace.** On manifest failure, run `json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constants)` and `Workspace.model_validate(raw)`, both imported from `src/runevidence/workspace.py`, with no `_resolve_members` and no `MAX_WORKSPACE_BYTES` admission test. Success means authority.
9. **Failure class.** Steps 5 through 8 run inside one `try` in `_classify_authority`: the 16-byte header read, the over-cap prefix read, the buffer extension and read loop, the UTF-8 decode, the JSON parse and both validators. A read error raised inside that `try` is therefore row 6 and never row 7; only the `open` in step 1 precedes it. Only `ManifestLoadError`, `WorkspaceError` and `ValueError` mean "not a loadable document"; `WorkspaceError` and pydantic's `ValidationError` are `ValueError` subclasses, and the workspace strict decode raises `UnicodeDecodeError` / `JSONDecodeError`, also `ValueError`. Every other exception, including `MemoryError` raised while appending a read chunk or while decoding, any `OSError` the reads raise, and the recursion case in step 10, means authority (row 6) and never escapes as a traceback. The classifier deliberately does not copy `load_workspace`'s blanket `except Exception` (`src/runevidence/workspace.py:436-437`), which would turn an allocation failure into "invalid document"; here the same exception class means the opposite because the guard fails closed.
10. **Recursion is authority.** A bare `RecursionError`, and a `ManifestLoadError` whose `__cause__` or `__context__` chain contains a `RecursionError`, mean authority beside `MemoryError`. Both describe a reader that ran out of interpreter stack rather than rejecting the bytes, and the delivered `parse_manifest_source` wraps recursion twice, around the decode (`src/runevidence/manifest.py:418-419`) and around `validate_manifest` (`:422-432`), so the wrapped form is the common one. `_is_recursion_failure(exc)` walks both links with a visited-identifier set and a 32-link bound, so a cyclic chain cannot hang the guard. The cost is admitted: a document near the interpreter's recursion limit is refused (row 6) instead of being replaced under `--force`. So is the bound: a genuine `RecursionError` wrapped more than 32 links deep is not found and the document is classified non-authority, hence replaceable. No reader in this checkout builds such a chain, and the alternative is an unbounded walk.

The descriptor has one owner: `_guard_export_target` opens it in step 1 and closes it in one `finally`, and `_classify_authority` never closes. Every return and raise path, including the over-cap and name-backstop returns, passes through that `finally`, so there is no double close and no leaked device.

### 3.3 The cap

`MAX_AUTHORITY_BYTES = 128 * 1024 * 1024` equals the delivered TensorBoard per-file read cap (`src/runevidence/checks/files.py:314`), so it adds no new size vocabulary. It bounds **bytes read from the target**, not peak memory: UTF-8 decode plus `json.loads` plus pydantic validation can hold several times the document size, and a 128 MiB document can therefore exhaust the process. That is admitted. If allocation fails, `MemoryError` is caught by the step 9 boundary and the file is refused as authority. The cap never converts an unread authority candidate into a replacement: an over-cap file is either non-authority by its first byte or refused.

Manifests have no reader bound (`parse_manifest_source` reads what it is given), so a document above the cap is real; the cap only decides when the guard stops proving non-authority.

### 3.4 Name backstop

`_is_authority_name(name)`:

1. Casefold unconditionally, then strip trailing `" "` and `"."`, which Windows ignores in a final component and which the guard applies on every platform for consistency. The fold does not depend on the platform: `os.path.normcase` is an identity function in `posixpath`, so the delivered `_is_case_insensitive()` test (`src/runevidence/workspace.py:60-61`) is false on macOS, whose default APFS is case-insensitive, and v2's conditional fold never ran there.
2. Compare with each canonical name, casefolded the same way.
3. `_BACKUP_RE` (`src/runevidence/models.py:100`) embeds `BACKUP_FILENAME`, which is `runevidence.json.bak`, so it matches only the two manifest backup spellings `runevidence.json.bak` and `runevidence.json.bak.N` for `N` a positive integer with no leading zero. The bare base name is not in that pattern: `is_own_file` (`:111-115`) accepts `MANIFEST_FILENAME` (`:95`) explicitly beside `backup_generation` (`:103-108`), which returns `1` for `runevidence.json.bak` and `N` for `runevidence.json.bak.N`. For the manifest the guard's helper is the union of those two. For the workspace it builds the same two spellings from `WORKSPACE_FILENAME` (`src/runevidence/workspace.py:26`) as a separate pattern, because `_BACKUP_RE` is manifest-only; it does not reuse `_BACKUP_RE` for `rungraph.json`. Its name test agrees with `is_own_file` and `backup_generation` on `runevidence.json` only, including generation 1 where the suffix is absent, and a separate test covers the workspace base name and generations. Both the `_BACKUP_RE` match and the workspace pattern are applied to the folded, trailing-stripped name from step 1, never to the raw basename; the two spelling residuals below are the only spellings that escape.
4. The backstop runs only after steps 1 and 2 accepted a regular file. An openable directory at a canonical name is therefore row 5 on POSIX; on Windows, and for any directory whose `open` is refused, it is row 7 at the open, never row 6, because the open and type check precede the name test.

The unconditional fold has one cost on a case-sensitive filesystem: `RUNEVIDENCE.JSON` and `runevidence.json.` are distinct names that would not collide with the canonical path, yet they now get the authority text. The refusal is harmless: no bytes are written or lost, and the same bytes under a canonical name would be refused anyway. Accepting that over-refusal buys one backstop that behaves identically on case-sensitive Linux, case-insensitive macOS and Windows, instead of one that silently disappears on macOS. `_is_case_insensitive()` remains where member resolution uses it (`src/runevidence/workspace.py:390`); the guard does not call it.

Remaining spelling residuals, all of which still run the content path: an 8.3 short alias (`RUNEVI~1.JSO`) and a compatibility-normalized (NFKC) spelling. The backstop folds case and trailing dots and spaces only; it does not apply NFKC. A case-distinct spelling is not a residual, because the unconditional fold already refuses it. NFD is not listed: both canonical names are ASCII, and ASCII has no decomposed spelling that differs, so an NFD residual would be vacuous. For the two real residuals a loaded document is still caught by steps 7 and 8; only a damaged document under such a spelling escapes the backstop and is replaceable.

### 3.5 False positives and negatives

False positives (refused, exit 2, nothing written): a fixture, test vector or archived copy under any name; a cache or other readable regular file at a canonical name or generation; a case-distinct or trailing-dot spelling of a readable regular file on a case-sensitive filesystem (3.4); a non-authority file above the cap that starts with `{` or is all whitespace. A directory under a canonical name or such a spelling is the type row instead: an openable directory is row 5, an unopenable one, including every directory on Windows, is row 7 at the open, and in both cases the open and type check precede the name test. None can lose data.

False negatives (still replaceable): a corrupt document at a non-canonical name, including a hard link to one (6.1, 8); an under-cap document that declares a future `schema_version` at a non-canonical name (2.3); a damaged document under a spelling residual (3.4); a document swapped in after the recheck (4.3, narrowed but not closed).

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
def _recheck_target(output: Path, identity: TargetIdentity) -> None:  # raises rows 8, 9, 12
def _publish_new(staging: Path, output: Path,
                 staging_identity: tuple[int, int, int, int],
                 identity: TargetIdentity) -> None:  # raises rows 8, 12
def _publish_existing(staging: Path, output: Path,
                      staging_identity: tuple[int, int, int, int]) -> None:  # raises row 12
def _link(staging: Path, output: Path) -> None:  # module-local os.link seam
def _lstat(path: Path) -> os.stat_result:  # module-local os.lstat seam
def _replace(staging: Path, output: Path) -> None:  # module-local os.replace seam
def _read(fd: int, count: int) -> bytes:  # module-local os.read seam
def _matches_staging(actual: os.stat_result,
                     staging_identity: tuple[int, int, int, int]) -> bool:
def _before_publish_new() -> None:  # module-local no-op injection point
def _is_recursion_failure(exc: BaseException) -> bool:  # bounded cause/context walk
class NoAbsenceClaim(ValueError):  # carries row 8's, 9's or 12's constant

def _is_authority_name(name: str) -> bool:
def _classify_authority(fd: int, output: Path, info: os.stat_result) -> bool:
```

The guard returns a record for `existed=False` and for a classified regular file, and raises for rows 5 through 7. There is no "verdict" flag a caller could ignore: the only way past the guard is a normal return. `_classify_authority` is the read-and-parse half (steps 5 through 10), separated so the new-path test can patch it to raise and prove it is not called; it receives `output` because `parse_manifest_source` needs the path beside the bytes. `_publish_new` and `_publish_existing` are the two publish halves (4.3), and both receive `staging_identity` for the output match test. The ordered match rule in 4.3 lives in one shared `_matches_staging(actual, staging_identity)` predicate, which both publish helpers, the post-link check and the second recheck call, so the rule cannot diverge between callers; it is tested directly once beside the helper rows. `_link`, `_lstat`, `_replace` and `_read` are the four seams a test patches to simulate a link that creates then raises, an `lstat` that cannot see the entry, a replace that succeeds then raises, and a read that fails mid-sentence; `_before_publish_new` is the hook the appeared-entry test uses after the recheck. Rows 8, 9 and 12 raise `NoAbsenceClaim` so the CLI can print them without the delivered suffix. Both export functions call the guard in place of their `lexists` test and hand the record to publish: `existed=False` goes to `_publish_new` with the staging identity and the record, and `existed=True` goes to `_recheck_target` then `_publish_existing` with the same staging identity. The delivered exists-without-force check reads `identity.existed` and never calls `os.path.lexists` again.

## 4. Order, precedence and the race

### 4.1 Insertion point

The guard call replaces the `lexists` read and returns the identity record. The delivered exists-without-force check then consumes that record's `existed` flag and does not call `os.path.lexists` again, so a target the guard classified absent cannot be refused as existing by a second path test.

- Manifest: after `src/runevidence/db_export.py:54-55`, before `:56-57`, so the function becomes symlink, input, **guard**, exists-without-force (from `identity.existed`), staging, publish.
- Workspace: after the `_refuse_export_target(...)` call at `src/runevidence/workspace_db.py:94` (definition `:82-89`), before the no-force check at `:95-96`, which also reads `identity.existed`.

It runs before `output.parent.mkdir` (`db_export.py:58`, `workspace_db.py:97`) and before staging is created (`db_export.py:59`, `workspace_db.py:98`). On refusal no parent is created when it was missing, no staging file exists and no byte at the target is touched.

### 4.2 Precedence

1. **Symlink.** The existing final-component check runs first and keeps its text. On POSIX a link present when the guard opens is refused by `O_NOFOLLOW` (unreadable text, row 7). A link that appears after the open is seen at the recheck: row 9 on an existing target, row 8 on a new path where the entry has appeared, and row 12 if it replaces the output after a successful `_link`. On Windows `O_NOFOLLOW` is 0, so a link is followed and its target decides the row in the order of the open and type steps: a dangling target is row 8 through the new-path recheck; a directory or unreadable target is row 7; a link at a canonical name or `.bak` generation that resolves to a readable regular file is row 6 under both flag settings by the step 4 backstop, whatever its bytes; a link at a canonical name or `.bak` generation whose target is a readable non-regular file (device or pipe) is row 5; a loadable authority document behind a non-canonical link name is row 6 by content; a readable non-authority regular file behind a non-canonical link name is row 9 with `--force` and row 10 without. All are races, not the delivered check. Replacing a link entry removes the link, never its target.
2. **Loaded input.** The loaded input is authority by definition, so the input guard runs first and keeps `over the input manifest`, `over the input workspace document` and `over an input member manifest`.
3. **Type before name and before the no-force refusal.** An openable directory named `runevidence.json` gets the not-regular text, because it cannot be a document. An unopenable directory, including every directory on Windows, cannot be opened at all, so it takes the unreadable text, row 7 at the open, before the name test is reached. A special file without `--force` also gets row 5 rather than the generic existing-path text.
4. **Name before content.** A canonical name is refused without a read; the matrix therefore gives the authority text to a canonical name even when the bytes are SQLite.
5. **Unreadable before the generic refusal.** The guard opens before the no-force check, so an unreadable existing target gets the unreadable text with or without `--force`.
6. **Authority before the generic refusal, in both flag states.** With `--force` an authority target is row 6. Without `--force` the same target is also row 6, not `<path> already exists; use --force to replace it`, because `--force` cannot authorize it.
7. **A non-authority regular file splits by flag.** Without `--force` it ends at the generic row 10 after the read; with `--force` it is replaced. That outcome is otherwise unchanged from `main`.
8. **A new path is unaffected by the refusal.** `FileNotFoundError` returns `existed=False` and the export proceeds to stage and publish, creating parents. The no-force check reads that flag rather than a second `lexists`, so a Windows dangling link classified absent is not reclassified as existing and reaches the new-path recheck (row 8).

Parent-path failures are decided at the same open. Four errors are distinguished and only three move: a parent component that is a file (`ENOTDIR`) is unchanged, it is treated as absent so the delivered `mkdir` failure still prints row 11 with the absence suffix, because no publish attempt reached the target; `EACCES`, `ENAMETOOLONG` and a parent `ELOOP` raise at the open and become row 7 before any staging exists.

### 4.3 The race, narrowed

The guard classifies one object and publish creates or replaces a path entry later. The guard therefore records `(st_dev, st_ino, st_size, st_mtime_ns)` from the classification `fstat`, or `existed=False`, and `_recheck_target(output, identity)` runs immediately before publish:

| Observation at recheck | Meaning | Outcome |
| --- | --- | --- |
| `existed=False`, `lstat` raises `FileNotFoundError` or `NotADirectoryError` | still new, or the parent is still not a directory | `_publish_new` |
| `existed=False`, `lstat` succeeds | appeared | row 8 |
| `existed=False`, `lstat` raises any other `OSError` | absence can no longer be proved | row 12 |
| `existed=True`, `lstat` raises `FileNotFoundError` | vanished | row 9 |
| `existed=True`, `lstat` raises `NotADirectoryError` | a parent component changed, so the classified entry is not shown to have vanished on its own | row 12 |
| `existed=True`, `lstat` raises any other `OSError` | the target state can no longer be proved | row 12 |
| `existed=True`, not `S_ISREG` | replaced by another type | row 9 |
| `existed=True`, `(dev, ino, size, mtime_ns)` differs | replaced or edited | row 9 |
| `existed=True`, tuple equal | unchanged | `_publish_existing` |

`os.lstat`, not `os.stat`, on this recheck and on every publish check, so a link is seen as a link. This recheck is O(1): one `lstat` and four integer comparisons, no read and no parse. For `existed=False`, `NotADirectoryError` is grouped with `FileNotFoundError`: it does not show the output absent, it says a parent component is not a directory, but the new-path publish then fails on that same parent, so both lead to `_publish_new`; the pre-staging `ENOTDIR` case never reaches this recheck because `mkdir` fails first. For `existed=True`, only `FileNotFoundError` names the entry itself; `NotADirectoryError` says a parent component changed, so the guard cannot attribute the disappearance to the object it classified and row 12's unproven text replaces row 9's vanish claim. An `OSError` other than those signals on an existing target is row 12 and never falls through to `os.replace`: the guard cannot prove the entry it classified is still there. v1 rejected the recheck because it would "double the read and validation cost"; that premise is false and is withdrawn. The residual is a write that preserves inode, size and nanosecond mtime inside one timestamp tick, which no path-based check can see. The recheck compares whichever identifier is still available: a zero device or inode on both sides is unavailable, but the other identifier is still compared, so only a target with both the device and the inode zero on both sides reduces the check to size and mtime. On such a filesystem the window is wider: any edit that keeps the size and lands inside the same mtime tick is invisible, and FAT stores mtime at 2-second resolution, so that tick is up to two seconds wide.

The identity comparison assumes the publish call preserves the staging inode. `os.link` creates a second name for the same inode by definition, and `os.replace` (rename on POSIX, `MoveFileEx` within one volume on NTFS) preserves the file's device and inode on local filesystems. A filesystem whose rename changes the reported file ID, whether a copy-and-delete server or FAT/exFAT where a file ID can be nonzero and still change, makes a real publish read as a different entry, so it is refused as row 12: a false refusal with the bytes published, never a silent replacement (6.1). Both identity readings come from the same platform in the same run, so the Windows `st_dev`/`st_ino` width differences do not affect the comparison.

**Matching `staging_identity`.** The route records `staging_identity = (st_dev, st_ino, st_size, st_mtime_ns)` from the open staging descriptor before its close (`db_export.py:145`, `workspace_db.py:140`). A publish is confirmed only when the entry at the output passes every test below, in order:

1. The entry is a regular file.
2. If both `st_dev` values are nonzero and they differ, no match.
3. If both `st_ino` values are nonzero and they differ, no match.
4. **Strong match:** both `st_dev` and `st_ino` are nonzero and equal, and `st_size` and `st_mtime_ns` are equal. Exit 0.
5. **Weak match:** at least one of `st_dev` and `st_ino` is zero on either side (an unavailable identifier), no test above failed, and `st_size` and `st_mtime_ns` are equal. Exit 0. Residual: on a filesystem that reports zero identifiers (Windows FAT/exFAT, some FUSE and SMB mounts) an unrelated file of identical size and mtime could be taken for the published bytes, and a re-export of the same document is the likely case, because it produces identical size and can land in the same mtime tick. Reading the published bytes would be the only stronger proof and the guard deliberately does not read them.
6. **Anything else** is not a match: row 12, except row 8 where the appeared-entry recheck or `EEXIST` applies.

A known difference is never ignored. `(0, 101, size, T)` against `(0, 202, size, T)` fails test 3 even though the device is zero, so it is row 12; a zero on one side is unavailable, not equal. Equal zeros prove nothing on their own: only the absence of a differing nonzero field, with equal size and mtime, yields a weak match. The rule applies identically to the link table, the second recheck, the fallback replace and `_publish_existing`.

**Publish is a disk-state machine, not an errno list.** Both publish helpers take that four-field `staging_identity` and confirm success from `_lstat(output)`, never from a call's return. There is no fallback errno set. Every link refusal, whatever its errno, is resolved by reading what is actually at the path, so a filesystem that cannot hard-link still publishes by replace exactly as it does today.

**New path.** `_publish_new(staging, output, staging_identity, identity)` runs in order:

1. Re-run the absence recheck from `identity`, then call the module-local no-op `_before_publish_new()`.
2. `_link(staging, output)`, recording whether it raised and whether the error was `EEXIST`.
3. `_lstat(output)` and branch on the entry actually present. `FileNotFoundError` means no entry. `NotADirectoryError` says a parent component is not a directory, so an entry at that path cannot be observed; it is grouped with absence only after a raised link, because the following replace then fails on the same parent before it can touch the output. After a returned link it is row 12: a successful link cannot leave its entry unobservable, so the outcome is unproven, with no second recheck and no fallback. Any other `OSError` is row 12.

| Entry at `_lstat(output)` | link returned | link raised `EEXIST` | link raised another error |
| --- | --- | --- | --- |
| regular file with a strong or weak match | exit 0 | exit 0 | exit 0 |
| absent | row 12 | second recheck | second recheck |
| any other entry, including a symlink to staging | row 12 | row 8 | row 12 |
| `_lstat` raises `NotADirectoryError` | row 12 | second recheck | second recheck |
| `_lstat` raises another error | row 12 | row 12 | row 12 |

A returned `_link` that leaves the path empty is row 12, because a successful link cannot leave no entry. The same applies to a returned link whose post-link `lstat` raises `NotADirectoryError`: the guard cannot see the entry it should have created, so it reports row 12 rather than trying the fallback. `EEXIST` is the only link failure that proves an entry was already at the path when the call ran, so it is the only one that may claim row 8; it identifies a different pre-existing entry only when a check finds one, and every other errno with a different entry is row 12, because the guard cannot tell that entry apart from one its own call created. The **second recheck** runs only when the link raised and the output is absent, including a `NotADirectoryError` at the post-link check, which is grouped with absence after a raise because the following replace fails on the same parent before it can touch the output. It repeats the absence test: a different entry is row 8 for `EEXIST` and row 12 for any other errno, and `_replace` is not called for it; a strong or weak match is exit 0 whatever the raised errno; a `FileNotFoundError` or `NotADirectoryError` is still absent; and any other `lstat` error is row 12. Only if it is still absent does `_replace(staging, output)` run, and the replace table decides.

**Replace verification.** `_publish_existing(staging, output, staging_identity)` runs `_replace` and applies the next table with no link step; the new-path fallback reaches the same rows from the second recheck.

| After the replace attempt | `_replace` returned | `_replace` raised |
| --- | --- | --- |
| regular file with a strong or weak match | exit 0 | exit 0 |
| absent | row 12 | row 12 |
| any other entry, any type, including a symlink to staging | row 12 | row 12 |
| `_lstat(output)` error other than absence | row 12 | row 12 |

A returned `os.replace` cannot leave the path empty, so a returned replace with an absent output is row 12. A raised replace whose output matches `staging_identity` exits 0: the rename took effect before the error, and the disk state, not the exception, decides. A raised replace with an absent output is row 12 on both helpers: a rename that changes the reported file ID, whether a copy-and-delete server or FAT/exFAT, can copy the bytes, raise before deleting staging and leave an intact staging entry, so `_lstat(staging)` cannot prove that nothing reached the output. Row 11 is therefore only a parent `mkdir`, staging write or fsync failure, before any publish attempt. Success is always read from `_lstat(output)`, never from the call's return. Any other `lstat` failure at any point is row 12.

The recheck-to-publish window is the one remaining gap on both paths: on the fallback an entry that appears between the second absence recheck and `os.replace` is replaced, and on an existing target an entry swapped in between `_recheck_target` and `_replace` is replaced, because `os.replace` has no content predicate. Both windows are named here and accepted; the identity recheck does not narrow either. The `EEXIST` proof assumes `os.link` either creates the entry or raises. A call that creates the entry and still raises, followed by another writer replacing it before the check, is seen as a different entry and reported as row 8 although the guard's own bytes were briefly at the path. The suite simulates create-then-raise to exercise the identity branch, so the assumption is stated rather than hidden; a real `os.link` does not raise after creating.

**Rows 8, 9, 11 and 12.** The absence suffix is reserved for rows 1 through 7, 10 and 11, where no publish attempt reached the target. Row 11 keeps it for a parent `mkdir`, staging write or fsync failure. Row 8 has exactly three triggers, the appeared-entry recheck, an `EEXIST` link failure whose post-link check finds a different entry, and an `EEXIST` link failure whose second absence recheck finds a different entry; no match test produces it. Its text describes the path, not the entry's age: an `EEXIST` entry that predates the run is a different entry and still gets it. It drops the suffix: an `EEXIST` replay that committed the link leaves a matching identity at the path and is exit 0, so row 8 is reached only when a different entry is present, and the guard has no proof it wrote nothing. Row 9 keeps its own `nothing was replaced` clause and suppresses the suffix, so the run prints exactly one absence statement. Row 12 prints no appended suffix. Rows 8, 9 and 12 raise a module-local `NoAbsenceClaim` (a `ValueError` subclass carrying the row's constant); a dedicated branch inserted before `src/runevidence/cli.py:600` prints it without the suffix, so `_db_export_failure` (`:612-617`, suffix at `:616`) is not reused for them. `src/runevidence/rungraph_cli.py:563-564` needs no change because its generic `ValueError` branch prints `str(exc)` into `_error`, which prints only the envelope. In `--json` mode the manifest route prints `{"ok": false, "exit_code": 2, "error": <row 8, 9 or 12>}` and the workspace route prints the `rungraph-error` envelope; both carry the same constant and no suffix. A successful publish is still not a durability claim and does not touch the hold.

## 5. Refusal texts

The new texts are module constants in `src/runevidence/db_export.py`, imported by `workspace_db.py` beside the existing `MANIFEST_EXPORT_FORMAT` alias (`workspace_db.py:18`); the delivered rows 1 and 11 already exist there and as identical duplicates in `workspace_db.py:63-68`, which keep their bytes. Row 10 is built inline at each route (`db_export.py:57`, `workspace_db.py:96`). Rows 1 through 9, 11 and 12 are fixed and value-free: they interpolate no path, name, size, hash or content, and exit 2 through the handlers in `src/runevidence/cli.py:591-617` and `src/runevidence/rungraph_cli.py:552-566`. Row 10 keeps its delivered `<path>` interpolation.

| # | Condition | Text | Route | Status |
| --- | --- | --- | --- | --- |
| 1 | final component is a symlink | `db-export: refusing to write the cache to a symlink.` | both | unchanged |
| 2 | target is the loaded manifest | `db-export: refusing to write the cache over the input manifest.` | runevidence | unchanged |
| 3 | target is the loaded workspace document | `db-export: refusing to write the cache over the input workspace document.` | rungraph | unchanged |
| 4 | target is a loaded member manifest | `db-export: refusing to write the cache over an input member manifest.` | rungraph | unchanged |
| 5 | target exists and is not a regular file | `db-export: refusing to write the cache to a target that is not a regular file.` | both | new |
| 6 | target is, or is name- or content-classified as, authority | `db-export: refusing to replace an existing authority document.` | both | new |
| 7 | target cannot be opened for reading | `db-export: refusing to replace an output that cannot be read.` | both | new |
| 8 | entry appeared at the recheck, or `_link` raised `EEXIST` and the post-link `lstat` or second recheck found a different entry | `db-export: the output path appeared after the export started.` | both | new |
| 9 | entry vanished, changed type or changed identity | `db-export: the output target changed before replacement; nothing was replaced.` | both | new |
| 10 | existing non-authority file without `--force` | `<path> already exists; use --force to replace it` | both | unchanged |
| 11 | parent `mkdir`, staging write or fsync failed | `db-export: the cache could not be written.` | both | unchanged text |
| 12 | a link, replace or `lstat` left the publish outcome unproven | `db-export: could not confirm the cache was published; inspect the output.` | both | new |

Rows 8 and 9 mirror the import texts (`src/runevidence/db_import.py:54-59`) without reusing the `db-import` prefix: row 9 keeps the import's `nothing was replaced` clause, and row 8 drops the import's `nothing was written` clause, because the guard cannot prove it wrote nothing. Row 8's text describes the path, not the entry's age, so an `EEXIST` entry that predates the run still gets it. The delivered `_db_export_failure` appends `Nothing was written.` to every text-mode refusal; rows 8, 9 and 12 are intercepted by the 4.3 branch and printed without it, because row 8 is shown only for a different entry and the guard cannot prove it wrote nothing, row 9 already says `nothing was replaced`, and row 12's outcome is unproven. Rows 5, 6, 7 and 10 keep the delivered suffix because no write was attempted; row 11 keeps it because no publish attempt reached the target. No existing text changes and no flag is added. Row 12 is a `NoAbsenceClaim`; in `--json` mode the manifest route prints `{"ok": false, "exit_code": 2, "error": <row 12>}` and the workspace route prints its `rungraph-error` envelope, with no suffix in either mode. The text-mode suffix exists only on the runevidence route (`src/runevidence/cli.py:616`); `rungraph` prints envelopes only, so suffix assertions are scoped to the runevidence route. Rows 11 and 12 split the old ambiguous row: row 11 is used only where nothing reached the target, row 12 where the outcome could not be proved. Neither is ever a raw traceback. The generic row 10 keeps its path interpolation, which is the delivered carve-out for this refusal.

## 6. Compatibility and matrix

### 6.1 Deliberate behavior changes

1. **A loadable manifest or workspace document at a non-canonical name is now refused.** This is the motivating case: today `--force` replaces it, now the strict reader accepts it and row 6 refuses it, with or without `--force`. The refusal is content based, so a renamed document no longer depends on having a canonical basename.
2. **A special file without `--force` moves from row 10 to row 5, and no special file reaches staging.** Today `lexists` answers first; now the type check precedes the no-force refusal, so an openable directory, FIFO or a device that opens gets row 5 whichever way `--force` is set, and no `.NAME.tmp-PID` file is attempted. An unopenable directory, including every directory on Windows, or a device whose `open` is refused gets row 7 at the open, and a Unix socket gets row 5 through the `ENXIO` / `EOPNOTSUPP` and `_lstat` follow-up in 3.2.1 when that follow-up still shows the socket; a follow-up that finds the socket gone is absence, and one that finds a regular replacement is row 7 with no write.
3. **An existing unreadable target is now refused.** Today `--force` replaces a mode-000 cache because the route never opens it; now the guard opens it, `EACCES` yields row 7, and the bytes survive. With no `--force` the same target also moves from the generic text to row 7.
4. **An existing target pays a bounded read and parse with or without `--force`.** Today the route answers from `lexists`; now it opens, type-checks, possibly reads up to 128 MiB and parses before either the generic refusal or the replace. The cost exists only for an existing target, applies to `--force` as well, and is what makes row 6 precede row 10. Opening and reading can update the target's atime; the guard writes nothing, so bytes, size and mtime are untouched, and the identity tuple uses mtime, not atime. A refusal can therefore move atime only.
5. **Windows directory targets** reach row 7 instead of row 5, because `os.open` refuses to open a directory on Windows; the outcome is still a fixed-text refusal with no write.
6. **An existing readable regular file at a canonical name or `.bak` generation is refused whatever the bytes.** A cache, a damaged document or any other readable non-cache regular file at the canonical name or a generation was replaceable with `--force`; the name backstop makes it row 6. The unconditional fold also refuses a readable regular file at a case-distinct or trailing-dot spelling on a case-sensitive filesystem (3.4). An openable directory under any of these names is the type row instead, row 5; an unopenable directory, including every directory on Windows, takes row 7 at the open, never row 6, because the open and type check precede the name test. This is the admitted false positive in 3.5.
7. **An overwrite of an existing non-authority file now rechecks identity before `os.replace`.** Normal single-process behavior is unchanged; an edit or replacement made before the recheck is refused with row 9 instead of overwritten, a vanished or type-changed entry is row 9, and an `lstat` error at the recheck is row 12. `main` never rechecks, so all three are new.
8. **A new-path export no longer overwrites an entry that appears after classification.** Today `os.replace` replaces that entry silently; now the recheck sees it and reports row 8, and the appeared bytes survive. The same row covers an `EEXIST` link failure whose post-link check or second absence recheck finds a different entry; that entry may have predated the run, because the text describes the path, not when the entry was created. The residual is an entry that appears between the second absence recheck and `os.replace`, which is still replaced (4.3).
9. **A workspace document over 16 MiB, or with a member path that cannot resolve, is now authority.** The classifier stops before the size admission and before `_resolve_members`, so a document `load_workspace` would refuse for size or member resolution is row 6; today `--force` replaces it.
10. **Three of the four parent-path errors are now selected before staging.** `ENOTDIR` at the open keeps its delivered outcome, row 11 through the absent path with the absence suffix, and is not a change; `ENAMETOOLONG`, `EACCES` and a parent `ELOOP` select row 7, where today they reach the generic write failure after `mkdir` or staging.
11. **An unproven publish gets new text and no appended suffix.** Rows 8, 9 and 12 print without the appended `Nothing was written.`, and row 12 is the only outcome for an unproven publish. On `main`, a raised `os.replace` prints row 11 with the suffix whatever the disk shows, even when the rename moved the bytes. Here a raised replace whose output matches `staging_identity` exits 0, and a raised replace that leaves the output absent is row 12, not row 11, because a copy-and-delete rename server, one case of a rename that changes the reported file ID, can copy the bytes, raise before deleting staging and leave an intact staging entry. Row 11 is now exactly: a parent `mkdir`, staging write or fsync failure. The cache may be lost on row 12, which is why it asks the operator to inspect the output.
12. **A publish is confirmed from disk, not from the call's return, on both paths.** v4 treated a successful `os.link` as proof and skipped `lstat`; v8 always re-`lstat`s and requires `staging_identity`, so a link that returns but leaves a different entry or none is row 12, not exit 0. The replace flips are: a raised replace that left `staging_identity` at the output now exits 0 where `main` printed row 11 with the suffix, and a raised replace is row 12 otherwise. A returned replace also verifies identity: on a filesystem whose rename changes the reported file ID, including a copy-and-delete server and FAT/exFAT where the ID can be nonzero and still change, a real publish is refused as row 12, a false refusal with the bytes on disk and never a silent replacement (4.3). This is deliberately fail-closed: a post-publish `lstat` error now exits 2 where `main` exits 0, including on a filesystem that denies `os.link` and serves the fallback `os.replace`. Both flips are relative to `main`, whose `os.replace` reports success from the call alone; the new-path link itself is item 8.
13. **An over-cap non-authority file that starts with `{` or is all JSON whitespace is now row 6.** The guard cannot prove non-authority from the bounded prefix, so it refuses; today `--force` replaces it. A first non-whitespace byte other than `{` stays replaceable.
14. **A read-time `OSError`, `MemoryError` or recursion failure on a non-canonical file is now row 6.** The header read, the prefix read, the read loop and the parse share one failure boundary and fail closed; today the target is never read and is replaced.
15. **A symlink that appears after the guard classified the target is refused.** On POSIX a link present at the open gives row 7 through `O_NOFOLLOW`; a link that appears later is row 9 on an existing target, row 8 on a new path where the recheck sees an appeared entry, and row 12 if it replaces the output after a successful `_link`. On Windows the link is followed, so the target decides the row before the name backstop is reached: a dangling link is row 8, a directory or unreadable target is row 7, a readable non-regular target (device or pipe) is row 5, a canonical name or `.bak` generation that resolves to a readable regular file is row 6 under both flags by the name backstop whatever its bytes, an authority document behind a non-canonical link name is row 6 by content, and a readable non-authority regular file behind a non-canonical link name is row 9 with `--force` and row 10 without. A dangling link classified absent stays absent through the no-force check because that check consumes `identity.existed`; a second `lexists` would refuse it as existing (row 10) instead of reaching the new-path recheck (row 8). Replacing a link entry removes the link, not its target, so no document behind it is lost. Today a later link is silently replaced by `os.replace`.
16. **A weak identity match can accept an unrelated same-size, same-mtime file, and a recheck with a zero inode still compares the device.** On a filesystem that reports `st_dev == 0` or `st_ino == 0` (Windows FAT/exFAT, some FUSE and SMB), the guard accepts a regular file with no differing nonzero identifier and with equal size and mtime (4.3). An unrelated file of identical size and mtime at the output could therefore be read as our publish; the likely case is a re-export of the same document, whose size is identical and whose mtime can fall in the same tick. The recheck compares any identifier that is still available, and reduces to size and mtime only when both the device and the inode are zero on both sides; in that case an edit that keeps the size inside one timestamp tick is also invisible, and FAT's mtime is stored at 2-second resolution. These are the named residuals; reading the published bytes would be the only stronger proof and is deliberately not done.
17. **An existing target deleted between the guard open and the no-force check is refused with row 10 where `main` would create a new cache.** The exists-without-force check reads `identity.existed`, so an entry the guard classified as existing is still treated as existing after it disappears. Without `--force` the run prints the generic `<path> already exists; use --force to replace it` although the path is now empty, while `main`'s later `lexists` would see no entry and create one. No bytes are lost: the refusal writes nothing, and with `--force` the same deletion is caught by the recheck as row 9.
18. **A late `ENOTDIR` on a new path is row 12 where `main` prints row 11.** A parent component that becomes a file after the guard open is absence at the first pre-publish recheck, so the link attempt runs; if the parent stays a file, the publish then fails unproven: a post-link check that raises `NotADirectoryError` is row 12, and a second recheck that raises it is still absence, so the fallback `os.replace` runs on the same parent and its post-replace `lstat` raises an error other than absence, also row 12. If the parent is restored before the link attempt the link can still verify and exit 0, which 4.3 and the test table say. `main` reaches that parent at `mkdir` and prints row 11 with the suffix. The trigger is a race, and the text is the unproven-publish text, never the write-failure text.

The list is exhaustive in the strong sense: every user-visible difference from `main` on these two routes, including the main refusal in item 1, the new confirmation step in item 12 and the late `ENOTDIR` flip in item 18, is one of these eighteen items. A difference not listed here is a defect in this list, not an unrecorded decision. v4's errno allowlist is gone: every link failure is resolved from disk state, so no filesystem needs a working `os.link`. The deliberate exception is item 12's post-publish metadata error, which is fail-closed by design. The named residuals are the two recheck-to-publish windows, a rename that changes the reported file ID, the zero-device-and-zero-inode size-and-mtime window, and the weak-match and re-export equality (4.3, 6.1.16), plus the 32-link recursion bound (3.2.10).

### 6.2 Matrix

Rows are exhaustive for the stated entry types; anything else reaches the existing write-error mapping. The `--force` columns are identical for every refusal that precedes the no-force check (rows 1 through 7), because the guard opens, types and reads before it compares `--force`. Every existing-target publish and recheck row below is reachable only with `--force`: without it the route stages nothing, so an existing target ends at the existing-file refusal (row 10). New-path link and fallback rows are reachable either way. Every `row 8`, `row 9` or `row 12` cell carries a no-suffix note naming the runevidence text route, because those three rows print without the appended `Nothing was written.` only there; rows 1 through 7, 10 and 11 keep it, and `rungraph` prints envelopes in every case. A `strong or weak match` means the ordered test in 4.3, so a cell that is a match also excludes every differing nonzero identifier.

| Target state or observation | `--force` absent | `--force` present |
| --- | --- | --- |
| No entry (new path) | link, then verify `staging_identity`; a link failure falls back to recheck-then-`os.replace` only while the entry stays absent. A different entry at the second recheck is row 8, no suffix on the runevidence text route, for `EEXIST` and row 12, no suffix on the runevidence text route, for any other errno, while a strong or weak match there is exit 0; a replace that returns or raises with a non-matching outcome is row 12, no suffix on the runevidence text route | same |
| Loadable manifest, any name, including non-canonical | row 6 | row 6 |
| Loadable workspace document, any name, including non-canonical | row 6 | row 6 |
| Workspace over 16 MiB, or a member path that cannot resolve | row 6 | row 6 |
| Existing canonical name or generation, readable regular file, any bytes, including SQLite | row 6 | row 6 |
| Existing canonical name or generation that is an openable directory | row 5 | row 5 |
| Existing canonical name or generation that is an unopenable directory | row 7 at the open | row 7 at the open |
| Non-loading JSON or non-JSON under the cap, non-canonical | row 10 (after the read) | replaced |
| SQLite header, non-canonical, any size, including an ordinary re-export | row 10 | replaced |
| Over cap, first non-whitespace byte `{` | row 6 | row 6 |
| Over cap, all JSON whitespace | row 6 | row 6 |
| Over cap, first non-whitespace byte not `{` | row 10 | replaced |
| Symlink, final component | row 1 | row 1 |
| Loaded input or member, including a hard link | row 2, 3 or 4 | row 2, 3 or 4 |
| Hard link to an unrelated authority document | row 6 | row 6 |
| Openable directory | row 5; every Windows directory is unopenable and takes row 7 | same |
| POSIX FIFO | row 5 | row 5 |
| Unix socket (`open` raises `ENXIO` / `EOPNOTSUPP`, follow-up `_lstat` shows a non-regular entry) | row 5 | row 5 |
| `open` raises `ENXIO` / `EOPNOTSUPP` and the follow-up `_lstat` raises `FileNotFoundError` (the entry is gone) | treated as absent: staging and the new-path rows decide, so an appeared entry is row 8, no suffix on the runevidence text route, a verified link is exit 0, and the link and fallback rows otherwise | same |
| `open` raises `ENXIO` / `EOPNOTSUPP` and the follow-up `_lstat` shows a regular file (the socket was replaced while it was inspected, and there is no descriptor to classify the replacement) | row 7, no write, because the replacement was never opened | same |
| Character or block device that opens | row 5 | row 5 |
| Device whose `open` is refused (`EACCES` / `EPERM`) | row 7 | row 7 |
| Unreadable: `EACCES`, `ENAMETOOLONG`, `ELOOP`, parent loop, or a parent without search permission | row 7 | row 7 |
| Parent component is a file (`ENOTDIR`) | row 11, with the suffix | row 11, with the suffix |
| Declared future-schema non-canonical manifest under the cap, including 0.12 with no new field | row 10 | replaced |
| Declared future-version non-canonical workspace under the cap (`version` `0.2`) | row 10 | replaced |
| Corrupt non-canonical file, including a hard link to one | row 10 | replaced |
| Entry appeared at the recheck | row 8, no suffix on the runevidence text route | row 8, no suffix on the runevidence text route |
| `_link` raised `EEXIST` and a different entry is present, including a symlink to staging | row 8, no suffix on the runevidence text route | row 8, no suffix on the runevidence text route |
| `_link` raised another error and a different entry is present | row 12, no suffix on the runevidence text route | row 12, no suffix on the runevidence text route |
| `_link` returned and `_lstat` shows no entry, a different entry or a symlink | row 12, no suffix on the runevidence text route | row 12, no suffix on the runevidence text route |
| `_link` returned and `_lstat` raises an error other than absence | row 12, no suffix on the runevidence text route | row 12, no suffix on the runevidence text route |
| `_link` raised any error and `_lstat` shows a strong or weak match | exit 0 | exit 0 |
| Link raised, the second absence recheck found a different entry | row 8, no suffix on the runevidence text route, for `EEXIST`; row 12, no suffix on the runevidence text route, for any other errno | same |
| Link raised (`EEXIST` or any other errno), and the second absence recheck finds a strong or weak match | exit 0 | exit 0 |
| `_link` raised `EEXIST`, and both the post-link check and the second recheck find the path absent | fallback `os.replace`; exit 0 on a verified replace, row 12 otherwise, no suffix on the runevidence text route | same |
| Existing target: `os.replace` returned, output is a strong or weak match | row 10 | exit 0 |
| Existing target: `os.replace` raised, output is a strong or weak match | row 10 | exit 0 |
| Existing target: output has a zero device or inode on at least one side, no differing nonzero identifier, equal size and mtime (weak match) | row 10 | exit 0 |
| Existing target: output reports a differing nonzero device or inode, with equal size and mtime | row 10 | row 12, no suffix on the runevidence text route |
| Existing target: output has a zero device or inode on at least one side, no differing nonzero identifier, and a different size or mtime | row 10 | row 12, no suffix on the runevidence text route |
| Existing target: `os.replace` returned, output absent, different or a symlink | row 10 | row 12, no suffix on the runevidence text route |
| Existing target: `os.replace` returned, `_lstat(output)` raises an error | row 10 | row 12, no suffix on the runevidence text route |
| Existing target: `os.replace` raised, output absent, different or a symlink | row 10 | row 12, no suffix on the runevidence text route |
| Existing target: `os.replace` raised, `_lstat(output)` raises an error | row 10 | row 12, no suffix on the runevidence text route |
| New-path fallback: `os.replace` returned or raised, output is a strong or weak match | exit 0 | exit 0 |
| New-path fallback: output has a zero device or inode on at least one side, no differing nonzero identifier, equal size and mtime (weak match) | exit 0 | exit 0 |
| New-path fallback: output reports a differing nonzero device or inode, with equal size and mtime | row 12, no suffix on the runevidence text route | row 12, no suffix on the runevidence text route |
| New-path fallback: output has a zero device or inode on at least one side, no differing nonzero identifier, and a different size or mtime | row 12, no suffix on the runevidence text route | row 12, no suffix on the runevidence text route |
| New-path fallback: `os.replace` returned or raised, any other non-matching outcome, including absent | row 12, no suffix on the runevidence text route | row 12, no suffix on the runevidence text route |
| Existing-target `lstat` error at the recheck, other than `FileNotFoundError`, including `NotADirectoryError` | row 10 | row 12, no suffix on the runevidence text route |
| Entry vanished or changed identity during export | row 10 | row 9, no suffix on the runevidence text route |
| New-path, first pre-publish absence recheck raises `NotADirectoryError` | link attempt, because the recheck treats it as absence; a verified link exits 0, otherwise the link rows decide | same |
| New-path `lstat` raises an `OSError` other than `FileNotFoundError` or `NotADirectoryError`, at any check | row 12, no suffix on the runevidence text route | row 12, no suffix on the runevidence text route |
| New-path, `_link` returned, post-link `_lstat` raises `NotADirectoryError` | row 12, no suffix on the runevidence text route; no second recheck and no fallback | same |
| New-path, `_link` raised a non-`EEXIST` error, `_lstat` raises `NotADirectoryError` | absent branch, second recheck; a different entry there is row 12, no suffix on the runevidence text route, with `_replace` never called, while a strong or weak match is exit 0; a continued absence, including another `NotADirectoryError`, reaches the fallback `os.replace`, exit 0 on a verified replace, row 12 otherwise, no suffix on the runevidence text route | same |
| New-path, `_link` raised `EEXIST`, `_lstat` raises `NotADirectoryError` | second recheck; a different entry is row 8, no suffix on the runevidence text route; a strong or weak match is exit 0; still absent falls to the fallback replace, exit 0 on a verified replace, row 12 otherwise, no suffix on the runevidence text route | same |
| Read-time `OSError`, `MemoryError` or recursion failure, non-canonical | row 6 | row 6 |
| POSIX symlink appears after `islink` and before the guard open | row 7 | row 7 |
| Windows dangling link between `islink` and open | row 8, no suffix on the runevidence text route | row 8, no suffix on the runevidence text route |
| Windows link between `islink` and open to a directory or an unreadable target | row 7 | row 7 |
| Windows link between `islink` and open to an authority document | row 6 | row 6 |
| Windows link between `islink` and open at a canonical name or `.bak` generation, any readable regular file target | row 6 | row 6 |
| Windows link between `islink` and open at a canonical name or `.bak` generation, dangling target | row 8, no suffix on the runevidence text route | row 8, no suffix on the runevidence text route |
| Windows link between `islink` and open at a canonical name or `.bak` generation, target a directory or unreadable | row 7 | row 7 |
| Windows link between `islink` and open at a canonical name or `.bak` generation, target a readable non-regular file (device or pipe) | row 5 | row 5 |
| Windows link between `islink` and open at a non-canonical name to a readable non-authority regular file | row 10 | row 9, no suffix on the runevidence text route |
| Symlink appears after open on an existing target | row 10 | row 9, no suffix on the runevidence text route |
| Symlink appears at the pre-publish recheck on a new path | row 8, no suffix on the runevidence text route | row 8, no suffix on the runevidence text route |
| Symlink replaces the output after a successful `_link` on a new path | row 12, no suffix on the runevidence text route | row 12, no suffix on the runevidence text route |

## 7. Documentation and delivered-doc amendments

Runtime docs:

- `src/runevidence/cli.py:4197,4200`: route help states the authority, type and unreadable refusals; `--force` help narrows to "replace an existing non-authority file". `:591-592` docstring gains one sentence and exit 2.
- `src/runevidence/rungraph_cli.py:831,834`: the same narrowing, plus a one-line docstring on the handler at `:552`.
- `README.md:384,437`: each `db-export` row states that a new path is created, that an existing authority document, non-regular target or unreadable target is refused, and that `JSON remains the authority`.
- `docs/rungraph-workspace.md:128-132`: the bullet currently names the workspace-document, member and symlink refusals, three of the four delivered rows (1 through 4). It gains the authority, non-regular and unreadable refusals and states that `--force` replaces only a readable, non-authority regular file.

The README rows and the guide bullet also state the read cost: an existing target is opened and may be read and parsed, with or without `--force`, before the generic `already exists` refusal, so the guard can place the authority refusal first. That cost is the visible price of 4.2.6 and is documented where users read the command, not only here.

Delivered docs whose refusal set is currently closed:

- `docs/sqlite-authority-boundary-and-cutover-rfc.md:119,123`: append to both cache-builder rows "It also refuses an output that is an authority document or cannot be ruled out as one, an output that is not a regular file, and an output that cannot be read", pointing at section 5 here as the single text list.
- `docs/sqlite-surface-reconciliation-rfc.md:225-233`: insert rows 5 through 10 after line 230 and replace the write row at `:231` with rows 11 and 12, twelve export rows in total, with row 10 keeping its delivered path interpolation and marked as the carve-out; the open-time `OSError` maps to row 7, except an `ENXIO` / `EOPNOTSUPP` refusal, which the follow-up `_lstat` decides as 3.2.1 says, parent `mkdir`, staging and fsync failures map to row 11, and link, replace and `lstat` outcomes map to rows 8 or 12 as 4.3 decides. State that the text-mode route prints rows 8, 9 and 12 without the delivered absence suffix. Replace the directory/FIFO implication that they fail at staging.
- Both docs gain one append-only dated note naming this RFC, the closed set and the preserved CLI pair. The earlier citation (`sqlite-authority-boundary-and-cutover-rfc.md:1-5`) is corrected to `:7`, and the standing decision is cited at `:187`. The `:119` / `:123` citation is exact.

Pins: the `cli.py` help edit changes its bytes, so `CLI_HASH` (`tests/test_experimental_cli_parser_contract.py:233-237`) is recomputed as an LF/CRLF pair. The current pair `d59e726e9f325a35b9c4c6ecc3ecceda42b77194d18a0a05b82f55b166a6194d` (LF) and `e2eba4c7d2a4d78222c6641dab19f15bbb99b34fb2a39a928c4f1da9dcd89082` (CRLF) is preserved: it is added as `HISTORICAL_40_ROUTE_PRE_EXPORT_TARGET_CLI_HASH` and joined to the `historical` union expression at `:307-314`, the same pair is added to the current-pin disjointness assertion at `:359-366`, and the pair is recorded in the dated note that each of the two delivered docs gains. Both places therefore name history, never a current pin. `rungraph_cli.py` is not pinned. If the help wording changes again, the pair moves in the same edit.

## 8. Tests

All cases live in `tests/test_db_export.py` and `tests/test_workspace_db.py`. Every document fixture uses a **non-canonical** name (`payload.json`, `other.document`, `alias.sqlite`) so the name backstop does not short-circuit the content path; canonical names and generations are used only where the backstop itself is the subject, in the `.bak` generation, canonical-directory, casefold, trailing-dot, canonical SQLite and Windows canonical-link cases. Every refusal asserts the exact text and exit 2, and rows 5 and 6 also assert an unchanged entry or bytes at the target. A row 7 case that observed an existing entry asserts it is still present with its original size and mtime; a row 7 case decided at the open before any entry was observed (a parent loop, a parent name too long, a parent without search permission, a refused device) asserts instead that no staging file was left and, where the parent was missing, that no parent was created. The socket-replacement row 7 observes an entry at the follow-up but never opens it, so it asserts the replacement's bytes and mtime are unchanged as well as no staging file. No `.NAME.tmp-*` is left in any case. Text-mode suffix assertions apply to the runevidence route only, because `rungraph` prints envelopes. The table has 106 rows: rows 1 through 105 are new or extended, and row 106 names the delivered cases that must not change. Each replace outcome is asserted on the helper that owns it: both the `_publish_existing` block and the fallback block carry the all-non-match row 12 rule, so a mutant in either helper dies on its own row, and row 11 is asserted only on the route's pre-publish `mkdir`, staging and fsync failures. The ordered match rule is also asserted once directly against `_matches_staging`, so the shared predicate is covered independently of the helpers. The Windows-only rows are the link cases, including the canonical-name link, the link whose target is a directory and the dangling link. The plain canonical-directory case runs on both platforms and carries the mutation probe that moves the name backstop before the type check.

| Case | Route | Expectation |
| --- | --- | --- |
| Loadable non-canonical manifest at `payload.json` (the motivating case) | both, with and without `--force` | row 6, bytes unchanged |
| Unrelated loadable workspace document at `other.document` | both, with and without `--force` | row 6, bytes unchanged |
| Legacy non-finite manifest with `NaN`, `Infinity` and `-Infinity` at `results[*].value`, non-canonical | runevidence | row 6; proves the real token rule |
| Manifest with `NaN` outside `results[*].value`, non-canonical | runevidence | replaced; proves the rule is path-specific |
| Workspace over 16 MiB with member folders absent | rungraph | row 6; proves no admission limit |
| Workspace with a member path that cannot resolve | rungraph | row 6; proves no `_resolve_members` |
| `runevidence.json.bak`, `.bak.2`, `rungraph.json.bak`, `.bak.3`, corrupt bytes | both | row 6 |
| Hard link to an unrelated authority document | both | row 6; original inode `nlink` and bytes unchanged |
| Hard link to a corrupt non-canonical file | both | replaced; the other link keeps the corrupt bytes (pins the 3.5 false negative) |
| Directory | both | row 5 on POSIX, row 7 on Windows; directory still exists and is empty of staging files |
| Existing canonical name that is a directory | both | row 5 on POSIX, row 7 on Windows, never row 6; mutation probe moves the name backstop before the type check and this case must fail |
| Character device (`os.openpty` slave, POSIX only) | both | row 5; pins the type check before the no-force row |
| Device whose `open` is refused (`PermissionError` injected for the target path only, POSIX only) | both | row 7 with and without `--force`; `fstat`, the name test and `_classify_authority` never run, so the type was never observed |
| POSIX FIFO (`os.mkfifo`, skipped on Windows) | both | row 5; run in a child process with a 30 s timeout to prove no hang |
| Unix socket (POSIX only) | both | row 5; exercises the `ENXIO` / `EOPNOTSUPP` and `_lstat` follow-up, whose non-regular result is the type row |
| `os.open` raises `ENXIO`, and a paired case `EOPNOTSUPP`, for the target path with nothing on disk | both, POSIX only | exit 0, cache at the output; the follow-up `_lstat` raises `FileNotFoundError`, so the run stages and the new-path rows decide, never row 5 or row 7 |
| The same `ENXIO` injection with an unrelated entry present at the first pre-publish recheck | both, POSIX only | row 8, no suffix; `_link` is never called and the entered bytes survive |
| `os.open` raises `ENXIO` for a socket path, and the socket is replaced by a regular file before the follow-up `_lstat` | both, POSIX only | row 7, no staging file and no write; there is no descriptor, so the replacement is neither classified as row 5 nor treated as absence |
| Over-cap file of 200 spaces, cap monkeypatched to 64 | both | row 6 (all-whitespace is inconclusive) |
| Over-cap file of 200 bytes starting `{` | both | row 6 (first-byte rule, not a parse) |
| Over-cap file of 200 bytes starting `[` | both | replaced; row 10 without `--force` |
| Non-canonical SQLite cache, everyday re-export with `--force` | both | replaced; without `--force` row 10 |
| Non-canonical SQLite header, `_read` seam spy | both | `_read` is called exactly once for 16 bytes and `parse_manifest_source` is never called; kills a header test moved after a full read |
| Loadable non-canonical manifest, one-byte-per-call `_read` seam | both | row 6; the loop reaches EOF and classifies the full document, not the first chunk |
| Header read raises `OSError(EIO)` from the under-cap `payload.json` fixture | both | row 6; the read error is inside the classifier's single `try` |
| Header read raises `MemoryError` from the same `payload.json` fixture | both | row 6; an allocation failure fails closed |
| Over-cap prefix read raises `OSError(EIO)` from the over-cap `{` fixture (cap monkeypatched to 64) | both | row 6; the prefix read shares the same boundary |
| Over-cap prefix read raises `MemoryError` from the same over-cap fixture | both | row 6; a failed read never downgrades an over-cap target to replaceable |
| Unreadable target (`chmod 000`, skipped as root) | both | row 7 with and without `--force` |
| Symlink loop parent (`loop -> loop`, target `loop/x.json`) | both | row 7, no traceback |
| Parent component is a file (`ENOTDIR`) | both | row 11, no staging and no parent left behind |
| Parent name too long (`ENAMETOOLONG`) | both | row 7, no traceback |
| Parent directory without search permission (`EACCES`, skipped as root) | both | row 7 with and without `--force`; no staging and no parent created |
| Damaged `RUNEVIDENCE.JSON` (casefold branch) | both | row 6; kills a fold conditional on `_is_case_insensitive()` on POSIX |
| Canonical name with a trailing dot (POSIX only) | both | row 6; pins the admitted over-refusal |
| Unknown-schema `0.12` manifest with an unknown field, non-canonical | runevidence | replaced (pins 2.3) |
| `0.12` manifest with no unknown field, non-canonical | runevidence | replaced; `schema_version` alone rejects it |
| Workspace document declaring `version` `0.2`, non-canonical | rungraph | replaced; pins the 2.3 workspace limitation |
| SQLite cache at a canonical name | both | row 6 (pins 6.1.6) |
| New path, missing parent, classifier patched to raise | both | exit 0, parent created, patched classifier never called |
| Identity change injected at the recheck | both | row 9; original bytes unchanged |
| Existing target deleted before the recheck (`_lstat` patched to raise `FileNotFoundError`) | both | row 9, no suffix, with `--force`; row 10 without; the no-`--force` half unlinks the file after the guard open, so it exercises 6.1.17 and kills a reintroduced `lexists` on POSIX, and the deletion is a vanish, not an unproven publish |
| Entry appeared for a new path (hook patched after the recheck) | both | row 8; `os.link` ran, the appeared bytes survive |
| Entry present at the first pre-publish recheck on a new path (`_lstat` patched for the first call) | both | row 8; `_link` is never called, so removing the recheck changes the outcome |
| First pre-publish recheck raises `NotADirectoryError` and the parent is restored before `_link` | both | exit 0, cache at the output, exactly one `_link` call and no `_replace`; the recheck's `NotADirectoryError` is absence, so the link attempt runs |
| Hook creates a symlink to staging at the output | both | row 8, never exit 0; the `lstat` type check rejects the link |
| Symlink replaces the output after a successful `_link` on a new path | both | row 12; the guard's own link may have published and been lost |
| Existing target, symlink replaces the path after the open | both | row 9 with `--force`; row 10 without |
| POSIX: final-component symlink created between `islink` and the guard open | both, POSIX only | row 7; `O_NOFOLLOW` refuses the link at the open, the target is never read, and the link and its target are unchanged |
| Windows: dangling link between `islink` and open | both, Windows only | row 8 with and without `--force`, no suffix |
| Windows: link between `islink` and open to a directory or an unreadable target | both, Windows only | row 7 |
| Windows: link between `islink` and open to a loadable authority document at a non-canonical link name | both, Windows only | row 6 with and without `--force`; the link entry and its target are unchanged |
| Windows: link between `islink` and open at a canonical name or `.bak` generation, target an ordinary cache | both, Windows only | row 6 with and without `--force`; the name backstop fires before the content test, and the target is unchanged |
| Windows: link between `islink` and open at a non-canonical name to a readable non-authority regular file | both, Windows only | row 10 without `--force`; row 9 with, no suffix |
| Windows: link between `islink` and open at a canonical name or `.bak` generation with a dangling target | both, Windows only | row 8 with and without `--force`, no suffix; the no-force check reads `identity.existed` and never calls `lexists` |
| Windows: link between `islink` and open at a canonical name or `.bak` generation, target a directory or an unreadable file | both, Windows only | row 7 with and without `--force` |
| Windows: link between `islink` and open at a canonical name or `.bak` generation, target a readable non-regular file (device or pipe) | both, Windows only | row 5 with and without `--force` |
| Windows: non-canonical dangling link between `islink` and open, without `--force` | both, Windows only | row 8, no suffix; a second `lexists` would instead produce row 10 |
| `_link` returns, `_lstat` finds no entry | both | row 12, no suffix; a successful link cannot leave the path empty |
| `_link` returns, `_lstat` finds a different inode with equal size and mtime | both | row 12, no suffix; the call's return is not proof |
| `_link` returns, `_lstat` finds an unrelated entry with a different size | both | row 12, no suffix; a size mismatch is neither a strong nor a weak match |
| Publish output is a regular file with a zero device or inode on one side, no differing nonzero identifier, equal size and mtime | both | exit 0; the weak match accepts size and mtime |
| Publish output with a zero device or inode on at least one side, no differing nonzero identifier, and a different size | both | row 12, no suffix; the size difference is the mismatch, not the zero |
| Publish output with a zero device or inode on at least one side, no differing nonzero identifier, and a different mtime | both | row 12, no suffix; the mtime difference is the mismatch, not the zero |
| Publish output reports `(0, 202)` against staging `(0, 101)` with equal size and mtime | both | row 12, no suffix; the differing nonzero inode is never ignored (closes the round-9 false success) |
| Publish output reports a differing nonzero device and equal inode, size and mtime | both | row 12, no suffix; the device half is compared on its own |
| `_link` returns, `_lstat` finds a symlink to staging | both | row 12, never exit 0, no suffix |
| `_link` returns, `_lstat(output)` raises `OSError(EIO)` on the post-link check (second call, not the recheck) | both | row 12, no suffix; the first check passed and the output really holds the cache |
| `_link` seam creates the output, then raises `EEXIST` | both | exit 0; `lstat` matches `staging_identity`; cache at the output |
| `_link` seam creates the output, then raises `EIO` | both | exit 0; same identity path, not row 12 |
| Link raises `EPERM`, `EXDEV`, `EACCES`, `EMLINK`, `ENOSYS` or `EEXIST` with the output absent | both | replaced via recheck-then-`os.replace`, one case per errno; the disk state, not the errno, selects the branch |
| `_link` raises `EEXIST`, `_lstat` finds a different inode with equal size and mtime | both | row 8, no appended suffix; `EEXIST` is the signal that an entry was at the path during the link attempt, and the differing inode is what distinguishes it from the staging object |
| `_link` raises `EEXIST`, `_lstat` finds a symlink to staging | both | row 8, never exit 0, no suffix |
| `_link` raises `EIO` after creating the output, and a third writer replaces it before `_lstat`, which finds a different inode | both | row 12, no suffix; a non-`EEXIST` error proves nothing about the entry, and the guard's own bytes are gone |
| Second recheck: `_lstat` returns absence, absence, then a different entry | both | row 12, no suffix, for `EIO` and row 8, no suffix, for `EEXIST`; exactly three `_lstat` calls, `_replace` never called |
| `_link` raises `EEXIST`, both the post-link check and the second recheck report absence, and the fallback `_replace` returns with a strong or weak match | both | exit 0, cache at the output; absence at both checks means the entry seen at the link call is gone, not that it never existed, so the fallback runs |
| `_link` raises `EEXIST`, both checks report absence, and the fallback `_replace` returns or raises with no entry or a non-match | both | row 12, no suffix |
| `_link` returns, post-link `_lstat(output)` raises `NotADirectoryError` | both | row 12, no suffix; exactly two `_lstat` calls and `_replace` never called, so no second recheck and no fallback |
| `_link` raises `EIO`, post-link `_lstat(output)` raises `NotADirectoryError`, the second recheck reports absence, and the fallback `_replace` matches `staging_identity` | both | exit 0; row 12, no suffix, when the replace leaves no entry or a non-match |
| `_link` raises `EIO`, post-link `_lstat(output)` raises `NotADirectoryError` or a plain `FileNotFoundError`, and the second recheck returns `staging_identity` | both | exit 0 in both variants, so the plain-absence path does not need the `NotADirectoryError` grouping; exactly three `_lstat` calls and `_replace` is never called in each |
| `_link` raises `EIO`, post-link `_lstat(output)` raises `NotADirectoryError`, and the second recheck finds a different entry | both | row 12, no suffix; exactly three `_lstat` calls and `_replace` is never called |
| `_link` raises `EEXIST`, post-link `_lstat(output)` raises `NotADirectoryError`, and the second recheck finds a different entry | both | row 8, no suffix; exit 0 when the second recheck matches `staging_identity`, with the same three `_lstat` calls and zero `_replace` as the `EIO` match case; still absent goes to the fallback `_replace`, exit 0 on a verified replace and row 12, no suffix, otherwise |
| Existing target, `_replace` returns, output matches `staging_identity` | both | exit 0, cache at the output |
| Existing target, `_replace` raises, output matches `staging_identity` (a raise after taking effect) | both | exit 0, cache at the output |
| Existing target, `_replace` returns, output absent | both | row 12, no suffix; kills the returned-replace row 11 |
| Existing target, `_replace` returns, output is a different inode with equal size and mtime | both | row 12, no suffix |
| Existing target, `_replace` returns, output is a symlink to staging | both | row 12, never exit 0, no suffix |
| Existing target, `_replace` returns, `_lstat` raises `OSError(EIO)` | both | row 12, no suffix |
| Existing target, `_replace` raises, output absent | both | row 12, no suffix; a rename that changes the reported file ID cannot turn this into row 11 |
| Existing target, `_replace` raises, output is a different entry | both | row 12, no suffix |
| Existing target, `_replace` raises, `_lstat(output)` raises `OSError(EIO)` | both | row 12, no suffix |
| New-path fallback, `_replace` returns or raises, output matches `staging_identity` | both | exit 0, cache at the output |
| New-path fallback, `_replace` returns, output absent, different, a symlink, or an `lstat` error | both | row 12, no suffix |
| New-path fallback, `_replace` raises, output absent, different, a symlink, or an `lstat` error | both | row 12, no suffix; the fallback never appends the suffix |
| Existing-target `_lstat` raises `EACCES`, `EIO` or `NotADirectoryError` at the recheck | both | row 12, no suffix, with `--force`; never falls through to replace |
| `MemoryError` injected in the read loop and the decode of `payload.json`, and in the parse of the same bytes | both | row 6 in each; no traceback |
| `RecursionError` raised directly by the classifier | both | row 6; fails closed instead of replacing |
| `ManifestLoadError` wrapping a `RecursionError` (`__cause__` and `__context__`) | both | row 6; the wrapped form is the common one |
| Near-limit deeply nested document, real reader | runevidence | row 6; pins the admitted over-refusal |
| Rows 8, 9 and 12 in `--json` mode | both | exit 2; manifest `{"ok": false, ...}` envelope, workspace `rungraph-error` envelope; no suffix |
| Row 8 text, text mode | runevidence | no appended suffix: neither `Nothing was written.` nor `nothing was written` |
| Row 9 text, text mode | runevidence | exactly one absence statement, `nothing was replaced`, and no `Nothing was written.` |
| `_is_authority_name` agrees with `is_own_file` and `backup_generation` on `runevidence.json` | n/a | true for the base name and each `.bak` generation; `backup_generation` is `None` for the base name, and generation 1 has no suffix |
| `_is_authority_name` covers `rungraph.json` and its generations from the separately built workspace pattern | n/a | true for the base name, `.bak` and `.bak.N`; proves the helper does not reuse the manifest-only `_BACKUP_RE` |
| `_matches_staging` direct: zero device and zero inode on both sides, equal size and mtime | n/a | true; the zero-zero weak case |
| Loaded input, member, symlink, hard link | both | existing tests unchanged: `test_db_export.py:44-89`, `test_workspace_db.py:439-497` |

The identity-change test wraps `_recheck_target`, so the injection lands exactly at the documented instant. The appeared-entry test patches the module-local `_before_publish_new()` to create the entry after the recheck, so the real `os.link` runs and raises `FileExistsError`; patching `_publish_new` itself would skip that branch. A second appeared case patches `_lstat` to return an unrelated entry on the first pre-publish recheck, so removing that recheck turns the run into a link attempt and fails both the row and the `_link` call count. The weak-identity cases patch `_lstat` (and the recorded staging identity) to report `st_dev == 0` or `st_ino == 0`, then vary size and mtime, so the size-and-mtime half of the match rule is exercised on its own; one pair keeps size and mtime equal and differs only in the nonzero inode, so the every-field rule is exercised too. The link-after-create tests patch `_link` to call the real `os.link` and then raise, so the identity comparison, not the errno, decides. The second-recheck case patches `_link` to raise and `_lstat` to report absence twice and then an unrelated entry, and counts the calls, so a helper that skips the recheck fails on the count as well as the row. The `EEXIST`-with-two-absent-checks case instead lets the fallback `_replace` run, asserting both the exit-0 verified replace and the row 12 non-match; the returned-link and raised-link `NotADirectoryError` cases patch `_lstat` only for the call each targets, so the returned-link row proves `_replace` was never called while the raised-link rows prove the second recheck and fallback still ran, including the different-entry row that stops before `_replace` and the match row that exits 0 without it; a mutant that routes the returned-link `NotADirectoryError` into the second recheck would find the real published entry there, exit 0 and call `_lstat` a third time, so that test's row 12 and two-call count kill it, not a `_replace` count. The `_replace` rows use a call-counting `_lstat` where the order matters (the existing-target raised-replace `EIO` row asserts the raise lands on the post-replace check, after `_replace` ran). The header and prefix read-failure rows name their fixture, and the SQLite-header case asserts the `_read` call count and that the manifest parser never ran before the header was accepted. The read-failure rows patch the module-local `_read` seam, so no test replaces `os.read`, `os.replace` or `os.link` on the process-global `os` module that `workspace_db`, `db_import` and every other caller share. The seam tests therefore patch exactly `_read`, `_link`, `_lstat`, `_replace` and `_before_publish_new`. The refused-device, POSIX link-between-check-and-open and socket-follow-up cases are the only exceptions: a device node that a non-root process can create and then be refused on, a link created between two delivered calls, and an `ENXIO` / `EOPNOTSUPP` refusal cannot be produced portably, so those tests patch `os.open` and `os.path.islink` with path-scoped wrappers that delegate every other path. The socket cases add a third path-scoped `os.open` wrapper, which raises `ENXIO` and, in a paired case, `EOPNOTSUPP` for the target path only; the replacement variant performs the swap inside that wrapper before raising, so a real socket becomes a regular file between the refusal and the follow-up `_lstat`.

## 9. Verification plan

1. Focused: the two test files under the repository's capped command form.
2. Full suite on Python 3.12: `PYTHONPATH=src:packages/runevidence-tensorboard/src .venv/bin/python -m pytest -q`.
3. Full suite on Python 3.10 with pydantic 2.6, the recorded minimum.
4. Mutation probes, each failing a named test: remove the guard; move it before the input guard; move it after the existence check; drop `O_NONBLOCK`; drop the `S_ISREG` check; map `ENXIO` to unreadable; treat a gone `ENXIO` / `EOPNOTSUPP` entry as unreadable; route a regular replacement at the socket follow-up to row 5 or to absence instead of row 7; classify a refused device `open` as not-regular; accept SQLite after a manifest parse; read the header after the full file; move the header or prefix read outside the single `try`; stop the read loop at the first short read; flip the over-cap branch to allow; treat all-whitespace as non-authority; remove the `.bak` grammar; reuse `_BACKUP_RE` for `rungraph.json`; make the fold conditional again; move the name backstop before the type check; route a canonical-name symlink to the content path; reintroduce `os.path.lexists` for the no-force check; skip the recheck; route a first-recheck `NotADirectoryError` to row 12 instead of the link attempt; trust a link return without the `lstat`; treat an existing-target `lstat` error as unchanged; accept an absent output after a returned replace as row 11; route a raised replace with an absent output to row 11; treat every link error with a different entry as row 8; skip the second absence recheck; route a returned-link `NotADirectoryError` into the second recheck, which exits 0 on the published entry instead of row 12 and trips the two-call count; let the second recheck's different entry fall through to `_replace`; treat a second-recheck match after a raised link as row 12; read the target through `os.read` instead of `_read`; classify a wrapped `RecursionError` as not a document; skip the post-replace verification; treat a raised replace with a matching output as an error; use `os.replace` for a new path; print `Nothing was written.` after row 8, 9 or 12; treat a zero device or inode as no match; ignore a differing nonzero inode when the device is zero; accept a zero device or inode without comparing size and mtime; change a text.
5. CLI pin refresh and both historical-union assertions.
6. Docs-contract test after the README and guide edits.
7. Packaging is not re-run; no dependency changes.

## 10. Decisions requested

1. Admit the target guard on both `db-export` routes with the twelve texts in 5 and exit 2.
2. Adopt the open/type/identity guard in 3.2 and 4.3, including the total disk-state publish machine, the always-`lstat` every-available-field identity comparison, the replace exit-0-or-row-12 rule, the scoped row 8, recursion fail-closed, rows 8, 9 and 12 sharing one no-suffix branch, and the one suppressed text-mode suffix.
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

- `:119` gains, after the symlink clause: "It also refuses an output that is an authority document or cannot be ruled out as one, an output that is not a regular file, and an output that cannot be read."
- `:123` gains the same clause after the workspace and member clauses.
- One append-only dated note after the table points at section 5 of this RFC as the closed text list and records the preserved CLI pair `d59e726e...` / `e2eba4c7...`. The set is no longer the four delivered rows (1 through 4); it is the twelve rows in 5.

`docs/sqlite-surface-reconciliation-rfc.md`, export table after `:230`: insert six rows, rows 5 through 10, for the non-regular target, the authority target, the unreadable target, the appeared entry, the changed entry and the path-bearing generic no-force text; rows 5 through 9 are verbatim from section 5, and row 10 takes section 5's `<path>` as the delivered interpolation the route still performs. Then replace the current write row at `:231` with rows 11 and 12: row 11 is the parent `mkdir`, staging-write or fsync failure, and row 12 is every unproven publish, including a raised replace with the output absent on both the existing target and the fallback. Row 8 is only for an entry the guard did not publish: the appeared-entry recheck, or an `EEXIST` link failure whose post-link check or second absence recheck finds a different entry; an `EEXIST` replay that committed the link matches `staging_identity` and is exit 0. An `EEXIST` link followed by two absent checks says only that the entry seen at the link call is now gone; it takes the absent branch into the second recheck and then `os.replace`, and can exit 0 on a verified replace or report row 12 otherwise. That brings the table to the same twelve rows as section 5; section 8's suite is 105 new or extended cases beside its delivered-case row. State beside rows 8, 9 and 12 that the text-mode route prints them without the delivered `Nothing was written.` suffix, while rows 1 through 7, 10 and 11 keep it. The mapping is exact: the open-time `OSError` is row 7, except an `ENXIO` / `EOPNOTSUPP` refusal, whose follow-up `_lstat` decides: row 5 for a non-regular entry, absence for `FileNotFoundError`, and row 7 for a regular replacement or any other result or failure; a parent `mkdir`, staging write or fsync failure is row 11; a link outcome is exit 0 on a strong or weak match, row 8 when `EEXIST` leaves a different pre-existing entry, and row 12 otherwise, except that an `EEXIST` whose entry is absent at both checks falls into the fallback `os.replace` and is exit 0 on a verified replace or row 12 otherwise; a non-`EEXIST` failure whose post-link check is absent goes to the second recheck: a different entry there is row 12 with `_replace` never called, a strong or weak match is exit 0, and only continued absence falls through to `os.replace`, whose outcome is exit 0 on a match and row 12 otherwise, including absent. A returned link whose post-link `lstat` raises `NotADirectoryError` is row 12, with no second recheck and no fallback. The link row and the fallback replace row are therefore the only two link outcomes. Replace any wording that implies a directory or FIFO fails at staging. The symlink row keeps its "file, missing path or itself" wording. Rows 1 through 9, 11 and 12 are fixed constants and the route does not echo exception text for them; row 10 is the one path-bearing text. The `runevidence` handler's `str(exc)` branch (`src/runevidence/cli.py:601`) therefore receives only the guard's own constants, never a path, a size or a name from this guard, and rows 8, 9 and 12 are intercepted by the branch before `:600` so that `str(exc)` is not reached for them either.
