# Discover preflight output budget (design RFC, v3)

Status: v3 design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at `1d2019748bd73dcc418b6a8b9b680c031545fff2`. It changes no source, test, schema, cache, export, flag, writer, release or authority.

Revision: v3 supersedes v2 at commit `a0d8165` (319 lines, sha256 `57af5f97...`). V2 remains in git history as the rejected revision of record. Change log: v3 measures the delivered init and `--json` serializer surfaces on ASCII, CJK and astral payloads with an uncapped reference emitter; replaces the calibrated JSON factor with structural copy charges (chunk list, joined copy, encoded copy, init join, escaped init envelope); charges the full covered payload including every discovered member, load errors retained twice, members JSON, nested messages, framing and count metadata; adopts one absolute baseline convention and makes the 1.3 rule satisfiable on every corpus row including the 600 CJK and apostrophe rows; re-derives the margin, the accepted ceiling and the boundary pair; adds the required P=0 220-invalid-manifest row and narrows the cap explicitly for it; corrects every shapes row; and fixes the pins and minors. The direction, the narrowed guarantee, the component trie and dict child index, the 51-byte refusal and its position, the preservation list, the 200 MiB new scope, P7 and the no-authority scope are unchanged.

## 0. Basis and decision

- Direction B: an exact preflight count of `P`, the number of nested-message pairs, and of the full serialized payload, then either the delivered emission path unchanged or one fixed over-budget refusal issued before any nested message or serializer copy is allocated. Accepted shapes take two passes, a count pass and an emission pass. It is not one walk per key in total.
- The 300 MiB budget at `tests/test_scale_memory.py:33` is unchanged. The 200 MiB threshold is a new output cap and a new public behaviour. The full design gate must authorize it before implementation.
- No implementation, merge, release, schema, cache format, export format, flag, writer or authority change is authorized by this document.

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
| 2,009 at depth 64 | 4,034,072 | killed at the 300 s timeout | n/a | 3.148 |

Depth multiplies the per-pair cost by 14.08x. The 10,000-folder depth-63 fan emitted 627,984 nested pairs, 251.88 MiB of recorded message text, and 343.92 MiB of peak delta in the text-emission prototype, over the 300 MiB budget. The universal 65n output bound fails on Windows junction chains and on POSIX deep-declared siblings, because both take depth from the resolved path, not from the 64-level walk cap.

The honest count is `P = sum over keys of h(key)`, where `h` is the number of distinct resolved keys among that key's ancestors. Flat with a root manifest is `P = n - 1`.

Two measured residuals sit before the nesting phase and are not fixed by any preflight inside `discover`:

| Residual | Shape | Measurement |
| --- | --- | --- |
| Declared-member load | 10,000 declared siblings under `node_modules`, 500-deep prefix, `P = 0`, 15.49 MB document | 343.64 MiB |
| Whitespace-padded manifest load | 16 MiB document, `P = 0`, `discover --json` | 319.81 MiB |

Both are allocated by `load_workspace` (`:440`) and `_resolve_members` (`:387`) before the resolved map exists. A resolved-depth cap inside `discover` would run after that allocation and is too late. V3 therefore narrows the guarantee instead of claiming the whole process.

## 2. Scope and guarantee

The guarantee is the `discover` nesting phase only, after `load_workspace` and `_resolve_members` have returned, including `discover`'s own per-manifest `load_manifest` loop that builds `members` and `errors`. It covers the post-load resolved map, the relative-path cache, the trie, the count metadata, the emission pass, the `discover --json` payload, the `init` join and error envelope, and the refusal path. It does not cover the tree walk, the workspace document parse, the declared-member resolution, the member-manifest reads inside `load_workspace`, or the folder list built before the nesting phase.

The 200 MiB cap is enforced when the tree has at least one nested pair. It bounds the predicted absolute peak of every surface it claims: the emission pass, `discover --json`, and `init` without `--force`. It does not refuse a `P = 0` tree. A `P = 0` tree has no nested block to replace, so the preflight computes and records its predicted surface but leaves the delivered behaviour unchanged. The required 220-invalid-manifest row is measured and predicted at 1684.94 MiB for the v3 fixture (and at 912.0 MiB for the recorded 478.65 MiB shape), which is the explicit narrowing: a `P = 0` load-error payload is outside the cap and outside the 300 MiB process claim.

The 300 MiB process budget is claimed only for accepted trees whose upstream load/resolve residual is measured at or below 100 MiB. The two recorded residuals above are outside it, and the process may exceed 300 MiB while `discover` correctly reports `P = 0` and accepts. That limitation is explicit, not a hidden exception.

Out of scope and queued as its own unit with its own design gate: the upstream `load_workspace`, `_resolve_members`, declared-member and folder-list residual. Candidate mitigations such as a streaming document parse, a declared-component cap or a resolve-only component store are not designed here and authorize no code.

The component trie still bounds the post-load resolved map. It is the construction bound for the phase in scope, not a claim about upstream memory.

## 3. Design

### 3.1 A component trie with a hash child index

The resolved map becomes a component trie:

- Each node is one distinct resolved path component. It holds a parent index, a child index and a key slot. The slot is `-1` when the node is not a discovered folder key.
- The child index is a per-node `dict[str, int]`. Lookup is a hash lookup, not a linear scan over 10,000 siblings. The v1 linear child lookup is removed. The build is O(C) hash inserts and O(C) node appends, charged as the 73 B node plus the 160 B edge in section 5.
- A resolved path is inserted component by component. The resolved `Path` is transient. Only the component strings and the nodes are retained.
- The key slot list is in first-insertion order of the distinct resolved keys. A second insertion of the same resolved key updates the node's folder index to the later folder, so the survivor is the last folder, while the slot order stays the first insertion. This reproduces the delivered dict: last value wins, first key order.
- The relative-path cache is one string per folder key, keyed by folder index. The survivor's string is used in text.

Why: the delivered map holds one `Path` per key and each `Path` holds one string object per component. At 10,000 keys and resolved depth 10,000 the map and cache are recorded at 1.2 to 1.4 GiB by a labelled synthetic projection, before any message exists. The trie shares prefixes and retains one node per distinct component, so the same shape is bounded by components plus the relative-path characters.

The trie and cache are charged as they are built. After each key insertion, `B` in section 5 is recomputed. If `B` plus the index term for the count so far exceeds the cap, the fixed refusal is appended and the build returns before the next path. That covers a fan of distinct deep junction chains, whose distinct-component count would otherwise grow with n times depth.

### 3.2 The seam and the two passes

The nesting phase uses one seam:

`_ancestor_slots(key_slot)` yields the key slots of the ancestor nodes, nearest first, by following trie parent links.

1. Count pass: one seam call per distinct resolved key. For every yielded ancestor slot at or above zero, increment `hits[outer]`, increment `P`, and add the storage, escape and framing lengths to the totals. No message string and no pair index is allocated.
2. Emission pass: only on acceptance. One more seam call per key. For every hit, append the inner slot to the outer's bucket. After the buckets are filled, render the strings in outer-major order.

The structural pin covers all three paths: base refusal makes 0 seam calls, count refusal makes exactly n calls, and acceptance makes exactly 2n calls. Parent-link steps, not calls, are the per-pass total: 0 on base refusal, the sum of trie depths on count refusal, and twice the sum of trie depths on acceptance. No other ancestor loop or `Path.parents` access exists in the phase. The two passes are O(nD + P) seam operations, where D is resolved depth; that is a count of seam work, not a running-time proof, since the delivered flat 10,000 baseline was 1,048.9 s.

### 3.3 Order and collapse

Emission iterates the key slot list in first-insertion order for the outer, then each bucket in the order the emission pass filled it for the inner, which is key-slot order. That is the delivered outer-major, inner-major order. A collapsed key keeps its first slot, uses the last folder as the value, and counts once in `P`. The survivor naming is unchanged.

## 4. Exact count

For each hit, the delivered text is:

`nested manifest: {inner!r} is inside {outer!r}`

The count pass caches per key the relative path string, its `repr`, the repr length, the storage width (1, 2 or 4 bytes per character), the UTF-8 length, the JSON-escaped length, and an ASCII flag. The fixed prefix is 17 bytes (`nested manifest: `), the separator is 11 bytes (` is inside `), so the message length is `28 + len(repr(inner)) + len(repr(outer))`.

For each hit the pass adds:

- `P += 1` and `hits[outer] += 1`.
- `chars += 28 + len(ri) + len(ro)`.
- `width = max(width_inner, width_outer, 1)`, the composed width used for storage, the join and headers.
- the escaped content length `json_escape_len` of the same parts, which is 6 bytes per BMP character and 12 bytes per astral character under `ensure_ascii=True`.
- `wide = wide or not (ascii(ri) and ascii(ro))`.

`repr` is used because the delivered text uses `!r`. A path containing a quote, apostrophe or backslash changes both the repr and the JSON length. All sums are exact for the tree. The framing is charged separately in section 5.

The count is `P = sum over keys of h(key)`. Flat with a root manifest is `P = n - 1`. The 10,000 depth-63 fan is `P = 627,984`.

## 5. Memory model

### 5.1 Constants

| Term | Value | Measured basis |
| --- | --- | --- |
| Process floor `F0` | 35.2 MiB | fresh child: 10.7 MiB pre-import, 34.95 to 35.14 MiB after `import runevidence.rungraph_cli`, 35.07 MiB empty `discover --json` |
| Trie node | 73 B | empty dict 64 B plus two array slots 9 B |
| Child edge | 160 B | marginal dict entry at one to four children |
| String header, ASCII | 49 B | compact `str` with allocator rounding |
| String header, non-ASCII | 76 B | BMP and astral compact `str` |
| String width | 1, 2 or 4 B per char | ASCII, BMP, astral |
| Member record | 512 B | measured 380 B (flat 10k) to 926 B (fan 10k) before strings |
| Member JSON token | 896 B | measured 8.12 MiB of encoder overhead on flat10k, 851 B per member, rounded up |
| Error token | 64 B | per emitted array-item separator |
| Error list slot | 8 B, 1.125 overalloc | CPython list growth |
| Pair index | 4 B per pair, 1.06 overalloc | measured `array('i')`, 4.205 B per slot at 19,999 |
| Bucket overhead | 64 B per outer | empty `array` object |
| Margin | 1.20 | maximum measured predicted/measured 1.26 (fan stage-derived); 1.184 on fresh-child rows |
| Threshold | 200 MiB | new cap |

The v2 1.90 JSON factor and 1.15 margin are retired. They were ratios of the old length model, not measurements of the serializer. V3 charges the serializer's actual copies in section 5.3 and keeps a 1.20 margin that is measured on the absolute surface.

### 5.2 One baseline convention

All predictions and measurements are absolute MiB above the same floor, `F0 = 35.2 MiB`, the measured post-import `VmHWM` of the real CLI in a fresh child. The prediction is `F0 + 1.20 * max(L_text, L_json, L_init)`; the measurement is the post-reset `VmHWM` after the CLI returns. The delta column in the apparatus is diagnostic only and is never compared with a prediction. This removes the v2 defect where a 16 MiB in-model floor was compared with a post-import delta: the 600 CJK and apostrophe rows now predict 37.96 and 41.28 MiB against 37.31 and 40.26 MiB measured, ratios 1.017 and 1.025. No small-shape exemption is needed.

### 5.3 Formula

Let:

- `n` = discovered folder keys after collapse, including the root key.
- `C` = distinct resolved components retained in the trie.
- `internal(s) = header(width(s)) + width(s) * len(s)`, the retained size of a compact `str`.
- `Trie = 73 * C + 160 * (C - 1) + sum over components of internal(component)`.
- `R = 8 * n + sum over keys of internal(relative_path)`.
- `Memb = 8 * n + 512 * n + sum over members of internal(path, id, schema_version, error)`.
- `e` = number of strings in `result.errors`.
- `Errs = 1.125 * 8 * e + sum over errors of internal(error)`.
- `B = Trie + R + Memb + Errs`. This is the retained count-phase payload.
- `I = 1.06 * 4 * P + 64 * n`, the bucket index and outer buckets, allocated only on acceptance.
- `L_text = B + I + 1 MiB`, the emission pass with one line of output at a time.
- `O_json` = the exact full length of the `discover --json` payload, computed from the same escape lengths, not by serializing.
- `L_json = B + 2 * O_json + 896 * n + 64 * e`.
- `K = internal("; ".join(errors))`, the `init` joined copy.
- `O_init` = the exact length of the `rungraph-error` envelope whose message is that join.
- `L_init = B + K + 2 * O_init + 896 * n + 64 * e`.
- `predicted = F0 + 1.20 * max(L_text, L_json, L_init)`; accept iff `predicted <= 200.0`.

Why two copies of the output: `json.dumps(..., indent=2)` builds the indent encoder's chunk list, one chunk string per token, and then joins it into the returned string, so the peak is `2 * O` plus token overhead. The delivered `print` then encodes one full copy `O` after the chunk list has been released, so the peak is still `2 * O`, not `3 * O`. Measured `dumps` allocation divided by output is 2.00 to 2.14 on content-dominated rows and 5.37 on the member-dominated flat 10k row, which is why the member token term exists. `print` encode allocation is 1.00 times the output on every row.

Why `L_init` is neither 1K nor 2K: the join itself is one copy `K` in internal width, then the error envelope is serialized at `2 * O_init`. For ASCII `O_init` is about `K`, so the total is close to `3K`; for CJK it is about `2.8K` because the escape triples the bytes. V2's `2K` and its `M` term are both wrong: `init` never serializes the members, though it retains their records.

The prediction includes `I` only on acceptance. The refusal path allocates no pair index and no message. The preflight peak is `B` plus the count metadata, and the accepted peak is `predicted`.

### 5.4 Calibration and measured surfaces

The accepted corpus is fixed before measurement: flat with a root manifest, the 600 CJK shape, the 2,000 ASCII apostrophe shape, the astral shape, the 575-folder CJK fan, the two boundary rows, and the largest single-file shape the caps allow. For every row that the delivered nesting loop reaches in reasonable time, both `predicted` and the real fresh-child `VmHWM` are recorded; the flat 10k and 628k-pair fan rows record the measured serializer stages and a predicted whole run. The model passes when `predicted >= measured` and `predicted / measured <= 1.3` on every surface. Refused shapes use the uncapped reference emitter, which builds the same payload with no threshold and writes to `/dev/null`; over-prediction is allowed there because refusal is the safe direction.

Measured serializer surfaces in MiB. `dumps` is the allocation inside `json.dumps` (chunk list plus joined copy); `write` is the encoded copy written by `print`; `members` is the member JSON alone. Rows marked emitter use the reference emitter on the delivered serializer functions.

| Fixture | n / P | JSON out | dumps | write | members | init join | init out | init dumps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| flat600cjk | 600 / 599 | 0.42 | 1.32 | 0.42 | 0.24 | 0.09 | 0.16 | 0.32 |
| flat2000apos | 2,000 / 1,999 | 0.51 | 2.62 | 0.51 | 0.37 | 0.09 | 0.09 | 0.18 |
| astral420 | 421 / 2,505 | 5.08 | 10.59 | 5.08 | 0.59 | 1.58 | 4.46 | 8.93 |
| flat10k (emitter) | 10,000 / 9,999 | 2.41 | 12.94 | 2.41 | 1.77 | 0.39 | 0.39 | 0.79 |
| boundary-700 | 710 / 7,045 | 52.39 | 105.65 | 52.39 | 3.50 | 17.15 | 48.84 | 97.68 |
| boundary-710 | 720 / 7,145 | 53.14 | 107.15 | 53.14 | 3.55 | 17.39 | 49.53 | 99.07 |
| cjk575 | 575 / 8,505 | 93.42 | 187.67 | 93.42 | 4.18 | 44.99 | 89.18 | 178.36 |
| fan10k (emitter) | 10,000 / 627,984 | 272.21 | 581.61 | 272.21 | 6.98 | 261.44 | 261.44 | 522.89 |
| p0invalid | 220 / 0 | 458.13 | 916.43 | 458.13 | 229.00 | 229.04 | 229.04 | 458.09 |

The fresh-child absolute results on the same rows are: flat600cjk `--json` 37.31, text 36.67, `init` 37.07; flat2000apos 40.26 and 38.69; astral420 49.93 and 50.56; boundary-700 167.21 and 176.83; boundary-710 169.31 and 179.01, uncapped; cjk575 265.09 and 287.52; p0invalid 1423.58 and 1195.68. The fan and flat10k fresh children are not run because the delivered nesting loop is the 1,048.9 s class; their serializer stages are measured and their whole-run values are predictions.

### 5.5 Predicted versus measured

Predicted and measured are both absolute MiB on the `F0` surface. The historical 575 CJK row is the 279.16 and 302.95 MiB pair recorded at the v2 gate; the v3 fixture is the same shape with slightly shorter names.

| Fixture and surface | Predicted | Measured | Ratio |
| --- | --- | --- | --- |
| flat600cjk `--json` / `init` | 37.96 / 37.46 | 37.31 / 37.07 | 1.017 / 1.010 |
| flat2000apos `--json` / `init` | 41.28 / 40.37 | 40.26 / 38.69 | 1.025 / 1.043 |
| astral420 `--json` / `init` | 51.70 / 52.65 | 49.93 / 50.56 | 1.035 / 1.041 |
| boundary-700 `--json` / `init` | 187.30 / 199.35 | 167.21 / 176.83 | 1.119 / 1.126 |
| boundary-710 `--json` / `init` | 189.46 / 201.69 | 169.31 / 179.01 | 1.118 / 1.126 |
| cjk575 `--json` / `init` | 302.98 / 330.10 | 265.09 / 287.52 | 1.143 / 1.148 |
| p0invalid `--json` / `init` | 1,684.94 / 1,409.98 | 1,423.58 / 1,195.68 | 1.184 / 1.179 |
| historical cjk575 `--json` / `init` | 302.98 / 330.10 | 279.16 / 302.95 | 1.085 / 1.090 |

Every row is predicted at or above the measurement and inside 1.3. The 600 CJK and apostrophe rows pass without any exemption. The largest fresh-child ratio is 1.184 on the P=0 row, which the cap does not claim; the fan's stage-derived ratio is 1.26, also inside 1.3.

## 6. Shapes

All values in MiB. `L_text`, `L_json` and `L_init` are the data terms from section 5.3; `max` is their maximum; `predicted` adds `F0` and the 1.20 margin. Labels: M measured, E measured with the reference emitter, C construction, A arithmetic, P projection.

| Shape | n | P | Basis | B | L_text | L_json | L_init | max | predicted | Outcome |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Flat, root manifest | 10,000 | 9,999 | E | 10.90 | 12.55 | 24.88 | 21.23 | 24.88 | 65.06 | accepted |
| 10,000 depth-63 fan | 10,000 | 627,984 | E; 343.92 text prototype M | 317.73 | 321.88 | 909.02 | 1,148.93 | 1,148.93 | 1,413.92 | refused |
| 20,000 doubling | 20,000 | 1,255,968 | A, unreachable under the caps | 635.5 | 642.0 | 1,817 | 2,381 | 2,381 | 2,892 | refused |
| 575 CJK fan | 575 | 8,505 | M | 35.30 | 36.37 | 223.15 | 245.75 | 245.75 | 330.10 | refused |
| Boundary, accepted | 710 | 7,045 | M | 20.93 | 22.00 | 126.75 | 136.79 | 136.79 | 199.35 | accepted |
| Boundary, refused | 720 | 7,145 | M, uncapped | 21.23 | 22.30 | 128.55 | 138.74 | 138.74 | 201.69 | refused |
| POSIX deep declared, refused | 20,000 | 1,287,920 | C, byte mean P | 645.4 | 652.8 | 1,909.4 | 2,451.3 | 2,451.3 | 2,976.8 | refused by bytes |
| POSIX deep declared, accepted | 20,000 | 0 | M upstream 343.64; P | 45 | 46 | 82.9 | 78.9 | 82.9 | 134.7 | accepted; residual outside |
| Windows junction | 10,000 | 49,995,000 | C, P | n/a | >= 202.2 | not computed | not computed | >= 202.2 | >= 277.9 | refused before index |
| 220 invalid manifests | 220 | 0 | M, required row | 458.32 | 459.34 | 1,374.78 | 1,145.65 | 1,374.78 | 1,684.94 | predicted, cap not enforced |
| Delivered 10,000 deep | 10,000 | n/a | P, synthetic `PurePath` | n/a | 1.2 to 1.4 GiB | n/a | n/a | n/a | replaced by the trie | not modelled |

Notes:

- The flat row's text is 9,999 messages of 38 characters. `P = n - 1` because the root is the only ancestor key. The serializer surfaces are measured; the fresh child is not run because the delivered loop is O(n^2) at n = 10,000.
- The fan row uses `P = 627,984` (root, 62 chain manifests and 9,937 leaves at depth 63), `C = 9,999` for the v3 fixture against the recorded "about 10,070", and 272,886,417 message characters, 260.25 MiB. The 343.92 MiB is the recorded text-emission prototype. The measured serializer surfaces are 272.21 MiB JSON output, 581.61 MiB dumps allocation, 261.44 MiB init join and 522.89 MiB init dumps allocation. The predicted whole-run peak is 1,413.92 MiB; the stage-derived absolute peak is about 1,125 MiB, so the model over-predicts by 1.26, inside 1.3.
- The 20,000 row is arithmetic on a shape the 10,000-manifest and 10,000-folder caps forbid. It is kept as arithmetic only; it is refused by a wide margin and no test relies on it.
- The POSIX refused construction is the root manifest, manifests at depths 1 to 63, 9,936 leaves at depth 64, and 10,000 declared siblings under an ignored child of a depth-64 leaf: 637,920 plus 650,000 is 1,287,920 pairs. It is a construction, not a measurement. The refusal is by `L_init` and `L_json`, not by `P`; `P` is below 2^31, so the index still fits.
- The POSIX accepted row has `P = 0`, so the nesting cap accepts it. Its 343.64 MiB is the recorded upstream declared-member residual, outside the guarantee. The predicted nesting surface is about 134.7 MiB. The recorded members payload of 17.1 MB is 16.3 MiB at 1.71 KiB per member; the model computes the member JSON exactly and carries no 17.1 MiB constant.
- The junction row is `P <= n(n-1)/2 = 49,995,000`. `I` alone is 202.16 MiB, so `predicted >= 277.9 MiB` and the run is refused before the index is allocated; the trie `B` check may refuse earlier. The 19.6 GiB text projection from v2 is retained only as the reason the row is not modelled. Windows only, unmeasured.
- The 220-invalid-manifest row is the required P=0 row. The v3 fixture is 220 folders with 5,000 three-field invalid artifact entries each, 240,168,280 error characters retained twice. It measures 1,423.58 MiB on `--json` and 1,195.68 MiB on `init`, and predicts 1,684.94 MiB. The recorded 478.65 MiB shape (192.64 MiB before output, 286.54 MiB output) is predicted at 912.0 MiB by the same terms. The row is a measured surface and an explicit exclusion, not a cap claim.
- The delivered 10,000-deep base is a labelled synthetic `PurePath` projection. The trie replaces it; the number is kept as the reason the trie exists, not as a measured allocation.

## 7. Refusal and surfaces

### 7.1 Threshold and text

If `predicted > 200.0 MiB` and `P > 0`, `discover` appends exactly one string to `result.errors` and returns before the emission pass:

```
nested manifest output exceeds the discovery budget
```

It is 51 ASCII bytes. It does not name P, the threshold or the shape. P is not named because the text must be fixed for every refused tree and because the refusal may not allocate a size-dependent string. The text is the public cause in the workspace error table; no finding code is added. The cap is on the predicted peak, not on the raw text.

Position: after the root, load, walk, no-manifests, per-manifest load and duplicate errors, at the point where the nested block would begin. It replaces the whole nested block, not one message inside it. The member list, every earlier error byte and the duplicate order are unchanged. Exit is 2 through `Discovery.exit_code`. The JSON shape is unchanged: `errors` carries the one string, `members` is the same list, and `exit_code` is 2. The existing payload keys `format`, `version`, `root`, `members`, `errors` and `exit_code` are unchanged.

### 7.2 Accepted surfaces

On acceptance, the emission pass writes the same messages as the delivered loop, in the same order, byte for byte. The predicted peak is at most 200.0 MiB, so the accepted worst surface of the nesting phase is at most 200.0 MiB on the measured surfaces before platform variance. The guarantee includes `rungraph discover --json`. The exact escaped lengths feed `L_json`, the structural copies are charged in section 5.3, and `_print_json` at `src/runevidence/rungraph_cli.py:60-61` is unchanged.

### 7.3 init, the joined text and --check

`init` calls the same `discover`. Without `--force`, a refusal becomes `_error("init", "discovery", "; ".join(result.errors) or "no manifests found")`. The joined message contains the 51-byte text after any earlier discovery errors, so the 51-byte equality holds only when there are no earlier errors. With an earlier error the message is the earlier text, `"; "`, then the 51 bytes, exit 2, and no workspace is written. The `rungraph-init` payload shape is unchanged. `init --force` keeps its current meaning: it ignores discovery errors and writes when members exist. The refusal is an output-budget refusal, not an invalidity refusal, so this is preserved, not widened.

`--check` keeps the delivered expression: discovery runs first, then checks for every member that loads. The check key is `item.path` (`src/runevidence/rungraph_cli.py:94` and `:111`), so the per-member `check` field is keyed and read by the member path, not by id or folder. The exit is 1 if any check found errors, otherwise the discovery exit. A refused run with a check error therefore exits 1, as any discovery error does today; without a check error it exits 2. Accepted runs are identical.

## 8. Apparatus

No discover scale vector exists. `tests/test_scale_memory.py` has no discover row. The 343.92 MiB, 343.64 MiB, 319.81 MiB and 478.65 MiB records came from in-process post-reset `VmHWM` probes, not from the harness.

The measurement method is one fresh Linux child:

1. The parent prepares the fixture and writes the spec. The child does no fixture work after the reset.
2. The child writes `5` to `/proc/self/clear_refs` and verifies the reset by reading `VmHWM` and `VmRSS` back.
3. Before importing the package the child records the fresh `VmHWM`; after `import runevidence.rungraph_cli` it records the post-import `VmHWM`. That second value is `F0`.
4. The child runs the real CLI, `rungraph discover --json`, `rungraph discover` or `rungraph init`, with stdout to a file or `/dev/null`.
5. The child records the absolute post-reset `VmHWM` and the delta over `F0`. The report exposes `predicted`, `P` and `F0` separately, so a low peak cannot hide an under-prediction and a high P cannot hide a low peak.

The design authorizes one Linux-only advisory scale vector with explicit scope: `discover-flat-10k`, `discover-fan-10k` (reference emitter), `discover-cjk-575`, `discover-astral-420`, `discover-boundary-accepted-cjk` (boundary-700) and `discover-boundary-refused-cjk` (boundary-710), the P=0 `discover-invalid-220` row, and the two residual rows. Each row records both `--json` and `init`, with the absolute 300 MiB assertion on the largest accepted `init` as well as on the largest accepted `--json`. It uses the existing child and reset helper and the uncapped test-only reference emitter for refused shapes. The baseline is the fresh-child post-import `VmHWM` named above, `F0 = 35.2 MiB`, and it is printed in every report. It is advisory like the other scale rows.

## 9. Preserved behavior

For every accepted run:

- Every existing error byte and order: root not a folder, workspace load, scan depth or limit, `no manifests found`, per-manifest load, `duplicate manifest`, `nested manifest`. The nested block is byte-identical to `main`.
- The member list and every field: `path`, `id`, `stable`, `loads`, `schema_version`, `error`, `duplicate`, `manifest`.
- Every cap: 10,000 manifests, 10,000 folders, depth 64, 16 MiB workspace, 10,000 members, claims and relationships.
- Text output, `--json` output, exit codes and the `init` payload.
- The collapsed-key order: first resolved key insertion order for iteration, last folder for the survivor and the text.
- `--check` exit parity, including the check-error precedence and the `item.path` check key.
- No writes, locks, temp files or network access in `discover`.

For a refused run, only the nested block changes: one fixed string in its position, members and earlier errors unchanged, exit 2. No other behavior is touched. A `P = 0` tree is never refused by this cap.

## 10. Tests and verification

| Area | Test | Expected | Fails before |
| --- | --- | --- | --- |
| Count | Flat root fixture | P = n-1 = 9,999; h = 1 | yes |
| Count | 10,000 depth-63 fan | P = 627,984; text = 260.25 MiB by the fixture byte sum | yes |
| Count | JSON bytes | `O_json` equals the `json.dumps` length of the rendered payload | yes |
| Count | Non-ASCII and apostrophe | escaped lengths, width and join match the rendered strings | yes |
| Accept | Flat fixture | full errors list and members byte-identical to `main` | no, regression |
| Refuse | Fan | one 51-byte error, position after duplicates, members unchanged, exit 2 | yes |
| Base | Distinct deep junction fan | same 51-byte text; trie peak plus index above the cap; count not run | yes |
| Boundary | boundary-700 and boundary-710 | 199.35 accepted with the exact list; 201.69 refused with one string | yes |
| P=0 | invalid-220 | predicted 1,684.94; no refusal; measured surfaces recorded | yes, model |
| JSON | Accepted and refused | accepted bytes identical to `main`; refused `errors` is one string | yes |
| init | Refused without force | envelope `discovery`, message equals the 51 bytes, exit 2, no file | yes |
| init | Refused after an earlier error | joined message is earlier text, `"; "`, then the 51 bytes; exit 2 | yes |
| init | Refused with force | writes the same members as today, exit 0 | no, preserved |
| --check | Refusal plus check error | exit 1; without check error, exit 2 | yes |
| Pin | Seam calls | 0 base refusal, n count refusal, 2n acceptance | yes |
| Pin | Parent-link steps | 0 base refusal, sum of trie depths on count refusal, twice it on acceptance | yes |
| Pin | Slot order | outer key-slot order, inner bucket fill order; match `Path` iteration | yes |
| Pin | No ancestor walk | source grep over the nesting phase for `.parents`, plus a patch of `Path.parents` installed only around the seam and restored before `relative_to` | yes |
| Trie | Collapse | first key position kept, last folder wins, `P` counted once | yes |
| Trie | Windows case, drive, junction; POSIX symlink, non-ASCII | same resolved keys and order as the Path map | yes |
| Differential | 25 random trees, collapse, deep fan | full error list, member fields and order identical to `main` | yes |
| Scale | boundary-700 | absolute `VmHWM` under 300 MiB on `--json` and `init` | yes |
| Scale | fan reference emitter | predicted at least the uncapped reference delta; refusal before emission | yes |
| Docs | Contract test | current suite green; implementation updates the guide and error table | no |

The first falsifier is the count-only fan: a prediction under the uncapped reference delta repeats the v1 error, and a preflight that allocates the message list or the 4P index removes the design's advantage. The second is boundary-700 on the real `--json` and `init` paths: a measured absolute peak at or above 300 MiB fails the guarantee, and a measured peak above the 200 MiB prediction fails the ceiling. The boundary pair records the over-prediction ratio; a ratio above 1.3 on any accepted row blocks acceptance.

## 11. Docs impact

The implementation, after the gate, must change:

- `docs/rungraph-workspace.md:33-34`: the `discover` exit sentence. Add the 200 MiB cap and the fixed refusal.
- `docs/rungraph-workspace.md:192`: the exit table `discover` row. Add the 51-byte cause text to the exit 2 row.
- `docs/rungraph-workspace.md:231-238`: the limits section. Add the cap, the fixed text, and the two residuals that are outside the guarantee.
- `docs/rungraph-workspace-rfc.md:110-140`: the Discovery section. Add the preflight, the cap, the refusal position and the P=0 exclusion.
- `docs/rungraph-workspace-rfc.md:478`: the exit table `discover` row. Add the 51-byte cause text to the exit 2 row.
- `docs/rungraph-workspace-rfc.md:516`: the error note. Add the public cause as prose. The cause is the full 51-byte text, not a shorter label.

Neither public page currently claims that `discover` is uncapped, so a no-cap removal is a no-op. V3 replaces it with the positive change: add the cap to the limits sentence and to both exit rows. No schema, cache, export or flag page changes. The public error table row is prose, not a new finding code.

## 12. Risks and residuals

- The trie must reproduce `Path` equality exactly: Windows case folding, drive and UNC anchors, POSIX byte decoding and symlink resolution. A mismatch changes which keys collapse or nest. Differential tests on Linux and Windows block this.
- The declared-member and manifest-load residuals are outside the guarantee. A tree can pass the nesting cap with `P = 0` and still exceed 300 MiB upstream. This is recorded, not fixed.
- The serializer charges are measured on one Linux host and one Python build. A measured accepted row outside 1.3 reopens the constants.
- The cap is on `predicted`, not on the measurement, so a tree near the boundary can be refused although its measured output would fit: boundary-710 predicts 201.69 and measures 179.01. The cost is bounded by the 1.20 margin.
- Long or non-ASCII component names raise the text, JSON, join and escaped-init terms. The model counts them, and the corpus includes CJK, apostrophe and astral names.
- The preflight doubles ancestor work on accepted runs. It is still O(nD + P) seam operations, but depth shapes can take seconds to tens of seconds. No wall cap is added.
- The 4P index is 32-bit. The fan is 627,984 and the junction ceiling is 49,995,000, both below 2^31. A future cap change must revisit this.
- Measurement is Linux only. Windows and macOS are unmeasured. The junction shape is a Windows path form and is bounded by construction, not measured.
- Refusing a legal tree is a behavior change. It is the one public cost of the budget and is authorized by the gate, not hidden in the docs.
- `init` joins every nested message and is the largest measured surface on every nested row, so the cap refuses some trees that would fit `--json` alone. That is deliberate.

## 13. Follow-up upstream unit

The upstream residual is a separate unit with its own design gate. It covers the workspace document parse, `_resolve_members`, the declared-member folder list, the manifest reads and the `Path` objects created before the nesting phase. It must measure the two rows in section 1 and propose a construction bound for the post-load map. It does not widen this RFC, and no part of it may be implemented under this gate.

## 14. Gate questions

| # | Gate question | V3 answer |
| --- | --- | --- |
| 1 | Approve the narrowed guarantee: the nesting phase after `load_workspace` and `_resolve_members`, with the 343.64 MiB declared-member residual and the 319.81 MiB manifest-load residual outside it, and the upstream unit queued separately? | Yes. The guarantee starts after both functions return, the two residuals are recorded as limitations, and section 13 queues the upstream unit under its own gate. |
| 2 | Approve the component trie with a per-node dict child index as the construction bound for the post-load resolved map and cache, with no resolved-depth cap inside `discover`? | Yes. The trie bounds the post-load map. A depth cap inside `discover` is rejected because the memory is already allocated upstream. |
| 3 | Approve the 200 MiB threshold on the predicted absolute peak, including `discover --json` and the `init` join, as a new public cap? | Yes. The cap is new public scope, it is enforced only when `P > 0`, and a `P = 0` load-error payload is an explicit exclusion. |
| 4 | Approve the 51-byte text, its position after the duplicate pass, exit 2, members and JSON shape unchanged, no P in the text, and the joined-with-earlier-errors case? | Yes. The text is fixed and unparameterised. The joined case is measured separately. |
| 5 | Approve the model constants: the 35.2 MiB absolute floor, the structural copy charges, `L_init = B + K + 2 * O_init`, the 1.20 margin and the 1.3 rule on the absolute surface? | Yes. The constants are measured, the 1.90 factor is retired, and every corpus row including the 600 CJK and apostrophe rows passes without exemption. |
| 6 | Approve the corrected shapes table with measured, emitter, construction, arithmetic and projection labels, the required P=0 row and the uncapped reference emitter for refused shapes? | Yes. Every row is labelled and no row is presented as a measurement it is not. |
| 7 | Confirm the Linux-only advisory scale vector with non-ASCII `--json` and `init` boundary rows, the absolute 300 MiB check on both, and the exposed `F0` baseline? | Yes. The vector is advisory, Linux only, and records the absolute peak, the delta and `F0`. |
| 8 | Confirm `init --force` continues to write after a budget refusal, `init` without `--force` returns the joined text, no finding code is added, no schema, cache, export, flag, writer, release or authority changes, and no implementation starts before the full gate closes? | Yes. All of these are preserved or newly recorded, and no implementation starts before the gate closes. |

## 15. Constraints

- P7 hold, verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation remain NO-GO pending a separately reviewed design and independent adjudication."
- The 300 MiB budget constant `PEAK_BUDGET_MB = 300.0` at `tests/test_scale_memory.py:33` is unchanged. The 200 MiB threshold is an additional output cap.
- No schema, cache format, export format, flag, release, writer or authority change.
- The declared-member merge is out of scope.
- This document authorizes no implementation. The next step is the full design gate.
