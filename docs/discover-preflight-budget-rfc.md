# Discover preflight output budget (design RFC)

Status: design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at `1d2019748bd73dcc418b6a8b9b680c031545fff2`. It changes no source, test, schema, cache, export, flag, writer, release or authority.

## 0. Basis and decision

- Frozen direction memo: `progress/DISCOVER-DIRECTION-2026-12-01.md`, 199 lines, sha256 `ec448fc27a061ca1984046fa0a3d69d361ec6d529448fd66ba1b77721fadd939`. Decision B: an exact preflight count of nested messages, with one fixed over-budget refusal before any nested message is allocated.
- Parked input: `docs/discover-bounded-scan-rfc` at `e250bbf`, 300 lines, sha `29fd1e0...`, with the resume conditions in `progress/DISCOVER-SCALE-GATE.md`. It is input only and is not folded into this document.
- Queue item 12 in `progress/QUEUE-SEARCH-2026-12-01.md` records the measured scan cost and the over-budget discover finding.
- The 300 MiB budget at `tests/test_scale_memory.py:33` is unchanged. The 200 MiB threshold in section 5 is a new output cap.

## 1. Problem and measured evidence

`discover` at `src/runevidence/workspace.py:530` builds `resolved = {folder.resolve(): folder ...}` at `:612`, then compares every ordered pair at `:613-619` with `outer in inner.parents`. That is n(n-1) pair tests and one `Path` per ancestor. Measured on one Linux host with scanned-only trees:

| Folders | Ordered pairs | Baseline (s) | Per pair (us) | Prototype (s) |
| --- | --- | --- | --- | --- |
| 500 | 249,500 | 2.708 | 10.49 | 0.093 |
| 1,000 | 999,000 | 10.214 | 10.05 | 0.180 |
| 2,000 | 3,998,000 | 40.694 | 10.09 | 0.376 |
| 5,000 | 24,995,000 | 260.621 | 10.39 | 1.008 |
| 10,000 | 99,990,000 | 1,048.9 | arithmetic | 1.779 |
| 500 at depth 64 | 249,500 | 37.533 | 147.7 | 0.679 |
| 2,009 at depth 64 | 4,034,072 | killed at 300 | n/a | 3.148 |

Depth multiplies the per-pair cost by 14.08x. The 500-folder depth-64 tree emitted 29,484 errors. The 10,000-folder depth-64 fan emitted 627,984 nested pairs, 251.88 MiB of message text, and 343.92 MiB of peak delta, over the 300 MiB budget. The 20,000 maximum is about 688 MiB by arithmetic. The v2 document stated that the fan sat under 300; it did not. Its universal 65n output bound also failed on Windows junction chains and on POSIX deep-declared siblings, because both take depth from the resolved path, not from the 64-level walk cap. Section 6 carries both shapes separately.

The delivered output is linear for ordinary walked trees but not bounded by 64 or 65 per key. The honest count is P = sum over keys of h(key), where h is the number of distinct resolved keys among that key's ancestors.

## 2. New public behavior

This design adds exactly one public cap and one public refusal. The cap is 200 MiB on the predicted worst-surface peak of the nested message block. The refusal is one fixed string, appended after the duplicate pass, in the nested list position, with exit 2, the member list unchanged, and the JSON shape unchanged. This RFC records the 200 MiB cap as public behavior, subject to the design gate. The documentation must remove any no-cap or no-budget-change claim for `discover`. The `init` surface is in scope. The public workspace error table gains the cause. The full design gate must authorize the cap and the text before implementation.

No other public change is made: no schema, cache format, export format, flag, release, writer, authority, finding code or error envelope change.

## 3. Design

### 3.1 A component trie, not a Path-keyed map

The resolved map becomes a component trie:

- Each node is a distinct resolved path component. It holds one parent link, a child table and a key slot. The slot is `-1` when the node is not a discovered folder key.
- A resolved path is inserted component by component. The resolved `Path` is transient. Only the component strings and the nodes are retained.
- The key slot list is in first-insertion order of the distinct resolved keys. The trie node stores the slot. A second insertion of the same resolved key updates the node's folder index to the later folder, so the survivor is the last folder, while the slot order stays the first insertion. This reproduces the delivered dict: last value wins, first key order.
- The relative-path cache is one string per folder key, keyed by folder index, and the survivor's string is used in text.

Why: the delivered map holds one `Path` per key and each `Path` holds one string object per component. At 10,000 keys and resolved depth 10,000 the map and cache are recorded at 1.2 to 1.4 GiB, before any message exists. The trie shares prefixes and retains one node per distinct component, so the same shape is bounded by components plus the relative-path characters, not by the sum of per-key depths.

The trie and cache are charged as they are built. After each key's insertion, the base term B in section 5 is recomputed. If B alone exceeds 200 MiB, the same fixed refusal is appended and the build returns before the next path. This uses the same text, position and exit as the output refusal, and it bounds the base allocation to the threshold plus one path. It covers a fan of distinct deep junction chains, whose distinct-component count would otherwise be quadratic in n and depth, as well as the shared chain in section 8.

### 3.2 The seam and the two passes

The nesting phase uses one seam:

`_ancestor_slots(key_slot)` yields the key slots of the ancestor nodes, nearest first, by following trie parent links.

The phase has two passes:

1. Count pass: one seam call per distinct resolved key. For every yielded ancestor slot at or above zero, increment `hits[outer]`, increment `P`, and add the message and JSON bytes for the pair to the totals. No message string is allocated.
2. Emission pass: only on acceptance. One more seam call per key. For every hit, append the inner slot to the outer's bucket. After the buckets are filled, render the messages in outer-major order.

The structural pin: seam calls are exactly n in the count pass and 2n on acceptance, one per key per pass. Each seam call is one parent-link loop. No other ancestor loop or `.parents` access exists in the phase. The pin does not claim one walk per key. Accepted keys are walked twice. Both passes are O(nD + P), where D is resolved depth.

### 3.3 Order and collapse

Emission iterates the key slot list in first-insertion order for the outer, then each bucket in the order the emission pass filled it for the inner. That is the delivered outer-major, inner-major order. A collapsed key keeps its first slot, uses the last folder as the value, and counts once in P. The survivor naming is unchanged.

## 4. Exact count

For each hit, the delivered text is:

`nested manifest: {inner!r} is inside {outer!r}`

The count pass caches per key: the relative path string, its `repr`, the repr length, the storage width (1, 2 or 4 bytes per character), the UTF-8 length, the JSON-escaped length, and an ASCII flag. The fixed prefix is 17 bytes (`nested manifest: `), the separator is 11 bytes (` is inside `), so the message length is `28 + len(repr(inner)) + len(repr(outer))`.

For each hit the pass adds:

- `P += 1` and `hits[outer] += 1`.
- `chars += 28 + len(ri) + len(ro)`.
- `storage += 49 + width * chars`.
- `utf8 += utf8(prefix) + utf8(ri) + utf8(sep) + utf8(ro)`.
- `json_bytes += json(prefix) + json(ri) + json(sep) + json(ro)`.
- `non_ascii = non_ascii or not (ascii(ri) and ascii(ro))`.

`repr` is used because the delivered text uses `!r`. A path containing a quote or backslash changes both the repr and the JSON length. All sums are exact for the tree. The JSON length is exact under `json.dumps` defaults (`ensure_ascii=True`, indent 2). The framing is added by the caller and is bounded by the constant term in section 5.

The count is P = sum over keys of h(key), where h is the number of distinct resolved keys among that key's ancestors. Flat with a root manifest is P = n-1. The 10,000 depth-64 fan is P = 627,984.

## 5. Memory model

### 5.1 Constants

| Term | Value | Basis |
| --- | --- | --- |
| Base floor | 16 MiB | measured interpreter, imports, `Discovery`, one empty member list |
| Base per key | 1.5 KiB | member entry, hits slot, per-key tuple, trie bookkeeping |
| Trie node | 96 B | parent, child table, key slot; compact arrays, not a dict per node |
| String header | 49 B | CPython compact str |
| String width | 1, 2 or 4 B per char | ASCII, BMP, astral |
| Error list slot | 8 B, 1.125 overalloc | CPython list growth |
| Bucket entry | 4 B, 1.125 overalloc | `array('i')` per outer |
| Bucket overhead | 64 B per outer | array object |
| Margin | 1.15 | calibrated, not a bare 1.5x |
| JSON factor, ASCII | 2.9 | measured range low |
| JSON factor, non-ASCII | 10.3 | measured range high |
| Threshold | 200 MiB | new cap |

### 5.2 Formula

Let:

- `C` = distinct resolved components retained in the trie.
- `R` = sum of `49 + width * len(relative_path)` over the keys.
- `B = 16 MiB + 1.5 KiB * n + 96 * C + R`.
- `I = 4 * P * 1.125 + 64 * n`.
- `S = sum(49 + width * message_chars)`.
- `E = 8 * P * 1.125`.
- `J` = exact JSON-escaped content bytes of the messages, excluding their two quotes and the array framing.
- `utf8` = exact UTF-8 content bytes of the same messages.
- `L = B + I + S + E`.
- `L_json = L + max(0, J - utf8)`.
- `k = 2.9` if `J == utf8`, else `10.3`.
- `predicted = 1.15 * k * L_json`.

`B` is the measured base plus the trie and cache. `I` is the 4P bucket index with array overallocation and per-bucket overhead. `S` is per-string storage, not a character count. `E` is the `Discovery.errors` list. `J` is the escaped byte count that the `--json` output must carry, and `L_json` adds its expansion over UTF-8 before the peak factor. `predicted` is the worst-surface peak: the text path is L, the `--json` path is k * L_json, and the threshold applies to the larger. The `json.dumps` path peaks at 2.9x to 10.3x the length model for non-ASCII names. The count uses the high end whenever `J` exceeds `utf8`.

The prediction includes `I` and `S`, which exist only on acceptance. The refusal path allocates neither. The prediction is the accepted peak, and the preflight peak is `B` plus the count metadata.

The measured base for the fan is derived from the 343.92 MiB record: 343.92 minus 251.88 MiB of text, 29.35 MiB of 49-byte headers, and 5.39 MiB of list slots and overallocation, leaving 57.30 MiB. The model's B for the fan is 91.6 MiB because it charges 64n trie nodes and 1.5 KiB per key. The difference is over-prediction, not a measured allocation.

### 5.3 Over-prediction

The model is required to meet two bounds:

- Worst surface: `predicted / measured_worst <= 1.3` for the fan, the 20,000 maximum, the boundary pair and the largest accepted shape.
- Text path: the final prediction charges the JSON factor to the text path as well, so it over-predicts the text peak by at most 4.3x for ASCII and 15.4x for non-ASCII. This is the price of one threshold that covers `--json`; it is stated, not hidden.

If the boundary pair measures a worst-surface ratio above 1.3, the constants are re-derived and the design gate reopens. The margin is 1.15. The JSON factors are the measured 2.9 and 10.3. The base, index, strings and JSON lengths are exact terms, not a bare multiplier.

## 6. Shapes

| Shape | n | h and P | Message text | Delivered peak or base | Model L and predicted | Outcome |
| --- | --- | --- | --- | --- | --- | --- |
| Flat, root manifest | 10,000 | h=1 for 9,999; P=9,999 | 0.362 MiB | not measured | 33.7 MiB; 112.4 MiB | accepted |
| 10,000 depth-64 fan | 10,000 | P=627,984 | 251.88 MiB | 343.92 MiB measured | 381.5 MiB; 1,272.3 MiB | refused |
| 20,000 maximum | 20,000 | P about 1,255,968 | about 503.76 MiB | about 687.84 MiB arithmetic | 747.0 MiB; 2,491 MiB | refused |
| Windows junction chain | 10,000 | P up to 49,995,000 | about 19.6 GiB at 420.6 B mean | 1.2 to 1.4 GiB base measured | base 32.2 MiB; L above 22 GiB | refused; no index allocated |
| POSIX deep declared | 20,000 | h at most 65/64 n; P at most 406,250,000 | about 159 GiB at the mean | cache at most 16.5 MiB by the document cap; `_resolve_members` outside and not measured | L about 180 GiB | refused by P |
| Boundary pair | selected | selected | selected | not measured | 195 MiB; 205 MiB | accepted; refused |

Notes:

- The flat row's text is 9,999 messages of 38 bytes each, with a 5-byte child name and the root path `.`.
- The 20,000 maximum is 10,000 scanned plus 10,000 declared at depth 64. The 687.84 MiB figure is 2 x 343.92 by arithmetic, and the text is 2 x 251.88. Its P is arithmetic from the fan, not a measured full-tree count, and the row is refused regardless.
- The junction chain is 10,000 sibling entries whose resolved paths form a chain. The delivered resolved map alone is 1.2 to 1.4 GiB. The trie shares the chain, so the base is about 32.2 MiB before the preflight. The preflight counts 49,995,000 pairs and refuses before allocating the 4P index or any message. If the 10,000 resolved paths do not share components, the base check in section 3.1 refuses when B reaches 200 MiB, before the count, with the same text and position.
- The deep-declared row uses the recorded 65/64 n relation at n=20,000, giving h at most 20,312 and P at most 406,250,000. The hard combinatorial ceiling is n(n-1) = 399,980,000. Both are over the threshold. The relative-path cache is bounded by the 16 MiB workspace document plus about 0.5 MiB of string headers. `load_workspace` resolves declared members before `discover`'s map and is out of scope; its Path base is recorded separately and is not claimed under this guarantee.
- Every row is either measured or recorded as not measured with its arithmetic or construction bound. No row is asserted as a measured full-tree count without a measurement.

## 7. Refusal and surfaces

### 7.1 Threshold and text

If `predicted > 200 MiB`, `discover` appends exactly one string to `result.errors` and returns before the emission pass:

```
nested manifest output exceeds the discovery budget
```

It is 51 ASCII bytes. It does not name P, the threshold or the shape. P is not named because the text must be fixed for every refused tree and because the refusal may not allocate a size-dependent string. The text is the public cause in the workspace error table; no finding code is added. The cap is on the predicted peak, not on the raw text: a tree with 200 MiB of message text is refused well before that text exists.

Position: after the root, load, walk, no-manifests, per-manifest load and duplicate errors, at the point where the nested block would begin. It replaces the whole nested block, not one message inside it. The member list, every earlier error byte and the duplicate order are unchanged. Exit is 2 through `Discovery.exit_code`. The JSON shape is unchanged: `errors` carries the one string, `members` is the same list, and `exit_code` is 2. The existing payload keys `format`, `version`, `root`, `members`, `errors` and `exit_code` are unchanged.

### 7.2 Accepted shapes

On acceptance, the emission pass writes the same messages as the delivered loop, in the same order, byte for byte. The model's predicted peak is at most 200 MiB, so the accepted worst surface is at most 174 MiB before platform variance, leaving 126 MiB under the 300 MiB budget. The guarantee includes `rungraph discover --json`. The count's JSON-escaped bytes choose the 2.9 or 10.3 factor, and `_print_json` at `src/runevidence/rungraph_cli.py:60-61` is unchanged.

### 7.3 init and --check

`init` calls the same `discover`. Without `--force`, a refusal becomes `_error("init", "discovery", "; ".join(result.errors) or "no manifests found")`, so the joined message contains the 51-byte text after any earlier discovery errors, exit 2, and no workspace is written. The `rungraph-init` payload shape is unchanged. `init --force` keeps its current meaning: it ignores discovery errors and writes when members exist. The refusal is an output-budget refusal, not an invalidity refusal, so this is preserved, not widened.

`--check` keeps the delivered expression: discovery runs first, then checks for every member that loads. The exit is 1 if any check found errors, otherwise the discovery exit. A refused run with a check error therefore exits 1, as any discovery error does today; without a check error it exits 2. Accepted runs are identical.

## 8. Base term for deep resolved paths

The delivered resolved map and relative-path cache at 10,000 keys and resolved depth 10,000 are recorded at 1.2 to 1.4 GiB before any preflight. This design uses 1.4 GiB as the conservative delivered figure when one number is needed. It is not a few MB and is not claimed as one.

The design chooses the construction bound: the component trie. The trie retains one node per distinct resolved component and one relative-path string per key. For the 10,000-deep chain the map and cache are 10,000 nodes, about 0.96 MiB at 96 B, plus 10,000 relative-path strings totaling about 50 MB of characters and 0.5 MB of headers, so about 52 MiB. With the 16 MiB floor and 1.5 KiB per key the model base is about 82 MiB, not 1.2 GiB. For the junction fan with shallow relative paths the base is about 32.2 MiB. The exact model adds the per-key and floor terms in section 5.

The alternatives are rejected for this proposal:

- A resolved-depth cap of 64 would also bound the base, but it adds a second public cap and a second fixed refusal, and it refuses the deep-declared and junction shapes that are legal today. The trie keeps them legal and lets the output threshold refuse them only when their message block is over budget.
- Stating the junction chain outside the guarantee without a construction bound would leave the 1.2 GiB breach in place and repeat the v2 failure. The trie removes it.

Residual: `load_workspace` and `_resolve_members` run before `discover`'s map. A declared member path deeper than the walk cap, or a declared shallow path that resolves through a junction chain, can still allocate in `_resolve_members` before this preflight. The member loop also materializes `root / member.path` for each declared path before the trie. The 16 MiB document cap bounds those characters but not the per-component `Path` overhead, so the deep-declared shape's total process peak is not claimed under this guarantee. That base is out of this slice and is a gate question. The nested declared-member merge stays out of scope.

## 9. Apparatus

No discover scale vector exists. `tests/test_scale_memory.py` has no discover row. The 343.92 MiB record came from an in-process post-reset `VmHWM` probe, not from the harness.

The design evidence uses the same method: one fresh Linux process, write to `/proc/self/clear_refs`, read `VmRSS` and `VmHWM`, run `discover()` on the fixture, and read the post-reset `VmHWM` delta. For the `--json` surface the child runs `rungraph discover --json` in the same way. The count-only preflight is measured separately with the emission pass disabled by the over-budget fixture. The fixture generator is test-only.

If the design gate authorizes it, the implementation adds one `scale` vector, Linux only, with explicit scope: the 10,000 depth-64 fan for the refusal, the boundary shape for the accepted `--json` peak, and the count-only preflight peak. It uses the existing child and reset helper, asserts the 300 MiB budget, and is advisory like the other scale rows. If it is not authorized, the boundary pair is recorded in the private design record and the public scale page stays `not measured` for discover.

## 10. Preserved behavior

For every accepted run:

- Every existing error byte and order: root not a folder, workspace load, scan depth or limit, `no manifests found`, per-manifest load, `duplicate manifest`, `nested manifest`. The nested block is byte-identical to `main`.
- The member list and every field: `path`, `id`, `stable`, `loads`, `schema_version`, `error`, `duplicate`, `manifest`.
- Every cap: 10,000 manifests, 10,000 folders, depth 64, 16 MiB workspace, 10,000 members, claims and relationships.
- Text output, `--json` output, exit codes and the `init` payload.
- The collapsed-key order: first resolved key insertion order for iteration, last folder for the survivor and the text.
- `--check` exit parity, including the check-error precedence.
- No writes, locks, temp files or network access in `discover`.

For a refused run, only the nested block changes: one fixed string in its position, members and earlier errors unchanged, exit 2. No other behavior is touched.

## 11. Tests and verification

| Area | Test | Expected | Fails before |
| --- | --- | --- | --- |
| Count | Flat root fixture | P = n-1 = 9,999; h = 1 | yes |
| Count | 10,000 depth-64 fan | P = 627,984; text = 251.88 MiB by the fixture byte sum | yes |
| Count | JSON bytes | `json_bytes` equals the `json.dumps` length of the rendered messages | yes |
| Accept | Flat fixture | full errors list and members byte-identical to `main` | no, regression |
| Refuse | Fan | one 51-byte error, position after duplicates, members unchanged, exit 2 | yes |
| Base | Distinct deep junction fan | same 51-byte text; trie peak at most 200 MiB plus one path; count not run | yes |
| Boundary | Pair just under and over | 195 MiB accepted with the exact list; 205 MiB refused with one string | yes |
| JSON | Accepted and refused | accepted bytes identical to `main`; refused `errors` is one string | yes |
| init | Refused without force | envelope `discovery`, message equals the 51 bytes, exit 2, no file | yes |
| init | Refused with force | writes the same members as today, exit 0 | no, preserved |
| --check | Refusal plus check error | exit 1; without check error, exit 2 | yes |
| Pin | Seam counter | n calls refused, 2n accepted; one parent loop per call; no other ancestor loop | yes |
| Scale | Count-only fan | predicted at least 343.92 MiB; preflight peak at most base plus 8 MiB; wall at most 30 s | yes |
| Scale | Largest accepted `--json` | measured peak under 300 MiB | yes |
| Differential | 25 random trees, collapse, deep fan | full error list, member fields and order identical to `main` | yes |
| Trie | Windows case, drive, junction; POSIX symlink, non-ASCII | same resolved keys and order as the Path map | yes |
| Docs | Contract test | current suite green; implementation updates the guide and error table | no |

The first falsifier is the count-only fan: a prediction under 343.92 MiB repeats the v2 error, and a preflight that allocates the message list or the 4P index removes the design's advantage. The second is the largest accepted shape on `rungraph discover --json`: a measured peak at or above 300 MiB fails the guarantee. The boundary pair records the over-prediction ratio; a ratio above 1.3 on the worst surface blocks acceptance.

## 12. Failure and cleanup

- The refusal is a normal return with one appended string, whether the base check or the count check raised it. No exception, no temp file, no lock, no partial output.
- The trie build and the cache stop at the 200 MiB base check, so they cannot grow past the threshold plus one path.
- The count pass allocates the trie, the cache, the per-key metadata, `hits` and the totals. It allocates no message string and no bucket index. The 4P index is allocated only on acceptance, with exact per-outer sizes, and is local to the call.
- A resolve or `OSError` during map construction propagates as it does today. The design adds no broad catch and no fallback.
- `MemoryError` propagates. There is no spill file and no disk fallback.
- `init` without `--force` writes nothing on refusal. `init --force` writes through the existing atomic replace and backup path, unchanged.
- `discover` remains read-only, so there is no cleanup rule beyond dropping local references on return.

## 13. Docs impact

The implementation, after the gate, must change:

- `docs/rungraph-workspace.md`: the `discover` exit sentence at line 33, the limits section at 233-238, the exit table at 192, and the payload note if it lists error causes. Add the 200 MiB cap, the fixed text and the `init` surface.
- `docs/rungraph-workspace-rfc.md`: section 3 Discovery and section 10 exit table and error note. Add the public cause `nested output over budget` to the `discover` exit row, add the `init` code `discovery` sentence, and remove any no-cap or no-budget-change claim for discover. The same cause is added to the public guide's exit table.
- `docs/scale-measurement.md`: if the vector is authorized, add the row and the method. Otherwise leave `not measured` and record the probe privately.
- `README.md`: no new link is required for this RFC. The workspace guide is already linked, and the docs contract test does not require a link for a design file.

No schema, cache, export or flag page changes. The public error table row is prose, not a new finding code.

## 14. Risks and residuals

- The trie must reproduce `Path` equality exactly: Windows case folding, drive and UNC anchors, POSIX byte decoding and symlink resolution. A mismatch changes which keys collapse or nest. Differential tests on Linux and Windows block this.
- `_resolve_members` and the declared-member merge remain outside the slice. The deep-declared base is not covered by the guarantee.
- Long or non-ASCII component names raise the text and JSON terms. The model counts them, but the boundary fixture must include both.
- The JSON factor is charged to the whole length model, so the final prediction over-predicts the text path by up to 4.3x for ASCII and 15.4x for non-ASCII. This is safe but refuses shapes that would fit the text path.
- The 2.9 factor is a measured low end for ASCII. Mixed scripts use 10.3, which is conservative. A measured case outside the range reopens the constants.
- The preflight doubles ancestor work on accepted runs. It is still O(nD + P) and far below the 1,048.9 s flat baseline, but the depth shapes can take seconds to tens of seconds. No wall cap is added.
- The 4P index is 32-bit. P stays below 2^31 under the 20,000 maximum and the junction bound. A future cap change must revisit this.
- Measurement is Linux only. Windows and macOS are unmeasured. The junction shape is a Windows path form and is bounded by construction, not measured.
- Refusing a legal tree is a behavior change. It is the one public cost of the budget and is authorized by the gate, not hidden in the docs.

## 15. Gate questions

1. Approve the component trie as the construction bound for the resolved map and cache, with `_resolve_members` recorded as an out-of-scope residual, or require a resolved-depth cap instead?
2. Approve the 200 MiB threshold on the predicted worst surface, including `rungraph discover --json`, as a new public cap?
3. Approve the 51-byte text, its position after the duplicate pass, exit 2, members and JSON shape unchanged, and no P in the text?
4. Approve the 1.15 margin and the 2.9 and 10.3 JSON factors, with the boundary pair as the calibration and the 1.3x worst-surface over-prediction bound?
5. Authorize the test-only Linux discover scale vector, or accept the private in-process probe only?
6. Confirm `init --force` continues to write after a budget refusal and `init` without `--force` returns the joined text?
7. Confirm no new finding code, no schema, cache, export, flag, writer, release or authority change?
8. Confirm no implementation starts before the full design gate closes.

## 16. Constraints

- P7 hold, verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation remain NO-GO pending a separately reviewed design and independent adjudication."
- The 300 MiB budget constant `PEAK_BUDGET_MB = 300.0` at `tests/test_scale_memory.py:33` is unchanged. The 200 MiB threshold is an additional output cap.
- No schema, cache format, export format, flag, release, writer or authority change.
- The declared-member merge is out of scope.
- This document authorizes no implementation. The next step is the full design gate.
