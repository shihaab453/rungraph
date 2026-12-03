# Row-route streamed load (design RFC): direction A, progressive admission

Status: design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at `239103726594bf3ec7b64f27d4dfa7029e5e1084` (`2391037`). It changes no source, test, schema, cache, export, flag, writer, release or authority. No number below is a bound. Every figure is labelled measured, one-run, median, indicative, probe or arithmetic where it appears, and section 2 labels each figure by source. Section 11, added after the change landed, records the implementation as built on `main` at `2fc841a`; it does not rewrite sections 1 to 10, and it says where a design figure is superseded.

## 1. Summary and scope

This is one RFC for direction A, progressive per-route admission. The streamed initial load is applied to all five row routes (`compare`, `matrix`, `runs`, `stats`, `leaderboard`), so the code change is uniform. The measured memory-reduction claim is narrower than the code change: it is carried only by `stats`, `leaderboard`, `compare` and plain `runs`. Plain `runs` joins the claim last, only after the `params`, `conditions` and `--summaries` arms in section 7. `matrix` is record-only, with its groups times distinct metric names cell term named and left unbounded. Both `runs --metadata` emitters are record-only, with the alias-plus-emitter term named and left unbounded.

The change is a call-site and private-helper change. Each route calls the existing private `_load_workspace_core`, iterates the resolved members in declaration order, reads and parses one member manifest at a time, builds that route's rows, and releases the model and its source bytes before the next member is read. The generator drops the yielded model and source after the yield, and the caller drops its loop variable at the end of each iteration, so the previous model is dead before the next parse begins. The memory term is one resident model at a time plus its source-byte transient, with the source bytes released after the parse, and during a parse the new model is the transient (section 5). No route retains the full `Manifest` mapping. The resolved member map stays complete because `compare` needs `manifest_path` for its pairwise rereads and `runs` needs the ids for its member check.

A route that fails parity keeps its `load_workspace` call in this unit and is not shipped as a parity-broken streamed route (sections 4.1 and 7). There is no cap, refusal, refusal text, exit-code change, flag, schema, cache, export, writer, release, authority or public API change. `load_workspace` and `LoadedWorkspace` keep their signature, return type and shape. `docs/scale-measurement.md` keeps its four-family claim and this document does not extend it to these routes.

## 2. Evidence

The canonical heavy fixture is 1,000 declared members at depth 1, paths `member-%05d`, 59,000-byte dense schema 0.3 manifests, a 38,087-byte document and `P = 0`. The source column separates the evidence sets: measurement report figures are from the row-route measurement report on this fixture, probe figures are direction-round probes on an earlier fixture and are not figures from this unit's measurement report, and arithmetic figures are computed from a cap or a probe, not run.

| Quantity | Value | Label | Source |
| --- | --- | --- | --- |
| Five routes at 1,000 members, MiB delta | 1,391.6 to 1,392.7 | Measured, three-run medians | Measurement report |
| The same routes at 250 members | about 349.3 | Measured, three-run medians | Measurement report |
| 1,000 to 250 ratio | 3.984 to 3.987 against 4.000 | Measured, derived | Measurement report |
| Payload-free 175-byte arm at 1,000 | 7.48, 7.39, 6.49, 6.44, 8.21 MiB | Measured, three-run medians | Measurement report |
| One 37 MiB, 600,000-result manifest | 609 MiB peak | Measured, one-run | Probe |
| Arithmetic at the 50 MiB `MAX_FILE_BYTES` cap | about 820 MiB | Arithmetic, from the probe | Derived |
| Matrix cell | about 1.05 KiB per value cell, about 193 B per missing cell | Measured from the control | Measurement report |
| Matrix after JSON emission, 750 members | 596.03 MiB | Measured, one-run | Probe |
| Matrix with 1,000 distinct metric names | 1,059.8 MiB | Measured, one-run | Probe |
| `compare50` | 75.54 MiB, 21.96 s, 1,225 pairs, 2,450 `load_manifest`, 2,500 parses | Measured, three-run medians | Measurement report |
| `runs --metadata --json` at 250 | 921.2 MiB | Measured, median | Measurement report |
| Plain and text `runs` at 250 | 349.3 MiB | Measured, median | Measurement report |
| `runs --metadata` output at 1,000 | 317,075,146 bytes | Measured, one-run | Measurement report |
| Emitter multiplier | 7.5x measured, 8.6x on a variant | Measured, not a constant | Measurement report and probe |

The 609 MiB, 596.03 MiB, 1,059.8 MiB and 8.6x rows are direction-round probes, not figures from this unit's measurement report, and they are labelled probe above. The earlier 349.0 MiB figure is also a probe: the measurement report records 349.3 MiB for plain and text runs at 250, and 349.3 is the value used here. The 0.23 and 0.24 KiB per-result figures that appear in section 5 are probes too, and they remain only as the pre-admission re-derivation step in section 7, not as admitted figures.

The uniform 1.385 MiB per member term is the retained `Manifest` model, not the route. The payload-free arm is the core-plus-rows class and is the basis for expecting a streamed route to land near it, but it is an inference about the streamed route, not a measurement of it. Section 7 measures the streamed code itself.

Two falsifier shapes constrain what the evidence means. At fixed N, a row-heavy manifest set must show a peak set by the largest single manifest parse, not by N times manifest bytes; if it scales with N times bytes, the mapping is still retained. Section 6 names the metric and the pass rule. The single-large-manifest arm uses a manifest near the 50 MiB file cap with many results, and the near-cap `compare` arm uses at least two matching metric rows from that same manifest, so a pair is live. The pair term is a resident baseline model plus the target's full parse transient plus the bridge projection, not two parsed models. The near-cap pair total is stated as arithmetic in section 4.2.

## 3. Mechanism

### 3.1 One private streamed member pass

Add one module-private generator in `src/runevidence/workspace_consumers.py`:

```
def _streamed_manifests(root, members):
    from .manifest import ManifestLoadError, parse_manifest_source
    from .workspace import read_member_manifest

    for item in members.values():
        try:
            source, _digest = read_member_manifest(root, item)
            manifest = parse_manifest_source(item.manifest_path, source).manifest
        except (ManifestLoadError, OSError, ValueError):
            continue
        yield item, manifest
        del manifest, source, _digest
```

The caller consumes it with a matching release:

```
for item, manifest in _streamed_manifests(root, members):
    rows.extend(_manifest_rows(item.member, manifest))
    del manifest, item
```

`members` is the resolved map returned by `_load_workspace_core`. Its insertion order is the document's declaration order, because `_resolve_members` walks `document.members` in that order. The generator makes exactly one `read_member_manifest` and one `parse_manifest_source` call per resolved member, in that order. The caught tuple is the same `(ManifestLoadError, OSError, ValueError)` as `load_workspace`. A member whose manifest fails is skipped, exactly as `value_rows` and `runs_data` skip `item.manifest is None` today.

The `del` after the yield runs when the caller asks for the next member, and the caller's `del` runs at the end of each iteration, so both references to the previous model and its source bytes are gone before the next read and parse begin. The source bytes are up to `MAX_FILE_BYTES` (50 MiB) for the member being parsed, and they are transient: they are released after the yield and are not retained. Without those two releases the generator would keep `manifest` and `source` alive across the yield and the caller would keep its loop variable, so the previous model and source would be resident during the next parse.

Each resolved `LoadedMember` keeps `member`, `folder`, `manifest_path`, a `None` manifest, a `None` digest and a `None` error. The core already returns them that way. The streamed pass never writes `item.manifest`, so the map holds no model and no digest.

### 3.2 Route-specific private functions

Add one private function per route, all in `workspace_consumers.py`, each taking `root` and `members`:

- `_compare_streamed(root, members, metric, run, *, latest)` collects the same six-scalar `value_rows` dicts member by member, passes the full row list through the shared row seam first when requested, then filters by `metric` and optional `run`, then runs the existing post-filter body of `compare_data` over the rows and the full `members` map. The pairwise loop is unchanged and uses `left_member.manifest_path` and `right_member.manifest_path`.
- `_matrix_streamed(root, members, *, latest)` collects the same rows, passes the full row list through the shared row seam first when requested, then runs the existing `matrix_data` body: `metrics = sorted({row["name"] ...})`, `grouped` by `(member, run)`, then `sorted(grouped.items())` and `for metric in metrics`.
- `_stats_streamed(root, members, metric, *, latest)` collects the same rows, passes the full row list through the shared row seam first when requested, filters `metric`, then calls `stats_from_rows`.
- `_leaderboard_streamed(root, members, metric, direction, top, *, latest)` collects the same rows, passes the full row list through the shared row seam first when requested, then filters `metric`, sorts the full eligible list, ranks and slices to `top`.
- `_runs_streamed(root, members, member, *, include_metadata, include_summaries)` reads and parses every one of the N members, then applies the member filter after the parse and before `inventory_rows`, keeps the resulting rows, then sorts by `(member, run)`.

The public `value_rows`, `compare_data`, `matrix_data`, `stats_data`, `leaderboard_data` and `runs_data` keep their signatures and behavior. Factor the six-key per-result dict body at `workspace_consumers.py:244-255` into one private `_manifest_rows(member, manifest)` builder that both `value_rows` and the streamed functions call, so there is one six-scalar row builder and no copied body. Factor the tail of `value_rows` into one private `_finalize_rows(rows, latest)`: it applies `_latest_rows` once when requested and returns the row list, so `_latest_rows` has one call site in the row layer. Factor the row-to-envelope bodies into private helpers that both the public function and the streamed function call. That gives one per-result body and one row-shape body per route, with no copied emitter logic. The CLI `cmd_compare`, `cmd_matrix`, `cmd_runs`, `cmd_stats` and `cmd_leaderboard` bodies change only at the loader call: call `_load_workspace_core(Path(args.root))`, then the route's private streamed function. The `runs` unknown-member check stays in `cmd_runs` after `_runs_streamed` and before emission.

### 3.3 Exact rows and release point

| Route | Row built from one member | Retained after release |
| --- | --- | --- |
| `compare` | one six-scalar dict per result; the shared seam first on the full row list, then filter by metric and optional run; pair dicts are built later from rereads | rows and up to 1,225 pair dicts; no model |
| `matrix` | one six-scalar dict per result; the shared seam first on the full row list if asked, then `(member, run)` groups and one cell per metric, missing combinations included | rows and cells; no model |
| `stats` | one six-scalar dict per result; the shared seam first on the full row list if asked, then the metric filter, then `stats_from_rows` aggregates | rows and aggregates; no model |
| `leaderboard` | one six-scalar dict per result; the shared seam first on the full row list if asked, then the metric filter, the full eligible sort, rank and slice to `top` | all metric rows and the sorted eligible list, then `top`; no model |
| `runs` | one `inventory_rows` row per run for each member that passes the member filter, with counts and the declared fields | rows, plus `params` and optional `metadata` by reference, a `conditions` copy and optional `--summaries` copies |

### 3.4 The resident term and its three states

The route function does not store the model in any list, dict, closure or return value. `compare`, `matrix`, `stats` and `leaderboard` rows hold copies: `_json_value(result.value)` and five scalar fields. `runs` rows hold `params` by reference, a `model_dump` copy of `conditions`, the `started_at` string, and `metadata` by reference only when `--metadata` is set.

The term has three states:

1. Between members: no earlier model is resident. The resident set is the document, the resolved member map, the rows built so far, and the model of the member whose rows are being built, together with its source bytes until the generator resumes. After the yield the generator deletes `manifest`, `source` and `_digest`, and the caller deletes `manifest` and `item`, so the previous model and its source bytes are dead before the next read. The generator is exhausted and the loop variable deleted before emission or the pairwise pass, so no parsed model survives into output.
2. During a stream parse: the new model is the transient, built from source bytes that are transient too. The source bytes are up to `MAX_FILE_BYTES` per member and are deleted after the yield, so they are not retained.
3. During a compare pair: the baseline model is resident while the target parses, the target parse is the transient, and the bridge projection is built from both. Both rereads go through `load_manifest`, whose `Path.read_bytes()` has no size cap, so the 50 MiB per side is inferred from the earlier capped read in the stream, not enforced on the reread. The pair peak is about 820 MiB for the resident baseline model plus about 820 MiB for the target parse transient plus the bridge projection at the 50 MiB cap, about 1,690 MiB in total. That is arithmetic, not measured (section 4.2).

The between-member pin wraps `parse_manifest_source` and asserts at parse entry, before the call touches the new bytes, that zero `Manifest` referents from earlier members in the stream are live, and, on the target parse of a compare pair, that exactly one baseline referent is live. It runs with `gc.disable()` and never calls `gc.collect()`, so a pass proves refcount release, not a collection. It also asserts every referent is dead after the route function returns. The at-entry assert is required, not only the after-route assert, because a model that survives one iteration and is released later would pass the after-route form. Sub-objects aliased by a `runs` row can survive; the `Manifest` object itself does not.

### 3.5 Route rules that do not change

- `compare` keeps 1,225 pair calls, 2,450 `load_manifest` and 2,500 parses at 50 rows, the `len(out) > 50` short circuit that emits `unavailable: too-many-pairs`, baseline-before-target rereads, and the per-pair exception swallow.
- `runs --member` reads and parses all N members, applies the member filter after the parse and before `inventory_rows`, then `cmd_runs` performs the unknown-member check after `_runs_streamed` and before emission. Skipping reads would change the read count and the I/O trace, so it is forbidden.
- `--latest` is member-local. `_latest_rows` runs once, from `_finalize_rows`, on the full row list before the metric and optional run filters for `compare`, `stats` and `leaderboard`, and before grouping for `matrix`, matching `value_rows(latest=...)` followed by the filter in the current code. `_latest_rows` groups on `(member, run, base name)`, so no group spans members; applying it per member or once after the stream gives identical rows. The pin is one `_latest_rows` call site in `_finalize_rows` and none in a route function or the per-member builder.
- `matrix` uses the same stream but remains record-only for the claim because its cells are `groups times distinct metric names`, with a cell for every missing combination.

## 4. Behavior preservation

### 4.1 Byte-identical definition

For every route and flag combination that completes on the base, the head must be byte-identical in raw stdout, raw stderr and exit code, at the same absolute fixture path. "Raw" means bytes, not decoded text, so newline translation and encoding are exercised. The definition also covers ordered I/O traces and unchanged input bytes. These routes write no files, so no written-byte comparison is in scope.

Byte identity is scoped to runs that do not exhaust resources. `MemoryError` is a subclass of `Exception`, and both the `compare` pair loop in `workspace_consumers.py` and the comparability boundary in `run_comparability.py` swallow it into `unavailable`. A base run that emits `unavailable` under memory pressure may therefore print real statuses on the head, because the streamed load leaves enough memory for the pair to complete. That difference is a disclosed removal of a resource-exhaustion symptom, not a parity failure, and it is outside the byte-identity scope.

The comparison preserves:

- the core-first refusal order: document read, `MAX_WORKSPACE_BYTES` check, JSON decode and hooks, validation, `_resolve_members`, then member reads;
- the exact swallow tuple `(ManifestLoadError, OSError, ValueError)` at the member read and parse;
- the resolved map, including ids, `member`, `folder` and `manifest_path`, in declaration order;
- declaration read order and per-route emit order, including JSON key order through the untouched `_print_json`.

A row that fails parity stops that route's admission. That route keeps its `load_workspace` call in this unit and is not shipped as a parity-broken streamed route; no other route inherits its claim or its scope. A row that completes on the base but crashes on the head is a regression, not a disclosed removal. Cutover is separate from claim admission: a route that fails parity keeps `load_workspace` and is not cut over, whatever its memory measurement says.

### 4.2 Compare and runs specifics

`compare` keeps the 50-row pairwise arm and the 51-row unavailable boundary. At 50 rows it still makes 1,225 pairs, 2,450 baseline and target loads, and 2,500 parses; the 51st matching row still short-circuits before any pair call. Baseline is loaded before target, and a baseline load failure still short-circuits the target load. The near-cap row uses a manifest near the 50 MiB cap with at least two matching rows from the same manifest, so a pair is live. The pair term is a resident baseline model, plus the target's full parse transient, plus the bridge projection, not two parsed models. The pair peak arithmetic is about 820 MiB for the baseline model, about 820 MiB for the target parse transient and the bridge projection at the 50 MiB cap, about 1,690 MiB in total. The figure is labelled arithmetic because the 820 MiB is cap arithmetic and the bridge has no measured split. The arm records the measured peak; the arithmetic is not presented as a measurement or a bound.

`runs` keeps N member reads and N parses, applies the member filter after the parse and before `inventory_rows`, performs the unknown-member check in `cmd_runs` after `_runs_streamed` and before emission, then emits. The `--member`, `--metadata`, `--summaries`, `--json` and text combinations keep their current output, including the 240 and 80 character text truncations and the full-object serialization before truncation.

### 4.3 Matrix cell order and the removed crash class

`matrix` cell order is the byte-identity trap: cells are emitted by `sorted(grouped.items())` and then by the sorted metric list, with a cell for a missing combination. The streamed pass must feed the same row order and the same metric universe. Because this RFC does not admit `matrix` to the memory claim, a matrix ordering failure stops matrix parity but does not stop the other routes. It is still a parity failure for matrix.

The removed crash class is the uncaught resource-exhaustion class, of which `MemoryError` is the example, not the whole list. `parse_manifest_source` converts `RecursionError` to `ManifestLoadError`, so a deeply nested manifest is caught by the loop and is not an example of this class. On the streamed routes those allocations do not occur, so a shape that crashed on the base may now complete. The same resource-exhaustion scope applies to `compare`: a base run that emits `unavailable` because the pair loop swallowed a `MemoryError` may print real statuses on the head, and byte identity covers only runs that do not exhaust resources. This is a disclosed symptom removal, not a matrix ordering or parity issue. The class does not include the output-bound cases: a high-metric matrix and `runs --metadata --json` can still exhaust memory at emission, before or after the change, and they are not claimed.

## 5. Memory statement

The structural statement is O(document + resolved members + one parsed model and its transient parse state, two models during a compare pair + route rows + emitted bytes). There is no retained `Manifest` mapping and no retained source bytes. The release in section 3.1 removes the second resident model and the retained source bytes that a naive generator would keep across the yield. The three unbounded terms are named and measured:

1. The per-manifest parse transient. The input file is capped by `MAX_FILE_BYTES` at 50 MiB, but the parsed model is larger: one 37 MiB, 600,000-result manifest peaks at 609 MiB (probe, one-run), and the arithmetic at the 50 MiB cap is about 820 MiB. The term is one resident model plus its source-byte transient, which is released after the parse; during a parse the new model is the transient. The stream does not hold one parsed manifest per member, because the parse carries source bytes, a decoded string and validation intermediates on top of the finished model. During a compare pair the term is a resident baseline model plus the target's full parse transient plus the bridge projection (section 4.2). This term is not capped by this RFC.
2. Route rows. `compare`, `matrix`, `stats` and `leaderboard` rows are O(total results). `compare` also keeps the pair list, bounded at 1,225 pair dicts on the 50-row arm. `leaderboard` keeps all metric rows and performs a full eligible sort before it slices to `--top`, so its rows term is the metric row set, not `top` entries. `stats` keeps the rows and its aggregates. `runs` rows add `params` by reference, a `conditions` copy, optional `metadata` by reference and optional `--summaries` copies that `summarize_metadata` rebuilds. An earlier shape measured about 0.23 KiB per result plus about 0.24 KiB per result for `stats`; both are probes and are re-derived on the canonical shape in section 7 before any route is admitted.
3. Emitted bytes. The multiplier is measured at 7.5x the printed bytes on one shape and 8.6x on a probe variant, and it is never treated as a constant. `runs --metadata --json` measured 921.2 MiB at 250 against 349.3 MiB for text and 349.3 MiB for plain runs, with 317,075,146 output bytes at 1,000.

`matrix` cells are `groups times distinct metric names`, with a cell for every missing combination, at about 1.05 KiB per value cell and about 193 B per missing cell. That term is unbounded here and is why matrix is record-only. Both `runs --metadata` emitters are record-only because the alias plus emitter term is unbounded. The claim is per route and measured, not a bound. Nothing in this document extends the four-family 300 MiB or 2.5x claim in `docs/scale-measurement.md` to these routes.

## 6. Tests

Add `tests/test_row_route_streamed_load.py`, default-suite and not scale-marked, with additive rows only. It covers:

- Differential rows per route against the base on Linux, Windows and macOS at the same absolute fixture path. Each side is a subprocess of its own tree's CLI; the comparison is raw stdout, raw stderr, exit code and ordered I/O traces. The trace is a child-side record of `(function, absolute path)` in call order for `read_member_manifest`, `parse_manifest_source` and `load_manifest`, compared as data. Each child records `runevidence.__file__`, and the test asserts the head resolves under the head `src` and the base under the base `src`, so a `PYTHONPATH` miss cannot compare a tree against itself. The fixture tree is hashed before and after each run and must be unchanged.
- The differential base is the existing second pinned base, `RUNEVIDENCE_DIFF_BASE_DB` at `194ebf4`, and this RFC adds no third base. Between `194ebf4` and `2391037` only the two db route bodies in `rungraph_cli.py` changed, plus the two imports they need; `cmd_compare`, `cmd_matrix`, `cmd_runs`, `cmd_stats`, `cmd_leaderboard`, `workspace_consumers.py`, `run_inventory.py` and `run_comparability.py` are identical. The test asserts that provenance by reading both revisions from the local object store and comparing the five route function sources and the three module files, and it fails if any differs. A shallow checkout fetches the `2391037` object for this read only, which is not a third base variable and not a third worktree. If the assertion fails, the same variable pins `2391037` instead. The existing `RUNEVIDENCE_DIFF_BASE` at `11432aa` is untouched.
- The full flag matrix. Every supported cell is a differential row, in text and in JSON where both emitters exist:

| Flag | `compare` | `matrix` | `stats` | `leaderboard` | `runs` |
| --- | --- | --- | --- | --- | --- |
| `--member` | no | no | no | no | yes |
| `--metadata` | no | no | no | no | yes |
| `--summaries` | no | no | no | no | yes |
| `--json` | yes | yes | yes | yes | yes |
| text | `--text` | `--text` | `--text` | `--text` | default, no `--text` |
| `--latest` | yes | yes | yes | yes | no |
| `--metric` | required | no | optional | required | no |

`compare --run` and `leaderboard --direction` and `--top` keep their delivered behavior and their differential rows.
- `--latest` rows use real stepped names, such as `loss @ 5` and a lower `loss @ 3` in the same member and run, so the latest-first order, the base-name rewrite, the `step` field and the post-latest metric and run filters are compared against the base. A seam pin asserts `_latest_rows` has one call site, `_finalize_rows`, applied to the full row list, and that neither the per-member builder nor a route function calls it.
- Failing-member rows, one per route, each asserting raw stdout, raw stderr, exit code and the ordered read and parse trace: a member whose manifest file is missing, which `_resolve_members` refuses at `workspace.py:380` before any member read (core refusal); an invalid manifest, which `parse_manifest_source` rejects and the stream swallows, so the member contributes no row; and an over-cap manifest, above `MAX_FILE_BYTES`, which `read_member_manifest` refuses and the stream swallows as delivered. Each row compares against the base with the same read and parse counts.
- Counters: `read_member_manifest = N` and `parse_manifest_source = N` on every route, `load_manifest = 0` except `compare`, where the 50-row arm records 2,450 pair loads and 2,500 parses. A positive control runs `load_workspace` on the same fixture and shows N reads and N parses, so a wrong patch target cannot pass vacuously.
- The between-member pin in section 3.4: at each parse entry, zero earlier `Manifest` referents live on the stream, one baseline referent live on a compare target parse, gc disabled and no `gc.collect()`. A control `load_workspace` run on the same fixture shows live referents at the second call, proving the pin can fail. Every referent is also dead after the route function returns and before emission.
- Fixed-N varying-results and single-large-manifest fixtures. The apparatus is named: the default module measures an in-child `tracemalloc` peak (`tracemalloc.get_traced_memory()` maximum) at a fixed N, with one large manifest and the rest small; the opt-in scale rows use `VmHWM` from `/proc/self/status` on Linux in a fresh child. The pass rule is a band against the largest single-manifest parse: within the larger of that arm's three-run spread and 8 MiB of the largest single-manifest parse peak, or at most 2.0 times that peak. A peak that grows with N times manifest bytes fails the route.
- `compare` 50/51 boundary and near-cap arms, the latter with at least two matching rows from the same manifest, baseline-before-target order and the short circuit.
- `runs` member and flag combinations: `--member` known and unknown, with and without `--metadata` and `--summaries`, text and `--json`. The unknown-member row must still show N reads and N parses before the error.
- `matrix` record-only: cell order and counts are asserted, but no memory threshold is asserted.

No delivered assertion is changed or weakened. The new module is additive.

The default suite budget is under 40 s on `ubuntu-latest` and under 60 s on `windows-latest` for the new module. The default fixtures are small: 51 members with manifests for the `compare` 50/51 boundary, and at most 20 for the other default rows. The slowest measured default test leg is 573 s of the 900 s cap. The module target is under 120 s and setup is budgeted at 60 s, so the arithmetic is 753 s of 900 s with about 147 s of headroom. The 18-minute fallback, 1,080 s, is taken only if the measured leg plus the module plus setup exceeds 900 s; current evidence says it will not be needed. No production timeout, flag or public behavior changes.

The 1,000-member differential, the 250 and 1,000 scale arms, the single-large, near-cap, large-params, large-conditions and metadata `--summaries` arms are opt-in under one test-only `RUNEVIDENCE_SCALE_ROW_ROUTE=1` guard and are record-only. The fixed-N varying-results arm runs at small sizes in the default module; its near-cap and payload variants are opt-in.

## 7. Measurement

The measurement plan uses three fresh-child runs per claim route per revision, on the heavy fixture and the matching tiny fixture, at 250 and 1,000 members, in one session on the same host and filesystem. Every row records its post-reset baseline, absolute peak, delta, wall time, exit code, output bytes and counters. Reset proof is the `clear_refs` write and a reset gap within the delivered 512 KiB tolerance; a failed reset fails the row.

The same-route control is the matching tiny-fixture arm in the same session. A claim route passes when its heavy median delta is at most the control median plus the larger of the control's three-run spread and 8 MiB, or at most 2.0 times the control median. Parity alone is not acceptance; a row that preserves output but exceeds the band fails that route.

Additional arms:

- The single-large-manifest arm at fixed N, to show the peak is the one-parse transient and not N times manifest bytes. The arm passes only when the peak is within the band in section 6 of the largest single-manifest parse; a peak that grows with N times manifest bytes fails the route.
- `compare`'s near-cap arm with at least two matching rows from the same manifest. The arm records the measured peak. The arithmetic in section 4.2, about 1,690 MiB at the cap, is labelled arithmetic and is not a measurement or a bound.
- A large-params arm and a large-conditions arm at a fixed N. The same payload bytes are placed in `run.params` in the first arm and in `run.conditions` in the second, and each arm measures the retained term after the model dies. The two placements separate a reference from a copy: `params` is held by reference and `conditions` is a `model_dump` copy.
- A metadata-bearing `--summaries` row that exercises `summarize_metadata` on a whitelisted adapter payload, and measures the retained summaries copies after the model dies.
- The copy-versus-reference decision. `conditions` is a copy, while `params` and `metadata` are references. If the arms show retention of the payload in the rows, plain `runs` stays record-only. If they show no retention, plain `runs` may carry the claim. Plain `runs` is not admitted to the claim before these arms run and pass.
- Record-only `matrix` and `runs --metadata` rows, including both emitters and the 317,075,146-byte output shape at 1,000.

Before any route is admitted, the row cost is re-derived on the canonical heavy fixture at 250 and 1,000 members, with and without `stats`, and the derived per-result figure replaces the earlier shape's 0.23 and 0.24 KiB probes. No route is admitted on the earlier figures.

The row-route scale arms are record-only. They do not read or compare `PEAK_BUDGET_MB` or `RATIO_BUDGET`; they assert only the report shape, reset gap, exit code and row facts.

If a route fails its measurement, that route is not admitted to the claim, and the remaining claim routes carry their own claims independently. If a route fails parity, it keeps its `load_workspace` call in this unit and is not shipped as a parity-broken streamed route; no other route inherits its claim. If all claim routes fail, this RFC makes no memory claim and the change may proceed only as a parity-only change if the gate permits; no route inherits a claim by analogy.

## 8. Queued residuals

Each item below needs its own design and its own gate. None is part of this unit and none may be folded into its implementation.

- The matrix cell-term unit: a cell per group and distinct metric name, including missing combinations.
- The `runs --metadata` output and emitter unit: both emitters, the alias term and the measured multiplier.
- The full-set decomposition for `validate`, `graph`, `report`, `report --baseline`, `impact` and `_author`.
- Rows B to E from the earlier residual set, with their provenance still unresolved.
- The pre-cap document read, specified by `docs/pre-cap-read-rfc.md` with the implementation landing in the pre-cap read feature: the document read is bounded at the seam before the 16 MiB check.
- Any per-manifest byte cap or refusal before parse.
- The write-side asymmetry at `save_workspace`, where a writer can produce a document the loader later refuses.
- The discover coverage gaps recorded in the delivered discover work.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A copied body instead of the private streamed path | The AST pin asserts each route function calls the private streamed helper, contains no `load_workspace` call and no model-retaining loop. A model-retaining loop is one whose body keeps a `Manifest` alive across iterations, for example by appending it to a list, storing it in a dict, closing over it, or yielding it to a caller that does; a loop that parses one manifest, copies scalars into rows and drops the model at the end of the iteration is not model-retaining |
| An accidental public seam | No signature change, no new public type, no `manifests=False` parameter, and a pin that `_load_workspace_core` stays private and unexported |
| A retained alias mistaken for a retained model | The between-member pin targets the `Manifest` object at parse entry, not the sub-objects a `runs` row may hold, and runs with gc disabled |
| The compare near-cap pair is not measured with two models | The arm requires two matching rows from the same manifest so baseline and target overlap, and the pair total is labelled arithmetic until the arm measures it |
| Plain `runs` retains a large `params`, `conditions` or `metadata` payload | The placement and `--summaries` arms in section 7 run before admission, and retention keeps plain `runs` record-only |
| `runs --member` skips reads | The rule is read and parse all N, filter by member after the parse, call `inventory_rows` only for the filtered member, then check; the counter and I/O trace pin it |
| A second `_latest_rows` call drifts the rows | The seam pin asserts one call site in `_finalize_rows`, on the full row list, outside the per-member builder |
| Matrix ordering drifts | Matrix is compared byte for byte and remains record-only, so an ordering failure cannot be hidden by a memory claim |
| The emitter multiplier is treated as a constant | No constant is adopted; both metadata emitters are record-only and each measured row records its own output bytes |
| Host variance | Base, control and head run in one session on the same host, filesystem and absolute fixture path, with three fresh children and reset proof |
| The differential base drifts from the row-route code | The provenance assertion compares `194ebf4` with `2391037` and falls back to `2391037` if any route function or consumer module differs |
| Scale cost | The 1,000-member rows are opt-in and record-only; the default module uses small fixtures |
| Claim overreach | The claim is per route and measured, matrix and both metadata emitters are excluded, plain `runs` waits on its arms, and no sentence extends the four-family claim |

## 10. Acceptance criteria for the design gate

- One private streamed path per route, each calling `_load_workspace_core`, with no public parameter, no second public loader and no change to `load_workspace` or `LoadedWorkspace`.
- No public change: no cap, refusal, text, flag, schema, cache, export, writer, release, authority or public API change.
- Byte identity is defined for raw stdout, stderr, exit, ordering, I/O traces and unchanged input bytes, for rows that complete on the base and do not exhaust resources, with the differential base at `194ebf4` or `2391037` if the provenance assertion fails.
- Counters and pins are defined: N reads and N parses per route, zero `load_manifest` except compare's 2,450 pair loads, a between-member pin that asserts zero earlier referents and one baseline referent at parse entry with gc disabled, one `_latest_rows` call site in `_finalize_rows`, and the fixed-N band in section 6.
- The three unbounded terms are named and measured: the per-manifest parse transient, route rows and emitted bytes. Matrix cells and the alias-plus-emitter term are named for the record-only routes. The canonical-shape row cost is a required pre-admission measurement in section 7, and the large-params, large-conditions and metadata `--summaries` arms gate plain `runs`.
- A route that fails parity keeps its `load_workspace` call in this unit and is not shipped as a parity-broken streamed route, and cutover is separate from claim admission.
- No bound is claimed, every figure is labelled by source, and no sentence extends the four-family 300 MiB or 2.5x claim to these routes.
- Constants stay verbatim: `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`, `MAX_WORKSPACE_BYTES`, `MAX_MEMBERS`, `NESTING_BUDGET_MB = 200.0`, `CONSTRUCTION_LIMIT_BYTES = 144_004_437` and `MAX_FILE_BYTES`.
- No delivered test assertion is changed or weakened, and all new tests are additive.
- The full available-seat design gate closes before implementation starts, on this text and no earlier revision.

## 11. Implementation notes (as built)

This section records the delivered implementation after the row-route unit on `main` at `2fc841a`. It describes what shipped, not a new design, and it does not change the acceptance criteria above.

### 11.1 The private streamed generator

One module-private generator lives in `src/runevidence/workspace_consumers.py`: `_streamed_manifests(root, members)`. For each resolved member in declaration order it calls `read_member_manifest` once, then `parse_manifest_source` once, yields `(item, manifest)`, and after the yield deletes `manifest`, `source` and `_digest`. `source` starts as `None` before the `try`, and the `except (ManifestLoadError, OSError, ValueError)` arm sets `source = None` before `continue`. A member whose read or parse fails therefore binds no source bytes across the skip, and it contributes no row, exactly as the design required. The value-route collector `_stream_rows` and `_runs_streamed` both iterate the generator and delete `manifest` and `item` at the end of each iteration, so the previous model is dead before the next read and parse begin.

### 11.2 The shared row seams

`_manifest_rows(member_id, result)` is the one six-scalar row builder; both `value_rows` and every streamed value route call it, so there is no copied row body. `_finalize_rows(rows, latest, metric=None, run=None)` is the one row seam: it applies `_latest_rows` once to the full row list when `--latest` is set, then the metric filter and the optional compare run filter. `_latest_rows` now has that one call site in the row layer.

### 11.3 The five streamed routes and their call sites

Five module-private functions take the root and the resolved member map: `_compare_streamed`, `_matrix_streamed`, `_leaderboard_streamed`, `_stats_streamed` and `_runs_streamed`. `cmd_compare`, `cmd_matrix`, `cmd_runs`, `cmd_stats` and `cmd_leaderboard` call `_load_workspace_core(Path(args.root))` and then the route's streamed function. The public `load_workspace`, `LoadedWorkspace`, `value_rows`, `compare_data`, `matrix_data`, `stats_data`, `leaderboard_data` and `runs_data` keep their signatures and behavior, and `_load_workspace_core` stays private and unexported. `_runs_streamed` reads and parses all N members, applies the member filter after the parse and before `inventory_rows`, and `cmd_runs` keeps the unknown-member check after the stream and before emission.

### 11.4 The release, alias and AST pins

- The release pin wraps `parse_manifest_source`. With `gc.disable()` and no `gc.collect()`, it asserts at every stream parse entry that zero `Manifest` referents from earlier members are live, and on a compare target parse that exactly one baseline referent is live. It also asserts every referent is dead after the route function returns, and a `load_workspace` control proves the pin can fail.
- The alias pin shows that a `runs --metadata --summaries` row still holds `params` and `metadata` by reference and a summaries copy after the `Manifest` itself is dead, which is the disclosed alias term.
- The AST pin asserts each CLI route calls its private stream rather than `load_workspace`, and that `_runs_streamed` keeps no `Manifest` in a list, dict, closure or return value. A mutant that appends every manifest to a list fails both the AST pin and the release pin.

### 11.5 Claim, record-only rows and row cost

The three-run admission series is complete. `stats`, `leaderboard` and canonical `compare` carry
measured reduction rows: three-run medians on one Linux host with CPython 3.12, each inside the
control band of the tiny median plus the larger of its three-run spread and 8 MiB, or 2.0 times
the tiny median. `stats` measures 8.145 MiB against 4.500 at 1,000 members and 6.586 against
2.340 at 250; `leaderboard` 8.125 against 4.504 and 6.629 against 2.352; `compare` 8.312 against
4.574 and 6.543 against 2.527. Plain `runs` passes the band, 7.344 against 5.941 at 1,000 and
5.473 against 2.777 at 250, but stays record-only: its `params`, `conditions` and `--summaries`
arms measure 97.2 to 97.5 MiB against a 2.816 MiB control, about 94.5 MiB retained, so the route
cannot carry the claim. `matrix` and both `runs --metadata` emitters are record-only. The 19
row-route scale rows are opt-in under `RUNEVIDENCE_SCALE_ROW_ROUTE=1` and assert no peak or ratio
bound. The row cost re-derived on the canonical heavy shape is about 0.28 to 0.32 KiB per result,
replacing the earlier 0.23 and 0.24 KiB probes.

### 11.6 CI budget and queued qualification

The 753 s arithmetic in section 6 is superseded by the measured figures: the slowest test step is 672 s and the slowest job about 775 s, leaving about 125 s of the 900 s default job limit. The job stays at 15 minutes, and the 80-minute advisory job and its 3,770 s of 4,800 s allocation are unchanged.

The three-run admission series is complete (section 11.5). `stats`, `leaderboard` and canonical `compare` are admitted; plain `runs` stays record-only because its payload arms block it; and no route is claimed by analogy or by parity alone. The four-family 300 MiB or 2.5x claim in `docs/scale-measurement.md` is not extended to these routes.
