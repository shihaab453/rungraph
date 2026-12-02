# Write-side workspace cap (design RFC): direction A, one refusal seam

Status: design proposal, documentation only. Nothing is implemented by this document. It is
written against `main` at `8e474527c4446a86662814bb13b81f20af51c4e6` (`8e47452`) and changes no
source, test, schema, packaging or authority. This docs-first PR precedes the feature PR and the
counts refresh; the design gate closes before implementation. No number below is a bound.

## 1. Summary and scope

The loader refuses a workspace document larger than `MAX_WORKSPACE_BYTES` (`16,777,216` bytes) at
`workspace.py:455-456` with
`WorkspaceError("workspace document is larger than 16777216 bytes")`. Every read route maps that
to a `rungraph-error` envelope and exit `2`. The authoring writers encode with
`canonical_document` (`workspace.py:1295-1296`) and never compare the encoded length to the same
constant. A model-valid `Workspace` can therefore be written through `save_workspace`
(`workspace.py:1326-1347`) even though the next load refuses it. The tool reports success for a
state its own loader rejects. That is a correctness asymmetry, not a performance residual and not
a missing warning.

Direction A puts one private comparison and one text behind every authoring write. A private
`_refuse_oversized_document(data: bytes)` in `workspace.py` checks `len(data) >
MAX_WORKSPACE_BYTES` and raises `WorkspaceError` with the loader text verbatim. `save_workspace`
calls it on `data = canonical_document(document)` after the encode and before the `expected_bytes`
comparison and the staging path. `init` (`rungraph_cli.py:146-206`) calls the same helper on the
freshly built document after model validation and before the dry-run return, then deletes the
temporary bytes before the save. `apply_patch` (`workspace.py:1474-1530`) calls it only in the
dry-run arm, after `_validate_refs` and after the `if not dry_run` branch decision, never before
it.

The five authoring routes are `init`, `patch`, `member`, `claim` and `relationship`. The
`workspace db-import` new-destination path at `workspace_db.py:412-431` is a known fifth writer
outside this unit (section 9). There is no new cap, text, code or exit; `MAX_WORKSPACE_BYTES`
stays `16 * 1024 * 1024`, the model limit stays 10,000 members, and no document is trimmed,
truncated or silently rewritten.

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

The helper is the only implementation of the comparison and the text: a private
`_refuse_oversized_document(data: bytes)` that raises `WorkspaceError` with
`f"workspace document is larger than {MAX_WORKSPACE_BYTES} bytes"` when
`len(data) > MAX_WORKSPACE_BYTES`. The loader calls the same helper in place of its inline `if`
at `workspace.py:455-456`, so there is one text. If an implementation keeps the loader inline
instead, a test asserts the two texts are byte-identical. The helper is not exported and is not a
public parameter.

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
through the lock and the backup. The call is wrapped so a `WorkspaceError` reaches the delivered
`_error("init", "workspace", ...)` mapping at `:195-196`, which gives `command: "init"`,
`error.code: "workspace"` and exit `2`.

The full refusal precedence for `init` is discovery; exists without `--force`; invalid model;
size; dry-run success at or below the cap; `BUSY`; the in-lock exists check; the backup name and
copy; and `save_workspace`, which checks the same helper again. Size beats `BUSY` because size
depends only on the model, not the lock or the filesystem. For `--force` the size refusal happens
before the backup name, copy and expected read; for a new path, before any file or staging. An
existing document without `--force` still reports `exists`, not size.

`init --dry-run` refuses symmetrically. It writes no success envelope, prints no "Would write"
line, and returns exit `2` with `command: "init"` and `error.code: "workspace"`. Without this
check the dry run would report a plan that the real write cannot execute.

For `patch`, `member`, `claim` and `relationship`, `apply_patch` checks only in the dry-run arm,
after `_validate_refs` and after the `if not dry_run` decision. It is never before that decision,
because a pre-branch check would make size beat the under-lock stale check. The non-dry path
keeps the delivered under-lock compare and its text. A dry run of an over-cap result refuses with
the command name, `error.code: "refused"`, exit `2`, and no success envelope and no "Would apply"
line. A direct Python call raises `WorkspaceError` instead of producing an envelope.

## 6. Stale precedence

The rule differs by route because the call site differs. A document that is both stale and
over-cap is refused by whichever check runs first:

| Route | First check | Result when both stale and over-cap |
| --- | --- | --- |
| `init` new path | Size, before the lock | Size refusal |
| `init --force` existing | Size, before the backup | Size refusal |
| Authoring non-dry | Initial `expected_sha256`, then the under-lock compare, then size inside `save_workspace` | `stale workspace document; retry` |
| Authoring dry-run | Initial `expected_sha256`, then validation, then size in the dry-run arm | `stale workspace document; retry` on the SHA; size after a current SHA |
| Direct `save_workspace` caller | Size, before `expected_bytes` | Size refusal |

Authoring is stale-first because both the initial SHA check at `workspace.py:1487-1493` and the
under-lock compare at `:1524-1525` run before `save_workspace`. `init --force` and a new `init`
path are size-first because they never load the existing document. A direct `save_workspace`
caller is size-first because the helper precedes the `expected_bytes` comparison. The stale text
and its exit are unchanged.

## 7. Backup guarantee

The guarantee is scoped to a size refusal. `init --force` keeps the previous `rungraph.json`
byte-identical, keeps every existing `.bak` and `.bak.N` intact, and creates no new backup and no
staging file. `init` to a new path creates no `rungraph.json` and no staging file. The staging
path is never opened, the backup name loop and `shutil.copy2` never run, and a `copy2` failure
that leaves a partial `.bak` is delivered behavior outside this unit. The guarantee is "a size
refusal happens before the backup", not "a failed init leaves no backup".

## 8. Text and envelopes

The text is the loader text verbatim, with the constant interpolated:
`workspace document is larger than 16777216 bytes`. There is no writer-specific text, no new
error code and no new exit. The existing `_error` mapping (`rungraph_cli.py:81-91`) produces:

| Route | `command` | `error.code` | Exit | Output |
| --- | --- | --- | --- | --- |
| `init`, including `--dry-run` | `init` | `workspace` | 2 | `rungraph-error` envelope |
| `patch`, `member`, `claim`, `relationship` | the command name | `refused` | 2 | `rungraph-error` envelope |
| direct Python `save_workspace` or `apply_patch` | none | none | none | `WorkspaceError` |

A dry-run refusal prints no success envelope and no "Would write" or "Would apply" line. The
loader's read refusal keeps its bytes and exit exactly.

## 9. Scope and the db-import exception

The unit covers the five authoring routes and does not claim that no writer anywhere can replace
the authority with bytes the loader refuses. The known exception is `workspace db-import` to a
new destination: `import_workspace` calls `_serialize(workspace)` at `workspace_db.py:412`, which
calls `canonical_document`, and then `_private_stage` at `:425` with no length check between
them. Its invalid-destination text at `:331-332` is `workspace document is too large`, not the
loader text. It is outside this unit under the P7 hold and needs its own gate after the P7
decision.

The RFC and the guide name this exception and do not claim a universal no-writer guarantee. The
P7 hold stays verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation
remain NO-GO pending a separately reviewed design and independent adjudication."

## 10. Tests and mutation probes

The feature PR adds default-suite rows for the 10,000-member model at 1,703 characters
(18,130,184 bytes, 1,352,968 over); the `save_workspace` straddle at cap-1, cap and cap+1, byte
identity at cap-1 and cap, and the exact text at cap+1; `init --force` at cap+1 with previous
bytes and backups unchanged, no new backup and no staging (creation spy); `init` to a new path
with no document and no staging; exists-without-force precedence over size; `init --dry-run` at
cap+1 with exit `2`, `init`/`workspace`, and no success output; per-command dry-run envelopes for
`patch`, `member`, `claim` and `relationship`; and stale precedence, including under-lock stale
plus over-cap.

Opt-in rows run the real on-disk 10,000-member shape through `init` and `patch`; no timeout is
raised and no row asserts a bound. Mutation probes, each of which must fail at least one named
row:

| Probe | Row that must fail |
| --- | --- |
| Delete the `save_workspace` check | cap+1 straddle |
| Change `>` to `>=` | cap straddle |
| Change the text | exact-text rows |
| Delete the `init` check | `init --force`, new-path and `--dry-run` rows |
| Move the `init` check after the backup | no-backup row |
| Move the check after the staging open | no-staging row |
| Skip the dry-run check | dry-run envelope rows |
| Move the check before the `if not dry_run` branch | stale-precedence row |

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
- All five authoring routes refuse an over-cap result with the envelope and exit in section 8,
  and both dry-run routes refuse instead of reporting a plan.
- `init --force` keeps the previous document and every existing backup, creates no new backup
  and no staging; a new path leaves no document and no staging.
- Authoring non-dry stays stale-first, `init` is size-first, and a direct `save_workspace` caller
  is size-first, per the matrix.
- The read refusal on `validate`, `graph` and `report` stays raw byte-identical with exit `2`;
  `db-import` is named as the exception and no universal no-writer guarantee is claimed.
- No cap, exit, text, db-import, budget or delivered assertion changes beyond the new write
  refusal; no silent trim. The docs PR lands first, the feature PR follows after the design
  confirmation, and the counts refresh follows the feature.

`PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`, `MAX_WORKSPACE_BYTES` (16 MiB),
`MAX_MEMBERS` (10,000), the nesting and construction caps and every timeout stay unmoved. P7
stays verbatim. The five authoring routes, the loader and the direct Python callers keep their
signatures and public behavior apart from the refusal described here.
