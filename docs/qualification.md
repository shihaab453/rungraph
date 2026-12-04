# RunGraph qualification record

This page records the evidence behind the statuses in
[docs/product-completion.md](product-completion.md). It is an engineering record, not a
release announcement. RunGraph remains an alpha: nothing here is published to a package
index, tagged or version-bumped.

## Capability status

Every primary capability in the completion contract is `COMPLETE` except two deliberate
platform bounds, F3 and B6, listed under Limitations.

| Area | Status | Evidence |
| --- | --- | --- |
| A1 frozen versioned schemas, migration | COMPLETE | schemas 0.1–0.11; `tests/test_schema_freeze.py`, `test_cli_migrate.py` |
| A2 generic ingestion | COMPLETE | generic adapter; empty scans refuse with exit 2 |
| A3 Lightning/Keras/Sacred/W&B/Hydra/MLflow/TensorBoard adapters | COMPLETE | adapter packages and tests; W&B local summaries, Sacred JSON-pointer metrics, TF2 media 0.10 |
| A4 result/claim/evidence/relationship/run/artifact authoring | COMPLETE | `runevidence result/evidence/relationship/run/artifact`; `tests/test_authoring.py`, `tests/test_run_authoring.py`, `tests/test_artifact_authoring.py` |
| A5 condition authoring 0.2–0.11 | COMPLETE | `conditions`; `tests/test_cli_conditions.py` |
| A6 source/environment capture | COMPLETE | `capture`; `tests/test_cli_capture.py` |
| A7 safe mutation | COMPLETE | backups, stale-byte checks, POSIX admission lock |
| B1–B5 file, value, graph, batch, unreadable input | COMPLETE | core checks; full suite |
| B6 directory artifacts | BOUNDED (Linux only) | guarded recording and re-verification; non-Linux filesystems fail closed |
| C1–C5 detail, lineage, impact, coverage, comparison, statistics | COMPLETE | analysis routes including `compare`, `matrix`, `leaderboard`, `stats`, `runs`; tests |
| C6 recorded-condition comparability 0.1–0.11 | COMPLETE (experimental verdict) | `comparability`, preflight; tests |
| C7 evidence-aware comparison | COMPLETE | `assess`; `tests/test_cli_assess.py` |
| C8 change analysis between snapshots | COMPLETE | fingerprint/diff/review-gate routes |
| D0–D6 workspace composition | COMPLETE | `rungraph` CLI; workspace tests, examples, `stats`, `runs` |
| E1 every route documented | COMPLETE | README reference; docs-contract route test |
| E2 TensorBoard, W&B and workspace examples | COMPLETE | `examples/tensorboard-scalars`, `examples/wandb-summary`, `examples/workspace-study` |
| E3 packaging and fresh install | COMPLETE | packaging advisory + `wheel-smoke` job |
| E4 platform behaviour stated | COMPLETE | README Platform behaviour |
| E5 machine-readable output documented | COMPLETE | README Machine-readable output |
| E6 end-to-end acceptance | COMPLETE | `tests/test_e2e_qualification.py` |
| F1 MLflow summary freshness | COMPLETE | schema 0.1/0.2 verification and refresh (RE-10) |
| F2 MLflow metric memory | COMPLETE | 50 MiB / 1M rows / 64 KiB line caps (ML-1) |
| F3 writer concurrency | BOUNDED | POSIX directory flock; Windows keeps the unlocked writer behavior |
| F4 resource and depth limits | COMPLETE | bounded readers, killing tests, and advisory scale measurement under 300 MiB / 2.5x |

## Verification evidence

- **Full suite**: 7,847 passed, 167 skipped, 236 deselected and 7 subtests on Python 3.12 with
  all three differential bases active; the local run at the final head also matches the CI
  ubuntu 3.10 latest count. The default suite deselects the 236 `scale` nodes: 23 earlier scale
  nodes, 10 discover preflight nodes, 18 declared-load nodes, 6 declared-db nodes, 19 row-route
  nodes, 54 full-set nodes, 7 single-pass nodes, 2 write-side cap nodes, 90 full-set base arm
  nodes and 7 pre-cap read nodes, 236 in total.
  The last Python 3.10 minimum-deps run with pydantic 2.6.4 recorded 7,844 passed, 170 skipped,
  236 deselected and 7 subtests; the CI ubuntu 3.14 latest run also recorded 7,844 / 170 / 236.
- **Scale and memory (advisory)**: `tests/test_scale_memory.py` measures peak additional resident
  memory and wall time for an exact 128 MiB TensorBoard snapshot, its 128 MiB + 1 refusal, an exact
  50 MiB CSV snapshot and its +1 refusal, 10,000 TensorBoard results, a 16 MiB workspace document
  with 10,000 claims, a 2,000-member workspace load and an opt-in 10,000-member load; every
  delivered vector asserts at most 300 MiB and, where the input dominates, 2.5 times the input.
  The 18 declared-load nodes are opt-in and record-only: they are skipped unless
  `RUNEVIDENCE_SCALE_DECLARED_LOAD=1` and record a measured reduction, not a bound.
  The six declared-db nodes, `db-check` and `db-export` over the heavy, heavy-padded
  and small fixtures, are opt-in and record-only under the same guard: they assert no
  peak or ratio bound.
  The 19 row-route nodes, `stats`, `leaderboard`, `compare`, `matrix` and `runs` over the
  heavy and tiny fixtures, are opt-in and record-only under `RUNEVIDENCE_SCALE_ROW_ROUTE=1`.
  The `stats`, `leaderboard` and `compare` rows carry three-run median reductions, each inside
  the 8 MiB control band, and no row asserts or claims a bound.
  The 54 full-set nodes, `validate`, `report` without `--baseline`, `impact`, non-detail
  `graph`, the `_author` patch, the two residuals and the heavy, padded, rich-object, near-cap,
  small failed/duplicate and streamed baseline fixtures, are scale-marked. The 53 rows behind
  the guard are opt-in under `RUNEVIDENCE_SCALE_FULL_SET=1`, the measurement rows among them
  are record-only, and the remaining node checks the band formula only. No full-set row
  asserts a peak or ratio bound.
  `docs/scale-measurement.md` records the method,
  its Linux-only limit and the budgets (F4 acceptance: `docs/product-completion.md:129`). The
  vectors run in the separate advisory `scale memory` job, not in the default suite.
- **Monorepo CI**: Ubuntu and Windows × Python 3.10 and 3.14, plus minimum dependencies on
  3.10; the packaging advisory and the install-and-run wheel smoke run on every pull request.
- **Wheel smoke**: all eight wheels build, install into a clean venv, and run
  `runevidence init/validate` and `rungraph discover/init/validate`.
- **TensorBoard byte refresh, phase 1**: `rehash --refresh-locators` verifies every
  recorded schema-0.5 to 0.11 scalar locator from one protected snapshot with the
  schema-keyed scanner `validate` uses, updates only artifact digest/size,
  requires values to match, and refuses unsupported targets before reading.
- **TensorBoard byte refresh, phase 2**: the same command verifies all nine
  TensorBoard locator kinds (scalar, string, histogram, image, audio, tensor,
  TF2 image, TF2 audio, TF2 histogram) on schemas 0.5 through 0.11, comparing
  each exactly as `validate` does, and leaves only jsonl/csv-cell/pointer/
  locator-less results on a target unhandled. Covered by
  `tests/test_refresh_locators.py`.
- **Rescan and merge**: `rescan` folds new TensorBoard observations into an existing
  schema 0.5 to 0.11 manifest without rewriting authored entries, under one folder
  lock and one atomic replacement, reporting ten classes plus `skipped` in text or in
  one `runevidence-rescan-v1` document. A refusal, a dry run and every pre-write
  validation or cap leave the manifest byte-identical and create no backup. Forced
  `init` over a manifest that still holds data reports the loss and needs
  `--accept-loss`, bound to the bytes that were reported. Covered by
  `tests/test_rescan_core.py`, `tests/test_rescan_cli.py` and
  `tests/test_rescan_init.py`, with 12 mutation probes that each kill a named test.
- **Schema 0.11 (P3)**: structured TF2 `[k,3]` histograms, covered by
  `tests/test_schema_0_11.py`, `test_schema_0_11_migration.py`, `test_cli_tf2_histograms.py`
  and `test_tensorboard_tf2_histograms.py`.
- **Targeted proof**: RE-10/ML-1 have 12 mutation probes that each kill a named test, plus an
  end-to-end MLflow lifecycle; the workspace layer has document, discovery, graph, claim,
  report, impact, compare, authoring and baseline tests, including explicit tests for impact
  through a run input, multiple producers, whitespace-only authoring text and ambiguous
  member endpoints; the examples are kept clean by `tests/test_examples.py`.
- **Realistic experiments**: `examples/dogfood-sklearn` (a real scikit-learn training run with
  two models) and `examples/dogfood-mlp-sweep` (a real preprocessing stage plus a three-job
  learning-rate sweep) are committed with their reports; `examples/tensorboard-scalars` holds
  real event bytes; `examples/workspace-study` composes two members.

## False-clean probe

Every capability class was exercised through its documented success path with a condition that
should have failed. The probe worked on copies of the examples and fresh temporary folders and
checked both the exit code and the visible output:

| Class | Condition that should fail | Observed |
| --- | --- | --- |
| `init` (generic, Lightning, Keras, Sacred, Hydra, MLflow, TensorBoard) | empty folder | exit 2, no manifest written |
| `validate` / `inspect` | changed value in a tracked file | hash mismatch, value mismatch and the affected claims at risk; exit 1 |
| `validate-batch` | one changed manifest | that manifest fails, aggregate exit 1 |
| `rehash` / `add` | unknown target, duplicate ID, already-tracked path | exit 2, nothing written |
| `migrate` | downgrade or unavailable target | exit 2, nothing written |
| `conditions` | malformed patch | exit 2, manifest byte-identical |
| `capture` | folder outside a git repository | exit 2, nothing written |
| `result` / `evidence` / `relationship` authoring | dangling reference, duplicate ID, malformed or invalid-UTF-8 file, missing or non-string `id` | exit 2, nothing written, no traceback |
| `run` / `claim` / `lineage` / `impact` | unknown ID | exit 2 |
| `coverage` / `coverage-gate` | selected structural flag | gate exit 1; coverage labels the claim |
| `fingerprint-compare` / `review-diff` / `impact-diff` / `review-gate` | changed file bytes | not their domain: they state that recorded assertions only were compared and point at `validate` |
| `comparability` | no recorded conditions | exit 2 (unavailable); preflight with the same pair exits 1 (not ready) |
| `assess` | changed artifact or value | target evidence errors, `NOT PERMITTED`, exit 1 |
| `assess` | selected result without a locator | `results.<side>.state = unverified`, `NOT PERMITTED`, exit 1 |
| `discover` / `init` (workspace) | empty root; existing document without `--force` | exit 2 |
| `validate` / `report` (workspace) | member evidence error | exit 1; unresolved references and cycles are named claim states, and `graph --fail-on-unresolved` exits 1 |
| workspace authoring | path escape, duplicate member path, stale SHA, malformed or non-object file, wrong patch envelope, operation without its payload, missing claim `id` | exit 2, no traceback, document byte-identical |
| workspace strictness | uncited claim warning with `--strict` | exit 1 and `"exit_code": 1` in JSON, for `validate` and `report` |
| workspace graph | unknown member or unknown workspace-claim reference | named unresolved node; `graph --fail-on-unresolved` exits 1 |
| workspace `impact` | unknown node | exit 2 |
| `inspect` | untracked file in the folder | reported as an info line, exit 0 (the documented meaning of `inspect`) |

The probe found and fixed these defects, each with a regression test:

- `result`/`evidence`/`relationship --file` and workspace `claim`/`relationship --file`
  raised a traceback on malformed JSON, invalid UTF-8 or a missing `id`; `patch` accepted a
  non-object file and discarded the supplied format/version. All now refuse with exit 2,
  write nothing and print no traceback, and `patch` validates its `rungraph-patch` 0.1
  envelope (`tests/test_authoring.py`, `tests/test_rungraph_authoring.py`).
- A patch operation missing its payload raised `KeyError`; it now refuses with a named
  message (`tests/test_rungraph_authoring.py`).
- A result ID that was not a string raised `TypeError`; required IDs and reference names are
  now checked as non-empty strings (`tests/test_authoring.py`).
- Workspace and member claims with an unresolved support reference were not `at-risk`, and a
  member claim did not follow relationship and dependency-closure errors, including the
  inputs of a cited result's run. Claim states and `report`/`impact` now share one
  dependency-direction closure, with `input_to` traversed from the run to its artifacts
  (`tests/test_workspace_graph.py`).
- An unknown member, unknown workspace-claim or ambiguous duplicate-ID member reference
  disappeared from `graph`'s unresolved list, raised `KeyError`, or was silently dropped;
  all are now named unresolved nodes, so `graph --fail-on-unresolved` exits 1, and new
  workspace claims/relationships into a member with duplicate IDs are refused
  (`tests/test_workspace_graph.py`, `tests/test_rungraph_authoring.py`).
- `report --strict --json` ignored strictness, and `validate --strict --json` printed
  `"exit_code": 0` before returning 1. Both now apply strictness before printing
  (`tests/test_rungraph_cli.py`).
- `result remove` and `evidence remove` wrote a document whose remaining claims still cited
  the removed object; they now refuse and point at the citing references
  (`tests/test_authoring.py`).
- The manifest authoring routes did not take the folder admission lock; they now participate
  in the same POSIX lock as the other writers (`tests/test_cli_writer_admission.py`).
- The README command reference did not name the workspace routes, and the workspace guide
  claimed `--json` for `graph`/`impact`; both are corrected and the docs-contract test now
  covers the workspace parser (`tests/test_docs_contract.py`).
- `assess` treated a manifest with no error findings as intact and permitted the comparison
  even when a selected result had no source locator, including every recorded-only 0.1/0.2
  result that is not a verifiable MLflow summary. Each selected result is now classified
  `verified`, `unverified`, `failed` or `missing`; `PERMITTED` requires both selected values
  to be `verified`, and an unavailable conditions verdict names its closed failure code
  (`tests/test_cli_assess.py`). Recorded-only comparison remains available through
  `comparability` and `compare`.
- Workspace verification could report success after a member changed: a member manifest that
  loaded once but could not be re-read or checked was skipped, so `validate` exited `0` and
  the member claim stayed `supported`. A manifest replaced with a different valid document
  passed the same way. A check failure or a snapshot-digest change is now an error, and every
  dependent claim — the member's evidence and workspace claims citing its results, artifacts
  or runs — is `at-risk`; `report`/`validate` exit `1` (`tests/test_workspace_graph.py`).
- Workspace creation renamed the previous document before an unlocked, non-atomic write, and
  accepted IDs the reader rejects. `init` now validates first, holds the workspace lock,
  replaces atomically and keeps a backup copy, so a failed `--force` leaves the document
  intact (`tests/test_rungraph_cli.py`).
- A member folder could be a symlink outside the workspace or be swapped for one after the
  containment check, `compare`/`matrix` raised `TypeError` on structured 0.8-0.11 values, a
  declared `manifest` filename was ignored by some readers and dropped by `init --force`, and
  Sacred resolved a path and then read it through a separate call. Member folders must now be
  physical and in-root, manifests are read through the protected walk with a digest check,
  structured values are serialized, the declared filename survives forced init and is the
  authority everywhere, and Sacred refuses hosts without protected descriptor reads
  (`tests/test_workspace.py`, `tests/test_rungraph_cli.py`,
  `packages/runevidence-sacred/tests`).
- Recursive scans and workspace claims were not all bounded: a deep folder could omit a file,
  workspace discovery accepted more folders than its stated cap, the MLflow walk had no depth
  bound, a 1,100-claim chain raised `RecursionError`, and Sacred allocated an oversized
  document before its cap. Scans now stop at depth 64, 10,000 folders and 1,000,000 files,
  claim states are evaluated iteratively, and Sacred reads through the capped reader
  (`tests/test_files.py`, `tests/test_workspace.py`, `tests/test_workspace_graph.py`,
  `packages/runevidence-mlflow/tests`).

- The blind external evaluation of real TensorBoard logs found and fixed: a `rehash`
  refusal that blocked unrelated files whenever any structured locator existed; step-baked
  adapter names that blocked cross-run comparison (now opt-in `--latest`); missing CLI routes
  for `dataset_id`, run authoring and run/artifact inventory; `--file` shapes absent from
  help (now in `docs/authoring-files.md`); text reports that omitted claim text and finding
  messages; and an init summary that omitted extracted results. Related additions include
  single-manifest/workspace `stats`, `runs`, `graph --detail`, workspace `--text`, and
  `adapters --json` (`tests/test_cli_locator_0_3.py`, `tests/test_metric_latest.py`,
  `tests/test_run_authoring.py`, `tests/test_artifact_authoring.py`,
  `tests/test_cli_stats.py`, `tests/test_cli_runs.py`, `tests/test_workspace_stats.py`,
  `tests/test_workspace_runs.py`, `tests/test_rungraph_cli.py`).
- `run --add/--edit` validates schema-0.2+ condition selectors with the same rules as the
  `conditions` command, so a missing or wrong-kind selector cannot be authored
  (`tests/test_run_authoring.py`).

No command reported a false success: every failing condition either changed the exit code or
was named in the output as a state or warning. Where a route deliberately compares recorded
assertions rather than bytes, its output says so and directs the user to `validate`. In
particular, a member that cannot be verified can no longer leave a `supported` claim behind.

## End-to-end scenarios

The qualification harness records two experiments from scratch with `init`, authors a
result and a claim in each, composes them with `rungraph init` plus a cross-member claim, and
runs the lifecycle through the documented commands:

1. Record and validate both experiments (`--strict`).
2. Compose the workspace; validate it and compare one metric across members.
3. Change a recorded metric value; member and workspace validation fail, `report` labels the
   affected claims `at-risk` (never `supported`), and `impact` names the cross-member claim.
4. Accept the intended change with `rehash`; member and workspace validation are clean and
   the comparison shows the new value.
5. Negative paths: a malformed patch operation is refused with exit 2, no traceback and an
   unchanged document; removing a cited result is refused; a member removed after it loaded
   becomes an error with at-risk claims.

A second lifecycle composes adapters instead of one adapter: a Sacred run folder and a
Lightning `version_*/metrics.csv` are ingested with their own adapters, one workspace spans
both, `compare` reads the same metric from each, and editing the Sacred value makes member
and workspace validation fail with the workspace claim `at-risk`. The fresh-install wheel
smoke repeats the same multi-adapter composition from installed wheels.
(`tests/test_e2e_qualification.py`, `.github/workflows/ci.yml`).

Negative paths are covered throughout the suite: missing/changed bytes, dangling and
ambiguous references, duplicate IDs, path escapes, unresolved cross-member references, claim
cycles, over-cap readers, malformed hooks, stale documents, refused writes and empty scans.

## Completion criteria

| Criterion (§4) | Evidence |
| --- | --- |
| 1. Scope defined and defensible | contract §1–§3; the delivered surface is the one the Phase A audit identified |
| 2. Every P0/P1 `COMPLETE` or bounded | capability table above; F3 and B6 are `BOUNDED`, with their named constraints in Limitations |
| 3. Capabilities work together | `tests/test_e2e_qualification.py`; README command reference; committed examples |
| 4. Guarantees fail when broken | 12 mutation probes for RE-10/ML-1; negative-path suites; the false-clean probe above |
| 5. Known correctness problems resolved or bounded | RE-10 and ML-1 fixed; F3 and directory artifacts bounded as stated |
| 6. Realistic multi-run, multi-tool experiment with corruption and propagation | `examples/dogfood-sklearn` (two real models), `examples/dogfood-mlp-sweep` (three-job Hydra sweep with two claims), `examples/workspace-study` (composition); the end-to-end harness corrupts a value and follows the claim-at-risk propagation |
| 7. Clean install, packaging and platform matrix | `wheel-smoke` (clean venv, eight wheels, both console scripts); seven CI jobs on Ubuntu, Windows and macOS, Python 3.10/3.12/3.14, minimum dependencies on 3.10 |
| 8. Evidence recorded and reproducible | this page, the exact commands below, and the full suite counts |
| 9. Limitations distinguished | the Limitations section, the README platform section, and the experimental comparability verdict |
| 10. No blocker contradicts the statuses | no unresolved blocker is recorded; the false-clean probe is closed |

## Limitations

- **F3, writer concurrency**: the built-in writers take a cooperative POSIX directory lock
  where the host provides it and exit `BUSY`/`LOCK_UNAVAILABLE` otherwise. Windows keeps the
  unlocked writer behavior with byte-level stale checks only. Editors and older versions are
  never locked out.
- **Comparability verdict**: the recorded-condition comparison remains experimental. It
  establishes only that five recorded dimensions matched; it is not artifact integrity,
  reproducibility, statistical equivalence or scientific truth.
- **Directory artifacts**: read-only checking is Linux-only and authoring is Linux/ext4 only;
  other filesystems fail closed, and Windows is not claimed.
- **Keras, Lightning, Sacred and W&B adapters**: all require POSIX directory-descriptor
  support for protected reads; hosts without it refuse `--adapter keras`, `--adapter
  lightning`, `--adapter sacred` or `--adapter wandb` rather than fall back to an
  unprotected read. The generic adapter remains available.
- **Adapters**: the MLflow adapter reads a local file store only; no tracking server, remote
  URI or network access.
- **Accepted changes**: `rehash` records the new bytes and value; it does not re-adjudicate
  whether a claim's wording is still true. `supported` remains an evidence state, not a truth
  judgement.
- **Release**: no tag, version bump or package-index publication. Installation is from the
  repository or a locally built wheel.

## Reproducing the baseline

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]" -e ./packages/runevidence-tensorboard \
  -e ./packages/runevidence-mlflow -e ./packages/runevidence-hydra \
  -e ./packages/runevidence-sacred -e ./packages/runevidence-keras \
  -e ./packages/runevidence-lightning -e ./packages/runevidence-wandb
python -m pytest
runevidence validate examples/tensorboard-scalars --strict
rungraph validate examples/workspace-study --strict
```

The full command reference is in the README; the workspace guide is
[docs/rungraph-workspace.md](rungraph-workspace.md).
