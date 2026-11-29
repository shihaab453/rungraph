# Scale and memory measurement at the 10,000-result, 128 MiB and workspace limits (design RFC v0.8)

Status: **DESIGN PROPOSAL. TESTS, CI AND DOCS ONLY. NOTHING IMPLEMENTED BY THIS DOCUMENT.**

This slice adds one Linux measurement harness, four measured vector families, one CI job and the
documentation that states what they assert. It changes no production code, cap, finding text, exit
code, schema or adapter behavior. A budget breach becomes a recorded observation, never a fix.

## 0. Changes in this version

v0.1 defined the harness, families, budgets, matrix, advisory job and docs; v0.2 proved the reset,
split the deadlines, added the loaded-workspace evidence and digest proof; v0.3 re-measured V3-load
(9.1 MiB, 78.3 s) and V3-members (0.4 MiB, 0.07 s), made the self-test primary, prefixed both env
vars with `RUNEVIDENCE_` and marked every wall advisory; v0.4 fixed the digest-proof reader, the
self-test floor and fresh child, the fixture and mutation wording, the V4 bytes-tag assertion and
the anchors; v0.5 anchored the deadline at the parent build start, paid session fixtures once,
bounded start by the child deadline and fixed the mutation attribution, F-S2 peak, `_targeted_parts`
and §10; v0.6 added the post-`prepare` recheck, a launch-relative timeout, an `argv` deadline and an
`mmap` proof buffer, and corrected the hung-build, sole-detector, tightened-cap and job-sum claims;
v0.7 set the 60 MiB rise floor, replaced the 5,690 s residual with the 3,770 s in-budget case, and
recorded the combined session budget, `SIGALRM` handler, disarm-before-recheck order, setup share
and cap text; v0.8 swaps the rise assertion for the post-`munmap` stale gap and restates §6.2 as a
budget sum.

## 1. Problem and scope

### 1.1 What is asserted today

- **300 MB, only at 16 MiB.** `tests/test_tensorboard_events.py:1223-1244` runs two 16 MiB summary
  vectors asserting `delta_mb <= 300`; `tests/test_tensorboard_tensors.py:274-300` does the same
  for a 16 MiB tensor-span vector.
- **Boundaries without memory.** Exactly 10,000 TensorBoard results are accepted and 10,001 refused
  (`tests/test_locator_tensorboard.py:536-552`); the csv-cell pair is the same
  (`tests/test_csv_checker.py:394-421`); the adapter has its own pair
  (`packages/runevidence-tensorboard/tests/test_tensorboard_adapter.py:644-656`).
- **File caps partly.** A 100 MiB artifact uses 128 MiB for TensorBoard and 50 MiB for csv-cell
  (`tests/test_locator_tensorboard.py:690-709`); 129 MiB is refused after hashing (`:712-727`); a
  51 MiB CSV is refused before parsing (`tests/test_csv_profile.py:412-420`); a 60 MiB JSONL
  artifact is hashed and its locator refused (`tests/test_locator_snapshot.py:157-180`: the first
  run asserts one open, no `hash-mismatch` and one `locator-unreadable` at `:171-173`). The exact
  128 MiB and 50 MiB accept cases are absent.
- **`tracemalloc` budgets elsewhere.** The JSONL line reader stays under 6 MiB traced
  (`tests/test_locator_profiles.py:87-107`), the graph depth under 30 MB
  (`tests/test_graph_depth.py:80-89`), and Hydra and MLflow have their own.

No vector combines 10,000 results with a 128 MiB artifact, and none measures the exact cap byte, a
workspace at its document, member or claim limits, or the inventory scan and its allocation. The
two VmHWM scripts also disagree on a baseline (§2.1). Measured here: peak resident memory and wall
time of one operation per child, on Linux, at and one byte over the artifact caps, at the manifest
and workspace caps, and at the inventory caps a 128 MiB file reaches; not measured: the caps §4
marks uncovered, pytest's RSS, virtual memory, CPU time, other filesystems and platforms.

## 2. Measurement model

### 2.1 The mixed-baseline flaw and the conformance gap

- `tests/test_tensorboard_events.py:1167-1173` reads `VmRSS` as the baseline, reads the 16 MiB
  input from stdin at `:1168` after it, then reads `VmHWM` as the peak, so the delta includes the
  input and any earlier spike.
- `tests/test_tensorboard_tensors.py:256-269` reads `VmHWM` on both sides. The input is read into
  `data` before the baseline, so the input is excluded while a second copy is included.
- Neither writes `/proc/self/clear_refs`; `5` there sets the peak counter to the current `VmRSS`.

This is a **conformance gap**, not only an incomparable pair: both earlier designs prescribe
`clear_refs` with a `VmRSS` baseline. The events test keeps a `VmRSS` baseline and omits
`clear_refs`; the tensors test reads `VmHWM` on both sides, and no delivered threshold changes here
(§5.5).

### 2.2 The harness contract

The harness is `tests/scale_harness.py`, fixtures and operations in `tests/scale_vectors.py`,
vectors in `tests/test_scale_memory.py`:

1. **Fresh child per vector.** `sys.executable -c <child>`, `cwd=REPO`, `PYTHONPATH` set to `src`,
   `packages/runevidence-tensorboard/src` and `tests`; no process is shared.
2. **Fixture first.** The parent writes each fixture byte, manifest and `spec.json` before the child
   starts; `spec.json` sits beside, not inside, the artifact root; V1-adapter discovery never sees
   it. Nothing is created after the reset. A fixture the vector builds itself is charged to its one
   preparation budget, and the child receives that budget's absolute deadline (§2.4).
3. **Prepare, then reset.** The child calls `prepare(spec)`, which performs every non-measured load
   (`load_manifest`, or `load_workspace` for V3-members and V3-claims) and returns a zero-argument
   callable. Fixtures stay referenced until after the peak read. Before the reset it runs
   `gc.collect()` and, where available, `malloc_trim(0)`.
4. **Reset and proof.** It writes `b"5\n"` to `/proc/self/clear_refs`, then reads `VmRSS` and
   `VmHWM`. `baseline_kb` is that post-reset `VmHWM`; pre-reset values are discarded. If `abs(VmHWM
   - VmRSS) > 512` KiB the kernel did not reset: exit 77 with `clear_refs did not reset VmHWM`. This
   per-vector gap is **secondary** to the self-test (§2.3): it refuses only a stale peak above
   tolerance, so a light-prepare vector on a kernel that ignored `clear_refs` could pass.
5. **One operation.** The prepared callable runs exactly once, only after step 4 passes, with no
   fixture construction, assertion or formatting inside the window.
6. **Peak, report and units.** The child reads `VmHWM` again and writes one JSON object:
   `delta_mb`, `seconds`, `baseline_kb`, `peak_kb`, `reset_gap_kb`, `nproc`, `mem_total_kb`,
   `python`, `kernel`, `outcome`. `delta_mb = (peak_kb - baseline_kb) / 1024.0`, the delivered
   arithmetic (`tests/test_tensorboard_events.py:1179`); the field says MB, the unit is MiB, and
   both terms are post-reset `VmHWM` readings.
7. **Address-space limit.** `resource.setrlimit(RLIMIT_AS, 2_500_000 * 1024)`, the delivered ceiling
   (`tests/test_tensorboard_events.py:1189-1193`). A kill or deadline fails, never skips.
8. **Parent checks.** Exit 0, expected `outcome`, budget, and `delta_mb >= -0.5` MiB, because
   Linux split-RSS counting can move `VmHWM` by a few hundred KiB without a reset. Exit 77 is a
   skip locally and a failure under `RUNEVIDENCE_SCALE_REQUIRED=1`; other exits fail with stderr.
9. **Session fixtures are paid once, outside the vectors.** The 128 MiB event file, the V3 member
   folders and the 16 MiB claim document are built once per session against **one** cumulative
   `session_build_budget_s` of 300 s, not one 300 s budget each, which is the assumption §6.2's
   accounting uses. Their measured build goes in the run report (the event file takes 30.5 s), and
   each is post-checked on return with no live kill: a breach raises `session-build-deadline`, so
   every dependent vector errors rather than skips. No vector absorbs that cost: V1-check,
   V1-adapter, V2-tb-accept, V2-tb-refuse (one byte appended to a copy) and V4 find the file
   present, so a vector's one budget covers only its own work.

### 2.3 The reset-proof self-test

`test_reset_proof` runs in its own fresh child through the same runner, with a fixed 120 s child
deadline that the §2.4 formula does not size, as for any contract-check child, and never in the
pytest parent, whose post-build peak could fail the stale-gap assertion for the wrong reason. It calls
the **same reset helper the vectors use** (it writes `b"5\n"` to `/proc/self/clear_refs`), never an
inline write. The child works in one fixed order: map `mmap.mmap(-1, 64 * 1024 * 1024)` anonymous,
touch one byte per 4 KiB page, `close()` it (the `munmap`), read `VmRSS` and `VmHWM`, and **assert
`VmHWM - VmRSS >= 60` MiB**. That gap is the stale peak: the touch raised `VmHWM` to at least
`RSS + 64` MiB whatever the earlier peak was, and the `munmap` returned the pages, so the gap is
about 64 MiB; the 4 MiB between the 60 MiB floor and the 64 MiB touch is an empirical allowance for
page rounding. An optional `VmRSS` fall of at least 32 MiB on the `munmap` supports it, and is
deterministic unlike a freed `bytearray`, but is not the proof. Then call the helper, re-read both
counters, and assert `abs(VmHWM - VmRSS) <= 512` KiB; without the reset the gap stays at the stale
peak, so the self-test is the **primary** evidence: the buffer is two orders of magnitude above
tolerance.

The pre-`mmap` rise assertion is removed because a transient startup allocation can leave `VmHWM`
above `VmRSS`, so a 64 MiB touch raised it by only about 52 MiB and a working reset failed the
60 MiB floor (53,464 KiB measured); the reference host's 0 KiB startup gap cannot be relied on.

**Mutation killed:** deleting the helper's `clear_refs` write fails the post-reset agreement
`abs(VmHWM - VmRSS) <= 512` KiB, not the `>= 60` MiB stale-gap assertion, which measures the touch
and the `munmap`; a vector's gap check (§2.2 step 4) fails the same way, only past 512 KiB.

### 2.4 One preparation budget and the outer deadlines

Each vector gets **one** `prepare_budget_s` (the `Prep (s)` column in §3.6) for the parent's build
of its own fixture and the child's `prepare`; session fixtures are outside it (§2.2 step 9).

- **Absolute deadline in `argv`.** Before the build the parent records `t0 = time.monotonic()` and
  `prepare_deadline = t0 + prepare_budget_s`, writes it to `spec.json` and passes the same float as
  `--prepare-deadline`; no duration is passed, and the child arms before importing `json`. Linux
  `CLOCK_MONOTONIC` is system-wide, so both processes read one clock.
- **Builds have no live kill.** The build runs to completion; the parent records `build_seconds` and
  fails with `prepare-deadline`, launching nothing, if the clock is past when it returns. A hung
  build is therefore bounded only by the job timeout (§6.2).
- **Minimal startup.** The child imports only `sys`, `time` and `signal`, reads `--prepare-deadline`
  from `argv`, computes `remaining_prepare_s = prepare_deadline - time.monotonic()` and arms
  `signal.setitimer(ITIMER_REAL, remaining_prepare_s)`; then `json`, the rest of `spec.json`, the
  harness and project imports, and `prepare`, all inside the timer. A `SIGALRM` handler raises the
  harness's `prepare-deadline` failure, so an expiry reports that outcome, not a raw signal. The
  sample is as early as the runtime allows, after the interpreter start and those three imports; a
  non-positive remainder fails at once, and `remaining_prepare_s` is the only name for what is left.
  Interpreter start, those imports, the argv read and the handoff gap sit outside the timer: the
  outer timeout's 30 s margin is sized for them, and they spend it from the absolute deadline, so a
  slow start shortens `remaining_prepare_s`, not the allowance.
- **Disarm, then recheck after prepare.** A child descheduled between the clock sample and the arm
  arms a stale timer, so `prepare` can finish past `prepare_deadline` with the timer unfired. The
  child therefore disarms as soon as `prepare` returns, then re-reads `time.monotonic()` and fails
  with `prepare-deadline` if past; disarming first means a child descheduled between the two is not
  killed for a timely `prepare`. Only on a pass does it record `prepare_seconds` and reset.
- **Reset and operation.** After the recheck passes, the reset and its proof get a fixed
  `reset_deadline_s` of 10 s, and `operation_deadline_s` covers exactly the one callable, raising
  `operation-deadline` if it fires.
- **Outer timeout, computed at launch.** Immediately before `subprocess.run` the parent sets
  `child_timeout_s = (prepare_deadline - time.monotonic()) + reset_deadline_s +
  operation_deadline_s + 30`; `prepare_deadline - t0` would always equal `prepare_budget_s` and
  overshoot by `build_seconds`, and a contract test asserts a launch delay shrinks it.

One deadline, not one remainder per phase. A 245 s build fails the parent check with no child
started. A 200 s build leaves 40 s, so a 39 s `prepare` has 1 s for start, imports and arm: a cold CI
start kills it part-way, and a stale-timer finish fails the recheck. V3-load has its own numbers:
78.3 s, a 240 s operation deadline and no 60 s file-vector bound (§5.3).

### 2.5 The delta is a lower bound, and why the reset removes the flaw

`prepare` parses the fixture through the same readers and then drops its references. Much of it can
stay resident and be reused by the operation without raising `VmHWM`, so the delta is a **lower
bound** on the working set, not an allocation total; `gc.collect()` and `malloc_trim(0)` reduce
retained free pages but cannot eliminate them. A breach is real; a pass means "no new resident peak
above the proven baseline". Both numbers come from one kernel-reset counter, and the equality check
proves it.

### 2.6 Unavailable measurements

If `/proc/self/status`, `/proc/self/clear_refs` or `VmRSS`/`VmHWM` is missing, the child writes
`{"unavailable": "<reason>"}` and exits 77; the test skips with that reason, and there is no
fallback to a lifetime baseline. The non-Linux guard fires before any `/proc` probe, so Windows and
macOS skip with `VmHWM and clear_refs are Linux-only`, never the exit-77 path.

## 3. Vectors

Each vector has one builder, operation, preparation budget, reset deadline, operation deadline,
child deadline and peak budget. Numbers come from one Linux host, CPython 3.12.

### 3.1 V1: combined worst case

**Fixture.** Schema 0.5, one `events.tfevents.probe` of exactly 134,217,728 bytes, and 10,000
scalars, tags `m00000` to `m09999`, steps 0 to 9999: 10,000 one-entry events, padding summaries of
exactly 16 MiB (`src/runevidence/tensorboard_events.py:57`; boundary
`tests/test_tensorboard_events.py:1099-1105`), then a final record solved to the exact size. Both
caps are active: the 10,000-result constant (`src/runevidence/checks/__init__.py:60`) and the
128 MiB snapshot cap (`src/runevidence/checks/files.py:314`), whose per-manifest raise is selected
by `_tensorboard_snapshot_ids` (`src/runevidence/checks/__init__.py:205-246`).

**Operations and assertions.** V1-check is `run_checks(loaded)`, with `load_manifest` in `prepare`,
zero findings, all 10,000 values verified. V1-adapter builds `adapter = TensorboardAdapter()`, calls
`adapter.discover(root)`, then `adapter.extract(root, discovery, project_id=..., project_name=...)`
(`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:221`, `:229`), the whole
ingest, 10,000 results, no `AdapterError`; §3.6 carries the measured peaks and walls.

### 3.2 V2: exact file boundaries

**Fixtures and operations.** Four children. 128 MiB accepted: the V1 file, one-result manifest,
no findings. 128 MiB + 1 refused: the same bytes plus one byte, `size_bytes` 134,217,729 and a
deliberately wrong `sha256` of `"0" * 64`. 50 MiB CSV accepted: `metrics.csv` of exactly
52,428,800 bytes, a 13-byte `run_id,value` header, 873,812 ordinary rows of 60 bytes (11-byte
`run-000001,` prefix, 48-character decimal value, newline) and a 67-byte final row whose
55-character value holds seven extra bytes, so `13 + 873,812 * 60 + 67 = 52,428,800` and the
builder asserts that length. Both value widths parse, and one csv-cell result at row 1 sits under
`MAX_RECORD_BYTES`, `MAX_FIELD_BYTES`, `MAX_COLUMNS` (`src/runevidence/checks/csv.py:68-72`).
50 MiB + 1 refused: the same CSV plus one newline, 52,428,801 bytes, size and digest updated.

**Assertions.** Accepted files: no findings, snapshot `ok`, value verified. Refused files: exactly
one `locator-unreadable` with `was not read because the artifact exceeds 128 MiB` or `... exceeds 50
MiB` (`src/runevidence/checks/results.py:956`, `:966`). Over the cap both readers hash the whole file
and keep no bytes: the CSV pair uses the generic loop
(`src/runevidence/checks/files.py:1524-1531`, `data=None` at `:1540`) and TensorBoard the raised
reader (`:1570-1589`, `data=None` at `:1615`). The result is skipped before any parse
(`src/runevidence/checks/results.py:951-970`).

**Digest proof.** The 128 MiB + 1 child asserts one `hash-mismatch` (the wrong manifest digest) and
one `locator-unreadable`. After the peak read it calls the vector's own dispatch,
`_read_snapshot_parts(root, parts, cap=TENSORBOARD_MAX_FILE_BYTES, tensorboard_raised=True)`, with
`parts, _state = _targeted_parts(root, art.path)`: that reduces to `_parts_for` for a relative path
and keeps a containment refusal distinct (`src/runevidence/checks/files.py:419-430`), and `art.path`
is the relative path `_parts_for` requires. It reaches `_read_tensorboard_snapshot`
(`src/runevidence/checks/files.py:1550`, selected at `:1510-1511`). `tensorboard_raised` selects
the fstat-sized reader; the default `_read_snapshot(target, root)` would take the generic 50 MiB
loop and could pass while the reader skipped the byte. `_read_snapshot_parts` returns a
`SnapshotRead`: `read.state == "over-cap"`, `read.snapshot.data is None`,
`read.snapshot.size == 134_217_729`, and `read.snapshot.digest` equal to a fresh in-test
`hashlib.sha256` over the complete 134,217,729-byte file in 1 MiB chunks, an oracle independent of
the manifest and reader. The proof runs after the peak read, outside both the peak and operation
windows, and has no phase of its own: it rides the 30 s margin of `child_timeout_s` (§2.4), which
bounds the child far above one page-cache re-read plus two SHA-256 passes. A reader that stops at
128 MiB hashes 134,217,728 bytes and fails; the proof and vector share one read path, so any other
reader invalidates it. It is also the **sole** detector of a reader that omits bytes while keeping
the over-cap state: `hash-mismatch` fires whatever was hashed (`"0" * 64`), so the vector's own
assertion cannot see the missing bytes. A read that stops at exactly 128 MiB is another shape, and
no `at-cap` state exists: the raised reader returns `changed`, the shrink-race branch
(`src/runevidence/checks/files.py:1606-1608`). The generic loop returns `ok` at that explicit 128 MiB
cap, since the 134,217,728 bytes read equal the limit, while its default 50 MiB cap returns
`over-cap` for the same read (`:1545`); the label depends on the cap passed, not only on the bytes.
So the vector's over-cap assertion fails on the raised reader's `changed`, and a truncating generic
read at the raised cap is `ok`. Both truncations are refused; only the first needs the proof. The
50 MiB + 1 child updates size and digest, so it asserts one `locator-unreadable` and no
`hash-mismatch`.

### 3.3 V3: workspace scale

**Fixtures and operations.** V3-load and V3-members use a workspace with one real folder and one
minimal `runevidence.json` per member (`src/runevidence/workspace.py:441-448`) plus `rungraph.json`.
Each member manifest records one run, `run-<member id>`, so the load assertions can name it.
2,000 members run in CI; V3-load-cap runs 10,000 only with `RUNEVIDENCE_SCALE_WORKSPACE_FULL=1`,
same builder. The workspace fixture is keyed by member count, so a full run with that variable set
builds a distinct 10,000-member fixture and the 2,000-member vectors keep theirs; the mixed run is
therefore defined, not shared. Measured build: 0.2 s for 2,000 members and 0.9 s for 10,000, far
inside the 300 s `session_build_budget_s`. V3-doc-load and V3-claims use a 16,777,216-byte document
with 10,000 claims of about 1.6 KiB (ceiling 64 KiB, `src/runevidence/workspace.py:176-177`) and
one member, so the document cap (`src/runevidence/workspace.py:29`, enforced at `:428-429`) and
claim cap (`:31`) are at their limit. Operations: `load_workspace`, `run_member_checks`
(`src/runevidence/workspace_graph.py:597`), `load_workspace` over the document, and `build_graph`
(`src/runevidence/workspace_graph.py:117`) plus `run_member_checks` plus `claim_states` (`:405`).

**Prepare split.** V3-load and V3-doc-load resolve only the root in `prepare`, V3-members' `prepare`
calls `load_workspace`, and the folders and document are session fixtures (§2.2 step 9).

**Assertions.** No `WorkspaceError`; expected counts; §5 budgets; and for V3-load and V3-members at
2,000, plus V3-load-cap when opted in: `len(loaded.members) == expected`; no `item.error`; every
expected member id present with `manifest.runs[0].id == run-<member id>`. V3-members returns 2,000
reports; V3-claims returns 10,000 states. Without this a member whose manifest fails to parse stores
`item.error` (`src/runevidence/workspace.py:445-447`) and the load still succeeds.

**Why V3-members is small.** The 0.4 MiB is real, not a missing report: each `Report` holds a
manifest path and a findings list (`src/runevidence/checks/__init__.py:251-254`), and the minimal
member has no artifacts, so the lists are empty and the two 2,000-entry dictionaries hold about 0.2
KiB per member. The manifests were parsed in `prepare` and stay referenced, so re-reading them adds
only transient parse objects served from freed heap, the §2.5 lower bound. Repeats measured 0.39 to
0.40 MiB at 0.07 s, with 2.09 MiB RSS delta under `tracemalloc`. A member with artifacts or findings
would be larger; this vector asserts the workspace path, not a per-member budget.

**The 10,000-member cap is not exercised in CI.** V3-members loads 2,000 members, so the cap check
(`src/runevidence/workspace.py:246-250`) never fires. The refusal logic is covered cheaply in the
default suite: with `MAX_MEMBERS` monkeypatched to 2 (`src/runevidence/workspace.py:30`), a
two-member document passes validation and a three-member one is refused at validation, so no member
loads and the branch is still exercised. The message is formatted from the limit (`:246-250`), so
`at most 2 members are allowed` is this fixture's rendered text, and the test asserts that string for
`2` only, never a hard-coded cap. V3-load-cap, opt-in only, exercises the accept at 10,000, not
10,001; no CI vector claims the cap is validated.

### 3.4 V4: tag inventory over 10,000 rows and 128 MiB

**Fixture and operation.** The shared V1 event file. Rows are capped by `MAX_RESULTS`
(`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:126`, `:598`); the
operation is `TensorboardAdapter()._tag_inventory(root)`.

**Assertion and result.** `status == "ok"`, `event_files == 1`, exactly 10,000 rows (keyed by tag,
so duplicates are not a separate claim), rows equal all `[f"m{i:05d}".encode("ascii"), 1]` pairs for
`i` in `0..9999` (the adapter returns `bytes` tags, never `str`). The scan is single-pass with a
two-copy allocation (`src/runevidence/checks/files.py:1676-1705`), so the peak is about twice the
file. Measured 256.0 MiB, 6.2 s, 2.00x. `_tag_inventory` returns a raw dict and never calls
`adapter_tags.validate_envelope`/`inventory`, so the core `runevidence-adapter-tags-v1` envelope
(`src/runevidence/adapter_tags.py:33-38`) is **not measured here** and §4 marks it.

### 3.5 `db-query --limit` truncation

`query_sqlite` fetches `limit + 1` rows and reports `truncated`
(`src/runevidence/db_export.py:287`, `:293`, `:298`), but only the untruncated path is tested
(`tests/test_db_query.py:11-19`). One unmarked default-suite case exports the two-run example cache
and queries `select id from runs order by id` at limits 2 and 1, asserting
`["run-baseline", "run-tuned"]` with `truncated is False`, then `["run-baseline"]` with `True`, exit
0. Both sides of the fetch are exercised; no cap, parser or output change.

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

The §3.6 columns are prep/op/child seconds: V3-load 240/240/520, V3-members 300/60/400, V3-load-cap
600/2,700/3,340. `not measured` for V3-load-cap means no recorded number, not no assertion: it
checks the peak.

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

`.../runevidence_tensorboard/adapter.py` abbreviates the adapter package's `src/.../adapter.py`.

## 5. Budgets

### 5.1 Absolute peak

Every vector asserts `delta_mb <= 300` MiB, the delivered design budget
(`docs/tensorboard-locator-rfc.md:397-400`, `docs/csv-locator-slice-c-rfc.md:350-355`). V4's peak of
256.0 MiB is the largest, 44 MiB of headroom, and that margin holds only while V4's two 128 MiB
copies and Python 3.12 are fixed; a third copy or an interpreter change would breach it, which is
why F-S2 is recorded, not relied on.

### 5.2 Ratio

Where input dominates, each vector asserts `delta_mb <= 2.5 * input_mb`; the five ratios are 1.04
(V1-check), 1.00 (V1-adapter), 1.02 (V2-tb-accept), 2.00 (V2-csv-accept, 100.2/50) and 2.00 (V4,
256.0/128). At 128 MiB the bound is 320 MiB, so it never binds under 300 MiB; it bites only for
V2-csv, where 2.5x of 50 MiB is 125 MiB. V2-csv-refuse buffers to the cap, about 52 MiB, and
V2-tb-refuse streams at 1.8 MiB; both assert only the 300 MiB bound, since the cap sets their peak.

### 5.3 Wall time

`seconds` covers only the measured callable. Bounds: 60 s for file vectors, 240 s for the
2,000-member load (78.3 s local, 3.07x) and 60 s for other workspace operations. V3-load-cap
asserts no wall. **Every wall bound here is advisory** until the first CI wall times are recorded:
guards on one Linux host; CI's image, filesystem and load may move them. Peak budgets ignore CI timing.

### 5.4 What a threshold is, and when walls are comparable

Each number is a regression guard for this code on Linux, well above the measured value; a breach
means "investigate". `VmHWM` moves in whole pages and cannot attribute memory to a line of code.

The page and report record, before any cross-run wall comparison: runner image (`ubuntu-24.04` at
measurement), CPython 3.12 patch, pytest, pydantic and adapter dependency versions, `nproc`,
`MemTotal`, kernel, temporary-filesystem type (`tmpfs`, `ext4`, `overlay`) and effective
`RLIMIT_AS`. Walls are comparable only when these match; any move requires re-measuring, because
F-S1's 78.3 s depends on the filesystem and is dominated by `resolve()` syscalls.

### 5.5 Recorded observations (none breach a budget, none fixed here)

- **F-S1, quadratic member load.** `_resolve_members` compares every member with every other
  (`src/runevidence/workspace.py:410-417`): 4.9 s at 500, 19.4 s at 1,000, 78.3 s at 2,000, about 4x
  per doubling. A quadratic extrapolation from those points puts 10,000 at roughly 33 minutes:
  arithmetic, not a measured 10,000-member run, and it must not be cited as one.
- **F-S2, two-copy reads.** `_read_scan_parts` is a single-pass read with a two-copy allocation, a
  `bytearray` then `bytes(buffer)` (`src/runevidence/checks/files.py:1676-1705`); the default
  snapshot read does the same (`:1540`). V4 measures 2.00x at 256.0 MiB on the 128 MiB cap file;
  V2-csv measures 2.00x at 100.2 MiB on its 50 MiB file.
- **F-S3, CSV snapshot copy.** `check_targeted_results` copies a non-`bytes` snapshot before the
  CSV profile (`src/runevidence/checks/results.py:1262`); V2-csv passes `bytes`, so it does not
  fire, and a type change would add a third copy the ratio would catch.
- **F-S4, conformance gap.** Recorded in §2.1: the delivered numbers are not comparable to each
  other or this harness, and no delivered threshold changes.

## 6. CI placement and developer workflow

### 6.1 Marker and the default suite

The measurement module **and** the harness-contract tests carry `@pytest.mark.scale`: the eleven
measured nodes, V3-load-cap, the reset-proof self-test and the contract checks, which need Linux
`/proc`. The `db-query` truncation test and the tightened-limit member cap case are deliberately
unmarked and stay in the default suite. `pyproject.toml` registers the marker and adds
`-m "not scale"` to `addopts` beside the existing `-ra` (`pyproject.toml:55-59`), so the default run
collects the unmarked cases and never the measurement nodes; the scale job passes `-m scale`
explicitly, overriding that default, and stays advisory. No existing test is removed,
reclassified or marked, including the delivered 300 MB tests
(`tests/test_tensorboard_events.py:1223-1244`, `tests/test_tensorboard_tensors.py:274-300`), and
`--collect-only` checks both directions.

### 6.2 The dedicated job

One job in `.github/workflows/ci.yml`, beside the advisory jobs (`:93-97`, `:429-435`): `scale
memory (advisory)`, `ubuntu-latest`, `timeout-minutes: 80`, Python 3.12, the test job's install
(`:67-75`, core then the adapter packages; `:77` is the `Show dependency versions` step),
`RUNEVIDENCE_SCALE_REQUIRED: "1"` and one step
`python -m pytest -m scale -q`, named like `packaging (advisory)`. It runs no existing test and is
not added to the `test` matrix (`:28-91`). The `ubuntu-latest` pin is what guarantees `/proc`; on a
non-Linux image the guard would skip every vector before the exit-77 path, so the pin, not
`RUNEVIDENCE_SCALE_REQUIRED=1` (which only turns an unavailable `/proc` into a failure), is what
keeps a green job meaningful. `test_v3_load_cap` self-skips unless
`RUNEVIDENCE_SCALE_WORKSPACE_FULL=1`, and that skip is not the exit-77 `/proc` path.

The job timeout is a backstop above a budget sum, not a wall-clock bound: `subprocess.run` starts
its timeout only after `Popen` returns, so process creation is charged per vector, outside every
child allowance. The eleven CI child allowances sum to 3,350 s; the reset-proof child adds 120 s and
the combined session build 300 s, so child and session-build allowances sum to 3,770 s of the
4,800 s timeout. That sum excludes the short §9.2 contract checks and session teardown; process
creation, pytest collection, setup, the oracle and those teardowns draw on the remaining 1,030 s.
No build is counted twice: the launch timeout shrinks by the build already spent, and each budget
contains its own build (§2.4). Only a build that overruns its budget, or a child that survives the
kill, can exhaust the spare before the job timeout; that timeout cannot attribute the survivor to a
vector.

### 6.3 Local reproduction

```
python -m pytest -m scale -q
RUNEVIDENCE_SCALE_WORKSPACE_FULL=1 python -m pytest -m scale -q -k v3_load_cap
```

`test_v3_load_cap` is the node for V3-load-cap. It prints the cap-sized wall locally only and checks
only its peak and load evidence, never a wall bound; without `/proc/self/clear_refs` every vector
skips with the harness reason, which is why the job sets `RUNEVIDENCE_SCALE_REQUIRED=1`.

## 7. Docs, counts and public claims

### 7.1 The measurement page

New `docs/scale-measurement.md`: the method, the `clear_refs` reset and its proof (self-test,
per-vector gap and the mutation it kills), the lower-bound caveat, the deadlines and session-build
split, the four families, the budget table, the Linux-only limit (`/proc`, `clear_refs`), the §5.4
environment record, the §6.3 commands, the tightened-limit case and the §4 matrix, including that
the core `adapter_tags` envelope is not measured. It cites `docs/tensorboard-locator-rfc.md:397-400`
and `docs/csv-locator-slice-c-rfc.md:350-355`.

### 7.2 Qualification counts

`docs/qualification.md:42-43` is updated to measured totals. The F4 row (`docs/qualification.md:38`,
`docs/product-completion.md:129`) gains the vectors as **advisory** evidence: a bullet names the
harness, families, peaks and advisory job; the evidence cell names `tests/test_scale_memory.py`,
`docs/scale-measurement.md`, the 300 MiB / 2.5x bounds and separate suite counts.

### 7.3 Public claims

The page claims only what the vectors assert: on Linux, for these four families, peak additional
resident memory stays under 300 MiB and, where input dominates, under 2.5 times the input. It makes
no claim about 10,000-member wall time, none for macOS or Windows, no general memory profile and no
throughput claim. `docs/platform.md:54-57` gains one sentence pointing at the page.

## 8. Per-module admission checklist

- **Production code: none.** No change to `src/` or `packages/*/src/`; every cap and text in §4
  stays byte-identical, with no schema, locator, finding text, exit code or adapter behavior change.
- `tests/scale_harness.py` and `tests/scale_vectors.py` (new): reset, proof, baseline, peak, JSON
  protocol, the `--prepare-deadline` deadline, the session-build budget, the deadlines
  (`child_timeout = prepare_deadline - now + 10 + op + 30`, at launch), session fixtures, child
  runner, skip reason, builders and one `prepare` per vector.
- `tests/test_scale_memory.py` (new): the eleven vectors, V3-load-cap, reset proof, contract
  checks, `pytest.mark.scale`, Linux guard and budgets.
- `tests/test_db_query.py` (edit, unmarked): limits 2 and 1. `tests/test_workspace.py` (edit,
  unmarked): the tightened-limit member cap case (`MAX_MEMBERS = 2`, document refused).
- `pyproject.toml` and `.github/workflows/ci.yml` (edits): marker, the `addopts` `-m "not scale"`
  exclusion that §10 adopts, and the advisory job.
- `docs/scale-measurement.md` (new); `docs/qualification.md`, `docs/platform.md` and
  `docs/product-completion.md` (edits).

## 9. Verification plan

1. **Reset proof.** The self-test runs in a fresh child under a 120 s deadline, maps 64 MiB
   anonymously, touches every page, unmaps, and asserts the `>= 60` MiB stale gap before the reset,
   then the `<= 512` KiB post-reset agreement; a simulated stale counter fails, a missing `/proc`
   exits 77.
2. **Harness contract.** JSON keys; `baseline_kb` is post-reset `VmHWM`; `seconds` excludes
   `prepare`; the child arms its timer from `argv` after only `sys`, `time` and `signal`, fails at
   once on a non-positive remainder, and a `SIGALRM` expiry reports `prepare-deadline`; it disarms
   when `prepare` returns, then re-checks the deadline before recording or resetting, and a build
   past the deadline launches nothing; each deadline fires on its own phase; `child_timeout_s`
   shrinks when launch is delayed; the session build is post-checked against the combined
   `session_build_budget_s`.
3. **Fixture exactness.** Event file exactly 134,217,728 bytes and the +1 exactly 134,217,729; CSV
   exactly 52,428,800 and 52,428,801 bytes; CRCs valid; 10,000 scalars; padding at most 16 MiB; the
   event file is built once per session.
4. **V1, V2, V4.** States, counts, refusal texts, budgets; the TensorBoard-reader digest equals the
   in-test file SHA-256; wrong digest yields `hash-mismatch`; V4 asserts all pairs, one event file.
5. **V3.** Exact member count, no `item.error`, each member with its run id, 2,000 reports, 10,000
   claim states, the §5 budgets; V3-load-cap adds the peak. The tightened-limit case loads a
   two-member document and refuses a three-member one at validation under `MAX_MEMBERS = 2`, the
   only CI check of the cap branch.
6. **Collection and regression.** `--collect-only` shows `db-query` and the cap case collected and
   measurement nodes excluded; `-m scale` selects exactly them; `--strict-markers` passes; delivered
   300 MB tests pass; docs-contract test and §7.3 read-through pass.
7. **Mutation probes.** Remove the helper's `clear_refs` write (the self-test's post-reset
   agreement `abs(VmHWM - VmRSS) <= 512` KiB fails, not its `>= 60` MiB stale gap); stop the
   over-cap read at 128 MiB (digest proof fails); drop the digest comparison (control loses
   `hash-mismatch`); break `db-query` slicing; drop the cap branch.

## 10. Decision

1. **The measurement contract in §2-§7 is adopted:** one Linux `clear_refs` child per vector; peak
   additional resident memory from a proven reset as the claim, every wall advisory; the four vector
   families with the §3.6 and §5 budgets; one advisory `scale` job that fails on an unavailable
   `/proc`; `@pytest.mark.scale` as the only default-suite exclusion, `addopts` too.

The change is tests, CI and docs only. It alters no production code, cap, finding text, exit code,
schema or adapter behavior, and a budget breach is recorded, never fixed here.

## 11. Non-goals

- Fixing F-S1 to F-S4, or changing any cap, threshold, message or exit code; measuring any cap
  outside §4, including the relationship, refs, scan, directory and remaining inventory caps and
  the core `adapter-tags` envelope.
- Non-Linux measurement, RSS of the pytest process, CPU time, throughput, allocator profiling.
- Porting or deleting the delivered 16 MiB VmHWM tests and the 100/129/51/60 MiB fixtures; a later
  slice may migrate them and nothing is retired here.
- A public memory, performance or platform guarantee, a hardware profile, or a release.
