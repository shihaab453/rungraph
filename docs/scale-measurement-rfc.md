# Scale and memory measurement near the 10,000-result, 128 MiB and workspace limits (design RFC v0.4)

Status: **DESIGN PROPOSAL. TESTS, CI AND DOCS ONLY. NOTHING IMPLEMENTED BY THIS DOCUMENT.**

This slice adds one Linux measurement harness, four measured vector families, one CI job and the
documentation that states what they assert. It changes no production code, cap, finding text, exit
code, schema or adapter behavior. A budget breach becomes a recorded observation, never a fix.

## 0. Changes in this version

v0.1 defined the harness, families, budgets, matrix, advisory `scale` job and docs; v0.2 proved the
reset, split the deadlines, added the loaded-workspace evidence and the digest proof, and kept
`db-query` in the default suite; v0.3 re-measured V3-load (9.1 MiB, 78.3 s) and V3-members (0.4 MiB,
0.07 s), made the self-test primary and the 512 KiB gap secondary, kept the member cap in an
unmarked `MAX_MEMBERS = 2` case plus an opt-in at-cap accept, moved both env vars to `RUNEVIDENCE_`,
fixed the CSV construction, and marked every wall advisory. v0.4 fixes the digest-proof reader, the
self-test's `>= 32` MiB pre-reset floor and fresh child, the shared preparation budget, the
session-scoped fixture and mutation wording, the V4 bytes-tag assertion, the anchors and deadline
count, and the CSV/ratio corrections (§1.1, §2.1-§2.4, §3.2, §3.4, §5.2, §6.1).

## 1. Problem and scope

### 1.1 What is asserted today

- **300 MB, only at 16 MiB.** `tests/test_tensorboard_events.py:1223-1244` runs two 16 MiB summary
  vectors asserting `delta_mb <= 300`; `tests/test_tensorboard_tensors.py:274-300` does the same
  for a 16 MiB tensor-span vector.
- **Boundaries without memory.** Exactly 10,000 TensorBoard results are accepted, 10,001 refused
  (`tests/test_locator_tensorboard.py:536-552`); the csv-cell pair is the same
  (`tests/test_csv_checker.py:394-421`); the adapter has its own pair, at
  `def test_result_budget_accepts_10000_and_refuses_10001`
  (`packages/runevidence-tensorboard/tests/test_tensorboard_adapter.py:644-656`).
- **File caps partly.** A 100 MiB artifact uses 128 MiB for TensorBoard and 50 MiB for csv-cell
  (`tests/test_locator_tensorboard.py:690-709`); 129 MiB is refused after hashing (`:712-727`); a
  51 MiB CSV is refused before parsing (`tests/test_csv_profile.py:412-420`); a 60 MiB JSONL
  artifact is hashed and its locator refused (`tests/test_locator_snapshot.py:157-180`: the first run
  asserts one open, no `hash-mismatch` and one `locator-unreadable` at `:171-173`; the wrong-digest
  run asserts both findings at `:179-180`). The exact 128 MiB and 50 MiB accept cases are absent.
- **`tracemalloc` budgets elsewhere.** The JSONL line reader stays under 6 MiB traced
  (`tests/test_locator_profiles.py:87-107`), the graph depth under 30 MB
  (`tests/test_graph_depth.py:80-89`), and Hydra and MLflow have their own budgets.

No vector combines 10,000 results with a 128 MiB artifact, and none measures the exact cap byte, a
workspace at its document, member or claim limits, or the inventory scan and its allocation. The
two VmHWM scripts also disagree on a baseline (§2.1). Measured here: peak resident memory and wall
time of one operation per child, on Linux, at and one byte over the artifact caps, at the manifest
and workspace caps, and at the inventory caps a 128 MiB file reaches. Not measured: the caps §4
marks uncovered, pytest's RSS, virtual memory, CPU time, other filesystems and platforms.

## 2. Measurement model

### 2.1 The mixed-baseline flaw and the conformance gap

- `tests/test_tensorboard_events.py:1167-1173` reads `VmRSS` as the baseline, reads the 16 MiB
  input from stdin at `:1168` after it, then reads `VmHWM` as the peak. The delta includes the input
  and any earlier spike.
- `tests/test_tensorboard_tensors.py:256-269` reads `VmHWM` on both sides. The input is read into
  `data` before the baseline, so the input is excluded while a second copy is included.
- Neither writes `/proc/self/clear_refs`; `5` there sets the peak counter to the current `VmRSS`.

This is a **conformance gap**, not only an incomparable pair: both delivered design documents
prescribe `clear_refs` with a `VmRSS` baseline, and the delivered tests follow neither. No delivered
threshold changes here; §5.5 records it.

### 2.2 The harness contract

The harness is `tests/scale_harness.py`, fixtures and operations in `tests/scale_vectors.py`,
vectors in `tests/test_scale_memory.py`:

1. **Fresh child per vector.** `sys.executable -c <child>`, `cwd=REPO`, `PYTHONPATH` set to `src`,
   `packages/runevidence-tensorboard/src` and `tests`. No vector shares a process with another or
   with pytest.
2. **Fixture first.** The parent writes every fixture byte, manifest and `spec.json` before the child
   starts; `spec.json` sits beside, not inside, the artifact root, so V1-adapter discovery never sees
   it. Nothing is created after the reset. The build's duration is charged to the vector's single
   preparation budget, and only the remainder is passed to the child (§2.4).
3. **Prepare, then reset.** The child calls `prepare(spec)`, which performs every non-measured load
   (`load_manifest`, or `load_workspace` for V3-members and V3-claims) and returns a zero-argument
   callable. Fixtures stay referenced until after the peak read. Before the reset it runs
   `gc.collect()` and, where available, `malloc_trim(0)`.
4. **Reset and proof.** It writes `b"5\n"` to `/proc/self/clear_refs`, then reads `VmRSS` and
   `VmHWM`. `baseline_kb` is that post-reset `VmHWM`; pre-reset values are discarded. If
   `abs(VmHWM - VmRSS) > 512` KiB the kernel did not reset: exit 77 with
   `clear_refs did not reset VmHWM`. This per-vector gap is a **secondary** check: it refuses only a
   stale peak still above tolerance, so a kernel that ignored `clear_refs` on a light-prepare vector
   could pass it. The self-test (§2.3) is the primary evidence.
5. **One operation.** The prepared callable runs exactly once, only after step 4 passes. No fixture
   construction, assertion or formatting inside the window.
6. **Peak, report and units.** The child reads `VmHWM` again and writes one JSON object:
   `delta_mb`, `seconds`, `baseline_kb`, `peak_kb`, `reset_gap_kb`, `nproc`, `mem_total_kb`,
   `python`, `kernel`, `outcome`. `delta_mb = (peak_kb - baseline_kb) / 1024.0`, the delivered
   arithmetic (`tests/test_tensorboard_events.py:1179`); the field says MB, the unit is MiB. Both
   terms are post-reset `VmHWM` readings, one counter and one start point.
7. **Address-space limit.** `resource.setrlimit(RLIMIT_AS, 2_500_000 * 1024)`, the delivered ceiling
   (`tests/test_tensorboard_events.py:1189-1193`). A kill or deadline fails, never skips.
8. **Parent checks.** Exit 0, expected `outcome`, budget, and `delta_mb >= -0.5` MiB. The tolerance
   exists because Linux split-RSS counting can move `VmHWM` by a few hundred KiB without a reset.
   Exit 77 is a skip locally and a failure under `RUNEVIDENCE_SCALE_REQUIRED=1`; other exits fail
   with stderr.

The 128 MiB event file (build 30.5 s) and the V3 fixtures are built once per session; the file is
shared by V1-check, V1-adapter, V2-tb-accept, V2-tb-refuse (which appends one byte to a copy) and V4.

### 2.3 The reset-proof self-test

`test_reset_proof` runs in its own fresh child through the same runner, never in the pytest parent
after the 128 MiB build, whose peak could otherwise fail the pre-reset assertion for the wrong
reason. It imports and calls the **same reset helper the vectors use** (it writes `b"5\n"` to
`/proc/self/clear_refs`), never an inline write, so deleting the helper's write still fails. In the
child: read `VmHWM`, allocate `bytearray(64 * 1024 * 1024)`, touch one byte per 4 KiB page, assert
`VmHWM` rose by at least 64 MiB; `del`, `gc.collect()`, `malloc_trim(0)` where available, read
`pre_reset_VmRSS` and `VmHWM`, and **assert `VmHWM - pre_reset_VmRSS >= 32` MiB** (well below the
64 MiB buffer; the reference host measures about 60 MiB after release). A retaining allocator keeps
`pre_reset_VmRSS` high, collapses the gap and fails the probe, so it cannot pass vacuously. Then call
the helper, re-read both, and assert `abs(VmHWM - VmRSS) <= 512` KiB; without the reset the gap is the
proven stale peak.

This self-test is the **primary** evidence; the per-vector gap is secondary (§2.2 step 4). The touched
buffer is two orders of magnitude above the tolerance, so a kernel that ignored `clear_refs` fails
here even where a vector's small gap would pass. **Mutation killed:** deleting the `clear_refs` write
fails this proof self-test and any vector whose stale gap exceeds the tolerance, not every per-vector
gap.

### 2.4 One preparation budget and the outer deadlines

Build and child preparation share **one** measured allowance, `prepare_budget_s` per vector (the
`Prep (s)` column in §3.6), so they cannot each consume a full budget.

- **Parent build and remainder.** The parent times `build` with `time.monotonic()`, records
  `build_seconds`, computes `remaining_prepare_s = prepare_budget_s - build_seconds`, writes it to
  `spec.json` as `prepare_remaining_s`, and fails with `prepare-deadline` if it is `<= 0`.
- **Child preparation.** The child arms `signal.setitimer(ITIMER_REAL, prepare_remaining_s)`, exactly
  the passed value, never a fresh full budget, and raises `prepare-deadline` if it fires. Process
  start and `prepare` must fit in what the build left.
- **Reset and operation.** After `prepare` the child disarms the timer; the reset and its proof get a
  separate fixed `reset_deadline_s` of 10 s. `operation_deadline_s` then covers exactly the one
  callable; the child raises `operation-deadline` if it fires.
- **Outer timeout.** `child_deadline_s = prepare_budget_s + 10 + operation_deadline_s + 30` is the
  `subprocess.run` timeout; a contract test asserts the equality, so a mis-set timeout fails.
- **Values.** V3-load: 240 s preparation, 240 s operation, 520 s child; V3-members: 300/60/400;
  V3-load-cap: 600/2,700/3,340. The 2,700 s operation covers a quadratic extrapolation of about 33
  minutes from the 2,000-member measurement (F-S1, §5.5); it is not a measured wall time.

A 200 s build under a 240 s preparation budget leaves 40 s, so a `prepare` that needs 150 s is killed
at 40 s: the two cannot both fit. A 60 s wall bound cannot kill a 79 s prepare, which it never covers.

### 2.5 The delta is a lower bound

`prepare` parses the fixture through the same readers and then drops its references. Much of that
memory can stay resident in the allocator and be reused by the operation without raising `VmHWM`,
so the delta is a **lower bound** on the working set, not an allocation total. `gc.collect()` and
`malloc_trim(0)` reduce retained free pages but cannot eliminate them. A breach is real; a pass
means "no new resident peak above the proven baseline".

### 2.6 Why this removes the flaw

Both numbers come from the same counter, which the kernel set to the current resident set; one
operation is the only thing that can raise it. `prepare` finishes before the reset, so construction
is excluded. The equality check proves the reset rather than trusting the write, and the self-test
proves the check detects a missing reset. Baseline is `VmHWM`: freeing pages lowers RSS, not the peak.

### 2.7 Unavailable measurements

If `/proc/self/status`, `/proc/self/clear_refs` or `VmRSS`/`VmHWM` is missing, the child writes
`{"unavailable": "<reason>"}` and exits 77; the test skips with that reason. There is no fallback to
a lifetime baseline. The non-Linux guard fires before any `/proc` probe, so Windows and macOS skip
with `VmHWM and clear_refs are Linux-only`, never the exit-77 path.

## 3. Vectors

Each vector has one builder, one measured operation, one preparation budget, one reset deadline, one
operation deadline, one child deadline and one peak budget. Numbers come from one Linux host,
CPython 3.12.

### 3.1 V1: combined worst case

**Fixture.** Schema 0.5, one `events.tfevents.probe` of exactly 134,217,728 bytes, and 10,000
scalars, tags `m00000` to `m09999`, steps 0 to 9999: 10,000 one-entry events, padding summaries of
exactly 16 MiB (`src/runevidence/tensorboard_events.py:57`; boundary
`tests/test_tensorboard_events.py:1099-1105`), then a final record solved to the exact size. Both
caps are active: 10,000 results (`src/runevidence/checks/__init__.py:60`) and 128 MiB
(`src/runevidence/checks/files.py:314`), selected by `src/runevidence/checks/__init__.py:204-247`.

**Operations and assertions.** V1-check is `run_checks(loaded)`, with `load_manifest` in `prepare`,
zero findings, all 10,000 values verified. V1-adapter builds `adapter = TensorboardAdapter()`, calls
`adapter.discover(root)`, then `adapter.extract(root, discovery, project_id=..., project_name=...)`
(`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:221`, `:229`), the whole
ingest, 10,000 results, no `AdapterError`. Measured: checker 132.8 MiB, 6.9 s, 1.04x; adapter
127.9 MiB, 6.6 s, 1.00x.

### 3.2 V2: exact file boundaries

**Fixtures and operations.** Four children. 128 MiB accepted: the V1 file, one-result manifest,
no findings. 128 MiB + 1 refused: the same bytes plus one byte; `size_bytes` is 134,217,729 and
`sha256` is deliberately `"0" * 64`. 50 MiB CSV accepted: `metrics.csv` of exactly 52,428,800
bytes. The header is `run_id,value` plus a newline (13 bytes). Each of 873,812 ordinary rows is 60
bytes: `run-000001,` (11 bytes, six-digit index), a 48-character decimal value and a newline. The
final row is 67 bytes: the same 11-byte prefix and newline with a 55-character value, seven
characters longer, so all seven extra bytes are in the value field. The arithmetic is
`13 + 873,812 * 60 + 67 = 52,428,800`, and the builder asserts `len(data) == 52_428_800` before
writing. Both value widths are valid decimal literals, so the profile parses every row. One csv-cell
result at row 1, under `MAX_RECORD_BYTES`, `MAX_FIELD_BYTES`, `MAX_COLUMNS`
(`src/runevidence/checks/csv.py:68-72`). 50 MiB + 1 refused: the same CSV plus one newline,
52,428,801 bytes (the builder asserts that length too), both `size_bytes` and `sha256` updated.

**Assertions.** Accepted files: no findings, snapshot `ok`, value verified. Refused files: exactly
one `locator-unreadable` with `was not read because the artifact exceeds 128 MiB` or
`... exceeds 50 MiB` (`src/runevidence/checks/results.py:956`, `:966`). Over the cap the file is
stream-hashed and never parsed (`src/runevidence/checks/files.py:1566-1569`, `:1605-1609`).

**Digest proof.** The 128 MiB + 1 child asserts one `hash-mismatch` (the wrong manifest digest) and
one `locator-unreadable`. After the peak read it calls the vector's own dispatch,
`_read_snapshot_parts(root, parts, cap=TENSORBOARD_MAX_FILE_BYTES, tensorboard_raised=True)`, where
`parts` comes from `_parts_for(root, path)`; that reaches `_read_tensorboard_snapshot`
(`src/runevidence/checks/files.py:1550`, selected at `:1510-1511`). The cap applies the vector's
128 MiB ceiling, and `tensorboard_raised` selects the fstat-sized TensorBoard reader instead of the
generic 50 MiB loop; the default `_read_snapshot(target, root)` would take that loop and could pass
while the reader skipped the appended byte. `_read_snapshot_parts` returns a `SnapshotRead`:
`read.state == "over-cap"`, `read.snapshot.data is None`, `read.snapshot.size == 134_217_729`, and
`read.snapshot.digest` equal to a fresh in-test `hashlib.sha256` over the complete 134,217,729-byte
file in 1 MiB chunks, an oracle independent of the manifest and reader. A reader that stops at
128 MiB hashes 134,217,728 bytes and fails. The proof and vector share one read path; any other
reader invalidates it. The 50 MiB + 1 child updates size and digest, so it asserts one
`locator-unreadable` and no `hash-mismatch`. Measured: 128 MiB accept 130.0 MiB, 6.4 s; +1 refusal
1.8 MiB, 0.1 s; 50 MiB accept 100.2 MiB, 0.6 s; +1 refusal 51.9 MiB, 0.1 s.

### 3.3 V3: workspace scale

**Fixtures and operations.** V3-load and V3-members use a workspace with one real folder and one
minimal `runevidence.json` per member (`src/runevidence/workspace.py:441-448`) plus `rungraph.json`.
Each member manifest records one run, `run-<member id>`, so the load assertions can name it.
2,000 members run in CI; V3-load-cap runs 10,000 only with `RUNEVIDENCE_SCALE_WORKSPACE_FULL=1`,
same builder. V3-doc-load and V3-claims use a 16,777,216-byte document with 10,000 claims of about
1.6 KiB (ceiling 64 KiB, `src/runevidence/workspace.py:176-177`) and one member, so the document cap
(`src/runevidence/workspace.py:29`, enforced at `:428-429`) and claim cap (`:31`) are at their
limit. Operations: `load_workspace`, `run_member_checks`
(`src/runevidence/workspace_graph.py:597`), `load_workspace` over the document, and `build_graph`
plus `run_member_checks` plus `claim_states` (`src/runevidence/workspace_graph.py:405`).

**Prepare split.** V3-load and V3-doc-load `prepare` only resolve the root; their measured
`load_workspace` does the member load or document parse inside the window. V3-members' `prepare`
calls `load_workspace`, so its preparation allowance admits that load; the 2,000 folders are written
by the parent and charged to the same one allowance (§2.4).

**Assertions.** No `WorkspaceError`; expected counts; §5 budgets; and for V3-load and V3-members at
2,000, plus V3-load-cap when opted in: `len(loaded.members) == expected`; no `item.error`; every
expected member id present with `manifest.runs[0].id == run-<member id>`. V3-members returns 2,000
reports; V3-claims returns 10,000 states. Without this a member whose manifest fails to parse stores
`item.error` (`src/runevidence/workspace.py:445-447`) and the load still succeeds. Measured: load at
2,000 9.1 MiB, 78.3 s; member checks 0.4 MiB, 0.07 s; document load 59.0 MiB, 0.1 s; claim pass
1.9 MiB, 0.1 s. Load at 500/1,000/2,000 took 4.9/19.4/78.3 s and 2.4/4.6/9.1 MiB.

**Why V3-members is small.** The 0.4 MiB is real, not a missing report. Each `Report` holds a
manifest path and a findings list (`src/runevidence/checks/__init__.py:251-254`); the minimal member
has no artifacts, so every findings list is empty. The two 2,000-entry dictionaries hold those
reports and lists, about 0.2 KiB per member. The manifests were parsed in `prepare` and stay
referenced, so re-reading them adds only transient parse objects served from freed heap; that is the
§2.5 lower bound. Repeats measured 0.39 to 0.40 MiB at 0.07 s; with `tracemalloc` active the same
call records 1.64 MiB of allocation churn and a 2.09 MiB RSS delta. A member with artifacts or
findings would be larger; this vector asserts the workspace path, not a per-member budget.

**The 10,000-member cap is not exercised in CI.** V3-members loads 2,000 members, so the cap check
(`src/runevidence/workspace.py:246-250`) never fires, and no CI run measures a cap-sized workspace.
The refusal logic is covered cheaply in the default suite: with `MAX_MEMBERS` monkeypatched to 2
(`src/runevidence/workspace.py:30`), two members load and three are refused with
`at most 2 members are allowed`, which exercises the branch and its message without a large fixture.
V3-load-cap, when opted in, exercises the at-cap accept with exactly 10,000 members; it is not in CI
and it does not test 10,001. Neither case lets a CI vector claim the real cap is validated.

### 3.4 V4: tag inventory over 10,000 rows and 128 MiB

**Fixture and operation.** The shared V1 event file. Rows are capped by `MAX_RESULTS`
(`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:126`, `:598`); the
operation is `TensorboardAdapter()._tag_inventory(root)`.

**Assertion and result.** `status == "ok"`, `event_files == 1`, exactly 10,000 rows, no duplicate
tags, rows equal all `[f"m{i:05d}".encode("ascii"), 1]` pairs for `i` in `0..9999` (the adapter
returns `bytes` tags, never `str`), plus the budget. The scan is a
single-pass read with a two-copy allocation: a `bytearray` converted to `bytes`
(`src/runevidence/checks/files.py:1676-1705`), so the peak is about twice the file. Measured
256.0 MiB, 6.2 s, 2.00x, 44 MiB under the 300 MiB budget. `_tag_inventory` returns a raw dict and never
calls `adapter_tags.validate_envelope`/`inventory`, so the core `runevidence-adapter-tags-v1`
envelope (`src/runevidence/adapter_tags.py:33-38`) is **not measured here** and is marked so in §4;
the vector does not claim it.

### 3.5 `db-query --limit` truncation

`query_sqlite` fetches `limit + 1` rows and reports `truncated`
(`src/runevidence/db_export.py:287`, `:293`, `:298`), but only the untruncated path is tested
(`tests/test_db_query.py:11-19`). One unmarked default-suite case: export the two-run example cache,
query `select id from runs order by id` at limits 2 and 1, assert ordered rows
`["run-baseline", "run-tuned"]` with `truncated is False`, then `["run-baseline"]` with
`truncated is True`, exit 0. Both sides of the `limit + 1` fetch are exercised. No cap, parser or
output change.

### 3.6 Vector table

| Vector | Fixture | Operation | Peak (MiB) | Wall (s) | Prep (s) | Op (s) | Peak bound | Wall bound |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V1-check | 128 MiB, 10,000 results | `run_checks` | 132.8 | 6.9 | 180 | 90 | 300 MiB, 2.5x | 60 s |
| V1-adapter | same file | `TensorboardAdapter.extract` | 127.9 | 6.6 | 180 | 90 | 300 MiB, 2.5x | 60 s |
| V2-tb-accept | 128 MiB, one result | `run_checks` | 130.0 | 6.4 | 180 | 90 | 300 MiB, 2.5x | 60 s |
| V2-tb-refuse | 128 MiB + 1, wrong digest | `run_checks` + digest proof | 1.8 | 0.1 | 180 | 90 | 300 MiB | 60 s |
| V2-csv-accept | 50 MiB CSV, one cell | `run_checks` | 100.2 | 0.6 | 120 | 60 | 300 MiB, 2.5x | 60 s |
| V2-csv-refuse | 50 MiB + 1 CSV | `run_checks` | 51.9 | 0.1 | 120 | 60 | 300 MiB | 60 s |
| V3-load | 2,000 real members | `load_workspace` | 9.1 | 78.3 | 240 | 240 | 300 MiB | 240 s |
| V3-members | 2,000 real members | `run_member_checks` | 0.4 | 0.07 | 300 | 60 | 300 MiB | 60 s |
| V3-doc-load | 16 MiB doc, 10,000 claims | `load_workspace` | 59.0 | 0.1 | 120 | 60 | 300 MiB | 60 s |
| V3-claims | same document | graph, checks, claims | 1.9 | 0.1 | 120 | 60 | 300 MiB | 60 s |
| V4 | 128 MiB, 10,000 tags | `_tag_inventory` | 256.0 | 6.2 | 180 | 90 | 300 MiB, 2.5x | 60 s |
| V3-load-cap (opt-in) | 10,000 real members | `load_workspace` | not measured | not measured | 600 | 2,700 | 300 MiB | none |

Child deadlines (§2.4): 520 s for V3-load, 400 s for V3-members, 3,340 s for V3-load-cap, which
asserts no wall, only its peak and load evidence (§6.3). `Prep (s)` includes the parent build and
the child gets only the remainder; `child = Prep + 10 + Op + 30` is the outer timeout.

## 4. Limit-to-vector coverage matrix

| Limit (value) | Anchor | Vector | Status |
| --- | --- | --- | --- |
| TensorBoard snapshot (128 MiB) | `src/runevidence/checks/files.py:314` | V1, V2-tb | measured at cap and +1 |
| Default snapshot (50 MiB) | `src/runevidence/locator_profiles.py:15`, `src/runevidence/checks/results.py:78` | V2-csv | measured at cap and +1 |
| TensorBoard results (10,000) | `src/runevidence/checks/__init__.py:60` | V1 | measured at cap with a 128 MiB file |
| TensorBoard tag metadata (16 MiB) | `src/runevidence/checks/__init__.py:61` | none | not measured; boundary only |
| csv-cell results and header (10,000, 16 MiB) | `src/runevidence/checks/__init__.py:54-55` | none | not measured; boundary only |
| CSV record, field (`MAX_FIELD_BYTES`), columns, rows, cells (1 MiB, 64 KiB, 1,024, 1,000,000, 10,000,000) | `src/runevidence/checks/csv.py:68-72` | V2-csv | structurally satisfied, not each measured |
| Merged summary (16 MiB) | `src/runevidence/tensorboard_events.py:57` | V1 fixture | used at cap; pinned elsewhere |
| Adapter results (10,000) | `.../runevidence_tensorboard/adapter.py:126` | V1-adapter | measured |
| Adapter retained tag bytes (16 MiB) | `.../runevidence_tensorboard/adapter.py:127`, used at `:602` | none | not measured |
| Inventory rows (10,000) | `.../runevidence_tensorboard/adapter.py:126`, `:598` | V4 | measured at cap |
| Inventory event files (1,024) | `.../runevidence_tensorboard/adapter.py:133` | none | not measured |
| Inventory event-path bytes `TAG_INVENTORY_MAX_EVENT_PATH_BYTES` (16 MiB) | `.../runevidence_tensorboard/adapter.py:134` | none | not measured |
| Inventory total read, entries, scanned bytes (512 MiB, 2,000,000, 64 MiB) | `.../runevidence_tensorboard/adapter.py:135-137` | none | not measured |
| Core adapter-tags envelope (10,000 rows, 16 MiB distinct) | `src/runevidence/adapter_tags.py:33-38` | none | V4 calls `_tag_inventory`, which skips the core envelope; not measured |
| Workspace document (16 MiB) | `src/runevidence/workspace.py:29` | V3-doc-load | measured at cap |
| Workspace members (10,000) | `src/runevidence/workspace.py:30`, check at `:246-250` | V3-load, V3-members, V3-load-cap; unmarked tightened-limit case | 2,000 measured in CI; the cap branch is covered at `MAX_MEMBERS = 2`; 10,000 only opt-in |
| Workspace claims (10,000) | `src/runevidence/workspace.py:31` | V3-claims | measured at cap |
| Workspace relationships, refs (10,000, 1,024) | `src/runevidence/workspace.py:32-33` | none | not measured |
| Scan depth, folders, files (64, 10,000, 1,000,000) | `src/runevidence/checks/files.py:62-64` | none | not measured |
| Directory file, total, members (256 MiB, 1 GiB, 10,000) | `src/runevidence/directory_hashing.py:66-75` | none | not measured |

`.../runevidence_tensorboard/adapter.py` abbreviates
`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py`. Uncovered limits are a
later slice; this document does not widen to them.

## 5. Budgets

### 5.1 Absolute peak

Every vector asserts `delta_mb <= 300` MiB, the delivered design budget
(`docs/tensorboard-locator-rfc.md:397-400`, `docs/csv-locator-slice-c-rfc.md:350-355`). V4's 256.0
MiB is the largest peak, 44 MiB of headroom. That margin holds only because V4's two 128 MiB copies
are deterministic and the job pins Python 3.12; a third copy or an interpreter change would breach
it, which is why F-S2 is recorded, not relied on.

### 5.2 Ratio

Where input dominates, each vector asserts `delta_mb <= 2.5 * input_mb`; the five ratios are 1.04
(V1-check), 1.00 (V1-adapter), 1.02 (V2-tb-accept), 2.00 (V2-csv-accept, 100.2/50) and 2.00 (V4,
256.0/128). The 256 MiB at-cap case is V4 only; V2-csv's 50 MiB file peaks at 100.2 MiB. At 128 MiB
the bound is 320 MiB, so it never binds under 300 MiB; it only bites for V2-csv, where 2.5x of
50 MiB is 125 MiB. V2-csv-refuse buffers to the cap, about 52 MiB; V2-tb-refuse streams at 1.8 MiB.

### 5.3 Wall time

`seconds` covers only the measured callable. Bounds: 60 s for file vectors, 240 s for the
2,000-member load (78.3 s local, 240 s is 3.07x) and 60 s for other workspace operations. V3-load-cap
asserts no wall; its 2,700 s operation deadline backs the §5.5 extrapolation. **Every wall bound here is advisory** until the first CI wall times are
recorded on the page: they are first-cut guards on one Linux host, and CI's runner image, filesystem
and load may move them. Peak budgets do not depend on CI timing; they are the measured claims.

### 5.4 What a threshold is, and when walls are comparable

Each number is a regression guard for this code on Linux, not a claim about slower hardware or a
memory profile. A guard sits well above the measured value; a breach means "investigate". `VmHWM`
moves in whole pages and cannot attribute memory to a line of code.

The page and report record, before any cross-run wall comparison: runner image (`ubuntu-24.04` at
measurement), CPython 3.12 patch, pytest, pydantic and adapter dependency versions, `nproc`,
`MemTotal`, kernel, temporary-filesystem type (`tmpfs`, `ext4`, `overlay`) and effective
`RLIMIT_AS`. The RFC's own numbers come with that stored record. Walls are comparable only when
these match; any move requires re-measuring. F-S1's 78.3 s depends on the filesystem because it is
dominated by `resolve()` syscalls.

### 5.5 Recorded observations (none breach a budget, none fixed here)

- **F-S1, quadratic member load.** `_resolve_members` compares every member with every other
  (`src/runevidence/workspace.py:410-417`): 4.9 s at 500, 19.4 s at 1,000, 78.3 s at 2,000, about 4x
  per doubling. A quadratic extrapolation from those points puts 10,000 at roughly 33 minutes:
  arithmetic, not a measured 10,000-member run, and it must not be cited as one.
- **F-S2, two-copy reads.** `_read_scan_parts` is a single-pass read with a two-copy allocation, a
  `bytearray` then `bytes(buffer)` (`src/runevidence/checks/files.py:1676-1705`); the default
  snapshot read does the same (`:1540`). V4 and V2-csv each measured 2.00x, 256 MiB at the cap.
- **F-S3, CSV snapshot copy.** `check_targeted_results` copies a non-`bytes` snapshot before the
  CSV profile (`src/runevidence/checks/results.py:1262`); V2-csv passes `bytes`, so it does not
  fire, and a type change would add a third copy the ratio would catch.
- **F-S4, conformance gap.** Both delivered design documents prescribe `clear_refs` with a `VmRSS`
  baseline; the delivered tests do neither, and `test_tensorboard_events.py` reads its 16 MiB input
  after the baseline (§2.1). Their numbers are not comparable to each other or this harness. The
  gap is recorded, not fixed; no delivered threshold changes.

## 6. CI placement and developer workflow

### 6.1 Marker and the default suite

The measurement module **and** the harness-contract tests carry `@pytest.mark.scale`: the eleven
measured nodes, V3-load-cap, the reset-proof self-test and the contract checks, which need Linux
`/proc`. The `db-query` truncation test and the tightened-limit member cap case are deliberately
unmarked and stay in the default suite. `pyproject.toml` registers the marker and adds
`-m "not scale"` to `addopts` (`pyproject.toml:55-59`), so the default run collects both unmarked
cases and never the measurement nodes. The cap case is cheap: three tiny member folders and a
monkeypatched `MAX_MEMBERS`. This excludes only tests carrying the new marker: no existing test is
removed, reclassified or marked, including the delivered 300 MB tests
(`tests/test_tensorboard_events.py:1223-1244`, `tests/test_tensorboard_tensors.py:274-300`), which
keep running in the default job. `--collect-only` checks both directions; if the override fails, the
module uses an environment-gated skip instead.

The `addopts` edit changes default selection for every run, not only this job, so it is called out as
part of what §10 admits; the new job is advisory and changes no ruleset or required context.

### 6.2 The dedicated job

One job in `.github/workflows/ci.yml`, beside the advisory jobs (`:93-97`, `:429-435`):
`scale memory (advisory)`, `ubuntu-latest`, `timeout-minutes: 20`, Python 3.12, the same install as
the test job (`:67-75`), `RUNEVIDENCE_SCALE_REQUIRED: "1"`, one step `python -m pytest -m scale -q`.
The name follows the delivered `packaging (advisory)` and `wheel smoke (advisory)` style. It runs no
existing test, reclassifies none, and is not added to the `test` matrix (`:28-91`), whose 10-minute
timeout is untouched. `RUNEVIDENCE_SCALE_REQUIRED=1` makes an unavailable `/proc` fail, so the job
cannot be green with nothing measured. `test_v3_load_cap` is marked `scale` and collected, but it
self-skips via an ordinary `pytest.skip` unless `RUNEVIDENCE_SCALE_WORKSPACE_FULL=1`, which this job
does not set; measurements stop at 2,000 members. That skip is not the exit-77 unavailable-`/proc`
path, so `RUNEVIDENCE_SCALE_REQUIRED=1` does not turn the missing opt-in into a failure.

### 6.3 Local reproduction

```
python -m pytest -m scale -q
RUNEVIDENCE_SCALE_WORKSPACE_FULL=1 python -m pytest -m scale -q -k v3_load_cap
```

`test_v3_load_cap` is the node for V3-load-cap. It prints the cap-sized wall locally only and asserts
only its peak and load evidence, never a wall bound; without `/proc/self/clear_refs` every vector
skips with the harness reason, which is why the job sets `RUNEVIDENCE_SCALE_REQUIRED=1`.

## 7. Docs, counts and public claims

### 7.1 The measurement page

New `docs/scale-measurement.md`: the method, why `clear_refs` is required and how the reset is
proven, the self-test as primary evidence and the per-vector gap as secondary, the mutation it
kills, the lower-bound caveat, the deadlines, the four families and fixtures, the budget table, the
Linux-only limit (`/proc` and `clear_refs`; Windows and macOS skip), the §5.4 environment record,
the §6.3 commands, the tightened-limit cap case, and the §4 matrix including that the core
`adapter_tags` envelope is not measured. It cites `docs/tensorboard-locator-rfc.md:397-400` and
`docs/csv-locator-slice-c-rfc.md:350-355` as the method's origin.

### 7.2 Qualification counts

`docs/qualification.md:42-43` is updated to measured post-change totals, not a prediction. The F4
row (`docs/qualification.md:38`, `docs/product-completion.md:129`) gains the vectors as
**advisory** evidence: one bullet names the harness, families, peaks and advisory job, and the
evidence column names `tests/test_scale_memory.py` and `docs/scale-measurement.md` with the
300 MiB / 2.5x bounds. Default-suite counts stay separate from `-m scale` counts; measurement tests
are not in the default total, while the unmarked `db-query` and cap cases are.

### 7.3 Public claims

The page claims only what the vectors assert: on Linux, for these four families, peak additional
resident memory stays under 300 MiB and, where input dominates, under 2.5 times the input. It makes
no claim about 10,000-member wall time or a CI 10,000-member measurement, none for macOS or Windows,
no general memory profile and no throughput claim. `docs/platform.md:54-57` gains one sentence
pointing at the page.

## 8. Per-module admission checklist

- **Production code: none.** No change to `src/` or `packages/*/src/`; every cap and text in §4
  stays byte-identical. No schema, locator, finding text, exit code or adapter behavior change.
- `tests/scale_harness.py` and `tests/scale_vectors.py` (new): reset, proof, baseline, peak, JSON
  protocol, the shared preparation budget and deadlines (`child = prep + 10 + op + 30`),
  session-scoped event file, child runner, skip reason; builders; one `prepare` per vector.
- `tests/test_scale_memory.py` (new): the eleven vectors, V3-load-cap, reset proof, contract
  checks, `pytest.mark.scale`, Linux guard and budgets.
- `tests/test_db_query.py` (edit, unmarked): limits 2 and 1.
- `tests/test_workspace.py` (edit, unmarked): the tightened-limit member cap case
  (`MAX_MEMBERS = 2`, two members load, three refused).
- `pyproject.toml` and `.github/workflows/ci.yml` (edits): marker, `addopts` exclusion, advisory job;
  the `addopts` change is part of what §10 admits.
- `docs/scale-measurement.md` (new); `docs/qualification.md`, `docs/platform.md` and
  `docs/product-completion.md` (edits).

## 9. Verification plan

1. **Reset proof.** The self-test runs in a fresh child, proves a `>= 32` MiB pre-reset stale peak
   and a `<= 512` KiB post-reset gap; a simulated stale counter fails; missing `/proc` exits 77.
2. **Harness contract.** JSON keys; `baseline_kb` is post-reset `VmHWM`; `seconds` excludes
   `prepare`; each deadline fires on its own phase; `child_deadline_s` equals
   `prepare_budget_s + 10 + operation_deadline_s + 30`; the near-zero tolerance is documented.
3. **Fixture exactness.** Event file exactly 134,217,728 bytes and the +1 exactly 134,217,729; CSV
   exactly 52,428,800 and 52,428,801 bytes; CRCs valid; 10,000 scalars; padding at most 16 MiB; the
   event file is built once per session.
4. **V1, V2, V4.** States, counts, refusal texts, budgets; the TensorBoard-reader digest equals the
   in-test file SHA-256; wrong digest yields `hash-mismatch`; V4 asserts all pairs and one event file.
5. **V3.** Exact member count, no `item.error`, each member with its run id, 2,000 reports, 10,000
   claim states, the §5 budgets; V3-load-cap adds the peak. The tightened-limit case loads two
   members and refuses three under `MAX_MEMBERS = 2`, the only CI check of the cap branch.
6. **Collection and regression.** `--collect-only` shows `db-query` and the cap case collected and
   measurement nodes excluded; `-m scale` selects exactly them; `--strict-markers` passes; 3.12 adds
   only the `db-query` and cap cases; delivered 300 MB tests pass; docs-contract test and §7.3
   read-through pass.
7. **Mutation probes.** Remove the helper's `clear_refs` write (the self-test fails on its `>= 32` MiB
   pre-reset stale peak, and any vector whose stale gap exceeds 512 KiB fails); stop the over-cap
   read at 128 MiB (digest proof fails); drop the digest comparison (control loses `hash-mismatch`);
   return `truncated` without slicing (`db-query` fails); remove the member cap branch (cap fails).

## 10. Decisions requested

This slice changes tests, CI and documentation, no delivered behavior. It asks whether such a
contract needs formal admission; if so, it is requested here, and implementation proceeds only after
that admission. The `pyproject.toml` `addopts` change is part of what is being admitted, because it
alters default test selection, not only this job's collection.

## 11. Non-goals

- Fixing F-S1 to F-S4, or changing any cap, threshold, message or exit code; measuring any cap
  outside §4, including relationship, refs, scan, directory and remaining inventory caps and the
  core `adapter-tags` envelope.
- Non-Linux measurement, RSS of the pytest process, CPU time, throughput, allocator profiling.
- Porting or deleting the delivered 16 MiB VmHWM tests and the 100/129/51/60 MiB fixtures; a later
  slice may migrate them. Nothing is retired here.
- A public memory, performance or platform guarantee, a hardware profile, or a release.
