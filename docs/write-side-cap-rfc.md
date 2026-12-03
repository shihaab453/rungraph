# Write-side workspace cap (design RFC): direction A, one refusal seam

Status: design proposal, documentation only. Nothing is implemented by this document. It is
written against `main` at `8e474527c4446a86662814bb13b81f20af51c4e6` (`8e47452`) and changes no
source, test, schema, packaging or authority. This docs-first PR precedes the feature PR and the
counts refresh; the design gate closes before implementation. No measured figure below is a bound;
the 16 MiB, 10,000-member and other caps are the delivered limits.

## 1. Summary and scope

The loader refuses a workspace document larger than `MAX_WORKSPACE_BYTES` (`16,777,216` bytes) at
`workspace.py:455-456` with
`WorkspaceError("workspace document is larger than 16777216 bytes")`. The load comparison is the
raw `rungraph.json` file byte length, before the UTF-8 decode. The read commands, including
`validate`, `graph`, `report`, `runs`, `impact`, `compare`, `matrix`, `stats`, `leaderboard`,
`db-check` and `db-export`, surface the loader error as a `rungraph-error` envelope with error code
`workspace` and exit `2`; `discover` folds it into its `rungraph-discover` result. The authoring
writers encode with `canonical_document` (`workspace.py:1295-1296`) and never compare the encoded
length to the same constant. The write comparison below is the canonical UTF-8 encoding byte
length, which is the bytes the atomic replace would publish. A model-valid `Workspace` can
therefore be written through `save_workspace` (`workspace.py:1326-1347`) even though the next load
refuses it. The tool reports success for a state its own loader rejects. That is a correctness
asymmetry, not a performance residual and not a missing warning.

Direction A puts one private comparison and one text behind every authoring write. A private
`_refuse_oversized_document(data: bytes)` in `workspace.py` checks `len(data) >
MAX_WORKSPACE_BYTES` and raises `WorkspaceError` with the loader text verbatim. `save_workspace`
calls it on `data = canonical_document(document)` after the encode and before the `expected_bytes`
comparison and the staging path. `init` (`rungraph_cli.py:146-212`) calls the same helper on the
freshly built document after model validation and before the dry-run return, then deletes the
temporary bytes before the save. `apply_patch` (`workspace.py:1474-1527`) calls it only in the
dry-run arm, after `_validate_refs` and after the `if not dry_run` branch decision, never before
it.

The five authoring routes are `init`, `patch`, `member`, `claim` and `relationship`. The
`workspace db-import` new-destination path at `workspace_db.py:412-431` is a known fifth writer
outside this unit (section 9). There is no new cap, text, code or exit for the size refusal;
`MAX_WORKSPACE_BYTES` stays `16 * 1024 * 1024`, the model limit stays 10,000 members, and no
document is trimmed, truncated or silently rewritten.

## 2. Reproduction

The counterexample is inside the model's own contract: 10,000 members is exactly `MAX_MEMBERS`,
and each path passes the `Member._path` validator (`workspace.py:125-137`). A one-member
document with an `m00000` id has a 294-byte canonical envelope, so a single path of 16,776,922
characters lands exactly on the cap.

| Shape | Canonical bytes | Against 16,777,216 |
| --- | --- | --- |
| 10,000 members, 1,703-character POSIX paths | 18,130,184 | 1,352,968 over |
| 10,000 members, 1,693-character paths | 18,030,184 | 1,252,968 over |
| 10,000 members, 1,568-character paths | 16,780,184 | 2,968 over |
| 10,000 members, 1,567-character paths | 16,770,184 | 7,032 under |
| one member, path 16,776,921 characters | 16,777,215 | cap-1 |
| one member, path 16,776,922 characters | 16,777,216 | cap |
| one member, path 16,776,923 characters | 16,777,217 | cap+1 |

The 1,568-character shape is realistic: seven components of 223 or 224 characters fit the
255-byte component and 4,096-byte path limits, so it can exist on disk, not only in memory.
Writing those bytes to a file and calling `_load_workspace_core` raises the loader
text at `workspace.py:455-456`, before the JSON decode and before `Workspace.model_validate`.
The boundary rows are not only synthetic: `canonical_document` re-encodes with `indent=2` and a
trailing newline, so a compact document just under the cap can grow over it on a one-operation
edit, a likely user path.

## 3. Direction and options rejected

Direction A is chosen: one comparison, one text, one exit and one primitive, so no caller can
drift from the loader by inventing a second policy. The rejected options are:

| Option | Why rejected |
| --- | --- |
| B. A check in every `canonical_document` caller with a writer-specific text | Duplicates policy, adds a public string, and a missed caller reintroduces the defect |
| C. Write, validate, then roll back | A crash between the write and the rollback leaves the refused document as the authority, and a reader can load it in the window |
| D. Document only, no code | The tool would still report success for a state its loader refuses |
| E. Raise `MAX_WORKSPACE_BYTES` | The cap is public and frozen; the model can be built above any finite cap, and read memory grows |
| F. Trim or canonicalize to fit | Dropping members or fields is data loss; rewriting paths or text is silent mutation and breaks byte identity |

## 4. The seam and exact order

The helper is the only implementation of the comparison and the text in the five authoring routes:
a private `_refuse_oversized_document(data: bytes)` that raises `WorkspaceError` with
`f"workspace document is larger than {MAX_WORKSPACE_BYTES} bytes"` when
`len(data) > MAX_WORKSPACE_BYTES`. The loader calls the same helper in place of its inline `if`
at `workspace.py:455-456`, so there is one text. If an implementation keeps the loader inline
instead, a test asserts the two texts are byte-identical. The helper is not exported and is not a
public parameter. One helper and one text serve both seams, but the measured bytes differ: the
load seam measures the raw file length before decoding, and the write seam measures the canonical
UTF-8 encoding.

`save_workspace` keeps its signature and its staging replace, with this order:

1. `data = canonical_document(document)` (`workspace.py:1327`).
2. `_refuse_oversized_document(data)`. A refusal leaves the previous authority bytes intact,
   creates no staging file and never compares `expected_bytes`.
3. The delivered `expected_bytes` comparison (`:1328-1334`), which raises the delivered
   "stale workspace document; retry".
4. The staging path `.{name}.tmp-{pid}`, write, flush, fsync (`:1335-1340`).
5. `os.replace(staging, path)` (`:1341`), with the delivered `finally` unlink (`:1342-1346`).

The check is before the staging path on purpose. If it ran after the staging open, the `finally`
unlink would still remove staging, but a crash or an unlink failure could leave a partial file.
The stated guarantee is no staging file at all. At cap the comparison is false and the write
proceeds; at cap+1 it refuses. The write is byte-identical for every document at or below the
cap.

## 5. init and dry-run contracts

`init` calls the helper on `canonical_document(workspace)` after `Workspace.model_validate` at
`rungraph_cli.py:167-170` and before the `args.dry_run` return at `:171-176`. The temporary bytes
are deleted before the save, so the document buffer and the encoded buffer are not both live
through the lock and the backup. The new pre-check sits outside the existing `try` at
`rungraph_cli.py:178`, so it needs its own `except WorkspaceError` that calls
`_error("init", "workspace", ...)` with exit `2`, giving `command: "init"` and
`error.code: "workspace"`. It does not reach the later mapping at `:195-196`.

The full refusal precedence for `init` is discovery; exists without `--force`; invalid model;
size; dry-run success at or below the cap; `BUSY`; the in-lock exists check; the backup name and
copy; and `save_workspace`, which checks the same helper again. Discovery runs first at `:148`,
and `discover` loads an existing workspace document, so an over-cap existing document fails in
discovery before the size check (section 6). When discovery returns members, size beats `BUSY`
because size depends only on the model, not the lock or the filesystem. For `--force` the size
refusal happens before the backup name, copy and expected read; for a new path, before any file
or staging. When discovery succeeds and the existing document is loadable, `init` without
`--force` reports `exists`, not size; an over-cap existing document fails in discovery first with
`init`/`discovery` and the loader text, exit `2`.

`init --dry-run` refuses symmetrically. It writes no success envelope, prints no "Would write"
line, and returns exit `2` with `command: "init"` and `error.code: "workspace"`. Without this
check the dry run would report a plan that the real write cannot execute.

The canonical encode can fail before the comparison on any string in the document that is not
valid UTF-8. The discovered member path, the manifest filename preserved from a declared member
(including under `init --force`), the value passed with `--name`, and the default workspace
directory basename are examples, not an exhaustive list. Any such string arrives in the model as a
surrogate and makes the encode inside `canonical_document` raise `UnicodeEncodeError`. `init`
builds a fresh document from discovery plus the ID and name and does not carry over workspace
metadata, so a value the serializer cannot reach is not an `init` case: the 300-deep serialization
failure stays in the authoring and `patch` paragraph below. The init pre-check catches that
canonical encoding failure separately from the `WorkspaceError` mapping and skips the size
comparison for that document; it does not map it to a new public error.
Under the default stdout encoding, a delivered `init --dry-run` on such a tree, member or name keeps
its delivered success plan and exit `0` instead of refusing, because the next step is the unchanged
dry-run return; the JSON plan escapes the surrogate and is the stable exit-`0` case under the
default test environment. A plan that itself carries that surrogate and is printed to a strict UTF-8
stdout fails at the print with the delivered output-layer error and exit `1`, not a size-cap
refusal, and the cap adds no new error, text, code or exit for it. A real `init` on the same input
still reaches `save_workspace`, whose encode raises the same `UnicodeEncodeError`
after the lock and, with `--force`, after the `.bak` copy, which is retained, exactly as
delivered. The exception is uncaught, so the real `init` exits `1` with the `UnicodeEncodeError`
traceback on stderr and no `rungraph-error` envelope. That real-write encoding failure is a
separate residual outside the size cap, and the size cap adds no new error, text, code or exit for
it.

For `patch`, `member`, `claim` and `relationship`, `apply_patch` checks only in the dry-run arm,
after `_validate_refs` and after the `if not dry_run` decision. It is never before that decision,
because a pre-branch check would make size beat the under-lock stale check. The non-dry path
keeps the delivered under-lock compare and its text. A dry run of an over-cap result refuses with
the command name, `error.code: "refused"`, exit `2`, and no success envelope and no "Would apply"
line. A direct Python call raises `WorkspaceError` instead of producing an envelope.

The dry-run size check calls `canonical_document` on both routes, and that call can raise before it
returns bytes. The failures are a `UnicodeEncodeError` from the encode and the `ValueError` or
`RecursionError` from `model_dump(mode="json")` for a value the serializer cannot reach, for
example a maximum serialization depth. On `init` the reachable case is the encoding failure: any
string in the document that is not valid UTF-8, such as a discovered member path, a declared
manifest filename (including one preserved under `--force`), the `--name` value or the default
directory basename. On the authoring and `patch` routes the model case is an escaped lone
surrogate in metadata or a `set-workspace` metadata value nested 300 arrays deep, which makes
`model_dump(mode="json")` raise `ValueError: Maximum serialization depth exceeded`. A delivered
`patch --dry-run` on the 300-deep value exits `0` with its success plan. Under the default stdout
encoding, a delivered `init --dry-run` prints its success plan and exits `0` for the unencodable
tree, member or name, and the JSON plan is the stable exit-`0` case because it escapes the
surrogate. A plan that itself carries the surrogate and is printed to a strict UTF-8 stdout fails
at the print with the delivered output-layer error and exit `1`, not a size-cap refusal, and the
cap adds no new error, text, code or exit for it.
The size check catches the canonical failure around the encode, both `UnicodeEncodeError` and the
`ValueError` or `RecursionError` from `model_dump(mode="json")`, skips the size comparison for
that document, and keeps the delivered dry-run output and exit in every case, including the
strict-stdout print failure, so this unit introduces no new dry-run failure for either class. Only
a document that serialized and encoded successfully reaches the size helper, and a size refusal is
never swallowed: the catch covers the canonical call only and then continues to the delivered
dry-run plan print, whose success or strict-stdout failure stays delivered behavior. The helper
does not catch `Exception` broadly and re-raises nothing new. The real-write serialization or
encoding failure is a separate residual outside the size cap:
a real `patch` on the 300-deep value exits `1` with the `ValueError` and no envelope, and a real
`init` on the unencodable tree, member or name exits `1` with a traceback and no envelope, exactly as
delivered. The size cap adds no new error, text, code or exit for either. Exit `1` is the general
unhandled-exception path, not serialization or encoding alone: the authoring commands catch only
`WorkspaceError`, so a readable workspace in a non-writable directory leaves the staging-file
`PermissionError` uncaught and exits `1` with a traceback and no envelope. `init` catches a staging
`OSError`, so the same permissions report `init`/`workspace` and exit `2`.

## 6. Stale precedence

The rule differs by route because the call site differs. For the authoring routes the patch reads
are size-first, and the in-cap stale compare is unchanged. The exact rule:

> An in-cap stale document keeps `stale workspace document; retry`. A document over the cap at
> either patch read (the initial read or the under-lock read) is refused with `workspace document
> is larger than 16777216 bytes`, refused, exit 2, at that read and before the stale check, even
> when the patch would shrink the result below the cap. The dry-run size arm stays after
> `_validate_refs`.

The two authoring rows below name the bounded read specified by `docs/pre-cap-read-rfc.md`, and its
implementation lands in the pre-cap read feature; the delivered read is unchanged until then.

| Route | First check | Result when both stale and over-cap |
| --- | --- | --- |
| `init` new path | Size, before the lock | Size refusal |
| `init --force` existing | Size, before the backup, only when discovery returns members | Size refusal; an over-cap existing document fails earlier in discovery (without `--force`: `init`/`discovery` with the loader text, exit `2`; with `--force`: `init`/`discovery`, `no manifests found`, exit `2`) |
| Authoring non-dry | Bounded initial read and size refusal, then initial `expected_sha256`, then the bounded under-lock read and size refusal, then the in-cap under-lock compare, then size inside `save_workspace` | Size refusal at that read, even for a shrinking patch; an in-cap stale document keeps `stale workspace document; retry` |
| Authoring dry-run | Bounded initial read and size refusal, then initial `expected_sha256`, then validation, then size in the dry-run arm after `_validate_refs` | Size refusal at the read; an in-cap document keeps `stale workspace document; retry` on the SHA; size after a current SHA |
| Direct `save_workspace` caller | Size, before `expected_bytes` | Size refusal |

For an in-cap document the authoring routes remain stale-first because both the initial SHA check
at `workspace.py:1487-1493` and the under-lock compare at `:1524-1525` run before `save_workspace`.
The document read is size-first at either patch read, so an over-cap document refuses with the size
text before the SHA comparison and before the under-lock stale compare. `init --force` and a new
`init` path are size-first when discovery returns members, because `cmd_init` itself does not load
the existing document. `discover` does: it loads the existing workspace document to read the
declared members, so an over-cap existing document fails in discovery before the size check and
neither a plain `init` `exists` row nor an `init --force` size-first row applies. A direct
`save_workspace` caller is size-first because the helper precedes the `expected_bytes` comparison.
The stale text and its exit are unchanged for an in-cap document.

## 7. Backup guarantee

The guarantee is scoped to a size refusal and applies when discovery returns members. `init
--force` keeps the previous `rungraph.json` byte-identical, keeps every existing `.bak` and
`.bak.N` intact, and creates no new backup and no staging file. `init` to a new path creates no
`rungraph.json` and no staging file. The staging path is never opened, the backup name loop and
`shutil.copy2` never run, and a `copy2` failure that leaves a partial `.bak` is delivered
behavior outside this unit. A successful `copy2` is kept if the later write fails. An existing
over-cap document fails in discovery, so `init --force` does not reach the backup, leaves the
document intact and creates no backup. The guarantee is "a size refusal happens before the
backup", not "a failed init leaves no backup".

## 8. Text and envelopes

The text is the loader text verbatim, with the constant interpolated:
`workspace document is larger than 16777216 bytes`. There is no writer-specific text, no new
error code and no new exit for the size refusal. The existing `_error` mapping
(`rungraph_cli.py:81-91`) produces:

| Route | `command` | `error.code` | Exit | Output |
| --- | --- | --- | --- | --- |
| `init`, including `--dry-run` | `init` | `workspace` | 2 | `rungraph-error` envelope |
| `patch`, `member`, `claim`, `relationship` | the command name | `refused` | 2 | `rungraph-error` envelope |
| direct Python `save_workspace` or `apply_patch` | none | none | none | `WorkspaceError` |

A dry-run refusal prints no success envelope and no "Would write" or "Would apply" line. An
over-cap existing document does not reach these codes for `init`: discovery fails first with
`init`/`discovery`, exit `2` (section 5). The loader's read refusal keeps its bytes and exit
exactly.

## 9. Scope and the db-import exception

The unit covers the five authoring routes and does not claim that no writer anywhere can replace
the authority with bytes the loader refuses. The known exception is `workspace db-import`: a new
destination has no size check. `import_workspace` calls `_serialize(workspace)` at
`workspace_db.py:412`, which calls `canonical_document`, and then `_private_stage` at `:425` with
no document-size check between them, so the payload is published. On an existing destination the
cache hash is verified before the destination size check (`workspace_db.py:397-404`): a cache
that does not match the destination returns `db-import: cache does not match the destination.`
even when the destination is over cap. Only after the hash matches does `_strict_document`
(`:329-340`) check the over-cap destination and return the generic
`db-import: destination is not a valid workspace document.` The inner
`workspace document is too large` check at `:331-332` is caught and re-raised at `:339-340` with
`from None`, so it is not the delivered text and must not be described as such. It is outside
this unit under the P7 hold and needs its own gate after the P7 decision.

The RFC and the guide name this exception and do not claim a universal no-writer guarantee. The
P7 hold stays verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation
remain NO-GO pending a separately reviewed design and independent adjudication."

## 10. Tests and mutation probes

The feature PR adds default-suite rows for the in-memory 10,000-member model at 1,703 characters
(18,130,184 bytes, 1,352,968 over); the `save_workspace` straddle at cap-1, cap and cap+1, byte
identity at cap-1 and cap, and the exact text at cap+1; `init --force` at cap+1 with previous
bytes and backups unchanged, no new backup and no staging (creation spy); `init` to a new path
with no document and no staging; exists-without-force precedence over size once discovery
succeeds; an over-cap existing `rungraph.json` (CAP+1 bytes) beside a valid member manifest
refusing in discovery at the `cmd_init` level, plain `init` with `init`/`discovery` and the loader
text and `init --force` with `init`/`discovery` and `no manifests found`, both exit `2`, the
document intact and no `.bak` or staging; `init` with a held `workspace_lock` reporting the size
text and not `BUSY` (POSIX only, probe 6); `init --dry-run` at cap+1 with exit `2`,
`init`/`workspace`, and no success output;
`init --dry-run` over a discovered member path that is not valid UTF-8 (for example `bad\xff`,
which the model holds as a surrogate) printing the delivered success plan and exit `0`, not a size
refusal and not a crash; `init --dry-run` with a surrogate in `--name`; `init --dry-run` with a
raw-byte surrogate in the workspace directory basename used as the default name, and the real
write on that basename exiting `1` with `UnicodeEncodeError` and no envelope (requires a
filesystem that accepts non-UTF-8 byte pathnames, so it runs on Linux and is skipped on APFS and
Windows); and `init --force --dry-run`
where a declared member's preserved manifest filename contains a surrogate, each printing the
delivered success plan and exit `0`, with the exit-`0` assertion using the JSON plan under the
default test environment; the real write's `UnicodeEncodeError`, traceback and exit `1` with no
envelope, and the retained backup for the `--force` case, are recorded as a residual. If the plan
itself contains a surrogate and the stdout encoding is strict, printing that plan can fail; that is
recorded as the delivered output-layer residual, not a size-cap failure. Per-command dry-run
envelopes for `patch`, `member`, `claim` and `relationship`; stale precedence, including under-lock
stale plus over-cap; a `patch --dry-run`
row for a model-valid `set-workspace` metadata value nested 300 arrays deep, whose
`model_dump(mode="json")` raises `ValueError: Maximum serialization depth exceeded`, where the
delivered command exits `0` with its success plan and the check keeps that delivered plan
and exit, not a size refusal and not a crash, while the real `patch` exits `1` with the `ValueError`
and no envelope, recorded as a residual and not asserted as a new envelope; and a lone-surrogate
metadata model whose `patch --dry-run` keeps its delivered output and exit `0` while the real save
still raises an uncaught `UnicodeEncodeError` and the command exits `1` with no envelope, recorded
as a separate residual with no new public text. The real `init` on the unencodable tree, member or
name keeps its delivered `UnicodeEncodeError` in `save_workspace`, exits `1` with no envelope, and is
recorded as a residual, not asserted as a new envelope.

Every authoring route at or below the cap was compared raw against `8e47452` at the same absolute
path, including file bytes, stdout, stderr and exit, in an 11-cell manual differential: `init`
new, `init` new `--dry-run`, `init --force`, `patch`, `patch --dry-run`, `member add`,
`member add --dry-run`, `claim add`, `claim add --dry-run`, `relationship add` and
`relationship add --dry-run`, all identical. A committed differential row is a residual: the
existing pattern materializes a pinned base through CI, and `8e47452` is not one of the three
materialized bases, so adding it would need a fourth CI base materialization that this fix does
not add.

The cheap cap evidence uses the in-memory 10,000-member model in the default suite. Two opt-in
on-disk rows run the real save seam, one for `init` and one for `patch`, as gate condition 8
requires. The opt-in 10,000-member `patch` row builds a hand-built 10,000-member document on disk,
or an equivalent heavy real patch row stated exactly in the test, and drives `apply_patch` through
the real `save_workspace` seam at the real path, with the previous document intact and no staging
file after a refusal. A real 10,000-distinct-leaf tree with its shared ancestors exceeds the
10,000-folder scan cap, so normal discovery cannot produce 10,000 equal-length seven-component
paths. That makes the init leg impossible through normal discovery, and the opt-in on-disk `init`
row therefore uses a fake `discover` that returns the over-cap member set (10,000
`DiscoveredMember` entries over the seven-component 223 or 224-character paths) and drives the
real `cmd_init`; the fake returns before any scan, so no folder-cap row is attempted. That faked
`discover` is recorded as an amendment to gate condition 8, which names the real on-disk `init`
and `patch` routes: the patch row keeps the real document and save seam, and the init row keeps
the real `cmd_init` and `save_workspace` with discovery faked. No timeout is raised and no row
asserts a bound. Mutation probes, each of which must fail at least one named row:

| Probe | Row that must fail |
| --- | --- |
| Delete the helper call in `save_workspace` | cap+1 straddle |
| Change `>` to `>=` | cap straddle |
| Change the text | exact-text rows |
| Delete the `init` check | `init --force` no-backup and `init --dry-run` rows; a new-path row still refuses through `save_workspace` |
| Move the `init` check after the backup | `init --force` no-backup row |
| Move the `init` check after `workspace_lock` | over-cap `init` with the folder lock held reports the size text, not `BUSY` |
| Move the check after the staging open | no-staging row |
| Skip the dry-run check | dry-run envelope rows |
| Move the check before the `if not dry_run` branch | under-lock stale plus over-cap authoring row |

The exact suite counts are recorded after the feature. A counts refresh follows in its own PR;
this docs PR does not change `docs/qualification.md`.

## 11. Measurement

The feature records one fresh Linux child per refused route, with `VmHWM` reset through
`/proc/self/clear_refs` and `tracemalloc` off, one run each and labelled one-run. The rows are an
encode-only control plus the refused writer, `init` at-cap success peak and time (second encode),
and the read refusal on `validate`, `graph` and `report`, raw byte-identical and exit `2`. No
figure is a bound and no row extends the 300 MiB or 2.5x claim.

## 12. Acceptance criteria, sequence and constraints

- The 10,000-member model validates and encodes to 18,130,184 bytes at 1,703 characters, or
  16,780,184 bytes at 1,568 characters, both over the cap and both refused; the `save_workspace`
  straddle writes cap-1 and cap byte-identically and refuses cap+1, leaving no staging.
- All five authoring routes refuse an over-cap result with the envelope and exit in section 8. The
  dry-run acceptance is scoped to both routes: the `init` dry run refuses an over-cap document,
  but an `init` dry run on a document, member or name that cannot be canonically encoded keeps the
  delivered success plan and exit `0` under the default stdout encoding, where the exit-`0`
  assertion is the JSON plan under the default test environment. A plan that itself carries the
  surrogate can fail to print on a strict UTF-8 stdout, which is the delivered output-layer
  residual with exit `1`, not a size-cap refusal. The authoring dry run refuses an over-cap result,
  but the lone-surrogate model and the model-valid 300-deep metadata model keep the delivered
  output and exit `0`. No other dry-run behavior changes.
- `init --force`, when discovery returns members, keeps the previous document and every existing
  backup, creates no new backup and no staging; a new path leaves no document and no staging. An
  existing over-cap document fails earlier in discovery: with `--force` it exits `2` with
  `discovery: no manifests found`, and without `--force` it exits `2` with `init`/`discovery` and
  the loader text, keeping the document intact and creating no backup.
- Authoring non-dry keeps the in-cap under-lock stale compare, while an over-cap document at
  either patch read is refused with the size text at that read, even for a shrinking patch;
  `init` is size-first, and a direct `save_workspace` caller is size-first, per the matrix.
- The read refusal on `validate`, `graph` and `report` stays raw byte-identical with exit `2`;
  `db-import` is named as the exception and no universal no-writer guarantee is claimed.
- The dry-run size check catches the canonical failure around the encode, both the
  `UnicodeEncodeError` and the `ValueError` or `RecursionError` from `model_dump(mode="json")`, on
  both routes, and keeps the delivered dry-run output and exit. Only a document that serialized
  and encoded successfully reaches the size helper, and a size refusal is never swallowed. The
  no-new-dry-run-failure claim therefore covers both serialization and encoding failures, scoped
  by route: `init` reaches only the encoding failure, from any string in the document that is not
  valid UTF-8, such as a discovered path, a declared manifest filename (including one preserved
  under `--force`), the `--name` value or the default directory basename, because it builds the
  document from discovery and the name and carries no workspace metadata, and authoring and
  `patch` reach both. The real-write serialization or encoding failure, including a real `init`
  that raises the `UnicodeEncodeError` in `save_workspace` after the lock and, with `--force`,
  after the `.bak` copy, which is retained, stays a separate residual outside this unit: the
  uncaught error makes the real `init` and
  the real authoring writes exit `1` with no envelope, and the size cap adds no new error, text,
  code or exit for it.
  Printing a dry-run plan that itself carries a surrogate can fail on a strict stdout; that
  output-layer failure is equally delivered behavior, and the size cap adds no new error, text,
  code or exit for it.
  Exit `1` is the general unhandled-exception path, not serialization or encoding alone: the
  authoring commands leave a staging `PermissionError` uncaught at exit `1` with a traceback and no
  envelope, while `init` catches a staging `OSError` as `init`/`workspace` exit `2`.
- The opt-in on-disk 10,000-member `patch` run is retained, with the real document and save seam.
  The opt-in on-disk 10,000-member `init` row uses the faked `discover`, recorded as an amendment to
  gate condition 8 because the 10,000-folder scan cap makes 10,000 equal-length seven-component
  paths impossible through normal discovery.
- No cap, exit, text, db-import, budget or delivered assertion changes beyond the new write
  refusal; no silent trim. The docs PR lands first, the feature PR follows after the design
  confirmation, then the six required checks and a three-seat code gate, then the counts refresh.

`PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`, `MAX_WORKSPACE_BYTES` (16 MiB),
`MAX_MEMBERS` (10,000), the nesting and construction caps and every timeout stay unmoved. P7
stays verbatim. The five authoring routes, the loader and the direct Python callers keep their
signatures and public behavior apart from the refusal described here.

## Delivery note

Delivered in `feat/write-side-cap` against `38a598f` (the squash merge of PR #165).

- Feature PR: https://github.com/shihaab453/rungraph/pull/166, source head
  `55f6b60dc0fffc1f4d5fa8d4e79e8c04427cb7a8`. Most of this note landed in that source and test
  head; the later commits fill in the URL, the section 10 rows and the tested final head, so the
  note is not a separate docs-only follow-up.
- Merge: merged in PR #166; the merge commit is recorded after merge.
- Source files: `src/runevidence/workspace.py` carries the private
  `_refuse_oversized_document` helper, the loader call in place of its inline check, the
  `save_workspace` call and the dry-run arm of `apply_patch`;
  `src/runevidence/rungraph_cli.py` carries the `init` pre-check. One helper and four call
  sites, with the same text and the delivered envelopes.
- Tests: `tests/test_write_side_cap.py` carries the default rows and the two opt-in on-disk
  rows behind `RUNEVIDENCE_SCALE_WRITE_SIDE_CAP=1` (the real 10,000-member `patch` run and the
  faked-discover `init` run recorded as the gate condition 8 amendment). The default rows
  include the over-cap existing-document `init` precedence pair, the held-lock size-versus-`BUSY`
  row (probe 6, POSIX only), the lone-surrogate `patch` dry-run and real-write pair, and the
  raw-byte surrogate directory basename pair (requires a filesystem that accepts non-UTF-8 byte
  pathnames, so it runs on Linux and is skipped on APFS and Windows).
- Mutation probes: all nine section 10 probes fail at their named rows, including probe 6 at
  `test_init_size_refusal_precedes_busy_under_a_held_lock`; the pairings are recorded in the
  feature PR and the gate record.
- Measurement: one fresh Linux child per route, `VmHWM` reset through
  `/proc/self/clear_refs`, `tracemalloc` off, one run each. The rows are the encode-only
  control, the refused writer, the `init` at-cap success peak and time (the second encode) and
  the raw read refusals on `validate`, `graph` and `report`. The numbers are one-run figures in
  the feature PR and are not a bound.
- Residuals: the `workspace db-import` new-destination path stays outside this unit under the
  P7 hold; an unencodable `init` still exits `1` with no envelope after the lock and, under
  `--force`, after the retained `.bak` copy; a real authoring write on the 300-deep value still
  exits `1`. No bound is claimed, and no cap, budget, timeout or delivered assertion moved.
