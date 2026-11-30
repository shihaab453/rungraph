# Persistence safety evidence and replacement hold (design)

Status: **DESIGN ONLY, v3.** Nothing here is implemented by this document. It creates no
writer, route, schema, test or CLI change, and authors only this file. The **S3P3P7
PERSISTENCE SAFETY HOLD remains in force** while this proposal is reviewed. A replacement
hold takes effect only if the panel admits it, by the terms in section 10. This document does
not discharge a cutover-checklist item, lift a dependent gate, or authorize SQLite authority,
migration, dual write or public activation. v3 folds the four reviewers' eight structural
defects through sections 1-9; the fold list is in the gate record.

Baseline for every source claim: `main` at `65da4f353b0375bd6430f46430867198e9683175`
(65da4f3), read in `/tmp/opencode/gate-persistence`. Measured evidence comes from
`/tmp/opencode/persistence-spike-report.md` and `/tmp/opencode/spike-persistence/`. The
harness called the writers and two CLI routes against synthetic folders with
`PYTHONPATH=src` and wrote only under `/tmp/opencode`. The original receipts came from the
working tree at 65da4f3; section 8 reproduces them from a pinned detached checkout.

## 0. Evidence labels

Every factual statement carries one label; an unlabelled statement is a requirement or an
inference, not an observation.

- **[MLK] measured, Linux process kill.** A child called one writer; the parent sent
  `SIGKILL` after a delay; the folder was inspected. Not power loss.
- **[MC] measured, concurrency.** Two live processes wrote one destination, or a plain
  writer wrote while a delivered writer ran. Per-trial counts, not rates.
- **[SD] source derived.** A line-anchored reading of 65da4f3. No execution implied.
- **[HI] historical.** A prior gate record not re-executed here. Recording is not verifying.
- **[BL] blocked.** Not producible here: no power-loss rig, no Windows custom-DACL host, no
  ReFS/SMB target, no atomic compare-and-swap primitive in the JSON path.
- **[IN] inference.** A conclusion from labelled facts, marked so a reviewer can reject it
  without disputing the facts.

A kill table states **scheduled** trials, **signals sent** and **confirmed SIGKILL exits**.
A signal sent to a child that exits 0 is not a kill result, and a child that exits before the
signal is not a kill result at all. "Old" and "new" are the exact bytes before and after the
write. "Parses" means `load_manifest` accepted the file; a missing file is not a truncation.

## 1. Inventory of delivered file writers

A **writer** is any delivered code path that creates, replaces, truncates or links a file in
a caller-named folder. Class **A** is an authority document (manifest JSON or workspace
document); **D** is a disposable derived store (SQLite cache or private staging database);
**O** is non-authority schema text, but only when the destination is not an authority
document. Class follows the destination, not the route name. Only class A rows carry the
authority crash, backup and lock obligations; D rows and non-authority O output are listed so
R2 cannot miss a parallel route.

"Folder lock" is the S4-1 admission flock (`cli.py:235-289`), POSIX `flock` only, never taken
by a library call. "Workspace lock" is `workspace_lock` (`workspace.py:620-643`). "Sibling
lock" is the cooperative apply lock file (`directory_cooperative_apply.py:231-290`).
"Parent fsync" is a containing-directory fsync after the rename.

| # | Writer and route | Class | Anchor | Staging and file fsync | Compare or guard | Admission | Backup | Parent fsync |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `save_manifest`, existing path | A | `manifest.py:508-536` | sibling `.<name>.*.tmp`, fsync 530 | none | none at library level | none | **no** |
| 2 | `save_manifest`, new path | A | `manifest.py:514-520`, `_write` 581-584 | **none**, plain text open | none | none | none | **no** |
| 3 | `save_raw` | A | `manifest.py:544-578` | sibling temp, fsync 563 | byte compare 566, advisory | none at library level | none | **no** |
| 4 | `init`, `init --force` | A | `cli.py:2179`, lock 2193, backup 2572-2575 | via 1-3; `_write_new_file` 3956-3971, fsync 3964 | expected bytes 2585; new path none | folder flock | generation `.bak`, 3847-3899 | **no** |
| 5 | `add`, `rehash` edits | A | `cli.py:3033-3044`, 3711, 3787, locks 3736/3804 | via `save_raw` | byte compare | folder flock | none | **no** |
| 6 | authoring via `_author_manifest` | A | `cli.py:1097-1135` | via `save_raw` | byte compare | folder flock 1098 | none | **no** |
| 7 | `capture` | A | `cli.py:1240-1245`, `capture.py:76` | via `save_raw` | byte compare | **none, bypasses the folder lock** | none | **no** |
| 8 | `conditions` | A | `cli.py:2927-2934`, `conditions_authoring.py:272-278` | migration backup plus `save_raw` | compare plus pre-backup read 259 | folder flock | generation `.bak` | **no** |
| 9 | `migrate` | A | `cli.py:2743-2746`, `migrate.py:437-442` | `_create_backup_file` 683-712, fsync 697 | compare plus pre-backup read 425 | folder flock | generation `.bak` | **no** |
| 10 | `rescan` | A | `cli.py:1746`, 2115-2129 | `_write_backup_generation` plus `save_raw` | read compare 2115 | folder flock | generation `.bak` | **no** |
| 11 | `db-import` manifest | A | `cli.py:645-648`, `db_import.py:362-430` | staging fsync 415 | hash, semantic compare 390-408, re-read 421 | folder flock, `follow_manifest_symlink=False` | `.bak` 320-350 | **no** |
| 12 | `db-import` workspace | A | `rungraph_cli.py:589-593`, `workspace_db.py:341-430` | staging fsync 409 | hash, compare, re-read 415 | workspace lock | `.bak` via `db_import` helper | **no** |
| 13 | workspace `init` | A | `rungraph_cli.py:161-176` | `save_workspace` 646-666, fsync 660 | expected 648-654 | workspace lock 620-643 | `shutil.copy2` 165-170, **no fsync, no exclusive create** | **no** |
| 14 | workspace author (`patch`, `member`, `claim`, `relationship`) | A | `rungraph_cli.py:678-708`, `workspace.py:840-845` | `save_workspace` | compare under lock 842 | workspace lock, **inside `apply_patch`** at `workspace.py:841` | none | **no** |
| 15 | workspace `db-export` | D | `workspace_db.py:139-141` | staging plus fsync 140 | none | none | none | **no** |
| 16 | `apply_directory_proposal`, non-dry | A | `directory_apply.py:121-141` | via `save_raw` 134 | recheck plus byte compare | **none at this entry point** | none | **no** |
| 17 | `apply_directory_proposal_cooperatively` | A | `directory_cooperative_apply.py:107-162`, lock 231-290 | via 16 | recheck under lock | sibling lock file, non-blocking | none | **no** |
| 18 | directory publication, `add/rehash --directory` | A | `directory_publication.py:557-706`, 1378-1436 | staging cell, fsync 645 | source re-verification 663-666 plus final guard | folder flock 360-438 | temp cell plus link, 1378-1436 | **yes**, 680 |
| 19 | `schema -o FILE` | O, **A if FILE is an authority document** | `cli.py:4020-4027` | plain open, truncating | none | none | none | **no** |
| 20 | `rehash --refresh-locators` | A | `cli.py:3630-3705`, lock 3652 | via `save_raw` | byte compare | folder flock | none | **no** |
| 21 | `runevidence db-export` | D | `db_export.py:52-149`, route `cli.py:591-601` | staging plus fsync 145 | none | none | none | **no** |
| 22 | `_experimental_versioned_manifest` | D | `_experimental_versioned_manifest.py:266-370` | SQLite `stage.sqlite`, DELETE journal, commit | revision CAS inside SQLite | none (private, Windows-only) | none | **no** |

Row 18 is the only row that fsyncs the folder after replacing an authority document
(`directory_publication.py:680`). Its `:1435` fsync follows backup linking, not the replace,
and it is the reference, not the norm.

Parent descriptors exist more widely than the missing fsync suggests. Rows 4-6, 8-11 and 20
hold the descriptor opened by `_acquire_folder_lock` (`directory_publication.py:444`);
rows 12-14 hold the `workspace_lock` descriptor (`workspace.py:624`); row 18 opens the parent
at `:444`. None fsyncs it. Rows 1-3, 7, 15, 16, 17, 19, 21 and 22 open none. The gap is the
missing fsync; where the descriptor exists it is already open. [SD]

Rows with no admission lock at any level are 1, 2, 3, 7, 15, 16, 19, 21 and 22. Rows 12, 13
and 14 take `workspace_lock`; row 14 takes it inside `apply_patch`, so a direct library
caller is serialized with workspace init and workspace db-import (the earlier claim that row
14 had no library-level lock was wrong). Rows 4-6, 8-11, 18 and 20 take the folder flock only
through the CLI; row 17 takes only the sibling lock file. Both locks are POSIX
`fcntl.flock`; on Windows and non-flock POSIX both yield unlocked (`cli.py:197-207`,
262-268; `workspace.py:620-628`). [SD]

**The three protocols are disjoint, not additive.** A CLI writer holding the folder flock
and a library cooperative-apply caller holding the sibling lock on the same manifest
destination each hold a protocol, but neither excludes the other, so together they do not
satisfy O3 or R8. Cooperative apply is a nonparticipant relative to the folder flock unless
it adopts that flock; the alternative is one protocol per destination, chosen by the
destination's owner. Counting the two as discharges of one destination is forbidden. [SD], [IN]

Nonparticipants at 65da4f3, named exhaustively: `capture` (row 7); non-dry
`apply_directory_proposal` (row 16); cooperative apply (row 17) relative to the folder flock;
`schema -o FILE` (row 19), including an authority destination until it refuses one; every
unlocked library entry point (`save_manifest`, `save_raw`, direct `save_workspace`,
`import_sqlite`, `import_workspace`, `export_sqlite`, `export_workspace`, private stage
functions); the direct write bodies `migrate.migrate_manifest` (`migrate.py:195`),
`conditions_authoring.author_conditions` (`conditions_authoring.py:139`) and the rescan body
(`_write_backup_generation` plus `save_raw`, `cli.py:2115-2129`) outside the CLI lock; the
Windows/non-flock fallback; and direct `db_import`/`workspace_db` import calls that bypass
the CLI. **No CLI route calls cooperative apply** (`directory_preview.py:73` is dry-run only),
so row 17 is library-only and its sibling lock binds only cooperating callers. [SD]

Class and destination. Rows 15, 21 and 22 are class D by destination contract: workspace
cache, manifest export store and private SQLite stage; none is an authority document. Row 19
differs because its destination is caller-named. When `schema -o FILE` names an existing
manifest JSON or workspace document, row 19 is class A for that invocation and O6, O8 and O9
apply; the implementation requirement is to refuse an authority destination with fixed text.
**Precedence: destination class overrides nominal route class for every row.** No row is
exempt because the route is normally derived or non-authority, and the earlier blanket claim
that rows 15 and 19 are "neither authority, so O6/O8/O9 do not apply" is withdrawn. A
partial schema output is regenerable and must never be presented as authority. [SD]

## 2. Obligations

Derived from S3P3P7 (`docs/directory-artifacts-foundation.md:438-592`), the cutover checklist
(`docs/sqlite-authority-boundary-and-cutover-rfc.md:66-73`), the blocking register
(`docs/sqlite-persistence-integration-gates.md:181-196`), and the S4 residual risks
(`docs/directory-authoring-s4-rfc.md:2013-2030`).

| ID | Requirement | Evidence | Acceptance criterion | Current gap |
| --- | --- | --- | --- | --- |
| O1 | A replacement must not silently discard a complete write that landed between the final comparison and `os.replace`. Accepted discharges are an admission protocol that excludes every writer to the destination, or a detection channel that names the lost write to an operator. Two success reports, a process-local comparison and a documented last-writer-wins contract are not discharges. Applies to the injection window and every class A writer. | [SD], [MC] | The S3P3P7 counterexample and the 300 ms pause both end in refusal or a named conflict for every class A writer, with no two-success trial. | No CAS primitive and no closed protocol; B8 is 3/3 two success. |
| O2 | A byte comparison must not be represented as versioned. A to B to A may be accepted as unchanged. | [HI], [SD] | Docs state the ABA limit; the S3P3P7 A, B, A receipt is cited; no history or epoch claim. | None for the statement; a version channel is a schema decision and is not proposed. |
| O3 | Every class A writer must be assigned to exactly one named admission protocol **on a given destination**: folder flock for CLI and directory routes, `workspace_lock` for workspace routes, or the sibling lock for cooperative apply. The protocols are not additive: a CLI folder-flock writer and a cooperative-apply caller on the same manifest destination do not exclude each other, so cooperative apply is a nonparticipant relative to the folder flock unless it adopts it, and the alternative is one protocol per destination. A competing participant is refused with fixed text, not queued. An unassigned writer is a nonparticipant and must be listed, not counted as serialized. | [MC], [SD] | Each protocol's contention test refuses exactly one participant (B11 sibling, B13 folder flock); a cross-protocol trial on one destination refuses the second participant; the inventory has no unassigned class A row. A workspace-lock contention trial is still missing. | `capture`, schema output on an authority target, library entry points, direct `migrate_manifest`/`author_conditions`/rescan bodies, direct db-import calls, cooperative apply relative to the folder flock, and the Windows/non-flock fallback are unassigned. |
| O4 | A lock left by a stopped holder needs a stated policy: manual recovery with exact operator text, or a lease with identity and expiry. No automatic stealing. | [MC], [SD] | A stale sibling lock is refused, left unmodified, and the operator text names the file and the recovery decision. No lease claim until measured. | Manual policy is available but must be written as a contract; B12 covers refusal only. |
| O5 | A nonparticipating writer cannot be excluded by a process-local comparison. A class A writer that cannot establish exclusion must not claim exclusive success: it must refuse, or report a detected loss. A documented last-writer-wins boundary is not a discharge. | [MC], [SD] | The 1000 ms post-commit clobber is prevented by a closed protocol or surfaced as a conflict; B10's 10/10 two-success is not accepted. | No provenance channel outside the file; detection after replace cannot restore lost bytes. |
| O6 | A kill during an existing-path replacement leaves exactly the old or exactly the new bytes, never a mixed or truncated authority file. A new-file create reaches the same bar: no file or the complete file, never a partial authority file. | [MLK] | 345/345 confirmed SIGKILL exits (349 signals sent) parse old or new; new-file **target** 110/110 complete; 0 truncated, mixed or partial. The new-file line is a target, not a measurement. | New-file branch is a plain write and fails today: 1/110 truncated (B3). Existing path meets the bar. |
| O7 | Staging leftovers need an owner and a resolution; they may not accumulate forever with no report. Only a writer that proves ownership of its own staging name by a recorded token or a pid plus nonce may remove it; a scan under the writer's lock is not proof, because the lock does not exclude nonparticipants. Unknown files are never deleted. | [MLK], [SD] | Repeated kills leave bounded, attributable leftovers; each has a token or report line; zero unknown deletions. | No token: rows 1-3 use random `NamedTemporaryFile` names; rows 11-13 use `.{name}.tmp-{pid}`, which is pid-only, not unique per attempt and non-exclusive, so ownership is unprovable after pid reuse or a concurrent attempt; the `finally` block cannot run after `SIGKILL`. |
| O8 | A backup is never visible at a generation name in a partial state. Its bytes equal the exact bytes admitted for replacement at the moment the backup is made. A restore validates each generation and selects a complete one, rejecting a truncated generation rather than following a fixed name or the first generation. | [MLK], [SD] | N kills leave 0 partial generation names; readback equals admitted bytes; a restore drill rejects the truncated `.bak` in B15's folder and picks a complete `.bak.N`. | Forced-init backup (row 4) truncated 3/100; workspace init (row 13) copies before reading expected and can retain A while replacing B; fixed-name or first-generation restore is the hazard. |
| O9 | Power-loss durability is claimed with an ordered fsync protocol and fault injection, or explicitly not claimed. `SIGKILL` is not power loss. A writer may claim kill atomicity from staging, file fsync and replace while leaving only the parent-fsync durability step unclaimed; that keeps this obligation blocking. | [BL] | A power-loss harness (or documented refusal) covers each supported filesystem; the contract names file fsync, parent fsync and ordering. | No parent fsync on any authority writer except row 18; ext4 here runs `commit=30`. |
| O10 | ACL, owner and hardlink equivalence must be measured on the actual writer, or refused. Default-creation DACL coincidence is not preservation. | [HI], [BL] | A custom-DACL, custom-owner and hardlink test runs on the target platform, or the writer refuses with a fixed message. | No Windows DACL host. Windows refusal exists only for directory publication and the directory admission lock, not universally; every other authority writer runs unlocked on Windows. Mode-bit copy is not ACL or owner preservation. |
| O11 | Artifact consistency and ABA across manifest, scanned tree and SQLite shadow are not an atomic snapshot. | [HI], [SD] | Docs call findings and proposals advisory; a mutation between scan and save is refused stale as a target; no cross-resource transaction claim. | No common transaction or freeze. No receipt varies a directory member after the tree rebuild while the manifest bytes stay identical; B9 varies only the manifest file before the comparison, so stale refusal is a target, not measured. |
| O12 | Historical preservation qualifications from R9, R10, R10R1 and R11 remain recorded, not silently upgraded. | [HI] | The 3,102 directory rows, 90 `.git` size deltas, hardlink alias questions, 274 refs and the R11 dry-run deviation remain; new evidence is appended. | Original evidence cannot be reconstructed; append-only documentation is the discharge. |
| O13 | Test execution is admitted per node: no permission-changing fixtures, no dry-run writer route under a read-only gate, exact node inventory and JUnit identity reconciliation. | [HI], [SD] | Zero prohibited starts, collected minus executed reconciled, guard self-test recorded, exclusions reported, no full-regression claim. | R11 shows route execution can hide inside a fixture; a node-level allowlist is required. |
| O14 | The writer inventory is closed and exhaustive at a named commit. A new writer, or a new route to an old writer, needs a new gate. | [SD] | A fresh caller scan plus independent review at the reviewed commit; any added caller is an explicit gate item. | Static scans can miss indirect callers (the `copytree`/`chmod` case); this document is the scan, not the review. |
| O15 | JSON manifests and workspace documents remain sole authority; SQLite stays disposable; the two bounded `db-import` writers keep the 2026-11-29 guard. | [HI], [SD] | No cutover, migration, dual write, shadow promotion or private activation; the `db-import` provenance and semantic-equality checks are unchanged. | None: a documentation and code-state prohibition, verified by reading. |
| O16 | Public directory writing stays at `add --directory` and `rehash --directory`, Linux/ext4, text only, through the S4-1 publication path. General S4, Windows parity, batch and CAS claims remain NO-GO. | [SD], [HI] | The two flags are the only public directory writers and G4-2b acceptance is recorded; otherwise both flags are NO-GO. | G4-2b acceptance is not recorded; no primitive makes compare-and-replace atomic against nonparticipants. |

## 3. Measured baselines

Host: Boat Box, Ubuntu 24.04, kernel `6.8.0-117-generic`; ext4 on `/dev/vda1`, mount options
`rw,noatime,lazytime,commit=30`; Python 3.12.3; source 65da4f3. Payload: a valid schema 0.1
manifest with 40,000 artifacts and 2,000 run params (raw 9,929,341 bytes, dump 13,045,946).
Existing-path seed: `examples/generic-experiment/runevidence.json` (4,529 bytes), copied as
the old file. New-file trials start with no target. Each trial used a fresh folder, `ulimit -v
2500000` and `timeout`; kill timing ran from a `go` byte after READY, so model building sat
outside the kill window. Medians for 13.0 MB: `save_manifest` 750 ms, `save_raw` 570 ms.

| ID | Experiment | Trials | Result |
| --- | --- | ---: | --- |
| B1 | `SIGKILL` during existing-path replace | 620 scheduled, 349 signals, 345 exits | Target always old or new. `save_manifest` 247 old / 63 new (274 of 274 signals exited -9); `save_raw` 55 old / 255 new (75 signals, 71 exited -9; 4 exited 0 around the signal). 0 truncated, 0 mixed, 0 unparseable, 0 `.bak`. The other 271 completed before the signal. |
| B2 | Orphan temps from B1 | 620 | `save_manifest` 34/310 (11.0%) left `.tmp`; `save_raw` 5/310 (1.6%). No delivered code removed them; a later save did not either (`exp1c_temp_cleanup.json`). |
| B3 | `SIGKILL` during new-file create | 110 scheduled, 76 signals | 76 complete, 33 missing, **1 truncated but present** at 610 ms; 34 exited before the signal. The original receipt records `killed` but **not `exit`**; section 8 records exit status, so this row's accounting is a gap until rerun. Cleanup cannot run after `SIGKILL`. |
| B4 | Two `save_raw`, same payload and expected bytes | 20 | 20/20 exactly one stale refusal; final new 20/20; 0 leftovers. |
| B5 | Two `save_manifest`, same payload | 20 | 20/20 both reported success; final new 20/20; identical bytes, so no loss was observable. |
| B6 | Two `save_manifest`, different payloads | 10 | 10/10 both reported success and one update was lost; final A 4, B 6. |
| B7 | Two `save_raw`, different payloads, same expected bytes | 10 | 10/10 exactly one stale refusal; final A 3, B 7; no silent loss. |
| B8 | `save_raw` with an injected 300 ms pause between comparison and replace | 3 | 3/3 both writers reported success; final was the `save_raw` payload; the plain writer's bytes were lost. |
| B9 | Plain writer before the comparison, 0-220 ms | 20 | 20/20 `save_raw` refused stale; direct payload final; no mixed file. Does not vary a directory member after the tree rebuild with manifest bytes unchanged, so it is not O11 evidence. |
| B10 | Plain writer 1000 ms after `go`, after the save committed | 10 | 10/10 save succeeded, then the direct write replaced it 10/10; both reported success; saved bytes had no lease. |
| B11 | Two cooperative applies | 10 | 10/10 exactly one wrote, loser refused `busy` without waiting, no lock left, manifest parsed, one new artifact. |
| B12 | Cooperative call with a simulated crashed lock | 3 | 3/3 refused `busy`; manifest unchanged 3/3; lock left unmodified 3/3. |
| B13 | Real `init --force` against a held folder flock | 3 | 3/3 exit 2 with `ERROR (BUSY)`, manifest unchanged, no backup created. |
| B14 | Backup generation naming, unit calls | 5 | No earlier generation overwritten or deleted; identical newest bytes reused; `.bak.3` chosen when only `.bak.2` exists. |
| B15 | `SIGKILL` during forced-init backup write | 100 scheduled, 90 delivered | 28 no backup, 69 complete and byte-equal, **3 truncated** at 0, 2,527,232 and 10,354,688 of 13,045,946. Manifest unchanged 100/100. The 10 at 3000 ms completed before the signal. The next run created `.bak.2` and left the 0-byte `.bak`. |
| B16 | Manual restore of a complete `.bak` in a fresh folder | 1 | Byte-identical, parses, `validate` exits 0. Not a restore drill for B15's folder: there the truncated generation is the oldest `.bak` and the complete one is `.bak.2`. A fixed-name or first-generation restore picks the truncated file; a validating restore rejects it and selects `.bak.2`. |
| B17 | Static durability scan | four files | For `manifest.py`, `cli.py`, `db_import.py` and `directory_publication.py`, rows 1-17 open no parent or open one only for the lock and fsync none; row 18 opens the parent with `O_DIRECTORY` at 444, fsyncs it after replace at 680, and fsyncs it again after backup publication at 1435. Workspace rows 13-15 were read by inspection and also have no parent fsync. The gap is the missing fsync. |

Baseline conclusions, all [IN]: existing-path replacement survives kill (B1); the new-file
branch, backup naming and temp handling do not meet the bar (B2, B3, B15); the byte guard is
advisory (B4, B7, B8, B10); cooperative participants are serialized (B11, B12); durability is
unproven (B17). B1-B17 characterize today's code and discharge none of O1-O16; O3, O6, O14
and O16 are not satisfied. O6 fails on the new-file branch, O3 has unassigned writers and
disjoint protocols, O14 lacks independent review, and O16 waits on G4-2b.

## 4. Correction: the publication path is a product path

The spike report says the publication protocol is "not reachable from any command", citing
`directory_publication.py:1-6`. That is stale at 65da4f3. `add PATH DIR --directory`
dispatches at `cli.py:3789` to `_cmd_add_directory` (`:3550`), which takes
`manifest_admission_lock`, loads under the held handle, and calls
`publish_directory_proposal` at `:3505`; `rehash PATH ID --directory` dispatches at `:3715` to
`_cmd_rehash_directory` (`:3581`) with the same calls at `:3537`. The flags are registered at
`:4502` and `:4536`.

Row 18 is a product path with the only correct fsync ordering in the tree; the hold must name
it rather than treat it as unreachable internals. Its crash behavior is **not** measured. Its
ordering is [SD] from `directory_publication.py:645` (staged), `:1399` (backup), `:1435`
(backup parent), `:670` (replace) and `:680` (replace parent), and remains [BL]. The stale
sentence is the defect O14 prevents; section 7 corrects it when code is next touched.

## 5. Proposed replacement hold

The hold replaces S3P3P7 only if admitted. Until then S3P3P7 stays verbatim. It is at least
as broad: it adds rules for writers and backups that S3P3P7 did not enumerate and keeps
every S3P3P7 limitation. "Authority document" means a manifest JSON file or a workspace
document.

- **R1 Authority.** JSON manifests and workspace documents are sole authority; SQLite is a disposable shadow. No cutover, migration, dual write, shadow promotion, epoch change or public activation of a private module. (O15)
- **R2 Closed writer list.** Section 1 is the complete delivered file-writer list at the reviewed commit. A new writer, a new caller of any row, or a new route to a listed writer is a new gate. (O14)
- **R3 Replacement protocol.** Every class A replacement must stage a complete sibling, fsync it and replace for kill atomicity, and fsync the parent for durability. There is no whole-sequence "non-durable contract" and no waiver of staging: the only step that may be explicitly not claimed is the parent fsync, which keeps O9 blocking. Rows 1, 3-14, 16, 17, 19 (authority target) and 20 fail this; row 18 passes. Row 2 is a new-file create governed by R4. Class D rows 15, 21 and 22 are not authority replacements and may not claim the authority bar. (O6, O9)
- **R4 New-file parity.** Creating a manifest or workspace document must be at least as crash-safe as replacing one: stage a complete sibling, fsync it, replace, and fsync the parent. There is no exception and no non-durable contract; the same parent-fsync qualification as R3 applies and keeps O9 blocking. The plain `_write` branch (`manifest.py:581-584`) must be replaced, not waived. (O6, O9)
- **R5 Backup atomicity.** Every backup (rows 4, 8, 9, 10, 11, 12, 13 and 18) must be staged under a private name, fsynced, read back and compared to the exact bytes admitted for replacement, published by link or no-replace rename, and its parent fsynced. A partial file at a generation name is a defect. Row 13's `shutil.copy2` before the expected read is nonconforming: it can retain A while replacing B. Row 18's link from a private cell is the model. Generation numbering and no-overwrite stay. (O8)
- **R6 Restore.** A restore must validate each generation's bytes and select a complete one. A fixed name, the first generation and any unvalidated generation are invalid selection rules: the truncated `.bak` in B15's folder is rejected and the complete `.bak.2` is chosen. Until a verified drill exists, restore stays manual, unproven and documented as such. (O8)
- **R7 Temp ownership and deletion.** Only a writer that proves ownership of its own staging name by a recorded token or a pid plus nonce embedded in the name may remove a leftover. A scan under the writer's lock is not ownership proof: the lock does not exclude nonparticipants. Unknown files are reported, never deleted; age alone never authorizes deletion. No unbounded silent accumulation. (O7)
- **R8 Coordination, total.** Every class A writer holds exactly one named admission protocol on a given destination: folder flock for CLI and directory routes, `workspace_lock` for workspace routes, or the sibling lock for cooperative apply. The protocols are not additive, so cooperative apply is a nonparticipant relative to the folder flock unless it adopts it, and the alternative is one protocol per destination. A competing participant is refused with fixed text, not queued. `capture`, non-dry library `apply_directory_proposal`, `schema -o FILE` (including an authority target until it refuses one), every unlocked library entry point, the direct `migrate_manifest`, `author_conditions` and rescan write bodies, the Windows/non-flock fallback and the direct `db_import` functions are nonparticipants today and must be listed as such. No CLI route calls cooperative apply. Library entry points are in scope. (O3, O14)
- **R9 Stale lock.** A lock left by a stopped holder is refused and preserved. A lease with identity and expiry is allowed only after its own evidence; manual recovery with exact operator text is the default. No stealing. (O4)
- **R10 Nonparticipants.** No process-local byte comparison may be described as a CAS or as excluding a nonparticipating writer. A documented last-writer-wins contract does not discharge this rule. A class A writer must hold an admission protocol that excludes every other writer or refuse; if it can do neither, it is a blocking defect. (O1, O5)
- **R11 ABA.** Equality is content equality at one instant. It carries no history. No equality-based claim may be used as a version or epoch claim. (O2)
- **R12 Power loss.** Power-loss durability is not claimed until an ordered fsync protocol is implemented and tested with a power-loss harness or documented refusal on each supported filesystem. `SIGKILL` evidence may not be promoted. (O9)
- **R13 Permissions and platform.** Windows writes are not refused universally: `_writer_lock` yields unlocked when `_directory_flock_available()` is false, and `workspace_lock` yields when `os.name == "nt"`. The only Windows refusals are directory publication and the directory admission lock (`unsupported-platform` / `lock-failed`). The hold claims no Windows guarantee. Any Windows support claim requires, before adoption, either a fixed refusal message on every authority writer or a measured custom-DACL, owner and hardlink harness on the real writer. POSIX mode-bit copy is not ACL or owner preservation. Hardlink aliases must be named: replace breaks the link, same-file checks refuse reuse. (O10)
- **R14 Artifact consistency.** Scans, proposals, findings and cache comparisons are advisory, not a transaction. Mutation between scan and save must refuse as stale. No cross-resource atomicity or ABA-freedom may be claimed. (O11)
- **R15 Historical preservation.** Every R9-R11 qualification stays recorded and append-only: 3,102 directory rows, 90 `.git` size deltas, hardlink aliases, 274 refs, the R11 dry-run deviation and the unexecuted S3P3P7 final revision. No run may rewrite prior evidence. (O12)
- **R16 Test execution.** Evidence runs use an admitted node list, no permission-changing fixtures, no writer route under a read-only gate, exact collected/executed reconciliation, a guard self-test, and a report of exclusions. No full-regression claim from a focused run. (O13)
- **R17 Directory surface.** Only `add --directory` and `rehash --directory` on Linux/ext4 through row 18, and only while G4-2b acceptance is recorded. If G4-2b is not accepted, both directory flags are NO-GO. General S4, Windows, batch and CAS claims remain NO-GO. (O16)

## 6. Coverage against S3P3P7 and the cutover checklist

"Carried" means the clause survives unchanged in meaning. "Strengthened" means the hold adds
an obligation S3P3P7 left implicit. "Blocking" means no evidence in this set can discharge
it; it stays open after adoption.

| S3P3P7 clause | Anchor | Disposition | New rules |
| --- | --- | --- | --- |
| Lost update between comparison and replace | `docs/directory-artifacts-foundation.md:445-467` | Strengthened: must refuse or report, not merely be characterized | R3, R10 |
| ABA accepted by equality | same, 468-470 | Carried | R11 |
| Cooperative lock binds only participants | same, 483-505 | Carried and widened to all three protocols, one protocol per destination, and library entry points | R8, R9 |
| Windows custom DACL unresolved | same, 507-526 | Carried, with the actual unlocked fallback and the two directory-only refusals stated | R13 |
| Final revision not executed; fixture error | same, 472-479 | Carried as a prohibition on citing it | R15, R16 |
| Preservation closeout qualifications | same, 578-592 | Carried append-only | R15 |
| No speculative CAS, lock stealing, DACL fixer | same, 572-576 | Carried | R9, R10, R13 |
| Public directory write NO-GO | same, 440-443 | Conditional on G4-2b; not widened here | R17 |

Cutover-checklist items S3P3P7 never mapped are added here. Each stays NO-GO.

| Cutover checklist item | Source anchor | Disposition | New rules |
| --- | --- | --- | --- |
| Owner approval of the exact authority, scope, migration and rollback | cutover RFC 66 | Not established. No panel or owner decision names all four for a cutover; adoption of this hold is not that approval. | R1, R15 |
| Authority rollback after an unknown acknowledgement | cutover RFC 69-71; register 181-196 | Not established. A rollback plus unknown-acknowledgement drill is required; a surviving authority generation is not a rollback controller. | R1, R15 |
| Verified backups, restore and rollback; on-disk format and version compatibility | cutover RFC 71 | Not established for a SQLite authority. JSON schema 0.1/0.2 and derived cache formats have no migration or compatibility proof; restore is manual. | R1, R5, R6, R11 |
| Reader and adapter parity; broad regression with reviewed omissions | cutover RFC 72 | Not established. Existing readers are advisory; no independent parity run, adapter matrix or admitted full-regression run exists. | R1, R14, R16 |
| Performance limits, observability and refusal diagnostics | cutover RFC 73; register 181-196 | Not established. No measured limit, observability contract or refusal-diagnostic inventory exists. | R7, R8, R16 |
| Operational ownership | cutover RFC 73; register 181-196 | Not assigned. Lock owners, temp owners, restore operators, retention and diagnostics need named roles. | R7, R8, R9, R16 |

Beyond S3P3P7, the hold strengthens backup atomicity (O8), new-file parity (O6), temp
ownership (O7), power-loss explicitness (O9), writer-list closure (O14) and test execution
(O13).

**Blocking after adoption:** O1 (no CAS or closed protocol), O3 (unassigned writers, disjoint
protocols and fallbacks), O5 (no provenance or exclusion), O6 (new-file branch fails), O7 (no
owner token), O8 (truncated backups and unvalidated restore), O9 (no power-loss rig), O10 (no
Windows ACL host and no universal refusal), O14 (scan without independent review), O16
(G4-2b not recorded).

**Documentation-only discharges, not blocking:** O2 (ABA statement plus the S3P3P7 A, B, A
receipt), O4 (manual stale-lock contract plus B12), O12 (append-only preservation), O15 (the
standing authority prohibition and unchanged `db-import` guard). O11 is documentary only:
the advisory/no-transaction statement, with the recorded gap that no receipt varies a
directory member after the tree rebuild while the manifest bytes stay identical. O13 is
achievable in a future admitted run; neither is blocking. Adoption does not make a blocking
obligation pass; it makes each an explicit refusal point.

## 7. Design requirements for a future implementation

A specification for a later, separately authorized implementation. Writing it here does not
authorize it.

1. **Parent-directory fsync.** After every authority `os.replace`, fsync the descriptor that
   holds the folder: the folder-lock fd for rows 4-6, 8-11 and 20, `workspace_lock` for
   rows 12-14, the publication handle for row 18; for rows 1-3, 7, 15, 16, 17, 19, 21 and 22,
   open the parent with `O_DIRECTORY | O_RDONLY` first. Define the failure policy (refuse and
   report durability-unknown, or warn with a fixed code); never swallow. Row 18's
   `_fsync(locked.fd, role="replace-parent")` at `directory_publication.py:680` is the model.
   Acceptance: a fault-injected failure produces the refusal or warning, and a kill after
   replace still shows the new bytes.
2. **Atomic backup creation.** Write to a private name, fsync, read back and compare to the
   exact bytes admitted for replacement, publish by `os.link` (no overwrite) or no-replace
   rename, fsync the parent, then remove the private name. A failed publish removes only the
   private name; row 13 must stop copying before the expected read. Acceptance: N kills leave
   0 incomplete generation names, readback equals admitted bytes, no prior generation changes.
3. **Temp cleanup with ownership.** Record a token or a pid plus nonce in the staging name. On
   the next write, under the writer lock, remove only names matching the writer's pattern and
   token; report and preserve every other name. A scan alone is not proof of ownership, and
   age never authorizes deletion. Acceptance: at most one attributable leftover, no growth on
   repeat, no unknown deletion.
4. **New-file staging.** A create uses the replacement sequence: complete sibling, fsync,
   no-replace publish to the absent target (`os.link` then unlink, or
   `renameat2(RENAME_NOREPLACE)` where available), parent fsync; on failure remove only the
   staged name. `_write` (`manifest.py:581-584`) and `_write_new_file` (`cli.py:3956-3971`)
   are replaced, not waived. Acceptance: 110/110 new-file kills leave no file or the complete
   file, 0 partial. This is the receipt O6 lacks.
5. **Expected-byte CAS or refusal.** A CAS claim needs one atomic step: an exclusive lock
   across compare and replace for every class A participant, plus an identity check (device,
   inode, size, mtime, digest) that detects a swap. Otherwise refuse to claim exclusivity;
   "advisory compare, last writer wins" is not an accepted contract. Acceptance: the S3P3P7
   counterexample and the 300 ms window end in refusal or a reported conflict.
6. **Coordination with nonparticipants.** Either close the writer set under one protocol per
   destination, or add durable provenance a later reader can use to detect a clobber, plus a
   report naming it. Adopting the folder flock is required before cooperative apply counts as
   a participant on a CLI destination. A process-local byte read cannot satisfy this, and a
   last-writer-wins docstring is not a discharge. Acceptance: the 1000 ms post-commit case is
   prevented or surfaced; no text claims exclusion.
7. **Windows and ACL evidence, or refusal.** Windows writes are unlocked except for directory
   publication and the directory admission lock, which refuse. Either run a harness on a
   Windows host with a custom DACL, custom owner and hardlink, recording original, staged and
   final descriptors; or extend a fixed refusal to every authority writer. Default-DACL
   equality is not evidence, and mode-bit copy preserves neither ACLs nor owner.
8. **Power loss, or an explicit block.** A claim needs a crash rig (device power cut, or an
   injector that drops unsynced writes) plus an fsync ordering argument for file, backup name
   and parent. Until then docs must say `SIGKILL` results do not establish durability across
   power loss. Acceptance: claim, rig, mount options and filesystem named together, or the
   block named.
9. **Test execution.** New evidence tests go in a dedicated module, run in a subprocess
   against a disposable `/tmp` tree, take no permission-changing action, do not invoke a
   writer route for a read-only gate, and reconcile collected and executed node identities.
   The R11 deviation (`docs/sqlite-existing-writer-authority-and-rollback-decision.md:13`) is
   the precedent for a fixture-level allowlist.
10. **Docstring truth.** Correct `directory_publication.py:1-6` when code is next touched and
    regenerate section 1 at the new commit; a stale reachability claim is a defect.

## 8. Harness appendix

The originals are in `/tmp/opencode/spike-persistence/harness/` (22 scripts) with receipts in
`results/`. **This appendix is a reconstruction, not a byte copy**; differences are named in
A.1, A.5 and A.6. A.1 pins the originals so a reviewer can see what changed.

A.1 Environment, source pin and working copy. Linux, Python 3.12.3, `ulimit -v 2500000`, one
fresh folder per trial. The working tree may move and is not a clean pin. The harness is
copied first and patched in the copy, never edited in place.

```bash
export REPO=/tmp/opencode/rungraph-65da4f3
export PY=/home/user/projects/rungraph/.venv/bin/python   # record: "$PY" --version
git -C /home/user/projects/rungraph worktree add --detach "$REPO" \
  65da4f353b0375bd6430f46430867198e9683175
test -z "$(git -C "$REPO" status --porcelain)"
test "$(git -C "$REPO" rev-parse HEAD)" = 65da4f353b0375bd6430f46430867198e9683175
export PYTHONPATH="$REPO/src"
export OUTROOT="$(mktemp -d /tmp/opencode/persist-repro.XXXXXX)"
cp -a /tmp/opencode/spike-persistence/harness "$OUTROOT/harness"
python3 - "$OUTROOT/harness" <<'PATCH'
import os, re, sys
from pathlib import Path
root = Path(sys.argv[1])
pairs = [
    ('Path("/home/user/projects/rungraph/src/runevidence")', 'Path(os.environ["REPO"]) / "src/runevidence"'),
    ('Path("/home/user/projects/rungraph")', 'Path(os.environ["REPO"])'),
    ('Path("/tmp/opencode/spike-persistence")', 'Path(os.environ["OUTROOT"])'),
    ('Path("/tmp/opencode/spike-persistence/', 'Path(os.environ["OUTROOT"], "'),
    ('"/home/user/projects/rungraph/src"', 'os.path.join(os.environ["REPO"], "src")'),
    ('str(REPO / ".venv/bin/python")', 'os.environ["PY"]'),
]
for path in sorted(root.glob("*.py")):
    text = path.read_text(encoding="utf-8")
    for old, new in pairs:
        text = text.replace(old, new)
    if re.search(r"\bos\.", text) and not re.search(r"^import os\b", text, re.M):
        text = text.replace("from __future__ import annotations\n", "from __future__ import annotations\n\nimport os\n", 1)
    path.write_text(text, encoding="utf-8")
PATCH
grep -rnE '(/home/user/projects/rungraph|Path\("/tmp/opencode/spike-persistence)' "$OUTROOT/harness" && exit 1 || true
sha256sum "$OUTROOT/harness"/*.py > "$OUTROOT/harness.sha256"
```

The patch covers the four scripts the reviewers named: `coop_child.py`, `coop_probe.py` and
`exp4_unit.py` had `sys.path.insert(0, "/home/user/projects/rungraph/src")`, and
`exp5_static.py` had `REPO = Path("/home/user/projects/rungraph/src/runevidence")`. All four
now read `REPO` and `PY` from the environment, with `import os` added where needed. Every
runner writes under `$OUTROOT` (`payload/`, `trials/`, `results/`), so a fresh root never
deletes or rewrites an earlier run; each runner's `if TRIALS.exists(): shutil.rmtree` is a
no-op on a new root. Never point `OUTROOT` at an older run.

Pins for the 22 originals (SHA-256, index only; patched copies hash differently and are
re-pinned into `$OUTROOT/harness.sha256` at reproduction time):

```text
175990b000051198c62f196d66e291f67ce3b14893fe3317c046c9d03137271e  backup_child.py  640e1883f97b5398aba71b29658dc83c8ec6ffa47962afc7b4ab567fed720d47  build_payload.py  4089724469f137d8fc56fea15cf3b0e076c0a0be7a76089744986e9292d0dc68  child_save.py  6ea079bd613d18907ce1f1313c4c0533842a598d730730067e93cead5f146489  coop_child.py
332b2e6f21c62ab206ca1e1e2960f532ec7088ba87cf28b7347f0215b01e3fe2  coop_probe.py  4b8d0ea0aef20a8ce5d5c4fe84a0f44b8e4d7027a28dad6d131e09ed73e583ce  cw_child.py  55b1ab8a93ae5ae41ead572a481c3531fb5eb6e9d59b5ef7c4f3188d0798e118  exp1_crash.py  19f00dcf4289b2ed84ff45248996938c6c2b0808a3db4cb0634f19e1025232b5  exp1b_newfile.py
3e20a23f6bd54a3ceea33cb9eec86fd0a334eed1322c658679f5a0cb62250e81  exp2_concurrent.py  d489b468c82706dfa858ab404e1300f053497c27f336af94f16d2b1cc51ed67b  exp2b_coop.py  22e3fe70553dccdb8829c3c9eea7868f579fe380441f2041682df1d983b0f14d  exp2c_stalelock.py  aaae90d67fc76cd32140d278604010a3f499389056cb7e5777c86c48f11b1bdb  exp2d_cli_lock.py
119ea604a00972d2c88475e670c692ee950a8a57f3f7e86b77a9bfd9df86eec3  exp2e_divergent.py  2b4a1be43fd07afb80a64c91b2aebc6d9464de00982461f038f3bab652db7973  exp3_nonparticipant.py  4f7f4e16e4cde50382079bd4c95d00de8368163d20f78a21a46d4517f85b19e9  exp3b_injected.py  dbf2f8caf4a273d98d254b299296ff4341ef2169441d23ad886cb4ea2099534a  exp4_backup.py
88aaa4ef666138eeed766fd40851ac4272ad5f38f2763340edcbbda1490f69f5  exp4_unit.py  da2e18adc7292691a8c1f6ff4fdb92b4d17ae7526cb66ac0561bb33fed74d18f  exp4b_backup_crash.py  ed884357c16e421b09f1f4cf92264607207fbf19c5b399a0dfa2795bb89a2d96  exp5_static.py  8d43e8c4c604c1907876f37992f5f416b8538a509f69b0fd1132352a59d50d99  injected_save_child.py
6b260f9cb0f3643dbd492ae7a9571d12083069cc03adf0c711c5a7c2c9415f52  lock_holder.py  1e5c59d19a6d55f262bac93414673597500f0e0759bf92586d55c2f94fba4aee  nonparticipant_child.py
```

Payload built by `build_payload.py 40000`: read
`examples/generic-experiment/runevidence.json`, replace `runs[0].params` with 2,000 entries,
replace `artifacts` with 40,000 entries carrying a fixed sha256 and 7 bytes, then dump with
`dump_manifest`. Raw 9,929,341 bytes; dumped 13,045,946. The original `payload_b` pair
(9,929,270 / 13,045,875 bytes) was an ad hoc edit; the snippet above rebuilds it and sizes
differ slightly.

A.2 Child protocol. The child reads expected bytes or builds the model **before** it writes
`ready`, then blocks on `stdin.readline()` and calls the writer once:

```python
import json, sys; from pathlib import Path
from runevidence.manifest import save_manifest, save_raw
from runevidence.models import Manifest
mode, payload_path, target_path, ready_path = sys.argv[1:5]
payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
model = Manifest.model_validate(payload) if mode == "manifest" else None
expected = Path(sys.argv[5]).read_bytes() if mode == "raw" else None
Path(ready_path).write_text("ready", encoding="ascii")
sys.stdin.readline()
if mode == "manifest":
    save_manifest(model, Path(target_path))
else:
    save_raw(payload, Path(target_path), expected_bytes=expected)
```

A.3 Parent protocol. Start with `stdin=PIPE`, poll for `ready`, write `go`, sleep the delay,
`os.kill(pid, SIGKILL)` if alive, `wait`, then classify. `sha` is SHA-256 hex; `data` is the
target bytes. `partial` covers a strict prefix of either old or new bytes:

```python
if not target.exists():            which = "missing"
elif sha(data) == new_digest:      which = "new"
elif sha(data) == old_digest:      which = "old"
elif new_bytes.startswith(data):   which = "partial_new"
elif old_bytes.startswith(data):   which = "partial_old"
else:                              which = "other"
parses = load_parses(target)       # delivered load_manifest, False if missing/unreadable
temps = [n for n in names if n.startswith(".runevidence.json.") and n.endswith(".tmp")]
baks  = [n for n in names if n.startswith("runevidence.json.bak")]
```

Record `exit` as well as `killed`: a signal sent to a process that exits 0 is not a kill
result (B1 has 4), and B3's original receipt recorded no `exit` at all. Every table reports
scheduled, signals sent and confirmed exits separately.

A.4 Sweeps. Existing path: `1,5,20,50,100,300,600,900` (10 reps per writer), then
`400,450,500,550,650,700,750,800`, then `560,570,580,590,600,610,620,630`, then
`200,220,240,250,260,270,280`; 310 scheduled per writer, 349 signals, 345 confirmed exits.
New file: `500,550,580,600,610,620,630,640,650,700,900`, 10 reps, 110 scheduled, 76 signals,
34 exits before the signal. Concurrent: two children wait on one `go` file; same and
divergent payloads, 10-20 reps. Injected window: wrap `Path.read_bytes` so the child announces
the read and sleeps 0.3 s, then run a plain writer. Nonparticipant offsets 0-160 (10),
170-220 (10) and 1000 ms (10). Backup kill: `0,2,5,10,20,40,80,150,300,3000`, 10 reps, 100
scheduled, 90 delivered; the 10 at 3000 ms completed before the signal. Backup naming: five
unit calls in fresh folders.

A.5 Reproduction commands. Run from `$OUTROOT` after A.1.

```bash
cd "$OUTROOT"
$PY harness/build_payload.py 40000
for a in "" "fine 400,450,500,550,650,700,750,800 10" \
         "window 560,570,580,590,600,610,620,630 10" \
         "rawwindow 200,220,240,250,260,270,280 10"; do $PY harness/exp1_crash.py $a; done
$PY harness/exp1b_newfile.py
$PY harness/exp2_concurrent.py
$PY harness/exp2e_divergent.py
$PY harness/exp3_nonparticipant.py
$PY harness/exp3_nonparticipant.py late 170,180,190,200,210,220,170,180,190,200 10
$PY harness/exp3_nonparticipant.py after 1000 10
$PY harness/exp3b_injected.py
$PY harness/exp2b_coop.py
$PY harness/exp2c_stalelock.py
$PY harness/exp2d_cli_lock.py
$PY harness/exp4_unit.py
$PY harness/exp4_backup.py
$PY harness/exp4b_backup_crash.py
$PY harness/exp5_static.py
```

The divergent `payload_b` pair is built from the first payload, since the original pair came
from an ad hoc edit with no stored builder:

```bash
$PY - <<'PY'
import json, os; from pathlib import Path
from runevidence.manifest import dump_manifest
from runevidence.models import Manifest
p = Path(os.environ["OUTROOT"]) / "payload"
r = json.loads((p/"payload.json").read_text(encoding="utf-8"))
r["runs"][0]["params"]["variant"] = {"value": "b", "note": "divergent"}
(p/"payload_b.json").write_text(json.dumps(r), encoding="utf-8")
(p/"payload_b.dumped.json").write_text(dump_manifest(Manifest.model_validate(r)), encoding="utf-8", newline="\n")
PY
```

`exp1c` and `exp4b_followup` were ad hoc follow-ups with no stored runner. Reproduce each
by loading its receipt, selecting the first row with a leftover `.tmp` (`exp1_window`) or a
`truncated_but_prefix` backup (`exp4b_backup_crash`), building the trial path from `mode`,
`delay_ms` and `rep`, copying it to a fresh folder under `$OUTROOT/trials`, and calling
`save_manifest` or `_backup_existing` once. Selection is dynamic, never a hard-coded folder:

```python
row = next(r for r in json.loads((root/"results/exp1_window.json").read_text()) if r["temp_siblings"])
src = root/"trials/exp1_window"/row["mode"]/f'{row["delay_ms"]:g}ms'/str(row["rep"])
row = next(r for r in json.loads((root/"results/exp4b_backup_crash.json").read_text())
           if any(b.get("truncated_but_prefix") for b in r["baks"].values()))
src = root/"trials/exp4b_backup_crash"/f'{row["delay_ms"]:g}ms'/str(row["rep"])
```

A.6 Receipts. `results/exp1*.json` (620 rows), `exp1b_newfile.json` (110), `exp2.json` (40),
`exp2e_divergent.json` (20), `exp2_coop.json` (10), `exp2_stalelock.json` (3),
`exp2_cli_lock.json` (3), `exp3*.json` (10 each), `exp3b_injected.json` (3), `exp4_unit.json`
(5), `exp4.json`, `exp4b_backup_crash.json` (100), `exp4b_followup.json` (1),
`exp1c_temp_cleanup.json` (1) and `exp5_static.json`; stdout in `log-*.txt`, trials in
`trials/`. The ad hoc follow-ups have no `log-*`; the selections above are the receipt, and
`exp1b`'s missing `exit` is recorded by the reconstruction.

## 9. Verification and admission

Discharge is per obligation; accept only the listed artifact, and treat the measured baseline
as characterization unless the artifact shows the new behavior.

| Obligation | Rule that implements it | Evidence class | Blocking | Acceptance recorded in |
| --- | --- | --- | --- | --- |
| O1 | R10 | [SD], [MC] | Yes | §2 O1, §7.5 |
| O2 | R11 | [HI], [SD] | No | §2 O2 |
| O3 | R8 | [MC], [SD] | Yes | §2 O3, §7.6 |
| O4 | R9 | [MC], [SD] | No | §2 O4 |
| O5 | R10 | [MC], [SD] | Yes | §2 O5, §7.6 |
| O6 | R3, R4 | [MLK] | Yes | §2 O6, §7.1, §7.4 |
| O7 | R7 | [MLK], [SD] | Yes | §2 O7, §7.3 |
| O8 | R5, R6 | [MLK], [SD] | Yes | §2 O8, §7.2 |
| O9 | R3, R12 | [BL] | Yes | §2 O9, §7.8 |
| O10 | R13 | [HI], [BL] | Yes | §2 O10, §7.7 |
| O11 | R14 | [HI], [SD] | No | §2 O11 |
| O12 | R15 | [HI] | No | §2 O12 |
| O13 | R16 | [HI], [SD] | No | §2 O13, §7.9 |
| O14 | R2, R8 | [SD] | Yes | §2 O14 |
| O15 | R1 | [HI], [SD] | No | §2 O15 |
| O16 | R17 | [SD], [HI] | Yes | §2 O16 |

Admission criteria: (a) sections 5 and 6 are at least as broad as S3P3P7, every clause
mapped; (b) no rule is weakened later; (c) blocking stays blocking; (d) S3P3P7 stays in force
until that acceptance is recorded. Nothing here authorizes an implementation, which needs its
own brief, commit range and evidence run.

## 10. Decision request

The panel decides one question, documentation-only: **adopt the replacement hold in section
5, with the section 6 coverage tables, the section 9 consistency table and the blocking list
unchanged, or keep S3P3P7 verbatim.** No writer, test, schema, flag or authority changes, and
no cutover, S4 widening or Windows path opens.

- Adopt records the hold as at least as broad, that O1, O3, O5, O6, O7, O8, O9, O10, O14 and
  O16 remain blocking, and that implementation is not authorized.
- Reject leaves S3P3P7 in force and this document as evidence; a split does not adopt it.

## 11. Limits and open questions

1. Only ext4 on one Linux host and no power-loss rig were used; Windows, SMB/NFS, overlay and
   ReFS are unmeasured, and `SIGKILL` preserves the page cache. [BL]
2. The comparison-to-replace window was not observed in 30 natural interleavings; a 300 ms
   injection demonstrated it, so no real-world rate may be quoted. [MC], [IN]
3. The spike exercised rows 1-4 and 17; the rest are static reading, so their crash behavior
   is unknown. Row 18 completes the sequence on inspection but is still unmeasured. [SD], [BL]
4. The S3P3P7 final revision was never executed after its safety stop, so no statement here
   may cite it as a pass. [HI] Automatic restore selection is unproven; a human must select a
   complete generation until a drill exists. [BL]
5. The writer list is static at 65da4f3; a caller scan can miss indirect calls, as the
   `copytree` to `chmod` case showed, so R2 needs review as well as grep. [HI] No owner
   decision is requested here: admission is the panel's.
