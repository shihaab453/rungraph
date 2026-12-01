# Discover preflight output budget (design RFC, v4)

Status: v4 design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at `1d2019748bd73dcc418b6a8b9b680c031545fff2`. It changes no source, test, schema, cache, export, flag, writer, release or authority.

Revision: v4 supersedes v3 at commit `83c7c8c` (356 lines, sha256 `d0a7d023...`). V3 remains in git history as the rejected revision of record. Change log: v4 excludes discover's transient per-manifest `load_manifest` peak from the guarantee and counts it in the upstream residual; charges member payload, records and JSON tokens at the discovered member count `m` and keys, `P`, `I`, `R` at the collapsed count `n`; defines `L_init = B + K + 2*O_init` and removes the member and error serialization that `init` never performs; re-derives the boundary pair, the accepted ceiling and the over-refusal band; corrects the cjk575 row and retracts the 912.0 null-artifact figure; folds the whole-run fan and flat10k measurements; scopes the absolute 300 MiB assertion to boundary-700; charges and then releases the repr and count metadata; fixes the constants, units and bookkeeping; and re-measures the boundary pair and the whole-run rows. The direction, the narrowed post-load guarantee, the component trie and dict child index, the 51-byte refusal, the preservation list, the absolute baseline, the P=0 exclusion, the apparatus rows, the 200 MiB new scope, P7 and the no-authority scope are kept.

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

Five measured residuals sit before the nesting phase and are not fixed by any preflight inside `discover`:

| Residual | Shape | Measurement |
| --- | --- | --- |
| Declared-member load | 10,000 declared siblings under `node_modules`, 500-deep prefix, `P = 0`, 15.49 MB document | 343.64 MiB delta, 379.4 MiB absolute |
| Whitespace-padded manifest load | 16 MiB document, `P = 0`, `discover --json` | 319.81 MiB delta, 355.0 MiB absolute |
| Padded child manifest, 150 MB | root manifest plus one child padded to 150,000,079 bytes, `n = 2`, `P = 1` | `discover --json` 321.50 MiB, `init` 321.45 MiB |
| Whitespace child manifest, 160 MiB | root manifest plus one valid child padded with 160 MiB of spaces, `n = 2`, `P = 1` | 354.92 MiB before discovery returns |
| `P = 0` load-error payload | 220 members with 5,000 null artifacts each, `P = 0` | `--json` 476.13 MiB, `init` 404.07 MiB |

All five are allocated by `load_workspace` (`:440`), `_resolve_members` (`:387`) or discover's per-manifest `load_manifest` loop at `:584` before the resolved map exists. A resolved-depth cap inside `discover` would run after that allocation and is too late. V4 therefore narrows the guarantee instead of claiming the whole process.

## 2. Scope and guarantee

The guarantee is the members and errors that `discover` retains after its per-manifest `load_manifest` loop, and the nesting and serialization phase. It covers the post-load resolved map, the relative-path cache, the trie, the count metadata, the emission pass, the `discover --json` payload, the `init` join and error envelope, and the refusal path. It does not cover the tree walk, the workspace document parse, the declared-member resolution, the member-manifest reads, the folder list built before the nesting phase, or the transient byte and parse peak inside any single `load_manifest` call. The retained member record and its error string are in scope; the 150 MB and 160 MiB padded-child peaks above are not.

The 200 MiB cap is enforced only when the tree has at least one nested pair. A tree has exactly one of three states:

- accepted: `P > 0` and `predicted <= 200.0`. The delivered emission path runs unchanged.
- refused: `P > 0` and `predicted > 200.0`. One fixed 51-byte string replaces the nested block.
- unenforced: `P = 0`. The preflight computes and records its predicted surface but leaves the delivered behaviour unchanged. A `P = 0` tree is never accepted or refused by this cap.

The unenforced state includes the required 220-invalid-manifest row and the 220 null-artifact row, which are measured at 1,423.58 / 1,195.68 MiB and 476.13 / 404.07 MiB. Those are explicit exclusions, not cap claims. The 200 MiB cap bounds the predicted absolute peak of the emission pass, `discover --json` and `init` without `--force`, for accepted and refused `P > 0` trees only.

The 300 MiB process budget is claimed only for a `P > 0` tree with no `P = 0` load-error payload whose upstream residual, measured as a delta above `F0`, is at or below 100 MiB. The 100 MiB residual is a delta, not an absolute peak. If the residual delta is `U` and the nesting prediction is `N`, the claim requires the conservative sum `U + N <= 100 + 200 = 300 MiB`; that sum double counts `F0` in the safe direction, so the actual peak is lower. The five residuals in section 1 are all above the 100 MiB delta and are outside the 300 claim. That limitation is explicit, not a hidden exception.

The 150 MB and 160 MiB padded-child shapes pass the preflight at about 35 to 36 MiB because the padded manifest bytes are transient and outside the counted payload. They are not covered by the 200 MiB cap or the 300 MiB claim; they are recorded as upstream counterexamples, not claimed as accepted guarantees.

Out of scope and queued as its own unit with its own design gate: the upstream `load_workspace`, `_resolve_members`, declared-member, folder-list and per-manifest load residual. Candidate mitigations such as a streaming document parse, a declared-component cap, a per-manifest byte cap or a resolve-only component store are not designed here and authorize no code.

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

1. Count pass: one seam call per distinct resolved key. For every yielded ancestor slot at or above zero, increment `hits[outer]`, increment `P`, and add the storage, escape and framing lengths to the totals. No message string and no pair index is allocated. The pass also fills a per-key cache of the relative path, its `repr`, its storage width and its escaped length.
2. Emission pass: only on acceptance. One more seam call per key. For every hit, append the inner slot to the outer's bucket. After the buckets are filled, render the strings in outer-major order.

The structural pin covers all three paths: base refusal makes 0 seam calls, count refusal makes exactly n calls, and acceptance makes exactly 2n calls. Parent-link steps, not calls, are the per-pass total: 0 on base refusal, the sum of trie depths on count refusal, and twice the sum of trie depths on acceptance. No other ancestor loop or `Path.parents` access exists in the phase. The two passes are O(nD + P) seam operations, where D is resolved depth; that is a count of seam work, not a running-time proof, since the delivered flat 10,000 baseline was 1,048.9 s.

The count-pass cache is released immediately after the count pass returns and before the pair index or any bucket is allocated. The relative-path cache and the trie persist because emission needs them. The released cache is charged as `Q` in the count-phase term, so the peak is `max(B + Q, B + I + ...)`, and it cannot sit on top of the serialization peak.

### 3.3 Order and collapse

Emission iterates the key slot list in first-insertion order for the outer, then each bucket in the order the emission pass filled it for the inner, which is key-slot order. That is the delivered outer-major, inner-major order. A collapsed key keeps its first slot, uses the last folder as the value, and counts once in `P`. The survivor naming is unchanged.

### 3.4 Member and key counts

Let `m` be the number of `DiscoveredMember` records that `discover` appends, one per folder in `folders`. Let `n` be the number of distinct resolved keys after collapse. They are equal on every scanned-only row and can differ by up to 10,000 on two legal mechanisms:

- Declared members can add folders under ignored directories after the scan. A workspace document may declare 10,000 members, and the scanner may find another 10,000, so the folder list can reach 20,000 even though the 10,000-manifest and 10,000-folder caps forbid a 20,000 scanned tree.
- On a case-insensitive filesystem, distinct folder paths can resolve to the same key. On Windows, case-differing siblings and junction targets collapse in `Path.resolve()`. The trie must apply the same casefold, so `n < m`.

The model therefore charges `8m`, `512m`, the exact member strings and the `896m` JSON token at `m`, and charges keys, `P`, `I` and `R` at `n`. The 710-folder plus 9,290 declared-alias shape is the exposing case: `m = 10,000`, `n = 710`. V3 charged the member payload and records at `n` and undercharged the member and token terms by `(512 + 896) * 9,290 = 12.47 MiB`, or `(8 + 512 + 896) * 9,290 = 12.55 MiB` including the list slot. V4 charges all of it.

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
| Member record, fixed | 512 B | deep size minus string payload is about 360 B on flat10k and fan10k; the measured per-member total including strings is 380 B (flat10k), 632 B (mid fixtures) and 926 B (fan10k). The model charges 512 B plus the exact strings, so it exceeds the 380 and 632 totals and approaches the 926 fan total; 512 B is a conservative fixed allowance, not a measured record size |
| Member JSON token | 896 B | measured 8.12 MiB of encoder overhead on flat10k, 851 B per member, rounded up |
| Error list slot | 9 B | 1.125 overallocated 8 B slot |
| Error JSON token | 64 B | per emitted array-item separator |
| Pair index | 4 B per pair, 1.06 overalloc | measured `array('i')`, 4.205 B per slot at 19,999 |
| Bucket overhead | 64 B per outer | empty `array` object |
| Count metadata | 640 B per key plus the repr | repr cache plus lengths, widths, flags and hit slot |
| Margin | 1.20 | raw under-prediction max 1.097 on the whole-run fan `--json` row |
| Threshold | 200 MiB | new cap |

The v2 1.90 JSON factor and 1.15 margin are retired. They were ratios of the old length model, not measurements of the serializer. V4 charges the serializer's actual copies in section 5.3 and keeps a 1.20 margin that is measured against the raw data term.

### 5.2 One baseline convention

All predictions and measurements are absolute MiB above the same floor, `F0 = 35.2 MiB`, the measured post-import `VmHWM` of the real CLI in a fresh child. The prediction is `F0 + 1.20 * max(L_text, L_json, L_init)`; the measurement is the post-reset `VmHWM` after the CLI returns. The delta column in the apparatus is diagnostic only and is never compared with a prediction. The `init` join and the `--json` payload are both measured against this one absolute surface. No small-shape exemption is needed, because the accept prediction is the maximum term, not each term separately.

### 5.3 Formula

Let:

- `n` = discovered folder keys after collapse, including the root key.
- `m` = discovered member records, one per folder in `folders`.
- `C` = distinct resolved components retained in the trie.
- `internal(s) = header(width(s)) + width(s) * len(s)`, the retained size of a compact `str`.
- `Trie = 73 * C + 160 * (C - 1) + sum over components of internal(component)`.
- `R = 8 * n + sum over keys of internal(relative_path)`.
- `Memb = 8 * m + 512 * m + sum over members of internal(path, id, schema_version, error, manifest)`.
- `e` = number of strings in `result.errors` after the phase; on acceptance `e = earlier + P`, on refusal `e = earlier + 1`.
- `Errs = 9 * e + sum over errors of internal(error)`.
- `B = Trie + R + Memb + Errs`. This is the retained count-phase payload.
- `Q = 640 * n + sum over keys of internal(repr(relative_path))`, the count metadata, released after the count pass.
- `I = 1.06 * 4 * P + 64 * n`, the bucket index and outer buckets, allocated only on acceptance after `Q` is released.
- `L_count = B + Q`.
- `L_text = max(L_count, B + I + 1 MiB)`, the emission pass with one line of output at a time.
- `O_json` = the exact full length of the `discover --json` payload, computed from the fixed envelope, the member framing and the same escape lengths, not by serializing. The fixed envelope is about 1 KiB and is inside `O_json`; there is no separate framing constant.
- `L_json = max(L_count, B + 2 * O_json + 896 * m + 64 * e)`.
- `K = internal("; ".join(errors))`, the `init` joined copy at the composed width.
- `O_init` = the exact byte length of the `rungraph-error` envelope whose message is that join.
- `L_init = max(L_count, B + K + 2 * O_init)`.
- `predicted = F0 + 1.20 * max(L_text, L_json, L_init)`; accept iff `P > 0` and `predicted <= 200.0`.

Why two copies of the output: `json.dumps(..., indent=2)` builds the indent encoder's chunk list, one chunk string per token, and then joins it into the returned string, so the peak is `2 * O` plus token overhead. The delivered `print` then encodes one full copy `O` after the chunk list has been released, so the peak is still `2 * O`, not `3 * O`. Measured `dumps` allocation divided by output is 2.00 to 2.14 on content-dominated rows and 5.37 on the member-dominated flat 10k row, which is why the member token term exists. `print` encode allocation is 1.00 times the output on every row.

Why `L_init` is neither 1K nor 2K: the join itself is one copy `K` at the composed width, then the error envelope is serialized at `2 * O_init`. For ASCII `O_init` is about `K`, so the total is close to `3K`; for CJK it is about `2.8K` because the escape triples the bytes. V2's `2K` and its `M` term are both wrong. V3's `896n + 64e` is also wrong for `init`: `init` never serializes the members or the error list, it only joins the errors and serializes the envelope. V4 charges `K + 2 * O_init` only. The member and error tokens remain in `L_json`, where the members and errors are serialized.

The count pass is `B + Q`. `Q` is released before `I` and before any serializer copy, so the accepted peak is the maximum of the count phase and the serialization phase. The refusal path allocates no pair index, no message and no serializer copy; it keeps `B` and appends the 51-byte string. The error charge is `9e`, the 1.125 overallocated 8 B list slot. The v3 prose's 17e was an accidental 8 + 9 double count; the 64e JSON token is separate and appears only in `L_json`, where the errors are serialized.

### 5.4 Calibration and measured surfaces

The accepted corpus is fixed before measurement: flat with a root manifest, the 600 CJK shape, the 2,000 ASCII apostrophe shape, the astral shape, the 575-folder CJK fan, the two boundary rows, and the largest single-file shape the caps allow. For every row that the delivered nesting loop reaches in reasonable time, both `predicted` and the real fresh-child `VmHWM` are recorded; the flat 10k and 628k-pair fan rows record the whole-run peak with an order-identical replacement of the delivered O(n^2) nested loop, plus the measured serializer stages. Refused shapes use the uncapped reference emitter, which builds the same payload with no threshold and writes to `/dev/null`; over-prediction is allowed there because refusal is the safe direction.

Measured serializer surfaces in MiB. `dumps` is the allocation inside `json.dumps` (chunk list plus joined copy); `write` is the encoded copy written by `print`; `members` is the member JSON alone; `init join` is the retained join at the composed width. Rows marked emitter use the reference emitter on the delivered serializer functions.

| Fixture | n / P | JSON out | dumps | write | members | init join | init out | init dumps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| flat600cjk | 600 / 599 | 0.42 | 1.32 | 0.42 | 0.24 | 0.09 | 0.16 | 0.32 |
| flat2000apos | 2,000 / 1,999 | 0.51 | 2.62 | 0.51 | 0.37 | 0.09 | 0.09 | 0.18 |
| astral420 | 421 / 2,505 | 5.08 | 10.59 | 5.08 | 0.59 | 1.58 | 4.46 | 8.93 |
| flat10k (emitter) | 10,000 / 9,999 | 2.41 | 12.94 | 2.41 | 1.77 | 0.39 | 0.39 | 0.79 |
| boundary-700 | 710 / 7,045 | 52.39 | 105.65 | 52.39 | 3.50 | 17.15 | 48.84 | 97.68 |
| boundary-710 | 720 / 7,145 | 53.14 | 107.15 | 53.14 | 3.55 | 17.39 | 49.53 | 99.07 |
| cjk575 | 575 / 8,505 | 93.42 | 187.67 | 93.42 | 4.18 | 31.08 | 89.18 | 178.36 |
| fan10k (emitter) | 10,000 / 627,984 | 272.21 | 581.61 | 272.21 | 6.98 | 261.44 | 261.44 | 522.89 |
| p0invalid | 220 / 0 | 458.13 | 916.43 | 458.13 | 229.00 | 229.04 | 229.04 | 458.09 |

The v3 cjk575 row printed 44.99 in the `init join` column. That is the UTF-8 output length, not the retained join; the retained join at width 2 is 31.08. V4 uses the retained width everywhere. The `dumps` column is an allocation, not an output length: on the null-artifact row the output is 142.25 MiB and `dumps` is 286.54 MiB, about 2.01 times the output. The 286.54 is not an output and must not be doubled again.

Fresh-child absolute results on the same rows, in MiB, are: flat600cjk `--json` 37.31, text 36.67, `init` 37.07; flat2000apos 40.26 and 38.69; astral420 49.93 and 50.56; boundary-700 167.43 and 177.09 (fresh re-run); boundary-710 169.27 and 179.06 (fresh re-run, uncapped); cjk575 265.09 and 287.52; p0invalid 1,423.58 and 1,195.68. The whole-run fan and flat10k rows used the delivered CLI with only the O(n^2) nested loop replaced in-process by an order-identical O(nD) loop; no source file was edited. Opus verified byte-identical stdout against the recorded boundary-700, boundary-700 init and flat2000apos runs. The fresh whole-run peaks are flat10k `--json` 56.41, `init` 54.20; fan10k `--json` 1,032.48, `init` 1,159.43, text 386.90. Opus's v3 run recorded 56.73, 54.20, 1,033.14, 1,160.32 and 386.82; the two runs agree within 0.9 MiB. Opus's v3 predicted/measured ratios on those rows were 1.090 (fan `--json`), 1.219 (fan `init`), 1.090 (fan text), 1.147 (flat10k `--json`) and 1.120 (flat10k `init`).

### 5.5 Predicted versus measured

Predicted and measured are both absolute MiB on the `F0` surface. The accept prediction is `F0 + 1.20 * max(...)`; the ratio is the accept prediction over the largest measured surface for that row. The deciding term is shown because it selects the boundary.

| Fixture | n / m | P | B | L_text | L_json | L_init | max | predicted | measured | ratio |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| flat600cjk | 600 / 600 | 599 | 0.95 | 1.99 | 2.33 | 1.41 | 2.33 | 38.00 | 37.31 / 37.07 | 1.018 |
| flat2000apos | 2,000 / 2,000 | 1,999 | 2.33 | 3.66 | 5.18 | 3.66 | 5.18 | 41.41 | 40.26 / 38.69 | 1.029 |
| astral420 | 421 / 421 | 2,505 | 3.10 | 4.13 | 13.76 | 14.03 | 14.03 | 52.04 | 49.93 / 50.56 | 1.029 |
| flat10k | 10,000 / 10,000 | 9,999 | 11.44 | 18.09 | 25.42 | 18.09 | 25.42 | 65.71 | 56.41 / 54.20 | 1.165 |
| boundary-700 | 710 / 710 | 7,045 | 20.92 | 22.56 | 126.74 | 135.75 | 135.75 | 198.10 | 167.43 / 177.09 | 1.119 |
| boundary-710 | 720 / 720 | 7,145 | 21.22 | 22.88 | 128.54 | 137.68 | 137.68 | 200.42 | 169.27 / 179.06 | 1.119 |
| cjk575 | 575 / 575 | 8,505 | 35.27 | 37.06 | 223.12 | 244.71 | 244.71 | 328.85 | 265.09 / 287.52 | 1.144 |
| fan10k | 10,000 / 10,000 | 627,984 | 313.56 | 322.81 | 904.85 | 1,097.88 | 1,097.88 | 1,352.66 | 1,032.48 / 1,159.43 / 386.90 | 1.167 |
| p0invalid | 220 / 220 | 0 | 458.32 | 459.34 | 1,374.78 | 1,145.45 | 1,374.78 | 1,684.94 | 1,423.58 / 1,195.68 | 1.184 |

Every accepted or refused `P > 0` row is at or above its measurement and at or below 1.3 on the largest measured surface. The largest deciding-surface ratio is 1.167 on fan `init`; flat10k `--json` is 1.165. The p0invalid 1.184 is an unenforced `P = 0` row and is outside the cap. The 1.184 is not the largest ratio in the record: the v3 cjk575 row's own inputs give 1.206, and the v3 whole-run fan `init` prediction gives 1.219. Those two are why v3's 1.184 claim was false. The margin itself is calibrated on the raw data term, `(measured - F0) / L`, whose maximum on the whole-run rows is 1.097 (fan `--json` on Opus's run; the fresh re-run gives 1.102). Both are below the 1.20 margin. The predicted/measured ratios include the additive `F0` and are diagnostics, not the calibration.

The cjk575 row is the units correction. V3 printed `B = 35.30`, `K = 44.99`, `O_init = 89.18` and `L_init = 245.75`. Those printed inputs do not reproduce: with the printed `K` and the spurious `896n + 64e`, `L_init = 35.30 + 44.99 + 2 * 89.18 + 1.01 = 259.66`, predicted `init` 346.79 and ratio 1.206. The printed 245.75 used the retained width `K = 31.08`; it was internally inconsistent with the table's 44.99. V4 fixes one unit and removes the spurious term: `L_init = 35.27 + 31.08 + 2 * 89.18 = 244.71`, predicted `init` 328.85, ratio 1.144. The 1.206 figure is the v3 row's true arithmetic, not a v4 row.

The null-artifact row is the 912.0 retraction. The v2 record reported 192.64 MiB before output and 286.54 MiB of output. The 286.54 is the `dumps` allocation, about 2.01 times the 142.25 MiB output. V3 charged it as an output and doubled it, producing 912.0. With `O_json = 142.25` and the structural 2*O charge, `L_json = 142.43 + 284.50 + 0.20 = 427.13`, predicted 547.76, measured 476.13, ratio 1.150. With `L_init = 142.43 + 71.10 + 2 * 71.10 = 355.74`, predicted 462.09, measured 404.07, ratio 1.143. The v3 formula with the spurious term gives 462.33 on `init`. If the old convention is kept and the 286.54 dumps figure is divided by the retired 1.90 factor to recover an implied `O = 150.8`, the prediction is about 568.22; that convention is shown only to retire it.

## 6. Shapes

All values in MiB. `L_text`, `L_json` and `L_init` are the data terms from section 5.3; `max` is their maximum; `predicted` adds `F0` and the 1.20 margin. Labels: M measured fresh child, E measured emitter stage, C construction, A arithmetic, P projection.

| Shape | n / m | P | Basis | B | L_text | L_json | L_init | max | predicted | Outcome |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Flat, root manifest | 10,000 / 10,000 | 9,999 | M, E | 11.44 | 18.09 | 25.42 | 18.09 | 25.42 | 65.71 | accepted |
| 10,000 depth-63 fan | 10,000 / 10,000 | 627,984 | M whole run, E | 313.56 | 322.81 | 904.85 | 1,097.88 | 1,097.88 | 1,352.66 | refused |
| 20,000 doubling | 20,000 / 20,000 | 1,255,968 | C, reachable by declaration | 635.5 | 642.0 | 1,817 | 2,287 | 2,287 | 2,779 | refused |
| 575 CJK fan | 575 / 575 | 8,505 | M | 35.27 | 37.06 | 223.12 | 244.71 | 244.71 | 328.85 | refused |
| Boundary, accepted | 710 / 710 | 7,045 | M | 20.92 | 22.56 | 126.74 | 135.75 | 135.75 | 198.10 | accepted |
| Boundary, refused | 720 / 720 | 7,145 | M, uncapped | 21.22 | 22.88 | 128.54 | 137.68 | 137.68 | 200.42 | refused |
| POSIX deep declared, refused | 20,000 / 20,000 | 1,287,920 | C, byte mean P | 645.4 | 652.8 | 1,909.4 | 2,356 | 2,356 | 2,862 | refused by bytes |
| POSIX deep declared, accepted | 20,000 / 20,000 | 0 | M upstream 343.64; P | 45 | 46 | 82.9 | n/a | 82.9 | 134.7 | unenforced; residual outside |
| Windows junction | 10,000 / 10,000 | 49,995,000 | C, P | n/a | >= 203.2 | not computed | not computed | >= 203.2 | >= 279.0 | refused before index |
| 220 invalid manifests | 220 / 220 | 0 | M, required row | 458.32 | 459.34 | 1,374.78 | 1,145.45 | 1,374.78 | 1,684.94 | unenforced |
| 220 null artifacts | 220 / 220 | 0 | M, v2 shape | 142.43 | 143.44 | 427.13 | 355.74 | 427.13 | 547.76 | unenforced |
| Delivered 10,000 deep | 10,000 / 10,000 | n/a | P, synthetic `PurePath` | n/a | 1.2 to 1.4 GiB | n/a | n/a | n/a | replaced by the trie | not modelled |

Notes:

- The flat row's text is 9,999 messages of 38 characters. `P = n - 1` because the root is the only ancestor key. The serializer surfaces are measured; the whole-run peak is measured with the fast loop and byte-identical stdout.
- The fan row uses the fixture with 10,000 keys: the root, 62 chain manifests and 9,937 leaves at depth 63. `C = 9,999` distinct components (62 chain names plus 9,937 leaf names; the root `.` is not a component). The alternative count of 10,000 would include the root; v4 uses 9,999. The measured serializer surfaces are 272.21 MiB JSON output, 581.61 MiB dumps allocation, 261.44 MiB init join and 522.89 MiB init dumps allocation. The whole-run peaks are 1,032.48 `--json`, 1,159.43 `init` and 386.90 text. The predicted whole-run peak is 1,352.66, ratio 1.167 against `init`.
- The 20,000 row is arithmetic on a shape the 10,000-manifest and 10,000-folder caps forbid for a scanned tree. It is reachable by declaration: a workspace document can declare 10,000 members, and 10,000 scanned folders plus 10,000 declared folders exceed the scanned caps while staying within the member cap. It is refused by a wide margin and no test relies on it.
- The POSIX refused construction is the root manifest, manifests at depths 1 to 63, 9,936 leaves at depth 64, and 10,000 declared siblings under an ignored child of a depth-64 leaf: 637,920 plus 650,000 is 1,287,920 pairs. It is a construction, not a measurement. The refusal is by `L_init` and `L_json`, not by `P`; `P` is below 2^31, so the index still fits.
- The POSIX accepted row has `P = 0`, so it is unenforced. Its 343.64 MiB is the recorded upstream declared-member residual, outside the guarantee. The predicted nesting surface is about 134.7 MiB. The recorded members payload of 17.1 MB is 16.3 MiB, or 1.67 KiB per member, not 1.71 KiB; the model computes the member JSON exactly and carries no 17.1 MiB constant.
- The junction row is `P <= n(n-1)/2 = 49,995,000`. `I` alone is 202.16 MiB, so `L_text >= 203.2 MiB` and `predicted >= 279.0 MiB`, and the run is refused before the index is allocated; the trie `B` check may refuse earlier. The 19.6 GiB text projection from v2 is retained only as the reason the row is not modelled. Windows only, unmeasured.
- The 220-invalid-manifest row is the required `P = 0` row. The v3 fixture is 220 folders with 5,000 three-field invalid artifact entries each, 240,168,280 error characters retained twice. It measures 1,423.58 MiB on `--json` and 1,195.68 MiB on `init`, and predicts 1,684.94 MiB. It is unenforced, not a cap claim.
- The 220 null-artifact row is the v2 shape reproduced by Opus: 220 manifests of 5,000 null artifacts. It measures 476.13 MiB on `--json` and 404.07 MiB on `init`; the output is 142.25 MiB. It predicts 547.76 and 462.09. The 912.0 figure is retracted.
- The 710-folder plus 9,290 declared-alias shape is the `m` versus `n` exposing case, and it is legal within the 10,000-member and 10,000-folder caps. The member payload, the records, the member strings and the JSON tokens are charged at `m = 10,000`; keys, `P`, `I` and `R` are charged at `n = 710`. The charge is `8m + 512m = 5,200,000 B = 4.96 MiB` for the list and records, plus the exact 10,000 member strings, plus `896m = 8,960,000 B = 8.55 MiB` of JSON tokens on the `--json` surface. V3 charged those terms at `n` and undercharged by `(512 + 896) * 9,290 = 12.47 MiB`, or `(8 + 512 + 896) * 9,290 = 12.55 MiB` including the list slot.
- The delivered 10,000-deep base is a labelled synthetic `PurePath` projection. The trie replaces it; the number is kept as the reason the trie exists, not as a measured allocation.

## 7. Refusal and surfaces

### 7.1 Threshold and text

If `predicted > 200.0 MiB` and `P > 0`, `discover` appends exactly one string to `result.errors` and returns before the emission pass:

```
nested manifest output exceeds the discovery budget
```

It is 51 ASCII bytes. It does not name P, the threshold or the shape. P is not named because the text must be fixed for every refused tree and because the refusal may not allocate a size-dependent string. The text is the public cause in the workspace error table; no finding code is added. The cap is on the predicted peak, not on the raw text.

Position: after the root, load, walk, no-manifests, per-manifest load and duplicate passes, at the point where the nested block would begin. It replaces the whole nested block, not one message inside it. The duplicate pass iterates `folders` in sorted order, keys on `(st_dev, st_ino)`, sets `entry.duplicate = True` for a repeated inode and appends one `duplicate manifest` error for each repeat. The member list, every earlier error byte and the duplicate order are unchanged. Exit is 2 through `Discovery.exit_code`. The JSON shape is unchanged: `errors` carries the one string, `members` is the same list, and `exit_code` is 2. The existing payload keys `format`, `version`, `root`, `members`, `errors` and `exit_code` are unchanged.

On a refusal, the emitted error count is `earlier + 1`, not `earlier + P`. The preflight prediction uses the would-be nested payload to decide; the refused payload is smaller because the nested block is replaced by the 51-byte string. The model charges the 51-byte string's internal size and token, not P nested messages.

### 7.2 Accepted surfaces

On acceptance, the emission pass writes the same messages as the delivered loop, in the same order, byte for byte. The predicted peak is at most 200.0 MiB, so the accepted worst surface of the nesting phase is at most 200.0 MiB on the measured surfaces before platform variance. The guarantee includes `rungraph discover --json`. The exact escaped lengths feed `L_json`, the structural copies are charged in section 5.3, and `_print_json` at `src/runevidence/rungraph_cli.py:60-61` is unchanged.

### 7.3 init, the joined text and --check

`init` calls the same `discover`. Without `--force`, a refusal becomes `_error("init", "discovery", "; ".join(result.errors) or "no manifests found")`. The joined message contains the 51-byte text after any earlier discovery errors, so the 51-byte equality holds only when there are no earlier errors. With an earlier error the message is the earlier text, `"; "`, then the 51 bytes, exit 2, and no workspace is written. The `rungraph-init` payload shape is unchanged. `init --force` keeps its current meaning: it ignores discovery errors and writes when members exist. The refusal is an output-budget refusal, not an invalidity refusal, so this is preserved, not widened.

`--check` keeps the delivered expression: discovery runs first, then checks for every member that loads. The check key is `item.path` (`src/runevidence/rungraph_cli.py:94` and `:111`), so the per-member `check` field is keyed and read by the member path, not by id or folder. The exit is 1 if any check found errors, otherwise the discovery exit. A refused run with a check error therefore exits 1, as any discovery error does today; without a check error it exits 2. The check phase reloads each member manifest and runs the check suite after discovery, so it is outside the 200 MiB output guarantee; the cap covers the discovery payload and its serialization, not the per-member check allocations. Accepted runs are identical.

## 8. Apparatus

No discover scale vector exists. `tests/test_scale_memory.py` has no discover row. The 343.92 MiB, 343.64 MiB, 319.81 MiB and the old v2 478.65 MiB record came from in-process post-reset `VmHWM` probes, not from the harness.

The measurement method is one fresh Linux child:

1. The parent prepares the fixture and writes the spec. The child does no fixture work after the reset.
2. The child writes `5` to `/proc/self/clear_refs` and verifies the reset by reading `VmHWM` and `VmRSS` back.
3. Before importing the package the child records the fresh `VmHWM`; after `import runevidence.rungraph_cli` it records the post-import `VmHWM`. That second value is `F0`.
4. The child runs the real CLI, `rungraph discover --json`, `rungraph discover` or `rungraph init`, with stdout to a file or `/dev/null`.
5. The child records the absolute post-reset `VmHWM` and the delta over `F0`. The report exposes `predicted`, `P` and `F0` separately, so a low peak cannot hide an under-prediction and a high P cannot hide a low peak.

The design authorizes one Linux-only advisory scale vector with explicit scope: `discover-flat-10k`, `discover-fan-10k`, `discover-cjk-575`, `discover-astral-420`, `discover-boundary-accepted-cjk` (boundary-700) and `discover-boundary-refused-cjk` (boundary-710), the `P = 0` `discover-invalid-220` row, the `P = 0` null-artifact row, and the five residual rows. Each nested row records both `--json` and `init`; the fan and flat10k rows also record text. The absolute 300 MiB assertion is scoped to boundary-700, the largest accepted `P > 0` row, on both `--json` and `init`. It is not asserted on p0invalid or on the POSIX accepted residual, which are unenforced and outside the guarantee. The vector uses the existing child and reset helper and the uncapped test-only reference emitter for refused shapes. The baseline is the fresh-child post-import `VmHWM` named above, `F0 = 35.2 MiB`, and it is printed in every report. It is advisory like the other scale rows.

Measurements, emitter stages, constructions and projections are kept separate. The measured surface table is E. The fresh-child absolute results are M. The shapes table labels every row M, E, C, A or P. The fan and flat10k whole-run rows are M with an order-identical loop substitution, not E alone; the substitution was verified byte-identical on boundary-700, boundary-700 init and flat2000apos. No construction is presented as a measurement.

## 9. Preserved behavior

For every accepted run:

- Every existing error byte and order: root not a folder, workspace load, scan depth or limit, `no manifests found`, per-manifest load, `duplicate manifest`, `nested manifest`. The nested block is byte-identical to `main`.
- The member list and every field: `path`, `id`, `stable`, `loads`, `schema_version`, `error`, `duplicate`, `manifest`.
- Every cap: 10,000 manifests, 10,000 folders, depth 64, 16 MiB workspace, 10,000 members, claims and relationships.
- Text output, `--json` output, exit codes and the `init` payload.
- The collapsed-key order: first resolved key insertion order for iteration, last folder for the survivor and the text.
- `--check` exit parity, including the check-error precedence and the `item.path` check key. The check phase itself is outside the cap.
- No writes, locks, temp files or network access in `discover`.

For a refused run, only the nested block changes: one fixed string in its position, members and earlier errors unchanged, exit 2. No other behavior is touched. A `P = 0` tree is unenforced by this cap.

## 10. Tests and verification

| Area | Test | Expected | Fails before |
| --- | --- | --- | --- |
| Count | Flat root fixture | P = n-1 = 9,999; h = 1 | yes |
| Count | 10,000 depth-63 fan | P = 627,984; C = 9,999; text = 260.25 MiB by the fixture byte sum | yes |
| Count | JSON bytes | `O_json` equals the `json.dumps` length of the rendered payload | yes |
| Count | Non-ASCII and apostrophe | escaped lengths, width and join match the rendered strings | yes |
| Members | 710 folders + 9,290 aliases | `8m` / `512m` / `896m` charged at m = 10,000, keys at n = 710 | yes |
| Accept | Flat fixture | full errors list and members byte-identical to `main` | no, regression |
| Refuse | Fan | one 51-byte error, position after duplicates, members unchanged, exit 2 | yes |
| Base | Distinct deep junction fan | same 51-byte text; trie peak plus index above the cap; count not run | yes |
| Boundary | boundary-700 and boundary-710 | 198.10 accepted with the exact list; 200.42 refused with one string | yes |
| P=0 | invalid-220 and null artifacts | predicted 1,684.94 and 547.76; no refusal; measured surfaces recorded; state unenforced | yes, model |
| Cache | Count metadata release | `Q` is allocated during the count pass and released before `I`; peak is `max(B+Q, B+I+...)` | yes |
| JSON | Accepted and refused | accepted bytes identical to `main`; refused `errors` is one string | yes |
| init | Refused without force | envelope `discovery`, message equals the 51 bytes, exit 2, no file | yes |
| init | Refused after an earlier error | joined message is earlier text, `"; "`, then the 51 bytes; exit 2 | yes |
| init | Refused with force | writes the same members as today, exit 0 | no, preserved |
| --check | Refusal plus check error | exit 1; without check error, exit 2; check phase outside the cap | yes |
| Pin | Seam calls | 0 base refusal, n count refusal, 2n acceptance | yes |
| Pin | Parent-link steps | 0 base refusal, sum of trie depths on count refusal, twice it on acceptance | yes |
| Pin | Slot order | outer key-slot order, inner bucket fill order; match `Path` iteration | yes |
| Pin | No ancestor walk | source grep over the nesting phase for `.parents`, plus a patch of `Path.parents` installed only around the seam and restored before `relative_to` | yes |
| Trie | Collapse | first key position kept, last folder wins, `P` counted once | yes |
| Trie | Windows case, drive, junction; POSIX symlink, non-ASCII | same resolved keys and order as the Path map | yes |
| Differential | 25 random trees, collapse, deep fan | full error list, member fields and order identical to `main` | yes |
| Scale | boundary-700 | absolute `VmHWM` under 300 MiB on `--json` and `init`; the only row with the absolute assertion | yes |
| Scale | fan reference emitter | predicted at least the uncapped reference delta; refusal before emission | yes |
| Docs | Contract test | current suite green; implementation updates the guide and error table | no |

The first falsifier is the count-only fan: a prediction under the uncapped reference delta repeats the v1 error, and a preflight that allocates the message list or the 4P index removes the design's advantage. The second is boundary-700 on the real `--json` and `init` paths: a measured absolute peak at or above 300 MiB fails the guarantee, and a measured peak above the 200 MiB prediction fails the ceiling. The boundary pair records the over-prediction ratio; a ratio above 1.3 on the largest measured surface of an accepted row blocks acceptance.

## 11. Docs impact

The implementation, after the gate, must change:

- `docs/rungraph-workspace.md:33-34`: the `discover` exit sentence. Add the 200 MiB cap and the fixed refusal.
- `docs/rungraph-workspace.md:192`: the exit table `discover` row. Add the 51-byte cause text to the exit 2 row.
- `docs/rungraph-workspace.md:231-238`: the limits section. Add the cap, the fixed text, and the residuals that are outside the guarantee.
- `docs/rungraph-workspace-rfc.md:110-140`: the Discovery section. Add the preflight, the cap, the refusal position and the P=0 exclusion.
- `docs/rungraph-workspace-rfc.md:478`: the exit table `discover` row. Add the 51-byte cause text to the exit 2 row.
- `docs/rungraph-workspace-rfc.md:516`: the error note. Add the public cause as prose. The cause is the full 51-byte text, not a shorter label.

Neither public page currently claims that `discover` is uncapped, so a no-cap removal is a no-op. V4 replaces it with the positive change: add the cap to the limits sentence and to both exit rows. No schema, cache, export or flag page changes. The public error table row is prose, not a new finding code.

## 12. Risks and residuals

- The trie must reproduce `Path` equality exactly: Windows case folding, drive and UNC anchors, POSIX byte decoding and symlink resolution. A mismatch changes which keys collapse or nest. The Windows case-collapse mechanism is also what can make `n < m`. Differential tests on Linux and Windows block this.
- The upstream residuals are outside the guarantee and are counted, not fixed: the 343.64 MiB declared-member load, the 319.81 MiB whitespace-padded manifest, the 321.50 / 321.45 MiB 150 MB padded child `--json` / `init`, the 354.92 MiB 160 MiB whitespace child, and the `P = 0` load-error payloads at 1,423.58 / 1,195.68 and 476.13 / 404.07. A tree can pass the nesting cap with `P = 0` and still exceed 300 MiB upstream. The 100 MiB residual condition is a delta above `F0`, and it excludes any `P = 0` load-error payload.
- The serializer charges are measured on one Linux host and one Python build. A measured accepted row outside 1.3 on its largest surface reopens the constants. The small init term on flat600cjk sits 0.18 MiB below its init measurement because the fixed command overhead is not in `B`; the accept prediction is the max term (38.00) and covers it. A future change that makes `init` the deciding term on a sub-2 MiB row must add a fixed command constant.
- The cap is on `predicted`, not on the measurement, so a tree near the boundary can be refused although its measured output would fit: boundary-710 predicts 200.42 and measures 179.06 on `init`. The over-refusal band at the boundary is about 21.36 MiB of measured headroom; the cost is bounded by the 1.20 margin and the boundary granularity.
- The accepted ceiling is `L_init <= 137.33 MiB` under the 1.20 margin and `F0 = 35.2`. Boundary-700 is 135.75, with 1.58 MiB of data-term headroom and 1.90 MiB of predicted headroom. Boundary-710 is 137.68, over by 0.35 MiB of data term and 0.42 MiB of predicted term. The repr and count metadata `Q` is 1.64 MiB on boundary-700 but is released before the serialization peak, so it does not consume this headroom.
- Long or non-ASCII component names raise the text, JSON, join and escaped-init terms. The model counts them, and the corpus includes CJK, apostrophe and astral names.
- The preflight doubles ancestor work on accepted runs. It is still O(nD + P) seam operations, but depth shapes can take seconds to tens of seconds. No wall cap is added.
- The 4P index is 32-bit. The fan is 627,984 and the junction ceiling is 49,995,000, both below 2^31. A future cap change must revisit this.
- Measurement is Linux only. Windows and macOS are unmeasured. The junction and case-collapse shapes are Windows path forms and are bounded by construction, not measured.
- Refusing a legal tree is a behavior change. It is the one public cost of the budget and is authorized by the gate, not hidden in the docs. The declared-alias 710 / 10,000 shape is charged at `m`, so it refuses earlier than v3, not later.
- `init` joins every nested message and is the largest measured surface on every nested row, so the cap refuses some trees that would fit `--json` alone. That is deliberate.
- `--check` and `init --force` are outside the cap: the check phase reloads manifests and runs checks after discovery, and `--force` writes when members exist even after a refusal. The cap is an output-budget cap on the discovery payload, not a gate on those paths.

## 13. Follow-up upstream unit

The upstream residual is a separate unit with its own design gate. It covers the workspace document parse, `_resolve_members`, the declared-member folder list, the `Path` objects created before the nesting phase, and the transient byte and parse peak of discover's per-manifest `load_manifest` loop. It must measure the five rows in section 1, including the 150 MB and 160 MiB padded child manifests at 321.50 / 321.45 and 354.92 MiB, and propose a construction or byte bound for the post-load map and the per-manifest read. It does not widen this RFC, and no part of it may be implemented under this gate.

## 14. Gate questions

| # | Gate question | V4 answer |
| --- | --- | --- |
| 1 | Approve the narrowed guarantee: the retained members and errors plus the nesting and serialization phase, with the per-manifest load transient, the 343.64 MiB declared-member residual, the 319.81 MiB padded-manifest residual and the 321.50 / 321.45 and 354.92 MiB padded-child peaks outside it, and the upstream unit queued separately? | Yes. The guarantee starts after the per-manifest loop and covers only its retained output. The five residuals are counted in sections 1, 12 and 13, and the 100 MiB condition is a delta above `F0` with no `P = 0` load-error payload. |
| 2 | Approve the component trie with a per-node dict child index as the construction bound for the post-load resolved map and cache, with no resolved-depth cap inside `discover`? | Yes. The trie bounds the post-load map, reproduces first-key order and last-folder survival, and applies the Windows casefold so `n` matches `Path` equality. A depth cap inside `discover` is rejected because the memory is already allocated upstream. |
| 3 | Approve the 200 MiB threshold on the predicted absolute peak, including `discover --json` and the `init` join, as a new public cap, with accepted / refused / unenforced states? | Yes. The cap is new public scope, it is enforced only when `P > 0`, and every `P = 0` tree is unenforced. A `P = 0` load-error payload is an explicit exclusion. |
| 4 | Approve the 51-byte text, its position after the duplicate pass, exit 2, members and JSON shape unchanged, no P in the text, and the joined-with-earlier-errors case? | Yes. The text is fixed and unparameterised. The duplicate pass is described with its inode key and one error per repeat. The joined case is measured separately, and the refused emitted error count is `earlier + 1`. |
| 5 | Approve the model constants: the 35.2 MiB absolute floor, member charges at `m` and key charges at `n`, `L_init = B + K + 2*O_init`, the released `Q`, the 1.20 margin and the 1.3 rule on the largest measured surface? | Yes. The member record is reconciled with the measured 360 B fixed, 380 / 632 / 926 B totals; the v3 spurious init term is removed; the cjk575 row uses the retained join width; and the margin is backed by the raw under-prediction max 1.097, not the predicted/measured 1.26 or 1.184. |
| 6 | Approve the corrected shapes table with measured, emitter, construction, arithmetic and projection labels, the required `P = 0` rows, the 20,000-by-declaration note, the 710 / 10,000 alias case, and the uncapped reference emitter for refused shapes? | Yes. Every row is labelled and no row is presented as a measurement it is not. The 912.0 null-artifact figure is retracted to 476.13 / 404.07 measured and 547.76 / 462.09 predicted. |
| 7 | Confirm the Linux-only advisory scale vector with non-ASCII `--json` and `init` boundary rows, the absolute 300 MiB check scoped to boundary-700 only, and the exposed `F0` baseline? | Yes. The vector is advisory, Linux only, and records the absolute peak, the delta and `F0`. The 300 assertion is on boundary-700, the largest accepted `P > 0` row, not on p0invalid or the POSIX accepted residual. |
| 8 | Confirm `init --force` continues to write after a budget refusal, `init` without `--force` returns the joined text, `--check` is outside the cap with exit parity, no finding code is added, no schema, cache, export, flag, writer, release or authority changes, and no implementation starts before the full gate closes? | Yes. All of these are preserved or newly recorded, and no implementation starts before the gate closes. |

## 15. Constraints

- P7 hold, verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation remain NO-GO pending a separately reviewed design and independent adjudication."
- The 300 MiB budget constant `PEAK_BUDGET_MB = 300.0` at `tests/test_scale_memory.py:33` is unchanged. The 200 MiB threshold is an additional output cap.
- No schema, cache format, export format, flag, release, writer or authority change.
- The declared-member merge is out of scope.
- This document authorizes no implementation. The next step is the full design gate.
