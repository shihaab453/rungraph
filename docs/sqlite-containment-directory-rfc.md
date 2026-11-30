# Private-directory containment for the SQLite export and import paths

Status: design proposal, documentation only. Nothing is implemented by this document. It is based on the source of `main` at `b26d4fb2384187b25af8425fb6df2a6732b7dc81`. JSON manifests and workspace documents remain the sole authority. The S3P3P7 persistence safety hold remains in force.

## 0. Changes in this version

1. Replaces the predictable shared staging name with a private directory created under the output parent by `tempfile.mkdtemp`, requested at `0o700`. The staging database, its SQLite journal, WAL and shared-memory sidecars, the import payload and the private backup copy all live inside that directory.
2. Removes every mode call. The directory is requested at `0o700` and each staging file at `0o600`; neither mode contains a group or other bit, so both are owner-only under any umask. A umask that clears an owner bit the next operation needs makes that operation fail with the write text rather than being corrected by a path chmod.
3. Makes the private directory, not the staging file, the unit of cleanup ownership. A run removes the directory only while its recorded device and inode still match.
4. Moves every absence claim before the publish call. After `os.replace` or `os.link` returns or raises, the import reports only confirmed success or an uncertain outcome.
5. Builds and verifies the import backup inside the private directory, then publishes it to the first free `.bak` generation with an exclusive link. No caller unlinks a published backup.
6. Keeps D04 and D06 in scope, because the private directory closes the backup ownership question and the destination read is the same read the FIFO case exercises. Defers D05, which the private directory does not make cheaper.
7. Publishes at `0o600` and admits an owner-only output on POSIX. No mode restoration is attempted, so there is no Windows portability question and no restore race.
8. Refuses a filesystem that reports a zero device or inode for the private directory or the staged entry, rather than proceeding on an identity the design cannot check.
9. Adds four fixed texts, withdraws the two shared-name staging-exists texts as unreachable, and keeps the appeared text only as a pre-publish observation.

## 1. Problem and evidence

The high findings are one class with three victims. A command writes or removes a name it never proved it owned, and one of those names can hold authority bytes or the only recovery copy. Five reproductions on disposable fixtures recorded:

| Finding | Recorded outcome |
| --- | --- |
| D01 import, staging symlink | `authority bytes changed: True; output is symlink: True` |
| D01 import, staging hardlink | `authority bytes changed: True`, then `db-import: could not write the destination.` |
| D02 replace commits then raises | `replace calls: 1; destination changed: True; backup remains: False` |
| D03 export, unowned staging file | `unowned staging file still present: False` |
| D03 export, unowned staging symlink | `symlink removed: True; authority bytes intact: True` |

The code paths on `main`:

- **D01.** Both importers derive `output.with_name(f".{output.name}.tmp-{os.getpid()}")` (`src/runevidence/db_import.py:408`, `src/runevidence/workspace_db.py:427`) and write it with `Path.write_bytes` (`db_import.py:413`, `workspace_db.py:432`), which truncates and follows a pre-existing entry. The fsync reopen follows the name again (`db_import.py:414-415`, `workspace_db.py:433-434`). Cleanup unlinks by name (`db_import.py:431-434`, `workspace_db.py:450-453`).
- **D02.** `published` is set only after the publish call returns (`db_import.py:424-429`, `workspace_db.py:443-448`), and the `finally` removes the backup whenever it is false (`db_import.py:435-439`, `workspace_db.py:454-458`). The manifest text route then adds `Nothing was written.` (`src/runevidence/cli.py:697`).
- **D03.** Both exporters test the staging name and unlink it before opening SQLite (`src/runevidence/db_export.py:413-417`, `src/runevidence/workspace_db.py:112-116`). Cleanup unlinks the same name again (`db_export.py:512-516`, `workspace_db.py:167-171`). SQLite also derives `-journal`, `-wal` and `-shm` names from the database path and may delete a pre-existing entry at one of them.

Why a private directory removes the class. The shared-name failures all depend on a name that exists before the command uses it: an attacker or a previous run can place a symlink, hardlink, directory or SQLite sidecar there, and the command then follows, truncates, unlinks or chmods it. A directory made by `mkdtemp` is a fresh random name the run creates itself. It is empty, it is owner-only, and it is never reused. The staging file and every SQLite auxiliary file are created inside it, so there is no pre-existing entry to follow or remove, and SQLite's derived names cannot collide with a user entry. The remaining shared names are the final output and the `.bak` generation, and both are acquired by atomic calls: `os.replace` onto an entry the target guard has just observed, and `os.link`, which fails when the name exists.

The earlier shared-name design at `50b62b5` left five blockers. This design answers each directly:

1. Its path `chmod` after an exclusive create could follow a swapped symlink. Here no mode call exists at all: section 3 relies on the create modes, whose group and other bits are zero.
2. Its import failure branch could adopt a foreign identity from `lstat` after close. Here the private directory owns cleanup, and a file identity is recorded only after the current entry matches the creation pair.
3. Its raised `EEXIST` link row could still claim that nothing was written. Here an absent output after any publish call is uncertain.
4. No test killed removal of its new-path pre-link check. Section 8 adds the swap test and the mutation probe that fail without the check.
5. Its FIFO fixtures never opened a FIFO, so removing `O_NONBLOCK` survived. Section 8 opens the FIFO in a child at the open boundary under a timeout.

## 2. Scope, invariants and the P7 hold

**Invariant.** JSON manifests and workspace documents remain the sole authority. The SQLite cache stays a disposable derived shadow. This design removes ways the delivered containment can lose authority bytes, an unowned entry or the verified backup. It adds no database feature, writer, authority path, schema, cache format or route, and it does not change what either command produces on a successful run.

**Hold, verbatim.** "S3P3P7 PERSISTENCE SAFETY HOLD remains in force. No public SQLite persistence, migration, writer changes or cutover is authorized by this RFC." (`docs/sqlite-authority-boundary-and-cutover-rfc.md:3`). The hold, its dependent conditions and the safety proof are unchanged.

In scope: D01, D02 and D03, plus D04 and D06 where the private directory or the required destination read closes them at low cost. Out of scope: D05, the workspace digest pin. It is a one-field change in the loader and exporter (`src/runevidence/workspace.py:444,467`, `src/runevidence/workspace_db.py:119,198`) and the private directory does not make it cheaper, so it is deferred rather than folded into this slice. G01 remains a test coverage item outside this provision. The final-component check-to-replace race stays disclosed and unchanged.

## 3. The private staging directory protocol

Both import routes and both export routes use one protocol. The helper lives beside the existing shared helpers in `src/runevidence/db_import.py` and is imported by `workspace_db.py`, as `_publish` and `_write_backup` already are (`workspace_db.py:32-46`).

1. **Create the directory.** For exports the delivered `output.parent.mkdir(parents=True, exist_ok=True)` stays (`db_export.py:412`, `workspace_db.py:111`). The import routes do not create a parent today, so a missing output parent is the write text. Then call `tempfile.mkdtemp(prefix=".runevidence-stage-", dir=output.parent)`. The fixed prefix identifies the tool in a directory listing, and the random suffix makes the name unpredictable. A fixed short prefix also avoids a name-length failure when the output name is already near the filesystem limit. `mkdtemp` never reuses a name, so a stale directory from a crash cannot be squatted and is never adopted.
2. **Open and identify it.** Open the new path with `os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)`. On POSIX, `fstat` the descriptor, require `S_ISDIR` and a non-zero `(st_dev, st_ino)` pair, then `lstat` the path and require the same pair. The descriptor stays open for the run. On Windows a directory cannot be opened as a file, so the run records the `lstat` pair and skips the descriptor comparison; the same-user residual in step 7 then applies to the name. A zero value, a non-directory, a failed open or a pair mismatch is the delivered write text; the run attempts `os.rmdir` on the still-empty directory and stops.
3. **No mode call.** The `0o700` and `0o600` modes are requested at creation. Because neither contains a group or other bit, the umask can only narrow the owner's own access, never grant another user access. A umask that clears the owner read or search bit of the directory makes the open fail or a later create fail, and a umask that clears the owner read or write bit of a staging file makes that create fail, in both cases with the write text. Nothing is corrected by a chmod, so no mode operation can follow a swapped symlink.
4. **Create every file inside it exclusively.** The staging payload or database and the backup copy are opened with `os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0), 0o600)`, using `dir_fd=dir_fd` and a bare name where the platform supports it, and the full private path otherwise. `O_EXCL` is redundant inside a fresh directory but keeps the ownership argument true if the directory is ever reused by a later design.
5. **SQLite sidecars stay private.** The export opens `stage.db` through `sqlite3.connect` on the private path. SQLite derives `stage.db-journal`, `stage.db-wal` and `stage.db-shm` beside it. All three are inside the owner-only directory. A pre-existing sidecar cannot exist there, so the earlier design's `lexists` refusal and its staging-exists text are withdrawn as unreachable. A sidecar that appears during the run can only be SQLite's own, because the directory is `0o700` and its name is random.
6. **Cleanup by directory identity.** The run keeps an ownership flag that starts true once the directory identity is recorded. Every required staging `lstat` that is non-regular, raises, or reports a device or inode different from the creation pair sets the flag false, except where a returned `os.replace` explains the absence by consuming the name. A raised publish sets it false unless the output matched. Every `finally` re-`fstat`s the directory descriptor, where one is held, and `lstat`s the directory path; both must still match the recorded pair. It removes files only when the flag is true and the checks pass. It then unlinks the known names `stage.db`, `stage.db-journal`, `stage.db-wal`, `stage.db-shm`, `payload.json` and `backup.bak`, ignoring absence, relative to the held descriptor where `dir_fd` is supported and by full path otherwise, then calls `os.rmdir` on the directory path. If the flag is false or a check does not match, it removes nothing and the directory is left whole. The published output and any published `.bak` are outside the directory and are never removed by this cleanup. This is the answer to blocker 2: no file identity is recorded on a failure branch, and a failure that cannot match the creation pair records no cleanup right at all.
7. **Residuals.** A same-user process can rename the private directory and put another directory at its name, or swap a file inside it. The directory identity check and the staging identity check narrow both windows; they do not close them, because the checks and the calls that follow are separate. A crash or a refused cleanup leaves a random `0o700` directory with its files. It is never reused, so it cannot redirect a later run; the operator inspects and removes it. There is no directory fsync, so crash durability is unchanged.
8. **A zero identity stops the run.** A filesystem that reports zero for the directory pair cannot prove which directory is being cleaned, so the run refuses before creating a file. The private directory proves ownership of the staged entry through the descriptor this run created and the creation pair it rechecks after the build, not through a name another process can replace, but it cannot prove the identity of the published entry. Both routes therefore refuse a zero file identity before publication rather than proceed on a foreign baseline. The zero file pair does not block directory cleanup, because the cleanup identity is the directory pair, which is non-zero by the check above.

## 4. Import publication

**Staging.** The payload is written through the descriptor in a loop over `os.write`, then `os.fsync(fd)`. After the fsync, `fstat(fd)` records the four-field identity `(st_dev, st_ino, st_size, st_mtime_ns)`. The descriptor is closed, then `os.lstat` on the private name must be a regular entry whose device and inode equal the creation pair, both non-zero. That `lstat` supplies the identity used for the pre-publish check and the publish match, because it is the state the entry holds at publication time and it avoids a Windows close-time modification time mismatch. A mismatch, a non-regular entry or a zero pair is `db-import: the staging file could not be verified.` with the `Nothing was written.` suffix, and the ownership flag is set false so cleanup leaves the whole private directory. A write or fsync failure takes the same `lstat` before cleanup; a non-regular entry, a pair mismatch or a zero pair sets the flag false, so a swapped entry is left rather than removed.

**Backup.** The backup is built inside the private directory from the `before` bytes, never by reading the destination a third time. It is created `0o600`, written through the descriptor, fsynced, and read back through the same `O_RDWR` descriptor. A short read or a byte difference is `db-import: backup does not match the destination bytes; nothing was replaced.`; any other failure is `db-import: could not create or verify the backup; nothing was replaced.`. The verified copy then gets a generation name by walking `.bak`, `.bak.2` and so on with `os.path.lexists`, so a dangling symlink is occupied. `os.link(private_backup, attempt)` publishes it. `EEXIST` means the name appeared and returns the backup-failed text; the run does not skip to the next generation. A returned link is followed by `os.lstat(attempt)`, which must match the private backup identity. A mismatch is the backup-failed text. A published `.bak` is never unlinked by the run, on success or on any failure, so the recovery copy always survives. This is the choice over creating the backup beside the output: the bytes are proven before the shared name is taken, the name is taken by an atomic exclusive link, and no later path read or path unlink can describe a different entry.

**Publication rows.** Pre-publish observations, first match, all with the absence suffix:

| Observation before the publish call | Outcome | Backup |
| --- | --- | --- |
| Staging create, write, fsync or identity check fails | `db-import: could not write the destination.` or the staging text | kept if already published |
| Backup build or publication fails | the backup-failed text | any published `.bak` stays |
| Destination bytes differ from `before` | `db-import: destination changed before replacement; nothing was replaced.` | kept |
| New path: `lstat(output)` finds an entry | `db-import: destination appeared after the import started; nothing was written.` | none |
| Staging recheck immediately before the call fails | the staging text | kept |

Post-publish observations, first match, never with the suffix:

| Observation after the call | Outcome | Backup |
| --- | --- | --- |
| `lstat(output)` is regular and matches the staged four-field identity | success, even when the call raised | kept |
| The output is absent | `db-import: could not confirm the destination was published; inspect the destination and any backup.` | kept |
| The output is present and does not match | the same uncertain text | kept |
| `lstat(output)` raises an `OSError` | the same uncertain text | kept |

A returned call is never success by itself. A match is success whatever the call returned, because a replace or link that took effect before raising is a real publication. The absent row is the answer to blocker 3: a raised `EEXIST`, a raised non-`EEXIST` error and a returned link with an absent output all report uncertainty, not an absence claim. The appeared text is reachable only before the call, from the new-path absence recheck, where the run can see that the entry it would create is already occupied and has not called the publish. The write text is reserved for pre-publish failures; a raised publish never selects it. No post-call read authorises deletion of the backup. The new path has no backup, so its backup column is empty throughout. A private backup that was never published is removed with the directory; no destination has been replaced at that point, so no recovery copy is owed.

## 5. Export publication

**Private build.** The exporter creates `stage.db` `0o600` exactly once, records the creation pair, closes it, and then lets `sqlite3.connect` open the existing empty entry by path (`src/runevidence/db_export.py:417` and `src/runevidence/workspace_db.py:116` are replaced). Sidecars are created beside it inside the private directory. After the build, the exporter reopens `stage.db` with `O_RDWR | O_NOFOLLOW | O_BINARY` (with `O_CLOEXEC` where defined), requires a regular entry, fsyncs, and `fstat`s it. The device and inode must be non-zero and equal the creation pair. A zero pair, a mismatch or any reopen failure is `db-export: the staging file changed or could not be verified; inspect it before retrying.`, raised as `NoAbsenceClaim` so it prints without the suffix, and nothing is published. A matching entry supplies the four-field identity for the pre-publish recheck and the publish match.

**Publish verification.** Reuse the delivered machine: `_recheck_target` (`db_export.py:282-298`), `_matches_staging` (`:300-311`), `_publish_existing` (`:314-327`), `_publish_new` (`:347-376`) and the fallback (`:330-344`). One private check is added: immediately before `_link` or `_replace`, `os.lstat` the staging name and the directory name. The directory must still match its recorded pair, and the staging entry must be regular with the recorded four fields. A mismatch raises the staging text through `NoAbsenceClaim`. `_publish_new` runs the target recheck, then the staging recheck, then `_before_publish_new`, then `_link`; `_publish_existing` runs the staging recheck after the caller's target recheck and before `_replace`. The fallback calls `_publish_existing`, so the fallback replace is covered by the same check. Success is always read from `os.lstat(output)` and a match with the staging identity, including after a raised replace or link. Every other outcome keeps the delivered export rows and their suffix rules (`docs/export-target-guard-rfc.md:245`).

## 6. Destination type and reads

The import destination is observed with `os.lstat`, replacing `output.exists()` (`src/runevidence/db_import.py:364`, `src/runevidence/workspace_db.py:368`). A missing entry or `NotADirectoryError` keeps the absent path. A present entry that is not a regular file, including a symlink to a regular file, a dangling symlink, a FIFO, a socket, a device or a directory, is `db-import: destination is not a regular file.` before any read, hash check, staging or backup. A stable Windows symlink that `O_NOFOLLOW` cannot refuse is caught by the post-open path check below.

`_read_before` (`db_import.py:290-294`, `workspace_db.py:325-329`) becomes one shared descriptor helper. It opens with `O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC | O_NOCTTY | O_BINARY`, `fstat`s the descriptor, refuses a non-regular entry, then `lstat`s the path and requires a regular entry whose device and inode equal the descriptor's. A symlink, a different regular entry or any other entry at the path is the not-regular text. A missing path or a failed `lstat` is `db-import: destination is missing or unreadable.`. The read then loops over `os.read` to EOF through the descriptor, never `read_bytes`. The first read and the final pre-publish re-read both use the helper, so a destination swapped for a FIFO after the first observation is still refused promptly. `O_NONBLOCK` makes a FIFO open return instead of waiting for a writer; the type check then refuses it. On a read error after the open, one `lstat` decides the text: absent is the missing text, a present non-regular entry is the not-regular text, and any other failure is the missing text. The helper exposes module-local seams around the open and the read loop for tests, not for the public contract. Because the helper opens and reads one descriptor, the backup path no longer has a separate untyped read of its own.

## 7. Texts and CLI suffix

Four new value-free texts:

| New text | Routes | Suffix |
| --- | --- | --- |
| `db-import: destination is not a regular file.` | both imports, at the observation and at every destination read | printed; nothing was written to the destination |
| `db-import: the staging file could not be verified.` | both imports, at the post-write identity check and the pre-publish recheck | printed; the destination was not published |
| `db-import: could not confirm the destination was published; inspect the destination and any backup.` | both imports, post-call uncertainty | never printed |
| `db-export: the staging file changed or could not be verified; inspect it before retrying.` | both exports, post-build identity and pre-publish rechecks | never printed |

The two shared-name staging-exists texts of the earlier design are withdrawn. The appeared text keeps its delivered bytes and suffix but moves to the pre-publish absence recheck. `PublicationUncertain(ValueError)` is added in `db_import.py`. `cmd_db_import` (`src/runevidence/cli.py:667-698`) catches it before the generic branch and prints `ERROR: {message}` with no suffix in text mode and the delivered JSON envelope with the same constant in `--json` mode. `cmd_db_import` in `src/runevidence/rungraph_cli.py:593-617` catches it before its generic branch; `_error` (`:64-74`) prints only the envelope, so the workspace route never appends the suffix. The export staging text is raised through `NoAbsenceClaim`, which both routes already catch before their generic branches (`cli.py:609-610`, `rungraph_cli.py:563-564`).

The no-absence rule is now explicit. An absence statement is allowed only before a publish call. Once `os.replace` or `os.link` has been called, the run either proves the published entry from the disk or reports uncertainty. This withdraws the import promise that a failed `os.replace` leaves the destination as it was (`docs/sqlite-surface-reconciliation-rfc.md:172`) and the backup removal on failure (`:173`), because a replace can take effect, raise, and leave the destination restored by another writer before the post-call check.

## 8. Tests and verification

One fixture per finding and per blocker, in the existing focused modules. Tests call the modules directly for seams and the CLI for exit codes and exact lines.

| Case | Setup | Expected |
| --- | --- | --- |
| Blocker 1, no mode call can follow a swap | Create the private staging entry, then replace its name with a symlink to a foreign `0o644` file before the first write or SQLite open | The foreign file keeps `0o644`; the run refuses with the staging text; the link is not followed |
| Blocker 2, failure branch identity | Inject a write or fsync failure after the private staging name is swapped for a foreign file | The foreign entry keeps its bytes and identity; the directory is left; the output is untouched |
| Blocker 3, raised `EEXIST` with absent output | Link seam raises `EEXIST` and leaves the output absent | Uncertain text, no suffix, backup kept; no absence claim |
| Blocker 4, new-path staging swap before the link | Swap the private staging entry after the post-build record and before `_publish_new`; count link calls | Staging text, no suffix; link count is zero; the output is absent and untouched |
| Blocker 5, FIFO open boundary | A child swaps the destination for a FIFO immediately before `_open_destination`, then calls the real open; parent timeout 10 s | Exit 2 with the not-regular text inside the timeout; the FIFO remains; no staging is left |
| D01 old staging symlink and hardlink | Plant the delivered `.{name}.tmp-{pid}` as a symlink, then a hardlink, and run both imports | The planted entry and its referent are unchanged; the import succeeds through the private directory |
| D02 replace commits then raises | `os.replace` seam performs the real replace and raises `EIO` | Exit 0; the output is the imported document; `.bak` equals the prior bytes and remains |
| D02 raised replace, output absent or changed | Seams remove or rewrite the output after a raised replace | Uncertain text, no suffix; `.bak` retained; injected bytes unchanged |
| D03 old staging file and symlink | Plant the delivered shared staging name as a file and as a symlink, then export | The entry and referent are unchanged; the export succeeds; SQLite never sees the shared name |
| Sidecars | Plant `-journal`, `-wal` and `-shm` beside the old shared name; run both exports | All three are untouched; the private sidecars are created and removed with the directory |
| Private-directory cleanup swap | After a run, replace the directory path with another directory before cleanup | The directory identity check refuses; the foreign directory and its contents are untouched |
| Restrictive umask (POSIX) | Run an import and an export under `0o022`, `0o077` and `0o027`, then under `0o200`, `0o400` and `0o777` | The first group succeeds with a `0o700` directory, a `0o600` staging file, a `0o600` output and a `0o600` backup; the second fails closed with the write text, publishes nothing and leaves no directory behind |
| Zero identity | Seams report a zero device or inode for the directory and for the staged file | The fixed text; the directory case creates no file, the file case publishes nothing; cleanup follows the directory identity |
| New-path and fallback | Link success, pre-call appearance, post-call absence, divergent real link, and a fallback replace after `EXDEV` with a staging swap | Appeared only before the call; uncertain after; the fallback staging check refuses and the output is untouched |

Mutation probes, each of which must make the named test fail:

| Probe | Test that must fail |
| --- | --- |
| Restore the shared staging name and `Path.write_bytes` | The D01 old-name rows |
| Insert an `os.chmod` on the staging path after the create | Blocker 1 |
| Remove the device and inode match before recording the cleanup identity | Blocker 2 |
| Restore the appeared row after a raised `EEXIST` | Blocker 3 |
| Remove the pre-link staging recheck | Blocker 4 |
| Remove `O_NONBLOCK` from the destination flags | Blocker 5 under the timeout |
| Remove the directory identity check in cleanup | The cleanup swap row |
| Remove the post-publish identity match | The D02 commit-then-raise and uncertainty rows |
| Restore a backup unlink after a failure | The retention rows |
| Remove the destination `fstat` regular check | The FIFO destination row |
| Remove the path-to-descriptor identity match | The open-to-`lstat` swap row |

Verification runs the focused suites `tests/test_db_import.py`, `tests/test_db_export.py` and `tests/test_workspace_db.py`; the adjacent `tests/test_db_check.py`, `tests/test_db_query.py` and `tests/test_db_roundtrip_examples.py`; the docs contract and CLI parser contract suites; the full default suite on Python 3.12; and the Python 3.10 minimum-dependency suite in a separate environment. No Windows, macOS or CI result is claimed by this document.

## 9. Risks and residuals

- **The staging recheck and the publish call are separate.** A swap inside that interval can still publish a different entry. The private directory and the random name reduce who can reach the entry, but the interval remains open.
- **Cleanup and the calls it makes are separate.** The directory identity check and the unlinks that follow can be split by a same-user swap. A swapped directory that passes the check could lose entries that are not this run's. The check narrows the window; it does not close it.
- **A crash leaves a private directory.** It is `0o700`, randomly named and never reused. It cannot redirect a later run, but it is not cleaned automatically, and its contents may include a staging cache or payload. The operator inspects and removes it.
- **A writable output parent.** If another user can rename entries in the output parent, they can move the private directory and put a symlink at its name. POSIX descriptor-relative creates and unlinks keep the run bound to the directory inode; Windows has no `dir_fd`, so a swap before a full-path create can redirect it. The identity checks refuse publication after a swap; they do not prevent a redirected create. The delivered routes already assume the output parent is trusted.
- **The published `.bak` now survives every failure.** The delivered step 13 removal is withdrawn. After a failed forced import the `.bak` remains, even when the destination is byte-equal to `before`. The operator inspects and removes it. A wrong retention leaves an extra file; a wrong deletion cannot be repaired.
- **A byte-equal destination after a raised replace is still uncertain.** Another writer can restore the exact before bytes inside the publish window. The backup is kept either way.
- **Metadata equality is not byte equality.** The publish match compares device, inode, size and modification time. An in-place edit that preserves those fields can evade it, as the delivered guard already discloses (`docs/export-target-guard-rfc.md:199,287`).
- **Owner-only output on POSIX.** A successful publish is `0o600`, and the staging file and backup are created `0o600`. Under any umask the group and other bits stay zero; a umask that clears an owner bit the create needs makes the command fail with the write text instead of publishing. A user who relied on group or other read access must adjust the mode after the command. On Windows the mode only controls the read-only attribute and the inherited access control list governs access.
- **A filesystem without hard links.** The backup publication and the new-path import use `os.link`; on a volume that does not support hard links the run reports the backup-failed or write text. The new-path import already required hard links (`src/runevidence/db_import.py:355`).
- **New refusals.** A symlink, FIFO, socket, device or directory destination is now refused before reading. A filesystem that reports a zero device or inode cannot publish. A stale private directory is left rather than reused.
- **Windows and macOS are unmeasured.** `O_NOFOLLOW` and `O_DIRECTORY` are absent or limited there, their terms are zero, and the path-to-descriptor check carries the symlink refusal that `O_NOFOLLOW` cannot. On Windows the directory is identified by its `lstat` pair rather than a descriptor. No native short-name, ACL or durability claim is added.

## 10. Non-goals and decisions requested

Non-goals: no cutover, no authority change, no new database feature, writer, route or flag, no schema, cache format or export format change, and no change to the P7 hold or its dependent conditions. The delivered guard on the requested output is untouched.

Decisions requested:

1. Admit the private staging directory, the absence of any mode call, and the directory-identity cleanup rule, including leaving a directory whose identity cannot be proven.
2. Admit the import backup protocol: build and verify inside the private directory, publish by exclusive link to the first free `.bak`, never unlink a published backup, and keep it on every failure once published.
3. Admit the no-absence rule for imports: success only on a staged identity match after the publish call, uncertainty for every other post-call outcome, and the appeared text only before the call.
4. Admit `0o600` staging and publication, owner-only on POSIX, with no mode restoration and no Windows portability claim.
5. Admit the zero-identity refusal for the directory and the staged entry, and the four new texts.
6. Confirm that D05 is deferred, that D04 and D06 are in scope, and that the P7 hold is unchanged.
