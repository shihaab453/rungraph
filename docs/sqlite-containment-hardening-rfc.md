# SQLite containment hardening: staging ownership, publish proof and destination type

Status: DESIGN PROPOSAL, v1. Nothing is implemented by this document. It is based on source review of `main` at `2fe49ad14b7b034d5894a948757ec1045741eb80`. JSON manifests and workspace documents remain the sole authority. The S3P3P7 persistence safety hold remains in force.

## 0. Changes in this version

v1 is the first design for this slice. It:

1. Replaces the by-path staging write in both import routes with an exclusively created, descriptor-owned staging entry, and refuses a pre-existing staging entry instead of unlinking it (section 3).
2. Replaces the import publish flag with a disk-state machine: success is an identity match at the destination, a destination proven to still hold the exact before bytes removes the redundant backup, and every other outcome keeps the verified backup and is reported as uncertain (section 4).
3. Applies the same staging ownership to both export routes, so no pre-existing entry at the staging name is ever unlinked, and the delivered publish state machine is reused unchanged (section 5).
4. Refuses a destination that is not a regular file, including a symlink, and reads the destination and the backup through owned descriptors (section 6).
5. Pins the workspace digest to the bytes the loader parsed (section 7).
6. Adds four fixed texts and one internal exception class, and reuses the export `NoAbsenceClaim` presentation for an uncertain import (section 8).
7. Adds a fixture per finding and a native-alias coverage item (section 9).

## 1. Problem and evidence

The delivered bounded guard covers the requested output of both exports and the provenance of both imports. It does not own the auxiliary staging and backup names, it trusts the import publish return, and it does not type the import destination before reading it.

D01, D02 and D03 were reproduced on disposable fixtures under `/tmp/opencode` against the pinned tree. D04, D05, D06 and G01 are source deductions. The reproduction used the repository `.venv` on Linux with `PYTHONPATH=src:packages/runevidence-tensorboard/src`, read-only on the checkout, and printed five `CONFIRMED` lines:

| Finding | Response | Recorded outcome |
| --- | --- | --- |
| D01 symlink | reproduced | `authority bytes changed: True; output is symlink: True; staging remains: False` |
| D01 hardlink | reproduced | `authority bytes changed: True; staging exists: False`, then `db-import: could not write the destination.` |
| D02 | reproduced | `replace calls: 1; destination changed: True; backup remains: False` |
| D03 file | reproduced | `unowned staging file still present: False; output exists: True` |
| D03 symlink | reproduced | `symlink removed: True; authority bytes intact: True` |

The exact code paths:

- **D01, high.** `import_sqlite` derives `output.with_name(f".{output.name}.tmp-{os.getpid()}")` (`src/runevidence/db_import.py:408`) and writes it with `Path.write_bytes` (`:413`), which truncates an existing entry and follows a symlink; the fsync reopen at `:414-415` follows the name again. `import_workspace` does the same at `src/runevidence/workspace_db.py:427,432-434`. Cleanup at `db_import.py:431-434` and `workspace_db.py:450-453` unlinks by name without proving ownership. A pre-existing symlink or hardlink therefore shares a document with the staging name, and the first write changes it before the backup or the publish.
- **D02, high.** `published` is set only after the publish call returns (`db_import.py:410,424-429`, `workspace_db.py:429,443-448`), and the `finally` removes the backup whenever it is false (`db_import.py:435-439`, `workspace_db.py:454-458`). A replace that commits and then raises loses the prior bytes and the verified backup, and the manifest text route then adds `Nothing was written.` (`src/runevidence/cli.py:697`). The workspace route prints a generic write failure through the envelope at `src/runevidence/rungraph_cli.py:64-74`.
- **D03, high.** Both exporters test the staging name and unlink it before opening SQLite: `src/runevidence/db_export.py:413-417` and `src/runevidence/workspace_db.py:112-116`. The delivered target guard has already approved the requested output, but this name is outside that guard. Cleanup unlinks the same name again at `db_export.py:512-516` and `workspace_db.py:167-171`.
- **D04, medium.** `_write_backup` (`db_import.py:320-350`) creates a new name exclusively at `:331-335`, then verifies by reading the pathname at `:336` and returns only the path at `:350`. A directory-entry change between creation and readback can make verification or cleanup describe another entry; cleanup is at `:435-439` and `workspace_db.py:454-458`.
- **D05, medium.** `load_workspace` reads and parses one snapshot (`src/runevidence/workspace.py:425,431`) and returns only the document (`:448`). `export_workspace` reads the path a second time for the digest (`src/runevidence/workspace_db.py:119`) while building rows from the first snapshot (`:120-149`). `check_workspace` repeats the second read at `:198`.
- **D06, medium.** `existed = output.exists()` (`db_import.py:364`, `workspace_db.py:368`) accepts a FIFO, and `_read_before` calls `Path.read_bytes` (`db_import.py:290-294`, `workspace_db.py:325-329`) with no regular-file check and no nonblocking open. On POSIX, opening a FIFO with no writer can wait indefinitely before the hash check.
- **G01, test gap.** The delivered tests cover the canonical name grammar, case folding, trailing dots and Windows symlink semantics, but no fixture proves that a native short name or a case-insensitive spelling reaches the same entry before asserting the guard. This is a coverage gap, not a measured platform defect.

The import RFC makes a promise this slice must restore: "A failed `os.replace` is the fixed write text and leaves the destination as it was." (`docs/sqlite-surface-reconciliation-rfc.md:172`). Its step 13 then removes the backup on any failed publish (`:173`). Under D02 neither half holds.

The findings are one class of defect with three different victims. D01 and D03 lose or change an entry the command never proved it owned, before any guard decision. D02 loses the one copy that could recover from an unproven replacement. D04, D05 and D06 make a verification, a digest or a read describe an object other than the one the command intended. The delivered guard already proves the requested output and the cache provenance; what is missing is the same proof for every auxiliary name and every destination read.

The reproduction also shows the ordering that makes D01 severe: the staging write happens before the backup (`db_import.py:413` then `:419`), so a symlinked staging name changes another document before the bytes it should protect have been copied at all. A later refusal cannot undo that write, which is why the fix must acquire the entry before the first byte, not verify it afterwards.

## 2. Scope, invariants and the hold

**Invariant.** JSON manifests and workspace documents remain the sole authority. The SQLite cache stays a disposable derived shadow. This slice removes ways the delivered bounded guard can lose authority bytes, an unowned entry, or the verified backup. It adds no database feature, writer, authority path, schema, cache format or route.

**Hold, verbatim.** "S3P3P7 PERSISTENCE SAFETY HOLD remains in force. No public SQLite persistence, migration, writer changes or cutover is authorized by this RFC." (`docs/sqlite-authority-boundary-and-cutover-rfc.md:3`). The hold, its dependent gates and the safety proof are unchanged by this design.

**Scope in one sentence.** Harden the delivered containment so both importers own their staging and backup entries, prove the publish outcome from disk, refuse a non-regular destination before reading it, and both exporters own their staging entry, without changing what the commands produce on a successful run.

## 3. Staging ownership

Both import routes and both export routes use one protocol. The staging path name stays the delivered `.{output.name}.tmp-{pid}`; only its acquisition and cleanup change.

1. **Create exclusively.** Open with `os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NOCTTY | getattr(os, "O_BINARY", 0)` and mode `0o600`, where the optional constants are read with `getattr(os, name, 0)`. `O_BINARY` is included for Windows binary mode, as the delivered export guard already does at `src/runevidence/db_export.py:224-233`; the term is zero on POSIX, so it changes nothing there. `FileExistsError` is the new staging-exists refusal; any other `OSError` is the delivered write text. A pre-existing file, directory, socket, device, live symlink or dangling symlink all make creation fail, because `O_EXCL` refuses the name whether or not it resolves.
2. **Own the identity.** `fstat` the descriptor and require `S_ISREG`. Record `(st_dev, st_ino, st_size, st_mtime_ns)` and keep the descriptor for the whole write.
3. **Write and fsync through the descriptor.** The import payload is written with a loop over `os.write`, then `os.fsync(fd)`, then a final `fstat` for the identity. The descriptor is closed before `os.replace` or `os.link`, so Windows can rename the entry.
4. **Export creates an empty entry before SQLite opens it.** SQLite has no descriptor-based open in the supported Python, so the exporter creates the empty entry exclusively, closes it, records `(st_dev, st_ino)`, and then lets `sqlite3.connect(staging)` open it by path. After the build and before publish, it reopens the name with `O_NOFOLLOW`, requires the same `(st_dev, st_ino)`, fsyncs, records the four-field identity and closes. A name that now holds another entry is `db-export: the cache could not be written.` and is never published.
5. **Cleanup proves ownership.** Every `finally` unlinks only when `lstat(staging)` reports a regular entry whose four identity fields equal the recorded identity. A missing, replaced, retyped or symlinked entry is left in place.
6. **A stale entry is refused, never removed.** On `main` an existing staging entry is silently unlinked (`db_export.py:415-416`, `workspace_db.py:114-115`) or overwritten (`db_import.py:413`, `workspace_db.py:432`). Here it stops the run with the fixed text in section 8. After a crash that leaves a staging entry, the operator inspects it before retrying; PID reuse makes this rare but possible.

The import helpers live in `db_import.py` and are imported by `workspace_db.py`, as `_publish` and `_write_backup` already are (`workspace_db.py:32-46`). The export helper lives in `db_export.py` and is imported by `workspace_db.py`, as `_guard_export_target` already is (`workspace_db.py:19-31`). The identity comparison reuses the delivered `_matches_staging` rule (`db_export.py:300-311`), so a known non-zero device or inode difference is never ignored.

A random staging name is not offered as the fix. A name drawn from randomness reduces the chance that an entry already exists, but a caller who can see the directory can still create that name before the command uses it, and a plain open would still follow or truncate it. Ownership here comes from `O_EXCL`, which makes the kernel refuse every pre-existing entry, and from the identity record, which proves after the fact that the entry being written and removed is the one this run created. Randomness would change only the odds of a collision, not the guarantee.

The `0o600` mode is a request, not a guarantee: umask narrows it and Windows maps it to its read-only bit. It keeps the staging and backup contents away from other users on a normal POSIX host and is not relied on for any correctness property.

## 4. Import publication state machine

The staging identity is captured before close. For an existing destination, after the backup and the final re-read, the importer calls `os.replace` and records whether it raised. It then reads the disk:

| Observation after the call | Outcome | Backup |
| --- | --- | --- |
| `lstat(output)` is regular and matches the staging identity | success, even when the call raised | keep, and report it |
| the call raised, and the destination read through the section 6 helper is a regular file byte-equal to `before` | proven no-write, `db-import: could not write the destination.` | remove with an identity check, because it is redundant |
| anything else, including an absent destination, a changed destination, a non-regular destination, an unreadable destination, or an `lstat` failure | unproven publication, the new uncertain text | keep |

For a new path the same shape applies around `os.link`:

| Observation after the call | Outcome |
| --- | --- |
| `lstat(output)` matches the staging identity | success, even when the call raised |
| the call raised `EEXIST`, and the output is absent or holds a different entry | `db-import: destination appeared after the import started; nothing was written.` |
| another raised error, with an absent output and a surviving owned staging entry | `db-import: could not write the destination.` |
| anything else | unproven publication, the new uncertain text |

The new path creates no backup, so no backup retention question arises there.

A returned call is never success by itself. `EEXIST` is the only link failure that proves the name was occupied when the call ran, so it is the only one that may claim the appeared text. A match with the staging identity is success whatever the call returned, because a link or replace that took effect before raising is a real publication. The proven no-write case is a raised call plus a regular-file read of the destination through the section 6 helper that compares equal to `before`, when a backup exists. An absent destination cannot supply that proof, and neither can a changed, retyped or unreadable one, so all of those keep the backup and report uncertainty. When in doubt the backup stays and the run says the outcome is unconfirmed.

On success the backup stays and is returned in the result as today. After the backup is created, it is removed only when the destination is proven to still hold the exact before bytes, because then the backup is redundant and no authority bytes depend on it. The proof is a regular-file descriptor read through the new destination helper that compares equal to `before`. Every other outcome keeps the backup: an absent destination, a changed destination, a non-regular destination, an unreadable destination, an unproven publication, or a staging or publish failure whose destination cannot be proven intact. In those cases the backup may be the only copy of the authority bytes. Neither import route gains a fallback replace, a retry or a new publication mechanism.

The asymmetry is deliberate. A wrong deletion cannot be repaired, while a wrong retention only leaves an extra `.bak` that the operator can inspect and remove. That is why the success row is read from the disk rather than the call, and why the only row that deletes the backup is the one where the destination is proven byte-equal to `before`, so the backup holds nothing that another entry does not already hold. A destination that is absent, changed, retyped or unreadable keeps the backup even when the previous bytes are probably recoverable from elsewhere, because the run cannot prove that.

## 5. Export staging ownership and cleanup

Both exporters replace the name test and unlink (`db_export.py:413-417`, `workspace_db.py:112-116`) with the exclusive empty-entry creation in section 3. SQLite then opens that name by path. After the build, the entry must still be the one this run created, or the run stops with the write text and publishes nothing.

The delivered publish state machine is reused unchanged: `_recheck_target`, `_publish_existing`, `_publish_new` and `_matches_staging` (`db_export.py:282-376`) already decide success from `lstat(output)` and the staging identity, and rows 8, 9 and 12 already print without the absence suffix through `NoAbsenceClaim` (`db_export.py:54-58`, `src/runevidence/cli.py:609-631`). The only change on that path is the staging identity now comes from an owned entry rather than a name that could have pre-existed.

Reusing the machine matters for more than code size. Rows 8, 9 and 12 were accepted together with their suffix rules, their weak-identity caveat and their treatment of a raised replace whose output matches. Re-deriving those rows for a second code path would create two slightly different definitions of a published cache. The staging change is upstream of that machine and alters only which inode the machine is asked to confirm.

Cleanup is the identity-checked unlink in section 3 (`db_export.py:512-516`, `workspace_db.py:167-171`). After a successful link the staging name still shares the published inode, so it is removed; after a successful replace the name is already gone. No pre-existing staging entry is ever unlinked, and the requested output guard is untouched.

## 6. Destination type and backup ownership

**Destination type.** The entry observation replaces `output.exists()` (`db_import.py:364`, `workspace_db.py:368`) with `os.lstat`. A missing entry or `NotADirectoryError` keeps the delivered absent path; any other `lstat` failure is `db-import: destination is missing or unreadable.` A present entry that is not a regular file, including a symlink to a regular file, a dangling symlink, a FIFO, a socket, a device or a directory, is refused with `db-import: destination is not a regular file.` before any read, hash check, staging or backup.

**Every destination read.** `_read_before` (`db_import.py:290-294`, `workspace_db.py:325-329`) opens with `O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC | O_NOCTTY | getattr(os, "O_BINARY", 0)` (optional terms via `getattr`; the `O_BINARY` term is zero on POSIX and matches the delivered export guard at `src/runevidence/db_export.py:224-233`), `fstat`s the descriptor, refuses a non-regular entry with the same text, and reads through the descriptor with a loop over `os.read`. The same helper supports the post-publish comparison in section 4, so a byte-equal destination can be proven from a regular-file descriptor read; on that comparison path an absent, non-regular or unreadable destination is a failed comparison rather than a refusal, and the import keeps the backup and raises the uncertain text. `O_NONBLOCK` makes a FIFO open return instead of waiting for a writer; the type check then refuses it. The first read and the final re-read both use this helper, so a destination swapped for a FIFO after the entry observation is still refused promptly. If the open fails, one `lstat` decides the text: absent is `db-import: destination is missing or unreadable.`, a present non-regular entry (including a symlink, which `O_NOFOLLOW` refuses with `ELOOP`) is the not-regular text, and any other failure is the missing text. The same split covers a read error after the open. The no-force refusal and its path-bearing text are unchanged, but a non-regular entry now reaches the type refusal first.

**Backup ownership.** `_write_backup` (`db_import.py:320-350`) creates the `.bak` generation with `O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | getattr(os, "O_BINARY", 0)` and mode `0o600`, writes `before` through that descriptor, fsyncs it, seeks to zero and reads the bytes back through the same descriptor, and compares them with `before`. `O_BINARY` keeps the readback a byte comparison on Windows; the term is zero on POSIX, as it is for the delivered export guard. It then `lstat`s the chosen name and requires the same identity. Only then does it return the path together with the identity. A readback mismatch, a short read, or a name that no longer refers to the created inode is the delivered backup text, and cleanup removes the name only when `lstat` matches the created identity. Beyond that failure cleanup, the helper never removes a verified backup; the import removes one only under the destination-intact proof in section 4. Generation selection (`.bak`, `.bak.2`, and so on) is unchanged.

Reading through the descriptor is what makes D04 a containment fix rather than a second name check. A pathname read answers "what is at this name now", which is not the question the backup needs to answer. The descriptor answers "what did this run write", and the closing `lstat` reconnects that answer to the name the operator will use. If the name moved, the run refuses; if it did not, the verified bytes and the reported name are the same object.

The destination bytes are still compared rather than identified. The import promise is byte equality with `before`, and a device, inode or timestamp comparison would refuse a legitimate copy that preserved content. The type check is the part that cannot be deferred, because a FIFO has no content to compare and a symlink names another object.

## 7. Workspace snapshot digest

`LoadedWorkspace` (`src/runevidence/workspace.py:277-282`) gains one internal field, `source_bytes: bytes`, holding the exact `data` the loader read at `:425` and parsed at `:431`. The single construction site at `:448` passes it.

`export_workspace` hashes `loaded.source_bytes` instead of reading the path at `src/runevidence/workspace_db.py:119`, and `check_workspace` uses the same field at `:198` so the check and the export describe one snapshot. No data model, writer, cache column, meta key or output document changes. When the file is unchanged the digest is identical to today's. When the file changes during the run, the cache now records the digest of the rows it actually wrote, and a later `db-check` reports drift against the new bytes, which is the correct signal. The field is a loader record, never serialised, so no document can be affected by it.

## 8. Texts and CLI suffix

Four new value-free texts. Each route prints exit 2, as today.

| New text | Routes | Text-mode absence suffix |
| --- | --- | --- |
| `db-import: destination is not a regular file.` | both imports, at the entry observation and at the pre-publish destination reads | printed on the manifest route: no publish was attempted; or the final read refused before a replacement, where the verified backup is kept |
| `db-import: a staging entry already exists; inspect it before retrying.` | both imports | printed on the manifest route: the destination was not touched |
| `db-import: could not confirm the destination was published; inspect the destination and any backup.` | both imports, unproven publish | never printed |
| `db-export: a staging entry already exists; inspect it before retrying.` | both exports | printed on the manifest route: no publish was attempted |

The uncertain import gets an internal `PublicationUncertain(ValueError)` in `db_import.py`, carrying only that constant. `cmd_db_import` in `src/runevidence/cli.py:667-698` gains `except PublicationUncertain as exc:` before its generic tuple and prints `ERROR: {message}` with no suffix, mirroring `_db_export_unproven` (`cli.py:625-631`); in `--json` mode it prints the delivered `{"format": "runevidence-db-import-v1", "ok": false, "error": message, "exit_code": 2}` envelope. `cmd_db_import` in `src/runevidence/rungraph_cli.py:593-617` gains the same branch before its generic tuple; `_error` (`:64-74`) prints only the envelope in both modes, so it never appends the suffix and no change is needed there. The retained backup is found by the delivered `.bak` and `.bak.N` rule; no path is interpolated, and no backup key is added to a failure envelope.

Every other text is reused unchanged: `db-import: could not write the destination.` for a proven no-write and for staging creation, write or fsync failure; `db-import: destination appeared after the import started; nothing was written.` for `EEXIST` with no owned publication; `db-import: destination changed before replacement; nothing was replaced.` for the final re-read; `db-import: destination is missing or unreadable.`, `db-import: could not create or verify the backup; nothing was replaced.` and `db-import: backup does not match the destination bytes; nothing was replaced.`; `db-export: the cache could not be written.` for staging creation, build-identity mismatch and fsync failure; `db-export: could not confirm the cache was published; inspect the output.` and export rows 5 to 9 and 12; and both path-bearing no-force texts. No existing text changes.

The suffix rule now has one import exception. The export guard already divides its rows: an unproven publish is printed without `Nothing was written.` because the disk cannot support the claim (`docs/export-target-guard-rfc.md:245-266`). The import uncertain row joins that set. The staging-exists and not-regular rows keep the suffix, because in both cases the destination entry was not written by this run. A final read that refuses the destination type now keeps the verified backup, because a non-regular destination cannot be shown to hold the before bytes; the not-regular text still carries the suffix because nothing was written to the destination. The appeared row keeps its delivered suffix behaviour, including its existing lower-case `nothing was written` clause; this slice does not edit that text.

## 9. Tests and verification

One fixture per finding, in the existing focused modules. Tests call the modules directly for helper seams and the CLI for exit codes and exact lines; text-mode assertions compare the whole line.

| Case | Setup | Expected |
| --- | --- | --- |
| D01 import symlink and hardlink | Pre-create the staging name as a symlink to an authority-shaped document, then as a hardlink, for new-path and forced imports on both routes | Exit 2 with the staging-exists text; the referent and both names keep their bytes; the entry is still present with its original identity; no backup and no publish |
| D01 and D03 export unowned entry | Pre-create the staging name as a regular file, then as a symlink, for both exports | Exit 2 with the export staging-exists text; the file, link and referent are unchanged; no cache, no staging unlink |
| D02 replace commits then raises | `os.replace` seam performs the real replace and raises `EIO` | Exit 0; destination is the imported document; `.bak` equals the prior bytes and remains |
| D02 destination intact after a raised replace | Seam raises without touching the output, so the destination is still byte-equal to `before` | `db-import: could not write the destination.` with the suffix; the redundant `.bak` is removed; destination bytes unchanged |
| D02 destination changed after a raised replace | Seam raises, then a hook rewrites the destination so it differs from `before` | Uncertain text, no appended suffix; `.bak` retained; the injected destination bytes unchanged |
| D02 absent output with owned staging | Seam removes the output and raises, staging survives | Uncertain text, no appended suffix; `.bak` retained, because the destination is gone and the backup is the only copy |
| D02 link commits then raises | `os.link` seam creates the output and raises | Exit 0; destination is the cache content |
| D02 link `EEXIST` | A different entry occupies the output at the link | Appeared text; the occupying bytes are unchanged |
| D03 no pre-existing staging unlink | An unowned entry at the staging name, then an injected cleanup | The entry survives cleanup with its bytes and identity |
| D04 backup name swapped | A seam renames the created `.bak` and puts another file at the name before readback, then again before cleanup | Backup text, no replacement, foreign entry untouched, target unchanged |
| D05 workspace edited between load and digest | Load a workspace, rewrite the file, export, then check | `workspace_sha256` equals the digest of the loaded bytes and the rows match the loaded document; `db-check` against the cache reports drift |
| D06 FIFO destination | `os.mkfifo` at the destination, forced import in a subprocess under a 10 s timeout, POSIX only | Exit 2 with the not-regular text well inside the timeout; the FIFO remains and no staging is left |
| D06 swap to FIFO before the final read | A hook replaces the destination with a FIFO after the backup | Exit 2 with the not-regular text; the FIFO remains; the backup is kept |
| G01 native alias | Create a canonical-named authority document, derive a native short name or a case variant, first assert both spellings reach one entry (`samefile`), then run both exports through the alias | Refusal at the alias where the volume provides one; skip with a reason where it does not. No Windows or macOS measurement is claimed here |

Verification: the focused suites `tests/test_db_import.py`, `tests/test_db_export.py` and `tests/test_workspace_db.py`; the adjacent `tests/test_db_check.py`, `tests/test_db_query.py` and `tests/test_db_roundtrip_examples.py`; the full default suite on Python 3.12 with `PYTHONPATH=src:packages/runevidence-tensorboard/src .venv/bin/python -m pytest -q`; the Python 3.10 minimum-dependency suite with pydantic 2.6 in a separate environment; the Windows and macOS CI jobs; the docs contract test; and the delivered 107-row export guard suite inside `tests/test_db_export.py`. Each ownership check gets a mutation probe: remove `O_EXCL`, remove the identity comparison in cleanup, remove the destination byte comparison after a raised replace, or restore the second digest read, and the matching test must fail.

The D02 cases reuse the delivered `_replace` and `_link` seams (`db_export.py:77-90`) rather than patching `os` at large; the import module needs the same two seams exposed for a commit-then-raise case. The D06 FIFO case runs in a child process because the failure it guards against is a hang, which an in-process assertion cannot bound safely. The alias item is the only platform-dependent row and is written to skip with a reason when the volume does not supply the alias, so no CI job can pass by measuring a different filesystem.

Existing fixtures that must change are the two that simulate a bad backup by patching `Path.read_bytes` (`tests/test_db_import.py:390-433`): the readback is now through the created descriptor, so they inject at the descriptor read seam and keep the same two fixed texts. The wrappers around `_write_backup` (`tests/test_db_import.py:341-386`, `tests/test_workspace_db.py:377` and nearby) keep working when the helper returns an owned record instead of a path, provided they pass the record through. The vanished-destination test (`tests/test_db_import.py:322-338`) patches `_read_before`, whose name and call sites stay; its expectation moves to the uncertain text with the backup retained, matching the D02 absent row above. The appeared test (`:436-454`) and the export guard cases keep their behaviour because `EEXIST` and the delivered publish rows are unchanged.

```text
pytest -q tests/test_db_import.py tests/test_db_export.py tests/test_workspace_db.py
pytest -q tests/test_db_check.py tests/test_db_query.py tests/test_db_roundtrip_examples.py
pytest -q tests/test_docs_contract.py
```

## 10. Risks and residuals

- **The final check and publish are still separate.** This slice narrows the auxiliary-path holes, not the final-component race. The delivered disclosure stands (`docs/export-target-guard-rfc.md:183-199`, `docs/sqlite-surface-reconciliation-rfc.md:177-182`).
- **A staging name can still be swapped after it is created.** The import writes through its descriptor, so the swap is detected before publish and the foreign entry is not removed. The export build still opens SQLite by path, so a swap between the empty-entry creation and the SQLite open can redirect the build: the swapped target can receive SQLite writes during the build, before the post-build identity check stops publication, so the swapped target's bytes may change. This is the same same-user race class as the final-component replacement already disclosed in the delivered export guard (`docs/export-target-guard-rfc.md:183-199`), not a hole for a pre-existing entry, because the exclusive create closes the pre-existing-entry case. The window is narrowed from unbounded to the interval between the exclusive create and the SQLite open, and the build is never published. No supported Python offers a descriptor-based SQLite open, so this residual is not closed here.
- **A renamed entry cannot be removed by name.** If a staging or backup entry is renamed away, the identity check refuses to unlink whatever now holds the name, so the name may leak. A foreign entry is preserved, never removed.
- **New refusals a legitimate workflow could hit.** A destination that is a symlink to a document was previously followed and is now refused; pass the resolved path. A FIFO, socket, device or directory destination is now refused before reading. A stale staging entry after a crash with PID reuse now refuses instead of self-cleaning. A replace that fails before taking effect on a live destination normally leaves the old entry present, so the destination reads back byte-equal to `before` through the new helper, the run reports the write text and removes the redundant backup. The uncertain text is reserved for a destination that cannot be proven intact, such as one that is absent, changed, retyped or unreadable when it is read after the call.
- **Windows and macOS.** No Windows or macOS behaviour was measured for this slice. `O_NOFOLLOW` and `O_CLOEXEC` are absent on Windows and their terms are zero, while `O_EXCL` still refuses a pre-existing entry. `O_BINARY` is requested where the platform defines it, so the staging, destination and backup descriptors stay in binary mode on Windows; the term is zero on POSIX. The identity match is the delivered strong/weak rule; a filesystem that reports a zero inode reduces it to size and mtime. Mode `0o600` is subject to umask and platform ACLs. No directory fsync, crash durability, ACL preservation or native short-name and case alias claim is added.

## 11. Non-goals and decisions requested

Non-goals: no cutover, no authority change, no new database feature, writer, route or flag, no schema, cache format or export format change, no release, and no change to the P7 hold or its dependent gates. The private `_experimental_*` modules and the delivered guard on the requested output are untouched.

Decisions requested:

1. Admit the four new public texts in section 8 and the staging-exists refusal in place of silent unlink or overwrite, including the behaviour change for a stale staging entry after a crash.
2. Accept that the P7 persistence safety hold is unchanged and that this design adds no authority, writer or durability claim.
3. Confirm that D01 to D06 are the whole scope of this slice, with G01 carried only as the test item in section 9.
