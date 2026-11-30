# Persistence safety evidence and replacement hold (design)

Status: **DESIGN ONLY, v1.** Nothing in this document is implemented by it. It creates no
writer, route, schema, test or CLI change, and it is the only file it authors. The
**S3P3P7 PERSISTENCE SAFETY HOLD remains in force** while this proposal is reviewed. A
replacement hold takes effect only if the review panel admits it, and only by the terms in
section 10. This document does not discharge a cutover-checklist item, does not lift a
dependent gate, and does not authorize SQLite authority, migration, dual write or public
activation.

Baseline for every source claim: `main` at `65da4f353b0375bd6430f46430867198e9683175`
(referred to below as 65da4f3), read in `/tmp/opencode/gate-persistence`. Measured evidence
comes from the spike report `/tmp/opencode/persistence-spike-report.md` and its harness in
`/tmp/opencode/spike-persistence/`. That harness called the writers and two CLI routes against
synthetic folders with `PYTHONPATH=src`; it wrote only under `/tmp/opencode`.

## 0. Evidence labels and how to read a claim

Every factual statement below carries one label. A claim without a label is a requirement
or an inference about what a reviewer should demand, not an observation.

- **[MLK] measured, Linux process kill.** A child called one delivered writer and the parent
  sent `SIGKILL` after a stated delay; the folder was then inspected. This is not power loss.
- **[MC] measured, concurrency.** Two live processes wrote the same destination, or one
  plain writer wrote while a delivered writer ran. Results are per-trial counts, not rates.
- **[SD] source derived.** A line-anchored reading of 65da4f3. No execution is implied.
- **[HI] historical.** A prior gate record that this document did not re-execute. Recording
  it is not re-verifying it.
- **[BL] blocked.** The evidence cannot be produced in this environment: no power-loss rig,
  no Windows host with a custom DACL, no ReFS/SMB target, no atomic compare-and-swap
  primitive in the current JSON path.
- **[IN] inference.** A conclusion drawn from labelled facts. It is marked so a reviewer can
  reject it without disputing the facts.

Counts are trial counts out of the stated total. "Old" and "new" are the exact bytes before
and after the write. "Parses" means the delivered `load_manifest` accepted the file; a
missing file is not a truncated file and is counted separately.

## 1. Inventory of delivered writers

This is the closed list of authority-document writers at 65da4f3; row 15 is included as a
delivered writer, while runevidence cache export (`db_export.py`) is a derived store. "Folder
lock" is the S4-1 admission flock (`src/runevidence/cli.py:235-289`), POSIX `flock` only and
never taken by library calls. "Parent fsync" is a containing-directory fsync after the rename.

| # | Writer and route | Anchor | Staging and file fsync | Compare or guard | Lock | Backup | Parent fsync |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `save_manifest`, existing path | `src/runevidence/manifest.py:508-536` | sibling `.<name>.*.tmp`, fsync at 530 | none | none at library level | none | **no** |
| 2 | `save_manifest`, new path | `src/runevidence/manifest.py:514-520`, `_write` 581-584 | **none**, plain text open | none | none | none | **no** |
| 3 | `save_raw` | `src/runevidence/manifest.py:544-578` | sibling temp, fsync at 563 | full byte compare at 566, advisory | none at library level | none | **no** |
| 4 | `init` and `init --force` | `src/runevidence/cli.py:2179`, lock 2193, backup 2572-2575 | via 1, 2 or 3; backup `_write_new_file` 3956-3971, fsync 3964 | `save_raw` expected bytes at 2585; new-path branch none | folder flock | generation `.bak`, 3847-3899 | **no** |
| 5 | `add` and `rehash` edits | `src/runevidence/cli.py:3033-3044`, 3711, 3787, locks 3736/3804 | via `save_raw` | byte compare | folder flock | none | **no** |
| 6 | authoring routes through `_author_manifest` | `src/runevidence/cli.py:1097-1135` | via `save_raw` | byte compare | folder flock at 1098 | none | **no** |
| 7 | `capture` | `src/runevidence/cli.py:1240-1245`, `src/runevidence/capture.py:76` | via `save_raw` | byte compare | **none, bypasses the folder lock** | none | **no** |
| 8 | `conditions` | `src/runevidence/cli.py:2927-2934`, `src/runevidence/conditions_authoring.py:272-278` | migration backup plus `save_raw` | byte compare plus pre-backup read at 259 | folder flock | generation `.bak` | **no** |
| 9 | `migrate` | `src/runevidence/cli.py:2743-2746`, `src/runevidence/migrate.py:437-442` | `_create_backup_file` 683-712, fsync 697 | byte compare plus pre-backup read at 425 | folder flock | generation `.bak` | **no** |
| 10 | `rescan` | `src/runevidence/cli.py:1746`, 2115-2129 | `_write_backup_generation` plus `save_raw` | read compare at 2115, then `save_raw` | folder flock | generation `.bak` | **no** |
| 11 | `db-import` manifest | `src/runevidence/cli.py:645-648`, `src/runevidence/db_import.py:362-430` | staging fsync at 415 | source hash, semantic compare 390-408, re-read 421 | folder flock, `follow_manifest_symlink=False` | `.bak` generation 320-350 | **no** |
| 12 | `db-import` workspace | `src/runevidence/rungraph_cli.py:589-593`, `src/runevidence/workspace_db.py:341-430` | staging fsync at 409 | hash, semantic compare, re-read 415 | workspace `flock` on the output parent | `.bak` generation via `db_import` helper | **no** |
| 13 | workspace `init` | `src/runevidence/rungraph_cli.py:161-176` | `save_workspace` 646-666, fsync 660 | expected bytes 648-654 | workspace `flock` 620-643 | `shutil.copy2` at 165-170, **no fsync, no exclusive create** | **no** |
| 14 | workspace author (`patch`, `member`, `claim`, `relationship`) | `src/runevidence/rungraph_cli.py:678-708`, `src/runevidence/workspace.py:840-845` | `save_workspace` | compare under the lock at 842 | workspace `flock` | none | **no** |
| 15 | workspace `db-export` | `src/runevidence/workspace_db.py:139-141` | staging plus fsync at 140 | none | none | none | **no** |
| 16 | `apply_directory_proposal`, non-dry | `src/runevidence/directory_apply.py:121-141` | via `save_raw` at 134 | recheck plus byte compare | **none at this entry point** | none | **no** |
| 17 | `apply_directory_proposal_cooperatively` | `src/runevidence/directory_cooperative_apply.py:107-162`, lock 231-290 | via 16 | recheck under lock, then `save_raw` | sibling lock file, non-blocking | none | **no** |
| 18 | directory publication, `add --directory` and `rehash --directory` | `src/runevidence/directory_publication.py:557-706`, 1378-1436 | staging cell, fsync 645 | source re-verification 663-666 plus final guard | folder flock 360-438 | temp cell plus link, 1378-1436 | **yes**, 680 and 1435 |
| 19 | `schema -o FILE` | `src/runevidence/cli.py:4020-4027` | plain open, truncating | none | none | none | **no** |

Three inventory facts matter. Row 18 is the only delivered path that fsyncs a parent
directory and the only one that creates a backup by link from a private staging cell; it is
the reference implementation, not the norm. Rows 7, 16 and 19 take no lock at all, and rows
1-3 and 13-15 take none at the library level. The folder lock is POSIX-only: on Windows and
on POSIX hosts without `fcntl.flock` the pre-retrofit unlocked behavior returns
(`src/runevidence/cli.py:197-207`, 262-268). [SD] A library caller can reach rows 1, 2, 3,
13, 14 and 16 directly; no CLI route calls non-dry `apply_directory_proposal` except through
row 17 (`directory_preview.py:73` is dry-run only), so the hold must cover library entry
points, not only commands. [SD]

## 2. Obligations

These are derived from S3P3P7 (`docs/directory-artifacts-foundation.md:438-620`), the
authority and cutover checklist (`docs/sqlite-authority-boundary-and-cutover-rfc.md:62-73`),
the blocking decision register (`docs/sqlite-persistence-integration-gates.md:181-196`), and
the S4 design's residual risks (`docs/directory-authoring-s4-rfc.md:2013-2030`).

| ID | Requirement | Evidence class | Acceptance criterion | Blocking prerequisite |
| --- | --- | --- | --- | --- |
| O1 | A replacement must not silently discard a complete write that landed between the byte comparison and `os.replace`. Either refuse, or report the loss to an operator. Two writers both reporting success is not acceptable evidence of safety. | [SD], [MC] | The S3P3P7 counterexample (real B written after a genuine equal comparison) and a 300 ms injected pause both end in refusal or a reported conflict, never two silent successes. | No atomic conditional replace exists in the JSON path; needs a lock plus identity CAS, or an explicit non-CAS contract with detection. |
| O2 | A byte comparison must not be represented as versioned. An A to B to A change may be accepted as if unchanged. | [HI], [SD] | The delivered design and docs state the ABA limit; a test shows A, B, A and the equality result; no history or epoch claim appears. | No version or history channel in the manifest format; a new channel is a schema decision. |
| O3 | Participating writers must be serialized by one named lock, and a competing participant must be refused, not queued silently. | [MC] | Two cooperative applies produce exactly one write and one fixed `busy` refusal, no waiting, no lock left, manifest parses (10/10 measured). | None for the measured Linux path; Windows has no equivalent. |
| O4 | A lock left by a stopped holder needs a stated policy: lease with identity and expiry, or manual recovery with an exact operator instruction. | [MC], [SD] | A simulated stale lock is refused, left unmodified, and the operator text names the file and the recovery decision. No automatic stealing. | Lease semantics would be a behavior change and need a gate; manual policy is available now but is not documented as a contract. |
| O5 | A nonparticipating writer (editor, script, second tool) cannot be excluded by a process-local comparison. The policy must be explicit: last-writer-wins, or durable provenance plus after-the-fact detection. | [MC] | The 1000 ms post-commit clobber is either surfaced as a conflict or the docs say plainly that the later write wins and the earlier save has no lease. | No provenance channel outside the file; detection after replace cannot restore the lost bytes. |
| O6 | A process kill during an existing-path replacement must leave exactly the old bytes or exactly the new bytes, never a mixed or truncated authority file. | [MLK] | 620/620 existing-path trials parse as old or new; 0 truncated or mixed. New-file creation must reach the same bar. | New-file branch is a plain write and fails the bar (1/110 truncated). |
| O7 | Staging leftovers must have an owner and a resolution. They may not accumulate forever with no report. | [MLK], [SD] | No unbounded `.tmp` growth across repeated kills; each leftover is attributable to a writer token or reported as an inconsistency; unknown files are never deleted. | No token, age or cleanup policy exists; the delivered `finally` block cannot run after `SIGKILL`. |
| O8 | A backup must never be visible at a generation name in a partial state, and a restore procedure must not select a truncated generation. | [MLK] | N kills during backup creation leave 0 truncated files at generation names; a restore picks a complete generation and validates it. | The init backup is written at its final name (`src/runevidence/cli.py:3956-3971`); measured 3/100 truncated. |
| O9 | Power-loss durability must be either claimed with an ordered fsync protocol and fault injection, or explicitly not claimed. `SIGKILL` is not power loss. | [BL] | A power-loss harness (or a documented refusal) covers each supported filesystem; the contract names file fsync, parent fsync, and ordering. | No parent-directory fsync on any authority writer except row 18; ext4 here runs `commit=30`. |
| O10 | ACL, owner and hardlink equivalence must be measured on the actual writer, or refused. Default-creation DACL coincidence is not preservation. | [HI], [BL] | A custom-DACL, custom-owner and hardlink test runs against the real writer on the target platform, or the writer refuses that platform with a fixed message. | No Windows host with a custom DACL in this evidence set; POSIX mode-bit copy is not ACL or owner preservation. |
| O11 | Artifact consistency and ABA across the manifest, the scanned tree and the SQLite shadow must not be claimed as an atomic snapshot. | [HI], [SD] | Docs say findings and proposals are advisory; a mutation between scan and save is refused as stale; no cross-resource transaction claim. | No common transaction or freeze across scan, save and cache. |
| O12 | Historical preservation qualifications from R9, R10, R10R1 and R11 remain recorded, not silently upgraded. | [HI] | The 3,102 directory rows, the 90 `.git` size deltas, hardlink alias questions, 274 refs and the R11 dry-run deviation remain in the record; new evidence is appended. | The original evidence cannot be reconstructed; only append and qualification are available. |
| O13 | Test execution must be admitted per node: no permission-changing fixtures, no dry-run writer route invocation under a read-only gate, exact node inventory and JUnit identity reconciliation. | [HI], [SD] | Zero prohibited starts, collected minus executed reconciled, guard self-test recorded, exclusions reported, no full-regression claim. | The R11 breach shows route execution can hide inside a fixture; a node-level allowlist is required. |
| O14 | The writer inventory must be closed and exhaustive at a named commit. A new writer, or a new route to an old writer, needs a new gate. | [SD] | Section 1 matches a fresh static scan at the reviewed commit; any added caller appears as an explicit gate item. | Static scans can miss indirect callers (the `copytree`/`chmod` case); needs a caller scan plus review, not grep alone. |
| O15 | JSON manifests and workspace documents remain the sole authority; SQLite stays a disposable shadow; the two bounded `db-import` writers keep the 2026-11-29 guard. | [HI], [SD] | No cutover, migration, dual write, shadow promotion or private activation; the `db-import` provenance and semantic-equality checks are unchanged. | The broader authority decision carries a 2 reject / 2 accept-with-limitations split; the hold stays. |
| O16 | Public directory writing stays at `add --directory` and `rehash --directory`, Linux/ext4, text only, through the S4-1 publication path. General S4, Windows parity, batch and any CAS claim remain NO-GO. | [SD], [HI] | The two flags are the only public directory writers; no other flag or platform is added; the non-CAS limit is stated. | No primitive makes compare-and-replace atomic against nonparticipants. |

## 3. Measured baselines

Harness specification. Host: Boat Box, Ubuntu 24.04, kernel `6.8.0-117-generic`; ext4 on
`/dev/vda1`, mount options `rw,noatime,lazytime,commit=30`; Python 3.12.3 at
`/home/user/projects/rungraph/.venv/bin/python`; source 65da4f3, read-only, no repo writes. Payload:
a valid schema 0.1 manifest with 40,000 artifacts and 2,000 run params (raw JSON 9,929,341
bytes, delivered dump 13,045,946 bytes). Each trial used a fresh folder, `ulimit -v 2500000`
and `timeout`. Primary writers: `save_manifest` and `save_raw`; B11-B16 add init and the
cooperative path. Kill timing ran from a `go` byte after the child signalled READY, so model
building sat outside the kill window. Median durations for 13.0 MB: `save_manifest` 750 ms,
`save_raw` 570 ms. These baseline characterizations of the delivered code pass no obligation.

| ID | Experiment | Trials | Result |
| --- | --- | ---: | --- |
| B1 | `SIGKILL` during existing-path replace | 620 (310 per writer) | Target always old or new. `save_manifest` 247 old / 63 new; `save_raw` 55 old / 255 new. 0 truncated, 0 mixed, 0 unparseable, 0 `.bak`. |
| B2 | Orphan temps from B1 | 620 | `save_manifest` 34/310 (11.0%) left `.tmp`; `save_raw` 5/310 (1.6%). No delivered code removed them; a later save did not either (`results/exp1c_temp_cleanup.json`). |
| B3 | `SIGKILL` during new-file create | 110 (500-900 ms) | 76 complete, 33 missing, **1 truncated but present** at 610 ms. The cleanup handler cannot run after `SIGKILL`. |
| B4 | Two `save_raw`, same payload and expected bytes | 20 | 20/20 exactly one stale refusal; 20/20 final was the new bytes; 0 leftovers. |
| B5 | Two `save_manifest`, same payload | 20 | 20/20 both reported success; final new 20/20; identical bytes, so no loss was observable. |
| B6 | Two `save_manifest`, different payloads | 10 | 10/10 both reported success and one writer's entire update was lost; final A 4, B 6. |
| B7 | Two `save_raw`, different payloads, same expected bytes | 10 | 10/10 exactly one stale refusal; final A 3, B 7; no silent loss. |
| B8 | `save_raw` with an injected 300 ms pause between comparison and replace | 3 | 3/3 both writers reported success; final was the `save_raw` payload; the plain writer's complete bytes were lost. |
| B9 | Plain writer before the comparison, 0-220 ms | 20 | 20/20 `save_raw` refused stale; direct payload final; no mixed file. |
| B10 | Plain writer 1000 ms after `go`, after the save committed | 10 | 10/10 save succeeded, then the direct write replaced it 10/10; both sides reported success, and the saved bytes had no lease. |
| B11 | Two cooperative applies | 10 | 10/10 exactly one wrote, 10/10 loser refused `busy` without waiting, no lock left, manifest parsed, exactly one new artifact. |
| B12 | Cooperative call with a simulated crashed lock | 3 | 3/3 refused `busy`; manifest unchanged 3/3; lock left unmodified 3/3. |
| B13 | Real `init --force` against a held folder flock | 3 | 3/3 exit 2 with `ERROR (BUSY)`, manifest unchanged, no backup created. |
| B14 | Backup generation naming, unit calls | 5 | No earlier generation overwritten or deleted; identical newest bytes reused; `.bak.3` chosen when only `.bak.2` exists. |
| B15 | `SIGKILL` during forced-init backup write | 100 (0-3000 ms) | 28 no backup yet, 69 complete and byte-equal, **3 truncated** at 0, 2,527,232 and 10,354,688 of 13,045,946 bytes. Manifest unchanged 100/100. The next run created `.bak.2` and left the 0-byte `.bak` (`results/exp4b_followup.json`). |
| B16 | Manual restore of a complete `.bak` over the manifest | 1 | Byte-identical, parses, `validate` exits 0. A restore that picks "newest name" would have picked the truncated generation in B15. |
| B17 | Static durability scan | source only | Only row 18 fsyncs a parent directory. No authority writer opens the parent with `O_DIRECTORY`. `grep` for `fsync`, `os.replace`, `O_DIRECTORY`, `dir_fd=` in `manifest.py` returns only the two file fsyncs and two replaces. |

Baseline conclusions, all [IN] from the labelled rows: process-kill replacement atomicity
holds for the existing-path writers (B1); the new-file branch, backup naming and temp
handling do not meet the same bar (B2, B3, B15); the byte guard is real but advisory (B4,
B7, B8, B10); cooperative participants are serialized (B11, B12); durability is unproven
(B17). B1-B17 characterize today's code. They do not discharge O1-O16 and they do not
qualify a replacement hold.

## 4. Correction: the publication path is a product path

The spike report states that the internal publication protocol is "not reachable from any
command", citing `src/runevidence/directory_publication.py:1-6`. That statement is stale at
65da4f3. The module docstring still says "No command imports the publication API"
(`src/runevidence/directory_publication.py:1-6`), but the delivered CLI does import and use
it:

- `add PATH DIR --directory` dispatches at `src/runevidence/cli.py:3789` to
  `_cmd_add_directory` (`:3550`), which takes `manifest_admission_lock`, loads under the
  held handle, calls `preflight_directory_publication`, and calls
  `dp.publish_directory_proposal` at `src/runevidence/cli.py:3505`.
- `rehash PATH ID --directory` dispatches at `src/runevidence/cli.py:3715` to
  `_cmd_rehash_directory` (`:3581`), with the same lock, preflight and publish calls at
  `src/runevidence/cli.py:3537`.
- The flags are registered at `src/runevidence/cli.py:4502` and `:4536`; the built-in
  writers separately import `builtin_writer_admission_lock` at `src/runevidence/cli.py:267`
  for the folder lock, which the docstring's second sentence already concedes.

Consequences for this design. First, row 18 is a measured-by-inspection product path with
the only correct fsync ordering in the tree, so the replacement hold must name it rather
than treat it as unreachable internals. Second, its crash and power-loss behavior is
**not** measured: the spike exercised rows 1-4 and 17. Its ordering is [SD] from
`directory_publication.py:645`, `:1399`, `:1435`, `:670` and `:680`, and it remains [BL]
for process kill and power loss. Third, the stale sentence is itself an inventory defect of
the kind O14 is meant to prevent: a docstring claim about reachability was contradicted by
the parser. The design requirements in section 7 include correcting it in code comments
when an implementation is authorized; this document changes no code.

## 5. Proposed replacement hold

The hold below replaces S3P3P7 only if admitted. Until then S3P3P7 stays verbatim. It is
deliberately at least as broad: it adds rules for writers and backups that S3P3P7 did not
enumerate, and it keeps every S3P3P7 limitation. "Authority document" means a manifest JSON
file or a workspace document.

- **R1 Authority.** JSON manifests and workspace documents are the sole authority; SQLite is
  a disposable shadow. No cutover, migration, dual write, shadow promotion, epoch change or
  public activation of a private module. (O15)
- **R2 Closed writer list.** Section 1 is the complete delivered writer list at the reviewed
  commit. A new writer, a new caller of rows 1, 2, 3, 13, 14, 16 or 19, or a new route to a
  listed writer is a new gate. (O14)
- **R3 Replacement protocol.** Every authority replacement must stage a complete sibling,
  fsync it, replace, and fsync the parent, or carry an explicit non-durable contract. Rows 1,
  2, 3, 4, 8, 9, 10, 11, 12, 13, 14, 16, 17 and 19 do not meet this today; row 18 does. (O6, O9)
- **R4 New-file parity.** Creating a manifest or workspace document must be at least as
  crash-safe as replacing one: staging plus fsync plus parent fsync, or an explicit
  documented exception. The plain `_write` branch (`manifest.py:581-584`) is not acceptable
  as a silent difference. (O6)
- **R5 Backup atomicity.** Every backup (rows 4, 8, 9, 10, 11, 12, 13) must be staged under a
  private name, fsynced, published by link or rename without overwrite, and its parent
  fsynced. A partial file at a generation name is a defect. Generation numbering and
  no-overwrite behavior stay. (O8)
- **R6 Restore.** A restore must select a complete, validated generation, not a name. Until
  a verified drill exists, restore stays manual, unproven and documented as such. (O8)
- **R7 Temp ownership.** Only a writer that can prove ownership of its own staging name
  (recorded token, pid plus nonce, or directory scan under the writer's lock) may remove a
  leftover. Unknown files are reported, never deleted. No unbounded silent accumulation.
  (O7)
- **R8 Coordination.** Participating writers hold one named lock and are refused with a
  fixed text, not queued. `capture`, non-dry library `apply_directory_proposal`, and
  `schema -o FILE` are nonparticipants today and must be listed as such, not described as
  safe. Library entry points are in scope. (O3, O14)
- **R9 Stale lock.** A lock left by a stopped holder is refused and preserved. A lease with
  identity and expiry is allowed only after its own evidence; manual recovery with an exact
  operator instruction is the default. No stealing. (O4)
- **R10 Nonparticipants.** No process-local byte comparison may be described as a CAS or as
  excluding a nonparticipating writer. The hold requires one of: a documented
  last-writer-wins contract that names the clobber case, or durable provenance that detects
  it after the fact. Silence is forbidden. (O1, O5)
- **R11 ABA.** Equality is content equality at one instant. It carries no history. No
  equality-based claim may be used as a version or epoch claim. (O2)
- **R12 Power loss.** Power-loss durability is not claimed until an ordered fsync protocol
  is implemented and tested with a power-loss harness or documented refusal on each
  supported filesystem. `SIGKILL` evidence may not be promoted. (O9)
- **R13 Permissions and platform.** Windows writes stay refused for ACL/owner equivalence
  until a measured custom-DACL, owner and hardlink harness exists. POSIX mode-bit copy is
  not ACL or owner preservation. Hardlink aliases must be named: replace breaks the link,
  same-file checks refuse reuse. (O10)
- **R14 Artifact consistency.** Scans, proposals, findings and cache comparisons are
  advisory views, not a transaction. Mutation between scan and save must refuse as stale. No
  cross-resource atomicity or ABA-freedom may be claimed. (O11)
- **R15 Historical preservation.** Every R9-R11 qualification stays recorded and append-only:
  3,102 directory rows, 90 `.git` size deltas, hardlink aliases, 274 refs, the R11 dry-run
  deviation and the unexecuted S3P3P7 final revision. No run may rewrite prior evidence. (O12)
- **R16 Test execution.** Evidence runs use an admitted node list, no permission-changing
  fixtures, no writer route invocation under a read-only gate, exact collected/executed
  reconciliation, a guard self-test, and a report of exclusions. No full-regression claim
  from a focused run. (O13)
- **R17 Directory surface.** Only `add --directory` and `rehash --directory` on Linux/ext4
  through row 18. General S4, Windows, batch, and CAS claims remain NO-GO. (O16)

## 6. Coverage against S3P3P7

"Carried" means the S3P3P7 clause survives unchanged in meaning. "Strengthened" means the
new hold adds an obligation S3P3P7 left implicit. "Blocking" means no evidence in this set
can discharge it; it stays open after adoption.

| S3P3P7 clause | Anchor | Disposition | New rules |
| --- | --- | --- | --- |
| Lost update between comparison and replace | `docs/directory-artifacts-foundation.md:452-470` | Strengthened: must refuse or report, not merely be characterized | R3, R10 |
| ABA accepted by equality | same, 470-476 | Carried | R11 |
| Cooperative lock binds only participants | same, 481-505 | Carried and widened to library entry points | R8, R9 |
| Windows custom DACL unresolved | same, 506-526 | Carried | R13 |
| Final revision not executed; fixture error | same, 527-561 | Carried as a prohibition on citing it | R15, R16 |
| Preservation closeout qualifications | same, 578-620 | Carried append-only | R15 |
| No speculative CAS, lock stealing, DACL fixer | same, 572-576 | Carried | R9, R10, R13 |
| Public directory write NO-GO | same, 440-443 | Narrowed by S4-2b (`directory-authoring-s4-rfc.md:3-9`), not widened here | R17 |

Obligations the hold strengthens beyond S3P3P7: backup atomicity (O8), new-file parity (O6),
temp ownership (O7), power-loss explicitness (O9), writer-list closure including backups,
schema output and workspace writers (O14), and test-execution rules (O13). Obligations that
stay blocking after adoption: O1 (no CAS primitive), O5 (no lease), O9 (no power-loss rig),
O10 (no Windows ACL host), O12 (historical evidence cannot be reconstructed), and O15
(authority split). Adoption of the hold does not make any of them pass; it makes them
explicit refusal points.

## 7. Design requirements for a future implementation

This section is a specification for a later, separately authorized implementation. Writing
it here does not authorize it.

1. **Parent-directory fsync.** After every successful `os.replace` of an authority document,
   open the parent with `O_DIRECTORY | O_RDONLY` (POSIX) and fsync it. Define the failure
   policy explicitly: refuse and report the replacement as durability-unknown, or warn with
   a fixed code. Do not swallow the error. Row 18's `_fsync(locked.fd, role="replace-parent")`
   at `directory_publication.py:680` is the model. Acceptance: a fault-injected fsync
   failure produces the declared refusal or warning, and a kill after replace still shows
   the new bytes.
2. **Atomic backup creation.** Write the backup to a private name in the target folder,
   fsync the file, publish it at the generation name by `os.link` (no overwrite) or
   no-replace rename, fsync the parent, read back, then remove the private name. A failed
   publish removes only the private name. Acceptance: N kills during backup creation leave
   0 generation names that are not complete, and a prior generation is never modified.
3. **Temp cleanup with ownership.** Record a token in the staging name or a sibling marker.
   On the next write, under the writer lock, remove only names that match the writer's own
   pattern and token, or are older than a stated age with a stated report line. Unknown
   names are reported and preserved. Acceptance: kills leave at most one attributable
   leftover, repeated writes do not grow the set, and no unknown file is deleted.
4. **Expected-byte CAS or a documented alternative.** If CAS is claimed, it must be one
   atomic step, for example an exclusive lock held across compare and replace for
   participants, plus an identity check (device, inode, size, mtime, digest) that detects a
   swap. If no such primitive is used, the contract must say "advisory compare, last writer
   wins after the call" and the refusal text must match. Acceptance: the S3P3P7
   counterexample and the 300 ms injected window both end in refusal or a reported conflict
   under the CAS option, and in a documented clobber under the advisory option. Use the
   words CAS, atomic and compare-and-swap only where that single step actually exists.
5. **Coordination with nonparticipating writers.** Either add a durable provenance marker
   that a later reader can use to detect a clobber (and a report that names it), or state
   the last-writer-wins boundary in every writer docstring and the user docs. A process-local
   byte read cannot satisfy this. Acceptance: the 1000 ms post-commit case is either
   detected or documented; no text claims exclusion.
6. **Windows and ACL evidence, or refusal.** Either run a harness on a Windows host with a
   custom DACL, a custom owner and a hardlink, using the actual writer, and record original,
   staged and final security descriptors; or keep Windows writes refused with a fixed
   message and a documented reason. Default-DACL equality is not evidence. An explicit
   POSIX statement is also required: mode-bit copy preserves neither ACLs nor owner.
7. **Power loss, or an explicit block.** A power-loss claim needs a crash rig (device power
   cut, or an equivalent fault injector that drops unsynced writes) plus an fsync ordering
   argument for the file, the backup name and the parent. Until then, the docs must say that
   `SIGKILL` results do not establish durability across power loss. Acceptance: the claim,
   the rig, the mount options and the filesystem are named together, or the block is named.
8. **Test execution.** New evidence tests go in a dedicated module, run in a subprocess
   against a disposable `/tmp` tree, take no permission-changing action, do not invoke a
   writer route for a read-only gate, and reconcile collected and executed node identities.
   The R11 deviation (`docs/sqlite-existing-writer-authority-and-rollback-decision.md:13`)
   is the precedent for why a fixture-level allowlist is required.
9. **Docstring truth.** Correct the reachability sentence at `directory_publication.py:1-6`
   when code is next touched, and regenerate section 1 at the new commit. A stale
   reachability claim is a defect, not a wording nit.

## 8. Harness appendix

The originals are in `/tmp/opencode/spike-persistence/harness/` (21 scripts) with raw
receipts in `results/`. This appendix reproduces the load-bearing child and parent logic, the
exact parameters and the commands; the other runners are thin wrappers around them.

A.1 Environment. Linux, Python 3.12.3, `PYTHONPATH=<repo>/src`, `ulimit -v 2500000`, fresh
folder per trial. Payload built by `build_payload.py 40000`: read
`examples/generic-experiment/runevidence.json`, replace `runs[0].params` with 2,000 entries,
replace `artifacts` with 40,000 entries carrying a fixed sha256 and 7 bytes, then dump with
the delivered `dump_manifest`. Raw 9,929,341 bytes; dumped 13,045,946 bytes.

A.2 Child protocol. The child builds the model or reads the expected bytes, writes `ready`,
blocks on `stdin.readline()`, then calls the writer exactly once:

```python
import json, sys; from pathlib import Path
from runevidence.manifest import save_manifest, save_raw
from runevidence.models import Manifest
mode, payload_path, target_path, ready_path = sys.argv[1:5]
payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
model = Manifest.model_validate(payload) if mode == "manifest" else None
Path(ready_path).write_text("ready", encoding="ascii")
sys.stdin.readline()
save_manifest(model, Path(target_path)) if mode == "manifest" else save_raw(payload, Path(target_path), expected_bytes=Path(sys.argv[5]).read_bytes())
```

A.3 Parent protocol. Start with `stdin=PIPE`, poll for `ready`, write `go`, sleep the delay,
`os.kill(pid, SIGKILL)` if alive, `wait`, then classify (`sha` is SHA-256 hex):

```python
if not target.exists():          which = "missing"
elif sha(data) == new_digest:    which = "new"
elif sha(data) == old_digest:    which = "old"
elif new_bytes.startswith(data): which = "partial_prefix"
else:                            which = "other"
temps = [n for n in names if n.startswith(".runevidence.json.") and n.endswith(".tmp")]
```

A.4 Sweeps. Existing path: delays `1,5,20,50,100,300,600,900` (10 reps per writer), then
`400,450,500,550,650,700,750,800`, then `560,570,580,590,600,610,620,630`, then a narrow
window at `200,220,240,250,260,270,280` (raw figures quoted); 310 trials per writer. New file: `500,550,580,600,
610,620,630,640,650,700,900`, 10 reps, 110 trials. Concurrent: two children wait on one `go`
file; same and divergent payloads, 10-20 reps. Injected window: wrap `Path.read_bytes` so the
child announces the read and sleeps 0.3 s before returning, then run a plain writer.
Nonparticipant offsets 0-160, 170-220 and 1000 ms. Backup kill: delays `0,2,5,10,20,40,80,
150,300,3000`, 10 reps, 100 trials. Backup naming: five unit calls in fresh folders.

A.5 Reproduction commands.

```bash
cd /tmp/opencode/spike-persistence
PY=/home/user/projects/rungraph/.venv/bin/python
$PY harness/build_payload.py 40000
$PY harness/exp1_crash.py
$PY harness/exp1_crash.py fine 400,450,500,550,650,700,750,800 10
$PY harness/exp1_crash.py window 560,570,580,590,600,610,620,630 10
$PY harness/exp1_crash.py rawwindow 200,220,240,250,260,270,280 10
$PY harness/exp1b_newfile.py
$PY harness/exp2_concurrent.py
$PY harness/exp2e_divergent.py
$PY harness/exp3_nonparticipant.py
$PY harness/exp3b_injected.py
$PY harness/exp2b_coop.py
$PY harness/exp2c_stalelock.py
$PY harness/exp2d_cli_lock.py
$PY harness/exp4_unit.py
$PY harness/exp4_backup.py
$PY harness/exp4b_backup_crash.py
$PY harness/exp5_static.py
```

A.6 Receipts. `results/exp1*.json` (620 rows), `exp1b_newfile.json` (110), `exp2.json` (40),
`exp2e_divergent.json` (20), `exp2_coop.json` (10), `exp2_stalelock.json` (3),
`exp2_cli_lock.json` (3), `exp3.json`/`exp3_late.json`/`exp3_after.json` (10 each),
`exp3b_injected.json` (3), `exp4_unit.json` (5), `exp4_backup.json`,
`exp4b_backup_crash.json` (100), `exp4b_followup.json` (1), `exp1c_temp_cleanup.json` (1),
`exp5_static.json`. Raw stdout is in `log-*.txt`; per-trial folders are under `trials/`.

## 9. Verification and admission

Discharge is per obligation. A reviewer should accept only the listed artifact, and should
treat the measured baseline as characterization unless the artifact shows the new behavior.

| Obligation | Artifact that would discharge it | Status after this document |
| --- | --- | --- |
| O1 | A test that runs the S3P3P7 counterexample and the 300 ms window against the new writer, with refusal or reported conflict | **Blocked**: no CAS primitive; needs implementation |
| O2 | Wording audit plus an A to B to A test | Partly dischargeable by documentation only |
| O3, O4 | The measured lock trials plus a written stale-lock contract | Lock trials exist [MC]; contract is design-only |
| O5 | A documented last-writer-wins boundary or a provenance detector with the 1000 ms test | **Blocked** |
| O6 | 620/620 existing-path plus a new-file sweep at the same bar | Existing path [MLK] passes; new file fails 1/110 |
| O7 | A kill sweep showing bounded, attributable leftovers and no unknown deletion | **Blocked**: no owner token |
| O8 | A backup kill sweep with 0 truncated generation names and a restore drill | 3/100 truncated today |
| O9 | A power-loss rig or explicit refusal on each supported filesystem | **Blocked** |
| O10 | A Windows custom-DACL/owner/hardlink run on the real writer, or a fixed refusal | **Blocked** on this host |
| O11 | Docs audit plus a mutation-between-scan-and-save test | Existing stale refusal is partial |
| O12 | The preserved R9-R11 record with an append-only diff | **Blocked**: cannot reconstruct |
| O13 | Node allowlist, JUnit reconciliation, zero prohibited starts | Achievable in a future run |
| O14 | A fresh static caller scan at the reviewed commit | Section 1 is that scan at 65da4f3 |
| O15 | The standing authority note plus an unchanged `db-import` guard | Recorded; no new work |
| O16 | Parser audit showing only the two flags | True at 65da4f3 |

Admission criteria: (a) the panel accepts sections 5 and 6 as at least as broad as S3P3P7,
with every S3P3P7 clause mapped to a rule; (b) no rule is weakened by a later editorial pass;
(c) blocking obligations stay named as blocking, not converted to "handled"; (d) the current
hold remains in force until that acceptance is recorded. Nothing here authorizes an
implementation; a future one needs its own brief, commit range and evidence run.

## 10. Decision request

The panel is asked to decide one question: **adopt the replacement hold in section 5, with
the coverage table in section 6 and the blocking list unchanged, or keep S3P3P7 verbatim.**

- An adopt decision records that the replacement hold is at least as broad, that O1, O5, O9,
  O10, O12 and O15 remain blocking, and that implementation is not authorized.
- A reject leaves S3P3P7 in force and this document as evidence; no rule in section 5 takes
  effect. A split does not adopt the hold either.

The decision is documentation-level: no writer, test, schema, flag or authority changes, and
it opens no cutover, S4 widening or Windows path.

## 11. Limits and open questions

1. Only ext4 on one Linux host was measured; Windows, SMB/NFS, overlay and ReFS are
   unmeasured, and `SIGKILL` preserves the page cache, so nothing here is a power-loss
   result. [BL]
2. The natural frequency of the comparison-to-replace window was not observed in 30 natural
   interleavings; it was demonstrated by a 300 ms fault injection. The hold may not quote a
   real-world rate. [MC], [IN]
3. The spike exercised rows 1-4 and 17; the rest are static reading, so their crash behavior
   is unknown. Row 18's ordering is the only one that looks correct on inspection. [SD], [BL]
4. The S3P3P7 final corrected revision was never executed after its safety stop, so no
   statement here may cite it as a pass. [HI] Whether a restore can choose a generation
   automatically is unproven; manual selection is required until a drill exists. [BL]
5. The writer list is static at 65da4f3. A caller scan can miss indirect calls, as the
   `copytree` to `chmod` case showed, so R2 needs review as well as grep [HI]. No owner
   decision is requested here: per the standing panel rule, admission is the panel's.
