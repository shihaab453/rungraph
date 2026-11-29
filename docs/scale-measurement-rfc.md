# Scale and memory measurement near the 10,000-result, 128 MiB and workspace limits (design RFC v0.1)

Status: **DESIGN PROPOSAL. TESTS, CI AND DOCS ONLY. NOTHING IMPLEMENTED BY THIS DOCUMENT.**

This slice adds one Linux measurement harness, four measured vector families, one CI job and the
documentation that states what they assert. It changes no production code, cap, finding text, exit
code, schema or adapter behavior. A budget breach becomes a recorded observation, never a fix.

## 0. Changes in this version

v0.1 defines one harness contract (§2); four vector families with fixture builders, one measured
operation each, and budgets (§3, §5); a limit-to-vector coverage matrix (§4); one `scale` marker,
one Linux 3.12 advisory job with a 20-minute timeout, and a local command (§6); a measurement page
and qualification-count updates with a limit on public claims (§7); and a test-only
`db-query --limit` truncation check (§3.5).

The design deliberately does not measure the 10,000-member load in CI (§3.3, §5.5): the delivered
nested-member containment check (`src/runevidence/workspace.py:410-417`) is quadratic in the member
count, and three measured points put a cap-sized load at roughly 33 minutes. The cap-sized load
runs on demand, while a 2,000-member load runs in CI as the regression guard.

## 1. Problem and scope

### 1.1 What is asserted today

- **300 MB, only at 16 MiB.** `tests/test_tensorboard_events.py:1223-1244` runs two 16 MiB summary
  vectors that assert `delta_mb <= 300`; `tests/test_tensorboard_tensors.py:274-300` does the same
  for a 16 MiB tensor-span vector.
- **Boundaries without memory.** Exactly 10,000 TensorBoard results are accepted and 10,001
  refused (`tests/test_locator_tensorboard.py:536-550`); the csv-cell pair is the same
  (`tests/test_csv_checker.py:394-424`); the adapter has its own
  (`packages/runevidence-tensorboard/tests/test_tensorboard_adapter.py:647-658`).
- **File caps partly.** A 100 MiB artifact uses 128 MiB for TensorBoard and 50 MiB for csv-cell
  (`tests/test_locator_tensorboard.py:690-719`); 129 MiB is refused after hashing
  (`:712-723`); a 51 MiB CSV is refused before parsing (`tests/test_csv_profile.py:412-420`); a
  60 MiB JSONL artifact is hashed and its locator refused (`tests/test_locator_snapshot.py:159-171`).
  The exact 128 MiB and 50 MiB accept cases are absent.
- **`tracemalloc` budgets elsewhere.** The JSONL line reader stays under 6 MiB traced
  (`tests/test_locator_profiles.py:87-106`), the graph depth under 30 MB
  (`tests/test_graph_depth.py:80-89`), and Hydra and MLflow have their own budgets.

### 1.2 What is not measured

No vector combines the two independent caps, 10,000 eligible results and a 128 MiB artifact, and
none measures the exact cap byte, a workspace at its document, member or claim limits, or the
tag-inventory scan and its two-pass copy. The two VmHWM scripts also disagree on a baseline (§2.1).

Measured here: peak resident memory and wall time of one operation per child, on Linux, at and one
byte over the artifact caps, at the per-manifest and workspace caps, and at the tag inventory caps
one 128 MiB file can reach. Not measured: the caps §4 marks uncovered, pytest's own RSS, virtual
memory, CPU time, other filesystems and other platforms.

## 2. Measurement model

### 2.1 The mixed-baseline flaw

The two delivered VmHWM scripts do not measure the same quantity:

- `tests/test_tensorboard_events.py:1167-1173` reads `VmRSS` as the baseline and `VmHWM` as the
  peak. `VmHWM` is a lifetime high-water mark, so the delta is the lifetime peak minus the current
  RSS and a spike anywhere before the baseline is attributed to the operation.
- `tests/test_tensorboard_tensors.py:256-269` reads `VmHWM` for both sides. The 16 MiB input is
  read into `data` at line 260, before the baseline, so the input is excluded while any second copy
  the reader makes is included: additional working set, not footprint.
- Neither writes `/proc/self/clear_refs`. A single `5` there sets the peak counter to the current
  RSS, the only way to make a peak reading attributable to one operation.

The scripts also run in different processes with different definitions, so their numbers are not
comparable to each other or to a future vector.

### 2.2 The harness contract

The harness is `tests/scale_harness.py`, with fixtures and operations in `tests/scale_vectors.py`
and vectors in `tests/test_scale_memory.py`:

1. **Fresh child per vector.** The parent runs `sys.executable -c <child>` with `cwd=REPO` and
   `PYTHONPATH` set to `src`, `packages/runevidence-tensorboard/src` and `tests`. No vector shares
   a process with another vector or with pytest.
2. **Fixture first.** The parent writes every fixture byte, every manifest and a `spec.json`
   before the child starts. Nothing in the fixture is created after the reset.
3. **Prepare, then reset.** The child calls `scale_vectors.prepare(spec)`, which performs every
   non-measured load (`load_manifest`, or `load_workspace` for the member-check and claim vectors)
   and returns a zero-argument callable. Fixtures stay referenced until after the peak read.
4. **Reset and proof.** The child writes `b"5\n"` to `/proc/self/clear_refs`, then reads `VmRSS` and
   `VmHWM`. If `VmHWM - VmRSS` exceeds 1,024 kB, the kernel did not reset the counter and the child
   exits 77 with `clear_refs did not reset VmHWM`, so a measured peak cannot pass as a lifetime one.
5. **One operation.** The child calls the prepared callable exactly once. Nothing else runs in the
   measured window: no fixture construction, no assertion, no output formatting.
6. **Peak, report and units.** The child reads `VmHWM` again and writes one JSON object to the path
   in `argv[1]`: `delta_mb`, `seconds`, `baseline_kb`, `peak_kb`, `reset_gap_kb`, `nproc`,
   `mem_total_kb`, `python`, `kernel` and the operation's `outcome`. `delta_mb` is
   `(peak_kb - baseline_kb) / 1024.0`, the arithmetic the delivered tests use
   (`tests/test_tensorboard_events.py:1179`); the field says MB, the unit is MiB.
7. **Guards.** The child runs under `resource.setrlimit(RLIMIT_AS, 2_500_000 * 1024)`, the delivered
   ceiling (`tests/test_tensorboard_events.py:1189-1193`), and under a per-vector
   `subprocess.run(timeout=...)`. A timeout or a kill is a failure, never a skip.
8. **Parent checks.** Exit 0, `delta_mb >= 0`, the expected `outcome`, and the budget. A negative
   delta means fixture pages were freed during the operation, which is a harness error and fails.
   Exit 77 becomes `pytest.skip(reason)` locally and a failure when `RUNEV_SCALE_REQUIRED=1`; any
   other exit fails with the child's stderr.

### 2.3 Why this removes the flaw

Both numbers come from the same counter after the kernel set it to the current resident set, and
one operation is the only thing that can raise it. Fixture construction is excluded because
`prepare` finishes before the reset and is retained so its pages cannot be freed inside the window.
The reset-gap check turns a non-resetting kernel into an explicit refusal, and the report carries
the host, so a breach reads as a host fact.

### 2.4 Unavailable measurements

If `/proc/self/status`, `/proc/self/clear_refs` or `VmRSS`/`VmHWM` is unavailable, the child writes
`{"unavailable": "<reason>"}` and exits 77, and the test skips with that reason. The harness never
falls back to a lifetime VmHWM baseline; on a non-Linux host the vector skips with
`VmHWM and clear_refs are Linux-only`.

## 3. Vectors

Every vector has one fixture builder, one measured operation and one budget. Numbers come from one
Linux host with CPython 3.12, to show the fixtures and budgets are real.

### 3.1 V1: combined worst case

**Fixture.** Schema 0.5, one artifact `events.tfevents.probe` of exactly 134,217,728 bytes, and
10,000 supported scalar results, tags `m00000` to `m09999` at steps 0 to 9999. A valid TFRecord
stream: 10,000 one-entry scalar events, then padding summaries of exactly 16 MiB each, the cap the
reader accepts (`src/runevidence/tensorboard_events.py:57`; inclusive boundary at
`tests/test_tensorboard_events.py:1099-1105`), then a final record whose payload is solved to land
on the exact size. Both caps are active: 10,000 results (`src/runevidence/checks/__init__.py:60`)
and 128 MiB (`src/runevidence/checks/files.py:314`), selected by
`src/runevidence/checks/__init__.py:204-247`.

**Operations and assertions.** V1-checker is `run_checks(loaded)`, with `load_manifest` in
`prepare`, zero findings, so all 10,000 values verify against an accepted snapshot. V1-adapter is
`TensorboardAdapter().extract(root, discover(root), ...)`, the whole ingest including discovery,
10,000 results, no `AdapterError`.
Measured: checker 132.8 MiB, 6.9 s; adapter 127.9 MiB, 6.6 s; fixture build 30.5 s.

### 3.2 V2: exact file boundaries

**Fixtures and operations.** Four children. 128 MiB accepted: the V1 file with a manifest of one
result. 128 MiB + 1 refused: the same bytes plus one appended byte, digest updated; over the cap it
is stream-hashed and never parsed (`src/runevidence/checks/files.py:1566-1569`, `:1605-1609`), so
the appended byte cannot change the asserted state. 50 MiB CSV accepted: `metrics.csv` of exactly
52,428,800 bytes, two columns, 873,813 data rows, one csv-cell result at row 1, under every
structural cap (`src/runevidence/checks/csv.py:68-72`). 50 MiB + 1 refused: the same CSV plus one
newline.

**Assertions.** Accepted files: no findings, so the snapshot state is `ok` and the value verified.
Refused files: exactly one `locator-unreadable` with the delivered `... exceeds 128 MiB ...` or
`... exceeds 50 MiB ...` text (`src/runevidence/checks/files.py:314`,
`src/runevidence/checks/results.py:78`). The 128 MiB + 1 vector records a deliberately wrong digest
and also asserts `hash-mismatch`, proving the over-cap file was still hashed, as the delivered
129 MiB test does (`tests/test_locator_tensorboard.py:712-723`). Measured: 128 MiB accept 130.0 MiB,
6.4 s; 128 MiB + 1 refusal 1.8 MiB, 0.1 s; 50 MiB accept 100.2 MiB, 0.6 s; 50 MiB + 1 refusal
51.9 MiB, 0.1 s.

### 3.3 V3: workspace scale

**Fixtures and operations.** V3-load and V3-members use a temporary workspace with one real folder
and one minimal `runevidence.json` per member (`src/runevidence/workspace.py:441-448`) plus a
`rungraph.json` listing every member. 2,000 members run in CI; 10,000 run only when
`RUNEV_SCALE_WORKSPACE_FULL=1`, using the same builder. V3-doc-load and V3-claims use a document of
exactly 16,777,216 bytes with 10,000 claims of about 1.6 KiB each (ceiling 64 KiB,
`src/runevidence/workspace.py:176-177`) and one real member, so the document cap
(`src/runevidence/workspace.py:29`, enforced at `:428-429`) and the claim cap (`:31`) are at their
limit. The operations are `load_workspace`, `run_member_checks`
(`src/runevidence/workspace_graph.py:597`), `load_workspace` over the document, and `build_graph`
plus `run_member_checks` plus `claim_states` (`src/runevidence/workspace_graph.py:405`). The first
two each pay the member load in `prepare`, because each gets a fresh child.

**Assertions.** No `WorkspaceError`, the expected member, report and claim counts, and the §5
budgets. V3-members at 2,000 returns 2,000 reports; V3-claims returns 10,000 claim states. The
cap-sized load asserts only the peak budget and records its wall time. Measured: load at 2,000
3.8 MiB, 79.4 s; member checks 0.1 MiB, 0.1 s; document load 59.0 MiB, 0.1 s; claim pass 1.9 MiB,
0.1 s. Load at 500, 1,000 and 2,000 took 4.9 s, 20.2 s and 79.4 s, the law in §5.5.

### 3.4 V4: tag inventory over 10,000 rows and 128 MiB

**Fixture and operation.** The V1 event file, unchanged. The row cap is `MAX_RESULTS` at
`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:126` and `:598`; the
operation is `TensorboardAdapter()._tag_inventory(root)`, the whole read-only scan.

**Assertion and result.** `status == "ok"`, 10,000 rows, the budget, no fix. The scan reads the
whole file into a `bytearray` and converts it to `bytes`
(`src/runevidence/checks/files.py:1676-1705`), so the peak is about twice the file. Measured
256.0 MiB, 6.2 s, 10,000 rows: 2.00x the input, 44 MiB under the 300 MiB guard.

### 3.5 `db-query --limit` truncation

`query_sqlite` fetches `limit + 1` rows and reports `truncated`
(`src/runevidence/db_export.py:287`, `:293`, `:298`), but only the untruncated path is tested
(`tests/test_db_query.py:11-19`). One test-only case is added: export the example cache, query
`select id from runs order by id` with the limit equal to the row count and with one less, so the
`limit + 1` fetch is exercised on both sides, and assert `rows` is exactly the limit, `truncated`
is `False` then `True`, exit 0. No cap, parser or output changes.

### 3.6 Vector table, with budgets

| Vector | Fixture | Operation | Peak (MiB) | Wall (s) | Peak bound | Wall bound |
| --- | --- | --- | --- | --- | --- | --- |
| V1-check | 128 MiB event file, 10,000 results | `run_checks` | 132.8 | 6.9 | 300 MiB, 2.5x | 60 s |
| V1-adapter | same file | `TensorboardAdapter.extract` | 127.9 | 6.6 | 300 MiB, 2.5x | 60 s |
| V2-tb-accept | 128 MiB event file, one result | `run_checks` | 130.0 | 6.4 | 300 MiB, 2.5x | 60 s |
| V2-tb-refuse | 128 MiB + 1, wrong digest | `run_checks` | 1.8 | 0.1 | 300 MiB | 60 s |
| V2-csv-accept | 50 MiB CSV, one cell | `run_checks` | 100.2 | 0.6 | 300 MiB, 2.5x | 60 s |
| V2-csv-refuse | 50 MiB + 1 CSV | `run_checks` | 51.9 | 0.1 | 300 MiB | 60 s |
| V3-load | 2,000 real members | `load_workspace` | 3.8 | 79.4 | 300 MiB | 240 s |
| V3-members | 2,000 real members | `run_member_checks` | 0.1 | 0.1 | 300 MiB | 60 s |
| V3-doc-load | 16 MiB document, 10,000 claims | `load_workspace` | 59.0 | 0.1 | 300 MiB | 60 s |
| V3-claims | same document | graph, checks, claims | 1.9 | 0.1 | 300 MiB | 60 s |
| V4 | 128 MiB, 10,000 tags | `_tag_inventory` | 256.0 | 6.2 | 300 MiB, 2.5x | 60 s |

## 4. Limit-to-vector coverage matrix

Every cap in this slice's scope, its anchor, and whether a vector measures it:

| Limit (value) | Anchor | Vector | Status |
| --- | --- | --- | --- |
| TensorBoard snapshot (128 MiB) | `src/runevidence/checks/files.py:314` | V1, V2-tb | measured at cap and +1 |
| Default snapshot (50 MiB) | `src/runevidence/locator_profiles.py:15`, `src/runevidence/checks/results.py:78` | V2-csv | measured at cap and +1 |
| TensorBoard results (10,000) | `src/runevidence/checks/__init__.py:60` | V1 | measured at cap with a 128 MiB file |
| TensorBoard tag metadata (16 MiB) | `src/runevidence/checks/__init__.py:61` | none | not measured; 4,096-entry boundary only |
| csv-cell results and header (10,000, 16 MiB) | `src/runevidence/checks/__init__.py:54-55` | none | not measured; boundary only |
| CSV record, columns, rows, cells (1 MiB, 1,024, 1,000,000, 10,000,000) | `src/runevidence/checks/csv.py:68-72` | V2-csv | structurally satisfied, not each measured |
| Merged summary (16 MiB) | `src/runevidence/tensorboard_events.py:57` | V1 fixture | used at cap; boundary pinned elsewhere |
| Adapter results (10,000) | `.../runevidence_tensorboard/adapter.py:126` | V1-adapter | measured |
| Adapter retained tag bytes (16 MiB) | `.../runevidence_tensorboard/adapter.py:127` | none | not measured |
| Inventory rows (10,000) | `.../runevidence_tensorboard/adapter.py:126`, `:598` | V4 | measured at cap |
| Inventory files, total read, entries, scanned and retained bytes (1,024, 512 MiB, 2,000,000, 64 MiB, 16 MiB) | `.../runevidence_tensorboard/adapter.py:133-137` | none | not measured |
| Inventory envelope (10,000 rows, 16 MiB distinct) | `src/runevidence/adapter_tags.py:33-38` | V4 (rows only) | rows measured; bytes not |
| Workspace document (16 MiB) | `src/runevidence/workspace.py:29` | V3-doc-load | measured at cap |
| Workspace members (10,000) | `src/runevidence/workspace.py:30` | V3-load, V3-load-cap | 2,000 in CI, 10,000 on demand |
| Workspace claims (10,000) | `src/runevidence/workspace.py:31` | V3-claims | measured at cap |
| Workspace relationships, refs (10,000, 1,024) | `src/runevidence/workspace.py:32-33` | none | not measured |
| Scan depth, folders, files (64, 10,000, 1,000,000) | `src/runevidence/checks/files.py:62-64` | none | not measured |
| Directory file, total, members (256 MiB, 1 GiB, 10,000) | `src/runevidence/directory_hashing.py:66-75` | none | not measured |

`.../runevidence_tensorboard/adapter.py` abbreviates
`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py`. Closing the uncovered
limits is a later slice, and this document does not widen to them.

## 5. Budgets

### 5.1 Absolute peak

Every vector asserts `delta_mb <= 300` MiB, the delivered design budget
(`docs/tensorboard-locator-rfc.md:397-400`, `docs/csv-locator-slice-c-rfc.md:350-355`), for
file-backed and workspace vectors alike. The largest measured peak is 256.0 MiB (V4), leaving
44 MiB of headroom; every vector passes without a code change.

### 5.2 Ratio

Where the input file dominates (V1, both V2 accept vectors, V4), each vector also asserts
`delta_mb <= 2.5 * input_mb`; measured ratios are 1.04, 1.02, 2.00 and 2.00. Refusals and V3 have
no ratio: their peaks are O(1) or unrelated to a file. The ratio catches a copy the 300 MiB budget
alone would absorb.

### 5.3 Wall time

`seconds` covers exactly the measured callable, so fixture construction never hides inside an
operation and has its own 180 s guard against a quadratic builder. The bound is 60 s for every
file-reading vector, 240 s for the 2,000-member load (measured 79.4 s) and 60 s for the other
workspace operations; the 10,000-member load has none (§5.5).

### 5.4 What a threshold is

Each number is a regression guard for this code on Linux, not a claim about slower CI hardware and
not a supported memory profile. A guard sits well above the measured value so host variance does
not flake it, and a breach means "investigate", not "the host is wrong". `VmHWM` moves in whole
pages; a vector cannot attribute memory to a line of code.

### 5.5 Recorded observations (none breach a budget, none is fixed here)

- **F-S1, quadratic member load.** `_resolve_members` compares every member with every other to
  refuse nesting (`src/runevidence/workspace.py:410-417`), n squared `resolve()` calls. Measured
  4.9 s at 500 members, 20.2 s at 1,000 and 79.4 s at 2,000, about 4x per doubling; the 10,000 cap
  is therefore roughly 33 minutes, which is why §3.3 runs 2,000 in CI and 10,000 on demand.
- **F-S2, two-copy reads.** `_read_scan_parts` builds a `bytearray` and returns `bytes(buffer)`
  (`src/runevidence/checks/files.py:1676-1705`), and the default snapshot read does the same
  (`:1540`). Both peak at about twice the file: V4 and V2-csv each measured 2.00x, which is
  256 MiB against the 300 MiB guard at the 128 MiB cap.
- **F-S3, CSV snapshot copy.** `check_targeted_results` copies a non-`bytes` snapshot before the
  CSV profile (`src/runevidence/checks/results.py:1262`). V2-csv passes `bytes`, so it does not
  fire; a type change would add a third copy the ratio would catch.
- **F-S4, incomparable delivered numbers.** The two 16 MiB vectors measure different quantities
  from each other (§2.1) and from this harness; no delivered threshold or number changes.

## 6. CI placement and developer workflow

### 6.1 Marker and the default suite

Every new test carries `@pytest.mark.scale`. `pyproject.toml` registers the marker and adds
`-m "not scale"` to `addopts` (`pyproject.toml:55-59`), so the default `python -m pytest` never
collects them. This excludes only tests carrying the new marker: no existing test is removed,
reclassified, renamed or marked, including the delivered 300 MB tests
(`tests/test_tensorboard_events.py:1223-1244`, `tests/test_tensorboard_tensors.py:274-300`), which
keep running in the default job. `--collect-only` is checked in both directions; if the override
does not hold, the new module uses an environment-gated skip instead.

### 6.2 The dedicated job

One job is added to `.github/workflows/ci.yml`, next to the advisory jobs (`:93-97`, `:429-435`):
`scale memory (advisory, Linux 3.12)`, `ubuntu-latest`, `timeout-minutes: 20`, Python 3.12, the
same install as the test job (`:67-75`), `RUNEV_SCALE_REQUIRED: "1"`, and one step,
`python -m pytest -m scale -q`. It runs only `-m scale`, so it runs no existing test and
reclassifies none, and it is not added to the `test` matrix (`:28-91`), whose 10-minute timeout is
untouched. `RUNEV_SCALE_REQUIRED=1` turns an unavailable `/proc` into a failure, so the job cannot
be green with nothing measured.

The job is advisory: required contexts are a repository ruleset setting outside this slice, and a
host-memory assertion is noisier than a functional test. It follows the `(advisory)` naming of the
packaging and wheel-smoke jobs (`:93-96`, `:429-435`); promotion is a separate decision.

### 6.3 Local reproduction

```
python -m pytest -m scale -q
RUNEV_SCALE_WORKSPACE_FULL=1 python -m pytest -m scale -q -k workspace_cap
```

The `workspace_cap` node prints the cap-sized wall time and asserts only its peak. Without
`/proc/self/clear_refs` every vector skips with the harness reason and the command is green with
skips, which is why the job sets `RUNEV_SCALE_REQUIRED=1`.

## 7. Docs, counts and public claims

### 7.1 The measurement page

A new `docs/scale-measurement.md` states the method and why `clear_refs` is required, the four
vector families and their fixtures, the budget table with the measured values, the Linux-only
platform limit (`/proc` and `clear_refs`; Windows and macOS skip), the commands from §6.3, and the
coverage matrix from §4 including what is not measured. It cites
`docs/tensorboard-locator-rfc.md:397-400` and `docs/csv-locator-slice-c-rfc.md:350-355` as the
method's origin.

### 7.2 Qualification counts

`docs/qualification.md:42-43` records the full-suite totals and is updated to the measured
post-change numbers, not a predicted count. The F4 row (`docs/qualification.md:38`,
`docs/product-completion.md:129`) gains the vectors as evidence, and one new bullet names the
harness, the families, the peaks and the advisory Linux job. Default-suite counts stay separate
from `-m scale` counts; the new tests are not added to the default total.

### 7.3 Public claims

The page claims only what the vectors assert: on Linux, for these four fixture families, peak
additional resident memory stays under 300 MiB and, where the input dominates, under 2.5 times the
input. It makes no claim about the 10,000-member load finishing in any wall time, none for macOS or
Windows, no general "memory profile" and no throughput claim. `docs/platform.md:54-57` gains one
sentence pointing at the page.

## 8. Per-module admission checklist

- **Production code: none.** No change to `src/` or `packages/*/src/`; every cap and text in §4
  stays byte-identical. No schema, locator, finding text, exit code or adapter behavior change.
- `tests/scale_harness.py` and `tests/scale_vectors.py` (new): reset, baseline, peak, JSON protocol,
  child runner, skip reason; the exact-size event builder, the CSV and workspace builders, and one
  `prepare` per vector. No assertions.
- `tests/test_scale_memory.py` (new): the eleven vectors and the opt-in cap load,
  `pytest.mark.scale`, the Linux guard and budgets.
- `tests/test_db_query.py` (edit): the `limit` and `limit - 1` truncation case.
- `pyproject.toml` and `.github/workflows/ci.yml` (edits): the `scale` marker, the `addopts`
  exclusion, and one advisory job with a 20-minute timeout.
- `docs/scale-measurement.md` (new), `docs/qualification.md` and `docs/platform.md` (edits).

## 9. Verification plan

1. **Harness contract.** Prove the reset-gap check rejects a simulated stale counter and a missing
   `/proc` path yields exit 77; assert the JSON keys and that `seconds` excludes `prepare`.
2. **Fixture exactness.** The event file is exactly 134,217,728 bytes, every record CRC is valid,
   the reader yields exactly 10,000 scalars, and each padding summary is at most 16 MiB.
3. **V1, V2, V4.** The states, counts and exact refusal texts in §3, plus the §5 budgets.
4. **V3.** 2,000 reports, 10,000 claim states, no `WorkspaceError`, the §5 budgets; the opt-in
   vector runs only with the environment variable and asserts the peak.
5. **Collection, marker and regression.** `--collect-only` proves the default suite excludes the new
   nodes and `-m scale` selects exactly them; `--strict-markers` passes; the default suite on 3.12
   is unchanged in count except the one `db-query` test, and the delivered 300 MB tests still pass.
6. **Docs.** Link check, docs-contract test, and a read-through that the page matches the vector
   table and no claim exceeds §7.3.
7. **Mutation probes.** Three probes must each kill a named test: remove `clear_refs` (baseline
   becomes a lifetime reading), drop the over-cap digest comparison (`hash-mismatch` disappears),
   and return `truncated` without slicing (the `db-query` row count fails).

## 10. Decisions requested

This slice changes tests, CI and documentation and no delivered behavior: no schema, locator, cap,
finding text, exit code or adapter result. The question is whether a test, CI and documentation
contract needs the formal admission a delivery slice needs. If it does, that admission is requested
here; if not, implementation proceeds as scoped and this RFC is the record.

## 11. Non-goals

- Fixing F-S1 to F-S4, or changing any cap, threshold, message or exit code; measuring any cap
  outside §4, including the relationship, refs, scan, directory and remaining inventory caps.
- Non-Linux measurement, RSS of the pytest process, CPU time, throughput, allocator profiling.
- Porting or deleting the two delivered 16 MiB VmHWM tests and the 100/129/51/60 MiB fixtures; a
  later slice may migrate them and retire the duplicates. Nothing is retired here.
- A public memory, performance or platform guarantee, a hardware profile, or a release.
