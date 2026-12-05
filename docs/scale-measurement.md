# Scale and memory measurement at the result, artifact and workspace limits

Status: **tests, CI and documentation only.** Nothing on this page changes a
production cap, a finding text, an exit code, a schema or adapter behavior. A
budget breach is a recorded observation, never a fix in this slice.

This page states what is measured, how, on which host, and what the numbers do
and do not claim. The vectors are `tests/test_scale_memory.py`,
`tests/scale_harness.py` and `tests/scale_vectors.py`.

## 1. What is measured

One fresh child process per vector measures **peak additional resident memory**
and **wall time of exactly one operation** at these limits:

- 10,000 TensorBoard results in one manifest over an exact 128 MiB event file.
- The exact TensorBoard snapshot cap (128 MiB) and one byte over it.
- The exact default CSV snapshot cap (50 MiB) and one byte over it.
- A workspace at its document cap (16 MiB) and claim cap (10,000), a
  2,000-member load, and the 10,000-member load as an opt-in vector.
- The TensorBoard tag inventory at 10,000 rows over the same 128 MiB file.
- The declared-manifest load family: an opt-in row A at 2,000, 4,000 and
  10,000 members under a 500-deep prefix, four width and depth controls, the
  heavy and padded 59,000-byte manifests, two 15,600,000-byte document rows
  and six named probes.
- The declared-db family: `db-check` and `db-export` over three fixtures, all
  reusing the same 38,087-byte workspace document with 1,000 declared members
  and `P = 0`.
- The row-route family: `stats`, `leaderboard` and `compare` over the heavy and
  tiny fixtures at 250 and 1,000 members, `matrix` and `runs --metadata` over
  heavy at 250, the single-large arm, the compare near-cap pair, and the `runs`
  `params`, `conditions` and `--summaries` arms.
- The full-set decomposition family: `validate`, `report` without `--baseline`,
  `impact`, non-detail `graph` and `_author` over the heavy, padded, rich-object,
  near-cap and small failed/duplicate fixtures, plus the `report --baseline`
  residual and the non-detail `graph` control.

The claim is deliberately narrow: on Linux, for these four families, peak
additional resident memory stays under 300 MB and, where the input dominates,
under 2.5 times the input. The V5 declared-load, V6 declared-db, V7 row-route
and V8 full-set families assert no 300 MiB peak budget or ratio bound and are not covered by
that claim; the V8 1,000-member completion's ceiling is an address-space limit, not the budget. The V7
row-route family does carry measured reduction medians for `stats`, `leaderboard`
and canonical `compare`, labelled as medians on one host, not as bounds. This page
makes no claim about 10,000-member wall time, macOS or Windows, a general
memory profile, throughput, or CPU time.

## 2. Method

### 2.1 One fresh child per vector, fixture first

The parent writes every fixture byte, manifest and `spec.json` before the child
starts. `spec.json` sits beside the artifact root, never inside it, so adapter
discovery cannot see it. The child is `sys.executable -c` with
`PYTHONPATH=src:packages/runevidence-tensorboard/src:tests` and `cwd` at the
repository root. No process is shared between vectors.

A fresh child matters because a prior peak can only inflate the stale gap. A
reused process would carry an unrelated high-water mark into the next vector,
and the reset would have to be trusted to erase it. A new process starts from
the interpreter's own small baseline instead.

The child imports only `sys`, `time` and `signal`, reads its absolute
`--prepare-deadline` from `argv`, arms one `SIGALRM`, then reads `spec.json`,
imports the project and calls `prepare(spec)`. Preparation performs every
non-measured load: `load_manifest`, or `load_workspace` for the member and
claim vectors. It returns a zero-argument callable, and every fixture stays
referenced until after the peak read.

Before the reset the child runs `gc.collect()` and, where available,
`malloc_trim(0)`. Fixture construction, assertions and formatting never run
inside the measured window, and the prepared callable runs exactly once.

### 2.2 Reset through `clear_refs`

The child writes `b"5\n"` to `/proc/self/clear_refs`. Writing `5` there sets
the kernel high-water mark (`VmHWM`) to the current resident size (`VmRSS`).
One shared helper, `scale_harness.reset_peak()`, performs that write; every
measured vector and the reset self-test call it.

After the write, the child reads `VmRSS` and `VmHWM` again:

- `baseline_kb` is the **post-reset** `VmHWM`, not `VmRSS` and not a pre-reset
  reading. Pre-reset values are discarded.
- If `abs(VmHWM - VmRSS) > 512 KiB`, the kernel did not reset and the child
  reports `clear-refs-did-not-reset` instead of measuring.
- `peak_kb` is `VmHWM` after the operation, and
  `delta_mb = (peak_kb - baseline_kb) / 1024`. The field is named MB; the
  arithmetic is MiB. It is exactly the delivered arithmetic in
  `tests/test_tensorboard_events.py`.

Both terms come from one kernel-reset counter, so the equality check proves
the baseline is the post-reset value.

### 2.3 The stale-gap proof

The reset has a primary proof of its own, `test_reset_proof`, in a fresh child
with a fixed 120 s deadline. It imports project code, maps 64 MiB anonymously,
touches one byte on every 4 KiB page, closes the mapping, and reads both
counters. The close returns the pages while `VmHWM` remembers the touch, so
`VmHWM - VmRSS` must be at least 60 MiB. That gap is the **stale peak**.

The self-test then calls the shared reset helper, re-reads both counters, and
asserts `abs(VmHWM - VmRSS) <= 512 KiB`. Without the reset the gap stays near
the stale peak, two orders of magnitude above tolerance.

Deleting the helper's `clear_refs` write makes the **post-reset agreement**
fail, not the `>= 60` MiB stale-gap assertion: the stale gap measures the touch
and the munmap, which still happen. This is the mutation the self-test kills.
The per-vector gap check is secondary; a light preparation on a kernel that
ignored `clear_refs` could pass it.

An earlier **rise floor** before the mmap was removed. A transient startup
allocation can leave `VmHWM` above `VmRSS`, so a 64 MiB touch raised the gap by
only about 52 MiB and a working reset failed a 60 MiB pre-touch floor
(53,464 KiB measured). The proof now asserts the post-`munmap` gap.

The 4 MiB between the 60 MiB floor and the 64 MiB touch is **measurement
drift**, not page rounding: the touch raises `VmHWM` by at least the mapped
size whatever the earlier peak was, and the slack absorbs counter sampling and
interpreter noise.

### 2.4 The delta is a lower bound

`prepare` parses the fixture through the same readers the operation uses and
then drops its references. Much of that memory can stay resident and be reused
without raising `VmHWM`, so `delta_mb` is a **lower bound** on the working set,
not an allocation total. `gc.collect()` and `malloc_trim(0)` reduce retained
free pages but cannot eliminate them.

A breach is therefore a real regression. A pass means "no new resident peak
above the proven baseline", not "the operation never allocated more than this".

### 2.5 Deadlines

Each vector has one preparation budget. Before the parent builds its fixture it
records `t0 = time.monotonic()` and `prepare_deadline = t0 + prepare_budget`.
The same absolute float is written to `spec.json` and passed as
`--prepare-deadline`. No duration is passed, so the child cannot restart the
budget; a non-positive remainder fails at once.

The parent build has no live kill. It runs to completion, and if the clock is
past `prepare_deadline` when the build returns, the parent raises
`prepare-deadline` and launches nothing. A hung build is bounded only by the
job timeout.

The child arms `signal.setitimer(ITIMER_REAL, remaining_prepare_s)` before
importing `json`. A `SIGALRM` handler raises the harness's `prepare-deadline`
failure, so an expiry reports that outcome instead of a raw signal. When
`prepare` returns, the child disarms the timer, then re-reads the clock and
fails if it is past the deadline. Disarming first means a child descheduled
between the two checks is not killed for a timely `prepare`.

The reset and its proof get a fixed 10 s. The measured callable gets exactly
its operation deadline. The outer subprocess timeout is computed at launch:

```
child_timeout_s = (prepare_deadline - now) + 10 + operation_deadline + 30
```

Using the absolute deadline rather than `prepare_budget` means a slow build
shrinks the outer timeout instead of being counted twice. The 30 s margin
covers interpreter start, the three imports, the `argv` read and the handoff;
those costs come out of the absolute deadline, not out of the allowance.

### 2.6 Environment record

Each report carries `nproc`, `mem_total_kb`, `python` and `kernel`. A wall time
is comparable only when these match and when the runner image, CPython patch,
pytest, pydantic, adapter dependency versions, temporary filesystem type
(`tmpfs`, `ext4`, `overlay`) and effective `RLIMIT_AS` also match. Any move
requires re-measuring. The 2,000-member load is dominated by `resolve()`
syscalls and therefore by the filesystem.

The child sets `resource.setrlimit(RLIMIT_AS, 2_500_000 * 1024)`, the delivered
ceiling. A kill or a deadline fails, never skips.

## 3. The measured families and their exact fixtures

### V1: combined worst case

Schema 0.5, one `events.tfevents.probe` of exactly **134,217,728 bytes**, and
10,000 scalars: tags `m00000` to `m09999`, steps 0 to 9999, one entry per
event. After the scalar records the file holds **seven padding summaries of
exactly 16 MiB** (the merged-summary cap) and **one final padding record solved
to the exact remaining size**. The final summary is about 15.7 MiB, under the
cap. The builder asserts the exact total.

Both caps are active: 10,000 TensorBoard results and the 128 MiB snapshot cap.

- **V1-check** loads the manifest in `prepare` and measures `run_checks`.
- **V1-adapter** measures `TensorboardAdapter().discover(root)` followed by
  `extract(...)`, the whole ingest.

Both assert zero findings, 10,000 verified results and no adapter error.

### V2: exact file boundaries

- **V2-tb-accept**: the V1 event file with a one-result manifest. No findings.
- **V2-tb-refuse**: the same bytes plus one byte, 134,217,729 bytes,
  `size_bytes` 134,217,729 and a deliberately wrong `"0" * 64` digest. The
  operation is `run_checks`; it asserts one `hash-mismatch` and one
  `locator-unreadable` with the 128 MiB text. A separate post-window digest
  proof is described below.
- **V2-csv-accept**: `metrics.csv` of exactly **52,428,800 bytes**: a 13-byte
  `run_id,value` header, 873,812 ordinary rows of 60 bytes (11-byte
  `run-000001,` prefix, 48-character decimal value, newline) and one 67-byte
  final row whose 55-character value holds seven extra bytes. The builder
  asserts `13 + 873,812 * 60 + 67 = 52,428,800`. One csv-cell result at row 1
  column 2 sits under every CSV structural cap.
- **V2-csv-refuse**: the same CSV plus one newline, 52,428,801 bytes, with size
  and digest updated. It asserts one `locator-unreadable` with the 50 MiB text
  and no `hash-mismatch`.

Over either cap the readers hash the whole file and keep no bytes, so the
refusal is a size decision made after the digest is checked.

#### The post-window digest proof

After the peak read, outside the peak and operation windows, the
V2-tb-refuse child makes **one dispatch read plus one oracle read**. The
dispatch read is the vector's own path,
`_read_snapshot_parts(root, parts, cap=TENSORBOARD_MAX_FILE_BYTES,
tensorboard_raised=True)`, with
`parts, _state = _targeted_parts(root, artifact.path)`. The raised reader is
selected by `tensorboard_raised`; the default `_read_snapshot` would take the
generic 50 MiB loop and could pass while the reader skipped the final byte.

The oracle is **one** `hashlib.sha256` pass over the complete 134,217,729-byte
file in 1 MiB chunks, independent of the manifest and the reader. The proof
asserts `state == "over-cap"`, `data is None`, `size == 134,217,729` and reader
digest equal to the oracle digest. A reader that stops at 128 MiB hashes
134,217,728 bytes and fails.

The proof is the sole detector of a reader that omits bytes while keeping the
over-cap state: `hash-mismatch` fires for the deliberately wrong digest
whatever was hashed, so the vector's own assertion cannot see the missing
bytes. The proof rides the 30 s margin of the outer timeout and has no phase of
its own.

### V3: workspace scale

V3-load, V3-members and V3-load-cap use a workspace with one real folder and
one minimal `runevidence.json` per member plus `rungraph.json`. Each member
manifest records one run, `run-<member id>`, so the load assertions can name
it. 2,000 members run in CI. V3-load-cap runs 10,000 only when
`RUNEVIDENCE_SCALE_WORKSPACE_FULL=1`; the fixture is keyed by member count, so
the opt-in run builds a distinct 10,000-member workspace and the 2,000-member
vectors keep theirs.

V3-doc-load and V3-claims use a **16,777,216-byte** document with **10,000
claims** and one member. The claims average about 1.6 KiB of text (the claim
cap is 64 KiB) and one solved final claim absorbs the exact-size remainder.
Both the document cap (16 MiB) and the claim cap (10,000) are at their limit.

- **V3-load** resolves the root in `prepare` and measures `load_workspace`.
- **V3-members** calls `load_workspace` in `prepare` and measures
  `run_member_checks`.
- **V3-doc-load** resolves the root in `prepare` and measures `load_workspace`
  over the document.
- **V3-claims** loads the workspace in `prepare` and measures `build_graph`,
  `run_member_checks` and `claim_states`.

Load and member vectors assert the exact member count, no `item.error`, and
every member with `manifest.runs[0].id == run-<member id>`. V3-members also
asserts 2,000 reports, no failed member and no finding. V3-claims asserts
10,000 claim states. V3-load-cap adds the same member evidence and the peak
budget, and asserts no wall.

The 10,000-member cap branch is not exercised in CI. With `MAX_MEMBERS`
monkeypatched to 2, a two-member workspace passes validation and a three-member
one is refused with `at most 2 members are allowed` in the unmarked default
suite. V3-load-cap exercises the accept at 10,000, never 10,001.

### V4: tag inventory over 10,000 rows and 128 MiB

The shared V1 event file. The operation is
`TensorboardAdapter()._tag_inventory(root)`. It asserts `status == "ok"`,
`event_files == 1`, exactly 10,000 rows, and every row equal to
`[f"m{i:05d}".encode("ascii"), 1]` for `i` in `0..9999`. The adapter returns
`bytes` tags, never `str`.

The scan is single-pass with a two-copy allocation, so the peak is about twice
the file: 256.0 MiB measured, 2.00x. `_tag_inventory` returns a raw dict and
never calls the core `adapter_tags.validate_envelope`/`inventory`, so the
`runevidence-adapter-tags-v1` envelope (10,000 rows, 16 MiB distinct tag bytes)
is **not measured here**.

### V5: declared-manifest load (opt-in, record-only)

These rows were added with the declared-load change
([`docs/discover-declared-load-rfc.md`](discover-declared-load-rfc.md) sections 6 to 8).
Every row is skipped unless `RUNEVIDENCE_SCALE_DECLARED_LOAD=1` is set. A fresh child
runs one `discover` CLI command per load-shape row; the probe rows run one staged
operation in a fresh child. A row asserts the report shape,
`outcome == "ok"`, the reset gap, the exit code (0) and its own facts: the member count,
the stdout byte length, and for the probe rows the stage, the `load_manifest` count and
the `resolve_members` count. A row never calls `_assert_report`, never reads
`PEAK_BUDGET_MB` or `RATIO_BUDGET`, and records its delta and absolute peak with no pass
or fail threshold.

- **Row A**, `row-a-2000`, `row-a-4000` and `row-a-10000`: N declared siblings under one
  `node_modules` prefix of 500 two-character ASCII components built from the alphabet
  `0123456789abcdefghijklmnopqrstuvwxyz` by `divmod(index, 36)`. Each leaf is `l%06d`,
  each member ID is `m%05d`, and each leaf holds one valid 0.1 manifest. The paths are
  declared, so P = 0. The compact documents are exactly 3,092,087 bytes at 2,000,
  6,184,087 at 4,000 and 15,460,087 at 10,000. The operation deadlines are 240, 480 and
  900 s.
- **wide150**, **cjk50**, **d100w2** and **d100w15**: 200 declared siblings under one
  shared prefix, each leaf `l%03d` with one valid manifest, P = 0, exit 0. `wide150`
  shares 150 components of 16 ASCII characters (`w%015d`) and its compact document is
  518,687 bytes. `cjk50` shares 50 components of 16 CJK characters
  (`chr(0x4E00 + i*16 + j)`), written with `ensure_ascii=False`, and its document is
  498,687 UTF-8 bytes. `d100w2` shares 100 two-digit components (`%02d`), 68,687 bytes.
  `d100w15` shares 100 components of `d%014d`, 328,687 bytes. All four use a 60 s
  operation deadline.
- **heavy** and **heavy-padded**: 1,000 declared members at depth 1, paths `member-%05d`,
  and a compact 38,087-byte document. Each member manifest is exactly 59,000 bytes. The
  canonical manifest is schema 0.3 with 7,200 `{"i": 0}` dicts in
  `results[0].metadata.rows` and 1,217 ASCII spaces inserted after `"metadata":{` to
  reach the byte count. The padded control keeps the same envelope and byte count but
  replaces `rows` with one `pad` string of the remaining length. Both use a 120 s
  operation deadline.
- **doc-ascii** and **doc-astral**: one real member `member-00000` and a document of
  exactly 15,600,000 bytes, from a 147-byte compact base plus a `metadata.pad` string.
  `doc-ascii` pads with 15,599,853 `x` characters; `doc-astral` pads with 3,899,963
  U+1F600 characters plus one `x` for the remainder, written with
  `ensure_ascii=False`. Both use a 120 s operation deadline.
- **The six named probes**: `probe-a10k-resolve` and `probe-a10k-scan` on row A at
  10,000 (900 s each), `probe-heavy-resolve` and `probe-heavy-scan` on heavy and
  `probe-control-resolve` and `probe-control-scan` on heavy-padded (300 s each). A probe
  child prepares nothing, resets and reads the baseline itself, arms its operation timer
  after that reset, and takes one sample after member resolution returns or at entry to
  the folder scan. A sample is a stage high-water mark since that child's reset, never a
  whole-run peak. The probe rows also recount `load_manifest`, `read_member_manifest` and
  the resolution entry.

The heavy canonical row is the measured result recorded for this family. On the named
fixture it measures 1,393.18 MiB delta at `11432aa` against 8.07 MiB on the merged head,
and 22.4 s against 5.8 s. The same row counts `read_member_manifest` 1,000 on the base
against 0 on the head, while `load_manifest` stays 1,000 on both sides, so the surviving
read is unchanged. The host is one Linux machine on CPython 3.12; a different host,
filesystem or interpreter requires re-measuring. It is a measured reduction on this
fixture, not a bound, and it does not describe any other route. The other rows in the
family are specified here and run only under the opt-in variable; this page records no
number for them and does not claim that every row was measured on the final head.

### V6: declared-db (opt-in, record-only)

These six rows were added with the db-check and db-export load change
([`docs/db-check-export-load-rfc.md`](db-check-export-load-rfc.md) sections 4 to 7).
`db-check` and `db-export` run over three fixtures: **heavy** and **heavy-padded**
(1,000 declared members at depth 1, paths `member-%05d`, one exact 59,000-byte manifest
each) and **small** (1,000 declarations whose member manifest is a minimal valid 105-byte
file). All six reuse the exact 38,087-byte `HEAVY_DOCUMENT_BYTES` document with `P = 0`,
so only the member manifest size varies between the rows.

The parent builds the cache for a `db-check` row before the child starts, from a
`LoadedWorkspace` built by the private core rather than by `load_workspace`, and records
the cache sha256 in the row. A `db-export` row writes a fresh output path, which the row
removes afterwards. Each row has a 30 s preparation budget and a 120 s operation deadline,
so the child allowance is `30 + 10 + 120 + 30 = 190` s. Every row is skipped unless
`RUNEVIDENCE_SCALE_DECLARED_LOAD=1`, the existing guard for the declared-load family; no
new variable and no production flag is added. A row asserts the report shape, the reset
gap, exit 0, zero `read_member_manifest` and zero `parse_manifest_source` calls, non-zero
output bytes and its source root. It never reads `PEAK_BUDGET_MB` or `RATIO_BUDGET`.

The three-run heavy result is the acceptance record for the family:

| Route | Base median (MiB) | Base reads/parses | Head median (MiB) | Head reads/parses | Control median (MiB) | Rule A limit | 2.0x limit | Result |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| db-check | 1,393.176 | 1,000/1,000 | 4.801 | 0/0 | 3.391 | 11.391 | 6.781 | pass |
| db-export | 1,393.262 | 1,000/1,000 | 4.812 | 0/0 | 3.395 | 11.395 | 6.789 | pass |

Each figure is the median of three fresh-child runs on one absolute fixture path in one
session. The rule is the RFC 6.5 comparison: the head median must be at most the control
median plus the larger of the control's three-run spread and an 8 MiB floor
(`3.391 + 8.000 = 11.391`), or at most 2.0 times the control median (`6.781`). Both routes
pass both limbs, with about 6.6 MiB of headroom under the 8 MiB band. Wall time falls from
about 19.6 s to 0.12 s for `db-check` and from about 18.4 s to 0.15 s for `db-export` on
this host, which is recorded but not adjudicated.

The host is one Linux machine on CPython 3.12; a different host, filesystem or
interpreter requires re-measuring. The 1.396 MiB per member figure and the 10,000-member
figures (13,960 MiB at 1x and 27,920 MiB at 2x) stay indicative and arithmetic, not a
measured constant, and nothing here is a bound. The six rows are record-only, and the
three-run series above is their acceptance record.

### V7: row-route streamed load (opt-in, record-only)

These 19 rows were added with the row-route streamed-load change
([`docs/row-route-streamed-load-rfc.md`](row-route-streamed-load-rfc.md) sections 6 and 7).
Every row is skipped unless `RUNEVIDENCE_SCALE_ROW_ROUTE=1` is set; no production flag is
added. Each row runs one CLI route as a fresh child and asserts the report shape,
`outcome == "ok"`, the reset gap, exit 0, the member count, the `read_member_manifest` and
`parse_manifest_source` counts and non-zero output bytes. It never calls `_assert_report`
and never reads `PEAK_BUDGET_MB` or `RATIO_BUDGET`, so no row asserts a peak or ratio bound.

The fixtures are:

- **heavy**: N declared depth-1 members, paths `member-%05d`, each holding one exact
  59,000-byte dense schema 0.3 manifest, the same manifest the declared-load family uses.
  **tiny**: the same N members with one minimal valid manifest each, which is the
  same-route control.
- **single large**: 20 members, where `member-00000` holds one 120,000-result schema 0.3
  manifest and the other 19 hold a minimal manifest, for the one-parse transient at fixed N.
- **near cap**: two members, where `member-00000` holds one about 44.2 MiB manifest with
  800,000 results plus two matching `pair` rows and `member-00001` holds a minimal manifest,
  so a same-manifest compare pair is live.
- **payload**: 250 declared members, each recording one 131,072-byte blob in `run.params`,
  in `run.conditions` or in a whitelisted `metadata.mlflow` field.

The routes are `stats`, `leaderboard` and `compare` over heavy and tiny at 250 and 1,000
members (four nodes each), `matrix` and `runs --metadata` over heavy at 250 (one node each),
the single-large arm (`stats`, one node), the near-cap pair (`compare`, one node), and
`runs` with the payload in `params`, in `conditions` and with `--summaries` at 250 (three
nodes). The four-node rows use a 60 s preparation budget and a 120 s operation deadline; the
single-large and near-cap rows use a 60 s preparation budget and a 180 s operation deadline,
so the child allowance is 220 s or 280 s.

`stats`, `leaderboard` and canonical `compare` carry measured reduction rows. The three-run
medians on one Linux host with CPython 3.12 are:

| Route | Members | Heavy (MiB) | Tiny (MiB) |
| --- | ---: | ---: | ---: |
| stats | 250 | 6.586 | 2.340 |
| stats | 1,000 | 8.145 | 4.500 |
| leaderboard | 250 | 6.629 | 2.352 |
| leaderboard | 1,000 | 8.125 | 4.504 |
| compare | 250 | 6.543 | 2.527 |
| compare | 1,000 | 8.312 | 4.574 |

Each point passes the control band: the heavy median is at or below the tiny median plus the
larger of the tiny three-run spread and 8 MiB, or at or below 2.0 times the tiny median. The
figures are three-run medians on one host and shape, not bounds. The `compare` rows are the
canonical rows, which take the delivered `unavailable: too-many-pairs` short circuit with 0 pair
loads, so they measure the streamed initial load, not the pair loop.

Plain `runs` passes the band at both points, 7.344 MiB against 5.941 at 1,000 and 5.473 against
2.777 at 250, but it stays record-only. The `params`, `conditions` and `--summaries` arms measure
97.2 to 97.5 MiB against a 2.816 MiB no-payload control, so about 94.5 MiB is retained across the
row and the emitter, and the route cannot carry the claim. `matrix` and both `runs --metadata`
emitters are record-only as well.

The compare near-cap pair is record-only at 1,502.453 MiB with 2 reads, 4 parses and 2 loads.
The single-large arm measures 135.859 MiB at 20 members against 135.809 MiB at 1, which shows
the one-parse transient rather than 20 times the manifest bytes. No bound is claimed, and the
four-family 300 MiB or 2.5x claim is not extended to these routes.

The row cost is re-derived on the canonical heavy shape: 0.277 and 0.274 KiB per result with
the manifests resident, and 0.316 and 0.297 KiB per result after the model is released, with
`stats` adding 0.0095 and 0.0007 KiB per result. The re-derived figure is about 0.28 to 0.32
KiB per result, which replaces the earlier 0.23 and 0.24 KiB per-result probes. The admitted
routes rest on the three-run medians above; no route is admitted on the earlier figures.

### V8: full-set decomposition (opt-in)

<!-- counts:full-set:begin -->
The full-set family has 54 nodes and 53 rows behind the guard. Generated by
`python scripts/refresh_counts.py`; do not edit this block by hand.
<!-- counts:full-set:end -->

<!-- counts:historical:begin -->
The full-set decomposition family began with the 48 nodes added by the decomposition
([`docs/full-set-decomposition-rfc.md`](full-set-decomposition-rfc.md) sections 6 and 7).
<!-- counts:historical:end -->

The family also includes the five report --baseline 250-member rows and the 1,000-member
completion added by the streamed report --baseline feature. Every row is scale-marked. The
rows behind the guard are skipped
unless `RUNEVIDENCE_SCALE_FULL_SET=1` is set;
every measurement row among them is record-only for memory except the five admitted 250-member route
cells below, and the remaining node asserts the RFC 7.2 band formula and measures nothing. A
measurement row never calls `_assert_report` and never reads `PEAK_BUDGET_MB` or `RATIO_BUDGET`, so
no full-set row asserts the 300 MiB peak budget or a ratio bound. The 1,000-member completion's
one peak-shaped assertion is an address-space ceiling equal to the child's `RLIMIT_AS`, not the
budget.

The admitted scope is `validate`, `report` without `--baseline`, `impact` and `graph` except
`--detail --format json`, including dot with or without `--detail`. Those routes run one streamed
compact per-member index pass and the shared graph, check, state and report cores. `_author` drops
its first parsed-model set and keeps id and duplicate sets, with its document and digest checks ahead
of the single member pass. `report --baseline` streams its baseline side as specified by
`docs/report-baseline-rfc.md` while the target stays full-model, so the route keeps the target set and remains
on the full-model path as a residual. `graph --detail --format json` stays outside this indexed set;
the single-pass path below is the delivered route.

The fixtures are:

- **heavy**: N declared depth-1 members, paths `member-%05d`, one exact 59,000-byte dense schema 0.3
  manifest each, with unique run and result ids so every member's object graph is built rather than
  skipped as ambiguous. At 1,000 members the document is the same 38,087 bytes as the declared-load
  and declared-db families.
- **heavy-padded**: the same manifest bytes and object counts, with one `metadata.pad` string instead
  of the 7,200 `{"i": 0}` rows, so a delta that tracks it attributes the term to per-object overhead
  rather than retained metadata.
- **rich-object**: 3 members, each with 40 runs, 40 artifacts, 120 results, 40 evidence records and 20
  relationships, and little retained metadata. The 20-member arm exceeded the 120 s operation budget,
  so this arm is 3 members.
- **near-cap**: two members, where `member-00000` holds one about 44.2 MiB manifest with 800,000
  results and `member-00001` holds a minimal manifest.
- **small failed/duplicate**: 5 members, one invalid, one with duplicate ids, one with empty
  collections and two readable.
- **controls and baseline set**: one member, `members: []`, the zero-byte document, and the five
  `report --baseline` variants (identical, changed, re-keyed, re-pathed, baseline-missing).

The 1,000-member route rows and the seven marginal phase arms use a 900 s preparation budget and a
300 s operation deadline; the 100-member detail control keeps the 900 s preparation budget with a
120 s operation deadline, and the 250-member, small failed/duplicate, rich-object, near-cap and
control rows use a 120 s operation deadline, except the five `report --baseline` 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline. A child that hits its deadline
fails the row, never skips. The head rows in the band series are head-only; the base comparator is
a separate opt-in arm (`RUNEVIDENCE_SCALE_FULL_SET_BASE=1`) that ran at `c699c12` through the
`21c4688` harness. The RFC section 2 figures remain indicative one-run numbers, not a 1,000-member
base differential.

The single-run `validate` split at 1,000 heavy members recorded 6.67 MiB for the core-only arm, 13.98
MiB with the stream, 13.88 MiB with the graph, 20.08 MiB with the check, 19.82 MiB with the state,
19.90 MiB with the projection and 29.22 MiB for the full route, with 901,203 output bytes. That is
one run's phase split, diagnosis only, and not a bound; it sits against the old 1,400.35 MiB
`validate` indicative baseline, which was itself one run. The arms can neither admit nor withdraw a
route.

The residual rows and the rich-object arm were recorded rather than skipped or deleted:

- `graph --detail --format json` runs on the delivered single-pass route
  ([`docs/single-pass-detail-rfc.md`](single-pass-detail-rfc.md)): one protected read per
  member, the graph block and detail rows from the same parsed model, incremental emission and
  no check pass, with output, ordering, errors, exit codes and JSON unchanged. The delivered
  route recorded these plain fresh-child VmHWM figures, one run each with `tracemalloc` off:
  heavy 100 at 6.727 MiB in 1.7 s with 36,166,576 output bytes, heavy 250 at 7.488 MiB in 3.8 s
  with 90,416,176 bytes, heavy 1,000 at 11.172 MiB in 16.0 s with 361,664,176 bytes, rich
  1,000 at 281.852 MiB in 9.8 s with 167,475,176 bytes, and the near-cap lookup at 1,439.309
  MiB in 30.7 s with 507,914,167 bytes. The instrumented heavy-100 control with `tracemalloc`
  on recorded 14.379 MiB in 11.1 s separately, inflated about 2.1x in memory and 6.5x in time
  by the tracer. These are single-run figures, not medians or bounds, and the route is not
  admitted. The rich 10,000 object-dense shape stays a declared cannot-run `SessionBuildDeadline`
  row at about 2.75 GiB arithmetic residual. The corrected pre-single-pass plain rows are
  historical: 511.9 to 537.5 MiB VmHWM delta and 2.36 to 2.58 s at 100 heavy members with
  36,166,576 output bytes, and 1,279.4 to 1,304.0 MiB and 7.0 to 8.1 s at 250 heavy members with
  90,416,176 output bytes, exit 0 and no out-of-memory; the 250-member row was above the 300 MiB
  budget by about 4x before the change. The plain non-detail near-cap `graph` reference anchor
  stays at 915.1 MiB in 8.2 s. No bound is claimed.
- Near-cap `validate` is the measured parse-transient row at 2,376.211 MiB.
- The other full-set rows were also recorded with the tracer on, so their peaks are overstated; that
  errs on the safe side and no delivered unit is reopened.
- The rich-object arm's three `validate`, `report` and `graph` rows run in about 36 s each on this
  host, inside the 120 s operation deadline.

The three-run band series completed on one code tree, with three fresh-child head runs per route
and point, not per revision. Each row is one fresh child with VmHWM reset through
`/proc/self/clear_refs` and this exact command:

```
RUNEVIDENCE_SCALE_FULL_SET=1 RUNEVIDENCE_SCALE_REQUIRED=1 PYTHONPATH=src:packages/runevidence-tensorboard/src .venv/bin/python -m pytest -v tests/test_scale_memory.py -m scale -k full_set -s
```

The three runs recorded 48 passed, 76 deselected and exit 0 in 987.38 s, 1,053.05 s and 1,018.92 s.
Runs 1 and 2 ran at tree `22e8c40`; run 3 ran at `ebf796e` after a docs-only merge, with identical
`src` and `tests`. The host is Linux 6.8.0-117-generic with 4 vCPU, 8,130,932 KiB MemTotal and
CPython 3.12.3. The three-run head medians and padded spreads are:

| Route | Members | Head H (MiB) | Padded P (MiB) | P spread (MiB) | Threshold (MiB) | Within |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `validate` | 250 | 10.977 | 6.859 | 0.015 | 14.859 | yes |
| `validate` | 1,000 | 22.734 | 21.730 | 0.011 | 43.460 | yes |
| `report` | 250 | 11.016 | 6.859 | 0.008 | 14.859 | yes |
| `report` | 1,000 | 22.738 | 21.781 | 0.093 | 43.562 | yes |
| `impact` | 250 | 11.012 | 5.035 | 0.094 | 13.035 | yes |
| `impact` | 1,000 | 21.137 | 16.414 | 0.105 | 32.828 | yes |
| `graph` | 250 | 9.555 | 8.555 | 0.011 | 17.110 | yes |
| `graph` | 1,000 | 32.238 | 31.871 | 0.090 | 63.742 | yes |
| `_author` | 250 | 10.281 | 3.184 | 0.703 | 11.184 | yes |
| `_author` | 1,000 | 16.367 | 10.621 | 0.105 | 21.242 | yes |

The head-only formula is `H <= max(P + max(P_spread, 8.0), 2.0 * P)`, with every term a delta in
MiB. The threshold column is that maximum, so the 8 MiB floor binds at 250 members for every route
except `graph`, and the 2.0x limb binds at 1,000 members for every route. All ten cells are within.

The base comparator arm closes the base half of RFC 7.2 for the cells that could complete. The base
tree is `c699c12`, run through the harness at `21c4688`; the head values are the frozen three-run
values above, from `22e8c40` for runs 1 and 2 and `ebf796e` for run 3. Five 250-member cells are
admitted as measured instrumented three-run reductions, per route and per member count, at 250
members only. No route is admitted route-wide or at 1,000 members, and the admission covers no other
fixture.

| Route | Members | H_head | P_head | P_spread | Band threshold | H_base | Base spread | H_head < H_base | Band | Parity |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| `validate` | 250 | 10.977 | 6.859 | 0.015 | 14.859 | 695.516 | 0.430 | yes | pass | ok |
| `report` | 250 | 11.016 | 6.859 | 0.008 | 14.859 | 695.406 | 0.168 | yes | pass | ok |
| `impact` | 250 | 11.012 | 5.035 | 0.094 | 13.035 | 695.062 | 0.223 | yes | pass | ok |
| `graph` | 250 | 9.555 | 8.555 | 0.011 | 17.110 | 695.836 | 0.211 | yes | pass | ok |
| `author` | 250 | 10.281 | 3.184 | 0.703 | 11.184 | 1,377.754 | 0.238 | yes | pass | ok |

All values are delta MiB. `H_head` and `P_head` are the head heavy and heavy-padded medians,
`P_spread` is the head padded three-run spread, and the band threshold is
`max(P_head + max(P_spread, 8.0), 2.0 * P_head)`. `H_base` is the base heavy median and the base
spread is its three-run spread. At 250 the head and base children are byte-identical on raw stdout,
stderr and exit code. The `author` written document is 30,856 bytes with sha256
`2b53df2c44ce5288430cc5fd8420c55e7a953010976ddff383c30c43b08fbb65` on both sides. Each of the five
cells passes parity, the band and the head-below-base check, so each is admitted at its route and
member count. The admission is cell-scoped: it does not extend to 1,000 members, to the near-cap or
rich-object shapes, or to another route.

At 1,000 members all five base cells are residuals. All 15 heavy instrumented base runs exit 6 with
`MemoryError` under the exact `2_500_000 * 1024` byte address-space ceiling, and the `graph` parity
repeat also records `OperationDeadline`. There is no `H_base` and no parity row, so no 1,000 cell can
be admitted. The plain tracer-off arm is record-only: `validate` 1,397.680, `report` 1,397.770,
`impact` 1,396.047 and `graph` 1,402.672 MiB at 1,000 members, while `author` exits 6. It is never an
admission basis; it shows the first four 1,000 OOMs are tracer-driven, because those four complete
without the tracer.

The near-cap `validate` and `graph` rows exit 6 with signal `timeout` and `OperationDeadline` at the
120 s operation deadline, with no peak. They are deadline failures, not OOMs, and stay record-only.

The rich-object base `validate` and `report` rows measure 7.805 and 7.867 MiB and exit 1 with
235,368 and 235,366 bytes; the bytes carry the fixture's conflicting-evidence findings and are
identical on the head. Parity is unmeasured for these rows. The rich base `graph` row completes at
10.805 MiB with exit 0. The head rich rows stay single-run context. The rich arm is one run per
route at 3 members, so the three-run withdrawal rule is unevaluated and the object-dense regime
remains a residual.

Both trees ran on the same host, Linux 6.8.0-117-generic with 4 vCPU, 8,130,932 KiB MemTotal and
CPython 3.12.3. The head and base memory sessions were separate; byte parity was measured in the same
session at the same absolute fixture path. `tracemalloc` was on, so every figure is instrumented with
the recorded about 2.1x memory and 6.5x time inflation. The 250 heavy rows use a 900 s preparation
budget and a 120 s operation deadline; the 1,000 rows use 900 s and 300 s; the near-cap, rich-object
and control rows use 120 s and 120 s. Each row is one fresh child with `VmHWM` reset through
`/proc/self/clear_refs` and a 512 KiB reset tolerance.

The base arm record's tree field is `7820c8c`, and `git diff --stat 7820c8c..21c4688 -- src packages`
is empty. The frozen head runs were `22e8c40` and `ebf796e`. `ebf796e..21c4688` adds the write-side
cap, +26 and -2 across `rungraph_cli.py` and `workspace.py`; the 1,000-member heavy document is
38,087 bytes and the `author` documents are 30,856 and 122,356 bytes, all far below the 16 MiB
`MAX_WORKSPACE_BYTES`, so the delta is inert on these fixtures.

The delivered single-run rows above stay single-run; this table is their three-run head record and
the base half of the admission. The 1,000, near-cap, rich-object and plain arms remain residuals.
These are medians and spreads on one host and shape, not bounds. The admission is a measured
reduction at five cells, and no number in this family extends the four-family 300 MiB or 2.5x
claim.

The `impact` rows now resolve and exit 0 with 146 B; the earlier selector refused at 164 B because
the empty-claim document is smaller. The selector fix is PR #162.

## 4. Budgets

Every bound vector asserts `delta_mb <= 300` MiB, the delivered design budget
([`docs/tensorboard-locator-rfc.md:397-400`](tensorboard-locator-rfc.md) and
[`docs/csv-locator-slice-c-rfc.md:350-355`](csv-locator-slice-c-rfc.md)).

Where the input dominates, a bound vector also asserts `delta_mb <= 2.5 * input_mb`.
At 128 MiB the bound is 320 MiB, so it never binds under 300 MiB. It bites only
for V2-csv, where 2.5 times 50 MiB is 125 MiB. The over-cap vectors assert only
the 300 MiB bound because the cap sets their peak.

| Vector | Fixture | Operation | Peak (MiB) | Wall (s) | Prep (s) | Op (s) | Peak bound | Wall bound |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V1-check | 128 MiB, 10,000 results | `run_checks` | 132.8 | 6.9 | 180 | 90 | 300 MiB, 2.5x | 60 s |
| V1-adapter | same file | `extract` | 127.9 | 6.6 | 180 | 90 | 300 MiB, 2.5x | 60 s |
| V2-tb-accept | 128 MiB, one result | `run_checks` | 130.0 | 6.4 | 180 | 90 | 300 MiB, 2.5x | 60 s |
| V2-tb-refuse | 128 MiB + 1, wrong digest | `run_checks` | 1.8 | 0.1 | 180 | 90 | 300 MiB | 60 s |
| V2-csv-accept | 50 MiB CSV, one cell | `run_checks` | 100.2 | 0.6 | 120 | 60 | 300 MiB, 2.5x | 60 s |
| V2-csv-refuse | 50 MiB + 1 CSV | `run_checks` | 51.9 | 0.1 | 120 | 60 | 300 MiB | 60 s |
| V3-load | 2,000 real members | `load_workspace` | 9.3 | 0.3 | 240 | 240 | 300 MiB | 240 s |
| V3-members | 2,000 real members | `run_member_checks` | 0.4 | 0.07 | 300 | 60 | 300 MiB | 60 s |
| V3-doc-load | 16 MiB doc, 10,000 claims | `load_workspace` | 59.0 | 0.1 | 120 | 60 | 300 MiB | 60 s |
| V3-claims | same document | graph, checks, claims | 1.9 | 0.1 | 120 | 60 | 300 MiB | 60 s |
| V4 | 128 MiB, 10,000 tags | `_tag_inventory` | 256.0 | 6.2 | 180 | 90 | 300 MiB, 2.5x | 60 s |
| V3-load-cap (opt-in) | 10,000 real members | `load_workspace` | 44.1 | 1.8 | 600 | 2,700 | 300 MiB | none |

The measured columns come from one Linux host on CPython 3.12. The
V3-load-cap row is the opt-in 10,000-member run; it still checks its peak and
its member evidence.

The child allowance of a vector is derived, not a separate column:
`prep + 10 + op + 30`. For example V3-load is `240 + 10 + 240 + 30 = 520 s`
and V3-members is `300 + 10 + 60 + 30 = 400 s`. At the table's numbers the
eleven CI child allowances sum to 3,350 s; the reset-proof child adds 120 s and
the combined session build 300 s, so child and session-build allowances sum to
3,770 s of the job's 4,800 s. That sum excludes process creation, pytest
collection, setup, the digest oracle and session teardown. Every wall bound is
advisory until the first CI wall times are recorded; peak budgets ignore CI
timing.

The declared-load family of section 3 is a separate opt-in set. It is not part
of the 3,770 s default allocation and does not run in the advisory job. The RFC
groups its rows into eight invocations, with three runs per row per revision.
Run once for the base source and once for the head source, the new rows are 16
invocations and a worst case of 19,590 s per revision, about 5.4 hours, accepted
once as an offline final-head run. The largest group is 2,910 s of 4,800 s; no
group covers both 10,000-member probes. The three v3 controls that the RFC
schedules separately are not part of that sum and keep their delivered
deadlines. The 80-minute advisory job and its `python -m pytest -m scale -q`
step are unchanged, because every new row skips without
`RUNEVIDENCE_SCALE_DECLARED_LOAD=1`.

The declared-db rows of V6 are a second opt-in set under the same guard.
Each has a 190 s child allowance (`30 + 10 + 120 + 30`) and is also outside the
3,770 s default allocation, so the default selection and its recorded
allowances do not change.

The row-route rows of V7 are a third opt-in set under `RUNEVIDENCE_SCALE_ROW_ROUTE=1`.
Each has a 220 s or 280 s child allowance and is outside the 3,770 s default allocation, so
the default selection and the 80-minute advisory job are unchanged.

The full-set rows of V8 are a fourth opt-in set: the rows behind the
`RUNEVIDENCE_SCALE_FULL_SET=1` guard and one band-formula node that measures nothing. The
1,000-member rows use a 900 s preparation budget and a 300 s operation deadline, and the
smaller arms use a 120 s operation deadline, except the five report --baseline 250-member rows,
which use a 300 s preparation budget and a 300 s operation deadline, so they are also outside
the 3,770 s default allocation. The default selection and the 80-minute advisory job are unchanged.

Session fixtures are paid once for the whole session against one cumulative
300 s allowance, not once per vector: the 128 MiB event file, its +1 copy, the
two CSV files, the member folders and the 16 MiB document. The build is
post-checked on return; a breach raises `session-build-deadline` so every
dependent vector errors rather than skips. No vector absorbs that cost in its
own preparation budget.

## 5. What the limits cover

| Limit | Vector | Status |
| --- | --- | --- |
| TensorBoard snapshot (128 MiB) | V1, V2-tb | measured at cap and +1 |
| Default snapshot (50 MiB) | V2-csv | measured at cap and +1 |
| TensorBoard results (10,000) | V1 | measured at cap with a 128 MiB file |
| TensorBoard tag metadata (16 MiB) | none | not measured; boundary only |
| csv-cell results and header (10,000, 16 MiB) | none | not measured; boundary only |
| CSV record, field, columns, rows, cells | V2-csv | structurally satisfied, not each measured |
| Merged summary (16 MiB) | V1 fixture | used at cap; pinned elsewhere |
| Adapter results (10,000) | V1-adapter | measured |
| Adapter retained tag bytes (16 MiB) | none | not measured |
| Inventory rows (10,000) | V4 | measured at cap |
| Inventory event files, path bytes, total read, entries, scanned bytes | none | not measured |
| Core adapter-tags envelope (10,000 rows, 16 MiB distinct) | none | V4 skips the core envelope; not measured |
| Workspace document (16 MiB) | V3-doc-load | measured at cap |
| Workspace members (10,000) | V3-load, V3-members, V3-load-cap, tightened-limit case | measured at 2,000 in CI and at 10,000 opt-in; cap branch covered at `MAX_MEMBERS = 2` |
| Workspace claims (10,000) | V3-claims | measured at cap |
| Workspace relationships and refs | none | not measured |
| Scan depth, folders, files | none | not measured |
| Directory file, total, members | none | not measured |

## 6. Cases that stay in the default suite

Two cases are deliberately unmarked and run without `-m scale`.

- **`db-query --limit` truncation.** `query_sqlite` fetches `limit + 1` rows
  (`src/runevidence/db_export.py:287`) and reports `truncated`
  (`:293`), which is emitted at `src/runevidence/db_export.py:299`. The
  default-suite case exports the two-run example cache and queries
  `select id from runs order by id` at limits 2 and 1: two ordered rows with
  `truncated` false, then one row with `truncated` true, both exit 0.
- **The tightened member cap.** With `MAX_MEMBERS` monkeypatched to 2, a
  two-member workspace passes validation and a three-member one is refused at
  validation with `at most 2 members are allowed`. The string is formatted
  from the limit, so the case asserts the rendered text for 2, never a
  hard-coded 10,000.

## 7. Linux-only limit

`VmRSS`, `VmHWM` and `/proc/self/clear_refs` are Linux interfaces. On macOS
and Windows the module skips with `VmHWM and clear_refs are Linux-only`, before
any `/proc` probe, so there is no fallback to a lifetime baseline. On Linux, a
missing `/proc/self/status`, a missing `clear_refs` or a missing counter exits
77 with the reason; the test skips locally and fails when
`RUNEVIDENCE_SCALE_REQUIRED=1`. Other failures, including a reset that did not
take effect, fail.

## 8. Running the vectors

The default suite excludes the `scale` marker through `addopts`, so ordinary
test runs stay fast:

```
python -m pytest
```

Run the whole measured set:

```
python -m pytest -m scale -q
```

Run the opt-in 10,000-member load:

```
RUNEVIDENCE_SCALE_WORKSPACE_FULL=1 python -m pytest -m scale -q -k v3_load_cap
```

Run the opt-in declared-load rows:

```
RUNEVIDENCE_SCALE_DECLARED_LOAD=1 python -m pytest -m scale -q -k declared
```

Run only the opt-in declared-db rows:

```
RUNEVIDENCE_SCALE_DECLARED_LOAD=1 python -m pytest -m scale -q -k declared_db
```

Run only the opt-in row-route rows:

```
RUNEVIDENCE_SCALE_ROW_ROUTE=1 python -m pytest -m scale -q -k row_route
```

Run only the opt-in full-set rows:

```
RUNEVIDENCE_SCALE_FULL_SET=1 python -m pytest -m scale -q -k full_set
```

The advisory CI job `scale memory (advisory)` runs on `ubuntu-latest` with
Python 3.12, an 80-minute timeout, `RUNEVIDENCE_SCALE_REQUIRED=1` and the
single step `python -m pytest -m scale -q`. The `ubuntu-latest` pin is what
guarantees `/proc`; the environment variable only turns an unavailable counter
into a failure. The job is advisory and is not part of the required ruleset or
the test matrix.

The default test job timeout is 25 minutes
(`.github/workflows/ci.yml:37`). That pytest job wrapper is a CI capacity guard,
distinct from the scale and operation deadlines. The measured slowest test step
is 672 s and the slowest job about 775 s, leaving about 725 s of the 1,500 s
limit. The 120 s Ubuntu and 180 s Windows design targets and the advisory
80-minute job are unchanged.
The last Python 3.10 run recorded a 775.59 s test step, also inside the 1,500 s
limit.

## 9. Known observations

These are recorded here.

- **Member load (F-S1).** Fixed. `_resolve_members` compared every member with
  every other member, `N^2` resolves, at 4.9 s for 500 members, 19.4 s for 1,000
  and 78.3 s for 2,000 in this harness, about 4x per doubling. A two-phase scan
  now resolves member 0 against each later member in declaration order, then
  looks up the remaining outers in a map of resolved paths, so each member is
  resolved once. V3-load measures 0.3 s at 2,000 members, a margin of about
  239.7 s to the 240 s bound. The opt-in V3-load-cap measures 1.8 s at 10,000.
- **Two-copy reads (F-S2).** The scan reader allocates a `bytearray` and then
  copies to `bytes`; V4 measures 2.00x at 256.0 MiB on the 128 MiB file and
  V2-csv measures 2.00x at 100.2 MiB on its 50 MiB file.
- **CSV snapshot copy (F-S3).** `check_targeted_results` copies a non-`bytes`
  snapshot before the CSV profile. V2-csv passes `bytes`, so it does not fire.
- **Mixed-baseline conformance gap (F-S4).** The delivered 16 MiB tests use
  different baselines (`VmRSS` then `VmHWM`, or `VmHWM` on both sides) and do
  not write `clear_refs`. Their thresholds do not change here, and their
  numbers are not comparable to this harness.
