# Discover preflight output budget (design RFC, v2)

Status: v2 design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at `1d2019748bd73dcc418b6a8b9b680c031545fff2`. It changes no source, test, schema, cache, export, flag, writer, release or authority.

Revision: v2 supersedes v1 at commit `96834ce` (292 lines, sha256 `fe8f1190...`). V1 remains in git history but is not the design of record. Change log: v2 narrows the guarantee, records the measured residuals, re-derives the model with distinct components and measured costs, corrects every shape row, pins all three seam paths, fixes the refusal and docs impact, and specifies the apparatus. The direction, the component trie, the 51-byte refusal and its position, the preservation list, the 200 MiB new-cap authorization, the P7 hold and the scope are unchanged.

## 0. Basis and decision

- Direction B: an exact preflight count of `P`, the number of nested-message pairs, and of the message bytes, then either the existing emission path unchanged or one fixed over-budget refusal issued before any nested message is allocated. Accepted shapes take two passes, a count pass and an emission pass. It is not one walk per key in total.
- The 300 MiB budget at `tests/test_scale_memory.py:33` is unchanged. The 200 MiB threshold in section 7 is a new output cap and a new public behaviour. The full design gate must authorize it before implementation.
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
| 2,009 at depth 64 | 4,034,072 | killed at 300 | n/a | 3.148 |

Depth multiplies the per-pair cost by 14.08x. The 10,000-folder depth-64 fan emitted 627,984 nested pairs, 251.88 MiB of message text, and 343.92 MiB of peak delta in the emission prototype, over the 300 MiB budget. The 20,000 maximum is about twice that by arithmetic. The universal 65n output bound fails on Windows junction chains and on POSIX deep-declared siblings, because both take depth from the resolved path, not from the 64-level walk cap.

The honest count is `P = sum over keys of h(key)`, where `h` is the number of distinct resolved keys among that key's ancestors. Flat with a root manifest is `P = n - 1`.

Two measured residuals sit before the nesting phase and are not fixed by any preflight inside `discover`:

| Residual | Shape | Measurement |
| --- | --- | --- |
| Declared-member load | 10,000 declared siblings under `node_modules`, 500-deep prefix, `P = 0`, 15.49 MB document | 343.64 MiB |
| Whitespace-padded manifest load | 16 MiB document, `P = 0`, `discover --json` | 319.81 MiB |

Both are allocated by `load_workspace` (`:440`) and `_resolve_members` (`:387`) before the resolved map exists. A resolved-depth cap inside `discover` would run after that allocation and is too late. V2 therefore narrows the guarantee instead of claiming the whole process.

## 2. Scope and guarantee

The guarantee is the `discover` nesting phase only, after `load_workspace` and `_resolve_members` have returned. It covers the post-load resolved map, the relative-path cache, the trie, the count metadata, the emission pass, the `--json` payload, the `init` join, and the refusal path. It does not cover the tree walk, the workspace document parse, the declared-member resolution, the manifest reads, or the folder list built before the nesting phase.

The 300 MiB process budget is not claimed for a tree whose declared-member or manifest-load residual exceeds 300 MiB. For the two measured rows above the process may exceed 300 MiB while `discover` correctly reports `P = 0` and accepts. That limitation is explicit, not a hidden exception.

Out of scope and queued as its own unit with its own design gate: the upstream `load_workspace`, `_resolve_members`, declared-member and folder-list residual. Candidate mitigations such as a streaming document parse, a declared-component cap or a resolve-only component store are not designed here and authorize no code.

The component trie still bounds the post-load resolved map. It is the construction bound for the phase in scope, not a claim about upstream memory.

## 3. Design

### 3.1 A component trie with a hash child index

The resolved map becomes a component trie:

- Each node is one distinct resolved path component. It holds a parent index, a child index and a key slot. The slot is `-1` when the node is not a discovered folder key.
- The child index is a per-node `dict[str, int]`. Lookup is a hash lookup, not a linear scan over 10,000 siblings. The v1 linear child lookup is removed. The build is O(C) hash inserts and O(C) node appends, and the re-derived build cost is the 73 B node plus the 160 B edge in section 5.
- A resolved path is inserted component by component. The resolved `Path` is transient. Only the component strings and the nodes are retained.
- The key slot list is in first-insertion order of the distinct resolved keys. A second insertion of the same resolved key updates the node's folder index to the later folder, so the survivor is the last folder, while the slot order stays the first insertion. This reproduces the delivered dict: last value wins, first key order.
- The relative-path cache is one string per folder key, keyed by folder index. The survivor's string is used in text.

Why: the delivered map holds one `Path` per key and each `Path` holds one string object per component. At 10,000 keys and resolved depth 10,000 the map and cache are recorded at 1.2 to 1.4 GiB by a labelled synthetic projection, before any message exists. The trie shares prefixes and retains one node per distinct component, so the same shape is bounded by components plus the relative-path characters.

The trie and cache are charged as they are built. After each key insertion, `B` in section 5 is recomputed. If `B` alone exceeds 200 MiB, the fixed refusal is appended and the build returns before the next path. That covers a fan of distinct deep junction chains, whose distinct-component count would otherwise grow with n times depth.

### 3.2 The seam and the two passes

The nesting phase uses one seam:

`_ancestor_slots(key_slot)` yields the key slots of the ancestor nodes, nearest first, by following trie parent links.

1. Count pass: one seam call per distinct resolved key. For every yielded ancestor slot at or above zero, increment `hits[outer]`, increment `P`, and add the message and JSON terms to the totals. No message string is allocated.
2. Emission pass: only on acceptance. One more seam call per key. For every hit, append the inner slot to the outer's bucket. After the buckets are filled, render the messages in outer-major order.

The structural pin covers all three paths: base refusal makes 0 seam calls, count refusal makes exactly n calls, and acceptance makes exactly 2n calls. The total parent-link steps equal the sum of trie depths. No other ancestor loop or `Path.parents` access exists in the phase. Accepted keys are walked twice. Both passes are O(nD + P), where D is resolved depth.

### 3.3 Order and collapse

Emission iterates the key slot list in first-insertion order for the outer, then each bucket in the order the emission pass filled it for the inner. That is the delivered outer-major, inner-major order. A collapsed key keeps its first slot, uses the last folder as the value, and counts once in `P`. The survivor naming is unchanged.

## 4. Exact count

For each hit, the delivered text is:

`nested manifest: {inner!r} is inside {outer!r}`

The count pass caches per key the relative path string, its `repr`, the repr length, the storage width (1, 2 or 4 bytes per character), the UTF-8 length, the JSON-escaped length, and an ASCII flag. The fixed prefix is 17 bytes (`nested manifest: `), the separator is 11 bytes (` is inside `), so the message length is `28 + len(repr(inner)) + len(repr(outer))`.

For each hit the pass adds:

- `P += 1` and `hits[outer] += 1`.
- `chars += 28 + len(ri) + len(ro)`.
- `width = max(width_inner, width_outer, 1)`, the composed width used for storage and headers.
- `S += header(width) + width * chars`, where `header` is 49 bytes for ASCII and 73 to 76 bytes for non-ASCII.
- `utf8 += utf8(prefix) + utf8(ri) + utf8(sep) + utf8(ro)`.
- `J += json_escape_len(prefix) + json_escape_len(ri) + json_escape_len(sep) + json_escape_len(ro)`.
- `wide = wide or not (ascii(ri) and ascii(ro))`.

`repr` is used because the delivered text uses `!r`. A path containing a quote, apostrophe or backslash changes both the repr and the JSON length. All sums are exact for the tree. The JSON length is exact under `json.dumps` defaults (`ensure_ascii=True`, `indent=2`). The framing is charged separately in section 5.

The count is `P = sum over keys of h(key)`. Flat with a root manifest is `P = n - 1`. The 10,000 depth-64 fan is `P = 627,984`.

## 5. Memory model

### 5.1 Constants

| Term | Value | Measured basis |
| --- | --- | --- |
| Base floor | 16 MiB | interpreter, imports, `Discovery`, one empty member list |
| Base per key | 3.4 KiB | fan residual after message, header, slot, trie and cache terms |
| Trie node | 73 B | empty dict 64 B plus two array slots 9 B |
| Child edge | 160 B | marginal dict entry at one to four children |
| String header, ASCII | 49 B | compact `str` with allocator rounding |
| String header, non-ASCII | 73 to 76 B, use 76 B | BMP and astral compact `str` |
| String width | 1, 2 or 4 B per char | ASCII, BMP, astral |
| Error list slot | 8 B, 1.125 overalloc | CPython list growth |
| Pair index | 4 B per pair, 1.06 overalloc | measured `array('i')`, 4.205 B per slot at 19,999 |
| Bucket overhead | 64 B per outer | empty `array` object |
| Member JSON | 1.71 KiB per member | 17.1 MiB for 10,000 members |
| JSON frame | 6 B per message, 6 B fixed | `indent=2` array with two quotes and `,\n  ` |
| Text member line | 0.12 KiB per member | measured text lines at 10,000 members |
| Margin | 1.15 | measured maximum residual 1.14 |
| JSON factor `k` | 1.90 | measured maximum expansion of `G`, 1.89 |
| Threshold | 200 MiB | new cap |

The 73 B node and 160 B edge replace the v1 96 B node guess. The 49 B ASCII header is retained as measured, and the 73 to 76 B non-ASCII header is added. The 4-byte index uses the measured 1.06 overallocation, not a guessed 1.125. The per-node cost is measured, not asserted.

### 5.2 Formula

Let:

- `n` = discovered folder keys after collapse.
- `C` = distinct resolved components retained in the trie.
- `component_strings = sum over C of header(width) + width * len(component)`.
- `R` = sum over keys of `header(width) + width * len(relative_path)`.
- `B = 16 MiB + 3.4 KiB * n + 73 * C + 160 * (C - 1) + component_strings + R`.
- `I = 1.06 * 4 * P + 64 * n`.
- `S` = message storage, headers plus characters, as accumulated in section 4.
- `E = 1.125 * 8 * P`.
- `J` = exact JSON-escaped content bytes of the messages, excluding their two quotes and the array framing.
- `utf8` = exact UTF-8 content bytes of the same messages.
- `M = 1.71 KiB * n`, the members payload on the `--json` surface.
- `F = 6 * P + 6`, the per-item JSON framing.
- `G = S + E + max(0, J - utf8)`.
- `K = max_width * chars + 2 * P`, the `init` join string, where `chars` is the total message character count.
- `T = 0.12 KiB * n`, the text member lines.

The surfaces are:

- `L_text = B + I + S + E + T`.
- `L_json = B + I + M + F + k * G`.
- `L_init = B + I + S + E + 2 * K + M`, evaluated whenever `P > 0`; if it exceeds the cap the run is refused, so `init` sees the refusal text rather than the nested messages.
- `predicted = 1.15 * max(L_text, L_json, L_init)`.

The JSON factor applies only to `G`, the message terms `S + E + (J - utf8)`. It is not applied to `B`, `I`, `M`, `T` or the 16 MiB floor. This removes the v1 failure where a 10.3 factor multiplied the floor and refused 600 CJK names that measured 1.83 MiB and 2,000 ASCII names with one apostrophe that measured 5.45 MiB.

The factor is chosen from measurement, not asserted. On the defined accepted corpus the maximum expansion of `G` is 1.89, rounded up to 1.90. V1's 2.9 and 10.3 are measured numbers, but they were measured against the UTF-8 message bytes alone, a denominator that omitted the headers and the escaped content. On the correct `G` denominator the same shapes measure 1.83 to 1.89, so 2.9 and 10.3 are retired as multipliers while their measurements stay in the record. The margin is the measured maximum residual 1.14, rounded up to 1.15. Both are re-measured by the apparatus in section 8 before the gate can close.

The prediction includes `I` and `S`, which exist only on acceptance. The refusal path allocates neither. The preflight peak is `B` plus count metadata, and the accepted peak is `predicted`.

### 5.3 Calibration and over-prediction

The accepted corpus is defined before measurement: flat with a root manifest, the 2,000 ASCII apostrophe shape, the 600 CJK shape, a mixed collapse, the largest accepted `--json` shape and the boundary pair. For every row both `predicted` and the real fresh-child `VmHWM` delta are recorded. The model passes when `predicted / measured <= 1.3` and `predicted >= measured` on every accepted row.

Refused shapes use an uncapped test-only reference emitter. It builds the same message list with no threshold, writes to `/dev/null`, and measures the same delta. It checks that the prediction refuses the shape and that `predicted >= measured`; over-prediction is allowed on refused shapes because refusal is the safe direction. A prediction below the reference measurement reopens the constants.

## 6. Shapes

| Shape | n | h and P | Measured or construction basis | B (MiB) | L (MiB) | predicted (MiB) | Outcome |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Flat, root manifest | 10,000 | h=1 for 9,999; P=9,999 | 0.362 MiB text, construction | 52.47 | 71.62 JSON | 82.36 | accepted |
| 10,000 depth-64 fan | 10,000 | P=627,984, C about 10,070 | 343.92 MiB emission prototype | 57.37 | 625.33 JSON | 719.13 | refused |
| 20,000 maximum | 20,000 | P=1,255,968 | doubling arithmetic from the fan | 98.74 | 1,234.78 JSON | 1,420.0 | refused |
| POSIX deep declared, refused | 20,000 | h at most 65, P at most 65n, recorded at most 1.28M | 420.6 B mean text, 513.4 MiB text, projection | 98.74 | 1,255.28 JSON | 1,443.6 | refused by bytes |
| POSIX deep declared, accepted | 10,000 | P=0 | 15.49 MB document; 343.64 MiB upstream residual, measured | 52.47 | about 70 JSON | about 80 | accepted; residual outside guarantee |
| Windows junction | 10,000 | P at most n(n-1)/2 = 49,995,000 | 19.6 GiB text at 420.6 B mean, labelled projection | 57.37 | about 19.6 GiB text | above 200 MiB | refused before index |
| Boundary pair | selected | selected | accepted row measured, refused row reference | selected | 169.6 and 178.3 | 195 and 205 | accepted; refused |
| Delivered base, 10,000 deep | 10,000 | n/a | 1.2 to 1.4 GiB resolved map and cache, labelled synthetic projection | n/a | n/a | n/a | replaced by the trie in the nesting phase |

Notes:

- The flat row's text is 9,999 messages of 38 characters. `P = n - 1` because the root is the only ancestor key.
- The fan row uses `C = 10,070`, the measured distinct-component count. The re-derived `B` is 57.37 MiB against the measured 57.30 MiB residual. The 343.92 MiB is the text emission prototype; the JSON surface is a projection until the reference emitter measures it. The text model is 348.28 MiB, predicted 400.52 MiB, ratio 1.165 against 343.92.
- The 20,000 row is arithmetic, not a measured full-tree count. It doubles the fan's n, P, text and base terms and keeps one floor.
- The POSIX deep-declared refused row uses h at most 65 and a recorded P of 1.28M. It is refused by message bytes when the output does not fit, not by P alone.
- The accepted deep-declared row has `P = 0`, so the nesting cap accepts it. Its 343.64 MiB is the upstream declared-member residual, outside the guarantee.
- The Windows junction row is a combinatorial ceiling and a text projection, not a measurement. The index term `I` alone is 202.77 MiB, so the prediction refuses before the index or any message is allocated. The 1.2 to 1.4 GiB base is a labelled synthetic `PurePath` projection for the delivered map and cache, not a measured allocation.
- Every row is labelled measured, arithmetic, construction or projection. No row is asserted as a measured full-tree count without a measurement.

## 7. Refusal and surfaces

### 7.1 Threshold and text

If `predicted > 200 MiB`, `discover` appends exactly one string to `result.errors` and returns before the emission pass:

```
nested manifest output exceeds the discovery budget
```

It is 51 ASCII bytes. It does not name P, the threshold or the shape. P is not named because the text must be fixed for every refused tree and because the refusal may not allocate a size-dependent string. The text is the public cause in the workspace error table; no finding code is added. The cap is on the predicted peak, not on the raw text.

Position: after the root, load, walk, no-manifests, per-manifest load and duplicate errors, at the point where the nested block would begin. It replaces the whole nested block, not one message inside it. The member list, every earlier error byte and the duplicate order are unchanged. Exit is 2 through `Discovery.exit_code`. The JSON shape is unchanged: `errors` carries the one string, `members` is the same list, and `exit_code` is 2. The existing payload keys `format`, `version`, `root`, `members`, `errors` and `exit_code` are unchanged.

### 7.2 Accepted surfaces

On acceptance, the emission pass writes the same messages as the delivered loop, in the same order, byte for byte. The predicted peak is at most 200 MiB, so the accepted worst surface of the nesting phase is at most 200 MiB before platform variance. The guarantee includes `rungraph discover --json`. The count's JSON-escaped bytes feed `G`, the measured factor 1.90 is applied, and `_print_json` at `src/runevidence/rungraph_cli.py:60-61` is unchanged.

### 7.3 init, the joined text and --check

`init` calls the same `discover`. Without `--force`, a refusal becomes `_error("init", "discovery", "; ".join(result.errors) or "no manifests found")`. The joined message contains the 51-byte text after any earlier discovery errors, so the 51-byte equality holds only when there are no earlier errors. V2 adds the joined case: with an earlier error the message is the earlier text, `"; "`, then the 51 bytes, exit 2, and no workspace is written. The `rungraph-init` payload shape is unchanged. `init --force` keeps its current meaning: it ignores discovery errors and writes when members exist. The refusal is an output-budget refusal, not an invalidity refusal, so this is preserved, not widened.

`--check` keeps the delivered expression: discovery runs first, then checks for every member that loads. The exit is 1 if any check found errors, otherwise the discovery exit. A refused run with a check error therefore exits 1, as any discovery error does today; without a check error it exits 2. Accepted runs are identical.

## 8. Apparatus

No discover scale vector exists. `tests/test_scale_memory.py` has no discover row. The 343.92 MiB and 343.64 MiB records came from an in-process post-reset `VmHWM` probe, not from the harness.

The measurement method is one fresh Linux child:

1. The parent prepares the fixture and writes the spec. The child does no fixture work after the reset.
2. The child writes `5` to `/proc/self/clear_refs` and verifies the reset by reading `VmHWM` and `VmRSS` back to the post-reset baseline.
3. The child runs the real CLI, `rungraph discover --json` or `rungraph init`, with stdout to a file or `/dev/null`.
4. The child records the absolute post-reset `VmHWM` and the delta over the baseline. The baseline is the post-reset `VmHWM` before the CLI call, after imports and fixture preparation.
5. The report exposes `predicted` and `P` separately, so a low peak cannot hide an under-prediction and a high P cannot hide a low peak.

The design authorizes one Linux-only advisory scale vector with explicit scope: the flat row, the largest accepted `--json` row, the boundary pair, the 10,000 depth-64 fan, the 20,000 arithmetic row and the two residual rows. It uses the existing child and reset helper and the uncapped test-only reference emitter for refused shapes. It asserts the absolute 300 MiB budget on the largest accepted row and records the delta against the post-reset baseline for the model ratios. It is advisory like the other scale rows.

## 9. Preserved behavior

For every accepted run:

- Every existing error byte and order: root not a folder, workspace load, scan depth or limit, `no manifests found`, per-manifest load, `duplicate manifest`, `nested manifest`. The nested block is byte-identical to `main`.
- The member list and every field: `path`, `id`, `stable`, `loads`, `schema_version`, `error`, `duplicate`, `manifest`.
- Every cap: 10,000 manifests, 10,000 folders, depth 64, 16 MiB workspace, 10,000 members, claims and relationships.
- Text output, `--json` output, exit codes and the `init` payload.
- The collapsed-key order: first resolved key insertion order for iteration, last folder for the survivor and the text.
- `--check` exit parity, including the check-error precedence.
- No writes, locks, temp files or network access in `discover`.

For a refused run, only the nested block changes: one fixed string in its position, members and earlier errors unchanged, exit 2. No other behavior is touched.

## 10. Tests and verification

| Area | Test | Expected | Fails before |
| --- | --- | --- | --- |
| Count | Flat root fixture | P = n-1 = 9,999; h = 1 | yes |
| Count | 10,000 depth-64 fan | P = 627,984; text = 251.88 MiB by the fixture byte sum | yes |
| Count | JSON bytes | `J` equals the `json.dumps` content length of the rendered messages | yes |
| Count | Non-ASCII and apostrophe | `J`, `utf8` and `width` match the rendered strings | yes |
| Accept | Flat fixture | full errors list and members byte-identical to `main` | no, regression |
| Refuse | Fan | one 51-byte error, position after duplicates, members unchanged, exit 2 | yes |
| Base | Distinct deep junction fan | same 51-byte text; trie peak at most 200 MiB plus one path; count not run | yes |
| Boundary | Pair just under and over | 195 MiB accepted with the exact list; 205 MiB refused with one string | yes |
| JSON | Accepted and refused | accepted bytes identical to `main`; refused `errors` is one string | yes |
| init | Refused without force | envelope `discovery`, message equals the 51 bytes, exit 2, no file | yes |
| init | Refused after an earlier error | joined message is earlier text, `"; "`, then the 51 bytes; exit 2 | yes |
| init | Refused with force | writes the same members as today, exit 0 | no, preserved |
| --check | Refusal plus check error | exit 1; without check error, exit 2 | yes |
| Pin | Seam counter | base refusal 0 calls, count refusal n, acceptance 2n | yes |
| Pin | Parent-link steps | total steps equal the sum of trie depths | yes |
| Pin | Slot order | emission inner-key slots in bucket fill order; outer-major | yes |
| Pin | No ancestor walk | monkeypatch `Path.parents` to raise after load, or a grep test over the phase | yes |
| Trie | Collapse | first key position kept, last folder wins, `P` counted once | yes |
| Trie | Windows case, drive, junction; POSIX symlink, non-ASCII | same resolved keys and order as the Path map | yes |
| Differential | 25 random trees, collapse, deep fan | full error list, member fields and order identical to `main` | yes |
| Scale | Largest accepted `--json` | absolute `VmHWM` under 300 MiB | yes |
| Scale | Fan reference emitter | predicted at least the uncapped reference delta; refusal before emission | yes |
| Docs | Contract test | current suite green; implementation updates the guide and error table | no |

The first falsifier is the count-only fan: a prediction under the uncapped reference delta repeats the v1 error, and a preflight that allocates the message list or the 4P index removes the design's advantage. The second is the largest accepted shape on `rungraph discover --json`: a measured absolute peak at or above 300 MiB fails the guarantee. The boundary pair records the over-prediction ratio; a ratio above 1.3 on an accepted row blocks acceptance.

## 11. Docs impact

The implementation, after the gate, must change:

- `docs/rungraph-workspace.md:33`: the `discover` exit sentence. Add the 200 MiB cap and the fixed refusal.
- `docs/rungraph-workspace.md:192`: the exit table `discover` row. Add the 51-byte cause text to the exit 2 row.
- `docs/rungraph-workspace.md:230-238`: the limits section. Add the cap, the fixed text, and the two residuals that are outside the guarantee.
- `docs/rungraph-workspace-rfc.md:108-140`: the Discovery section. Add the preflight, the cap and the refusal position.
- `docs/rungraph-workspace-rfc.md:478`: the exit table `discover` row. Add the 51-byte cause text to the exit 2 row.
- `docs/rungraph-workspace-rfc.md:516`: the error note. Add the public cause as prose. The cause is the full 51-byte text, not a shorter label.

Neither public page currently claims that `discover` is uncapped, so the v1 instruction to remove a no-cap claim is a no-op. V2 replaces it with the positive change: add the cap to the limits sentence and to both exit rows. No schema, cache, export or flag page changes. The public error table row is prose, not a new finding code.

## 12. Risks and residuals

- The trie must reproduce `Path` equality exactly: Windows case folding, drive and UNC anchors, POSIX byte decoding and symlink resolution. A mismatch changes which keys collapse or nest. Differential tests on Linux and Windows block this.
- The declared-member and manifest-load residuals are outside the guarantee. A tree can pass the nesting cap with `P = 0` and still exceed 300 MiB upstream. This is recorded, not fixed.
- The JSON factor and the margin are measured on one Linux host. A measured accepted row outside 1.3 reopens the constants.
- Long or non-ASCII component names raise the text, JSON and join terms. The model counts them, and the calibration corpus includes CJK, apostrophe and mixed-width names.
- The preflight doubles ancestor work on accepted runs. It is still O(nD + P), but depth shapes can take seconds to tens of seconds. No wall cap is added.
- The 4P index is 32-bit. The 20,000 maximum P is 1,255,968 and the junction ceiling is 49,995,000, both below 2^31. A future cap change must revisit this.
- Measurement is Linux only. Windows and macOS are unmeasured. The junction shape is a Windows path form and is bounded by construction, not measured.
- Refusing a legal tree is a behavior change. It is the one public cost of the budget and is authorized by the gate, not hidden in the docs.

## 13. Follow-up upstream unit

The upstream residual is a separate unit with its own design gate. It covers the workspace document parse, `_resolve_members`, the declared-member folder list, the manifest reads and the `Path` objects created before the nesting phase. It must measure the two rows in section 1 and propose a construction bound for the post-load map. It does not widen this RFC, and no part of it may be implemented under this gate.

## 14. Gate questions

| # | Gate question | V2 answer |
| --- | --- | --- |
| 1 | Approve the narrowed guarantee: the nesting phase after `load_workspace` and `_resolve_members`, with the 343.64 MiB declared-member residual and the 319.81 MiB manifest-load residual outside it, and the upstream unit queued separately? | Yes. The guarantee starts after both functions return, the two residuals are recorded as limitations, and section 13 queues the upstream unit under its own gate. |
| 2 | Approve the component trie with a per-node dict child index as the construction bound for the post-load resolved map and cache, with no resolved-depth cap inside `discover`? | Yes. The trie bounds the post-load map. A depth cap inside `discover` is rejected because the memory is already allocated upstream. |
| 3 | Approve the 200 MiB threshold on the predicted worst surface, including `rungraph discover --json` and the `init` join, as a new public cap? | Yes. The cap is new public scope and must be authorized before implementation. |
| 4 | Approve the 51-byte text, its position after the duplicate pass, exit 2, members and JSON shape unchanged, and no P in the text, including the joined-with-earlier-errors case? | Yes. The text is fixed and unparameterised. The joined case is measured separately. |
| 5 | Approve the model constants, the measured 1.15 margin and the measured factor 1.90, with 2.9 and 10.3 retired, and the 1.3x bound calibrated on the defined accepted corpus? | Yes. The margin and factor are measured and re-measured by the apparatus. The retired numbers stay in the record, not in the formula. |
| 6 | Approve the corrected shapes table with measured, arithmetic, construction and projection labels, and the uncapped test-only reference emitter for refused shapes? | Yes. Every row is labelled and no row is presented as a measurement it is not. |
| 7 | Confirm the Linux-only advisory scale vector with the accepted and refused rows, the absolute 300 MiB check and the post-reset delta baseline? | Yes. The vector is advisory, Linux only, and records both the absolute peak and the delta. |
| 8 | Confirm `init --force` continues to write after a budget refusal, `init` without `--force` returns the joined text, no finding code is added, no schema, cache, export, flag, writer, release or authority changes, and no implementation starts before the full gate closes? | Yes. All of these are preserved or newly recorded, and no implementation starts before the gate closes. |

## 15. Constraints

- P7 hold, verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation remain NO-GO pending a separately reviewed design and independent adjudication."
- The 300 MiB budget constant `PEAK_BUDGET_MB = 300.0` at `tests/test_scale_memory.py:33` is unchanged. The 200 MiB threshold is an additional output cap.
- No schema, cache format, export format, flag, release, writer or authority change.
- The declared-member merge is out of scope.
- This document authorizes no implementation. The next step is the full design gate.
