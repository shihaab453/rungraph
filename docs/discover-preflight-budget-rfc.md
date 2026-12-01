# Discover preflight output budget (design RFC, v13)

Status: v13 design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at `1d2019748bd73dcc418b6a8b9b680c031545fff2`. It changes no source, test, schema, cache, export, flag, writer, release or authority.

Implementation addendum (as built): the design is now implemented and merged at `main` `176900f` (`feat: bound the workspace discovery nesting scan (#142)`). Section 16 records the delivered behaviour and the as-built corrections. Sections 0 to 15 remain the frozen v13 design of record and their numbers are not rewritten; the sentence above describes the document as originally issued.

Revision: v13 supersedes v12 at commit `1567156` (520 lines, sha256 `c34cdb0d...`). V12 remains in git history as the v12 editorial revision, and v11 remains the gated revision of record at `0643faf` (518 lines, sha256 `674dfca2...`).

Change log: v13 is an editorial completion of v12. It folds the five residual editorial items from the v12 confirmation and changes no design, cap, bound, shape, preservation rule, alias or resident number, the P7 hold, the 300 MiB constant or the scope. E1: section 12 restates the POSIX maximum as 16,448 B with its formula `76 + 4 * 4,093` and the 76 B non-ASCII header, instead of a bare number. E2: the carried v11 summary now scopes the 4,094-byte usable relative path to Linux under the `/` root and labels the 16 B gap as a CPython string measurement. E3: gate answers 5 and 8 attribute the 5,208 B and 16,048 B measurements to CPython and mark the 8,268 / 8,264 B `surrogateescape` values as model values with no CPython measurement. E4: the M3 wording says 640 B per key for the `Q = 1.64` metadata, matching `Q = 640 * n + sum` in section 5.3, instead of a bare 640 B of metadata. E5: "about 3.9 KiB per entry" becomes about 3.8 KiB (3,884 B, about 3.9 kB decimal), which is 2.63 MiB / 710. Every v11 and v12 number of record, the M1 to M5 editorial fold, P7, the 300 MiB constant and the no-implementation statement are unchanged.

The v12 change log follows: v12 is an editorial revision of v11. It folds the five editorial conditions from the three-seat v11 gate and changes no design, cap, bound, shape, preservation rule, alias or resident number, the P7 hold, the 300 MiB constant or the scope. M1: the alias sites state that 219.40 is the rounded-input value (`35.2 + 1.20 * 153.50`) and that 219.36 comes from the approximate 153.47, so 219.36 is no longer described as "on the rounded inputs". M2: the alias shape row prints 710 / 10,000 under the `n / m` header, with the `m > n` label kept. M3: the 2.63 / 2.67 MiB depth-10 resident figures gain their derivation from the long CJK boundary paths and the tie to `Q = 1.64`, state that the parts expansion is included, and are distinguished from the 0.34 / 0.79 list-only figures and the 2.92 / 2.80 whole scan-phase `VmRSS` deltas. M4: 7.7255 becomes 7.7256, which is 8,100,880 / 1,048,576. M5: every restated POSIX cost carries the 76 B header, the 16 B gap is labelled a CPython string measurement, and the 4,094-byte envelope is scoped to Linux under `/`. The v11 numbers and hashes of record are unchanged.

The v11 change log follows: v11 corrects the POSIX cached-path ceiling and the alias, resident and wording minors. The 8,241 B figure is withdrawn because it applied the 49 B ASCII header to a non-ASCII `surrogateescape` string. The model maximum is 16,448 B: one astral plus 4,092 ASCII at a 4,096-byte relative path is 4,093 characters at width 4, and the 76 B non-ASCII header gives `76 + 4 * 4,093`. The `surrogateescape` width-2 case is 8,268 B (`76 + 2 * 4,096`), or 8,264 B for the real 4,094-byte relative path on Linux under the `/` root (`76 + 2 * 4,094`), because `PATH_MAX` 4,096 includes the NUL and the root `/` costs one byte there; that 4,094-byte figure is scoped to that root and platform. A measured long mixed path of 4,000 bytes (one emoji, 3,981 ASCII letters and 15 separators, 3,997 characters) is 16,064 B in the model against 16,048 B reported by CPython, so the 16 B gap is a CPython string measurement and not a modelling error. The short measured mixed path stays 5,208 B reported by CPython and 5,224 B modelled, the same 16 B CPython string-measurement gap. The operative Windows 131,140 B is unchanged, so no cap moves. The write-bound test gains the long mixed-width and `surrogateescape` cases, and the prose notes the 76 B header wherever a non-ASCII POSIX cost is stated. The alias row prints 7.73 MiB for 9,290 records at 872 B, a rounded allowance whose exact `internal()` value is 868 B; 153.50 is the rounded-input `L_json`, so 153.47 is approximate. The resident correction replaces the 0.2 MiB depth-10 retained list with 2.63 and 2.67 MiB, labels the 2.92 / 2.80 MiB whole scan-phase `VmRSS` deltas (2.91 / 2.95 MiB earlier and 3.44 / 3.57 MiB fresh), scopes `sys.getsizeof` to the resident `Path` estimate, and calls the 137.33 MiB construction cap a bound on retained `G`, not on output. It keeps the accepted construction, Windows, component, multi-root, alias, resident, production-guard, `V = 0`, P7 and scope parts unchanged.

## 0. Basis and decision

- Direction B: an exact preflight count of `P`, the number of nested-message pairs, and of the full serialized payload, then either the delivered emission path unchanged or one fixed over-budget refusal issued before any nested message or serializer copy is allocated. Accepted shapes take two passes, a count pass and an emission pass. It is not one walk per key in total. There are two refusals, not one: a nesting refusal (51 bytes) is issued after `P` is known, and a construction refusal (52 bytes) is issued during trie growth, before `P` is known, and may fire on a `P = 0` tree. They are separate caps with separate claims.
- No implementation, merge, release, schema, cache format, export format, flag, writer or authority change is authorized by this document. The 300 MiB budget at `tests/test_scale_memory.py:33` is unchanged; the 200 MiB nesting threshold is a new output cap and the 137.33 MiB construction cap is a new construction cap on retained `G`, not on output, and both are new public behaviour that the full design gate must authorize before implementation.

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

Depth multiplies the per-pair cost by 14.08x. The 10,000-folder depth-63 fan emitted 627,984 nested pairs and 260.24 MiB of recorded message text in the corrected fixture, 261.44 MiB after the `init` join, and 386.97 MiB of peak in the v5 text run, over the 300 MiB budget. An earlier fixture recorded 251.88 MiB of text at the same `P`. The v4 and v5 fixtures on disk have 32-character leaf names and 280-character relative paths, and the 14-character arithmetic (14 x 9,937 x 63 = 8,764,434 characters = 8.36 MiB) matches the 8.36 MiB difference, but the earlier fixture's dimensions are not established, so the cause is unknown. The corrected measured values are the record: `P = 627,984` and 260.24 MiB. The universal 65n output bound fails on Windows junction chains and on POSIX deep-declared siblings, because both take depth from the resolved path, not from the 64-level walk cap.

The honest count is `P = sum over keys of h(key)`, where `h` is the number of distinct resolved keys among that key's ancestors. Flat with a root manifest is `P = n - 1`.

Six residuals sit before or beside the nesting phase and are not fixed by any preflight inside `discover`. Five are upstream and one is the refused-path payload that this design introduces:

| Residual | Shape | Measurement |
| --- | --- | --- |
| Declared-member load | 10,000 declared siblings under `node_modules`, 500-deep prefix, `P = 0`, 15.49 MB document | 343.64 MiB delta, 379.4 MiB absolute |
| Whitespace-padded manifest load | 16 MiB document, `P = 0`, `discover --json` | 319.81 MiB delta, 355.0 MiB absolute |
| Padded child manifest, 150 MB | root manifest plus one child padded to 150,000,079 bytes, `n = 2`, `P = 1` | `discover --json` 321.50 MiB, `init` 321.45 MiB |
| Whitespace child manifest, 160 MiB | root manifest plus one valid child padded with 160 MiB of spaces, `n = 2`, `P = 1` | 354.92 MiB before discovery returns |
| `P = 0` load-error payload | 220 null-artifact members (476.13 / 404.07); separately 220 invalid manifests (1,424.85 / 1,196.82) | `--json` and `init` MiB as listed |
| Refused-path retained payload | P=65, 65 load errors of 1,091,673 characters each, 51-byte refusal substituted | `--json` 457.52 MiB, `init` 387.77 MiB (independent runs 458.71 / 388.99 and 457.99 / 389.61) |

All six are allocated by `load_workspace` (`:440`), `_resolve_members` (`:387`), discover's per-manifest `load_manifest` loop at `:584`, or the retained member and error lists. A resolved-depth cap inside `discover` would run after the upstream allocation and is too late. V11 narrows the guarantee instead of claiming the whole process, and it records the refused-path payload because a refusal does not remove it.

V4 also left the last successful `LoadedManifest` alive into nesting. `manifest.py:206` is the class and `:209` is the `source_bytes` field that retains the exact snapshot. Discover's loop variable is still bound when the resolved map is built. A 160 MiB padded last manifest measured 196.02 MiB `VmRSS` at the end of the member loop (167,772,158 source bytes), and a 180 MiB variant measured 215.93 MiB (188,743,678 source bytes); the v4 gate recorded 195.55 and 215.48. The released control measured 36.88 and 35.74 MiB. All four figures are `VmRSS` samples in one process, taken immediately before and after the release, not two runs and not `VmHWM`; `VmHWM` is a high-water mark and cannot fall. The 0.47 and 0.45 MiB differences against the v4 gate are run variance. Section 3.5 fixes the lifetime; the read and parse transient remains upstream.

## 2. Scope and guarantee

The guarantee is the members and errors that `discover` retains after its per-manifest `load_manifest` loop, and the trie, count, nesting and serialization phase. It covers the post-load resolved map, the relative-path cache, the trie, the count metadata, the emission pass, the `discover --json` payload, the `init` join and error envelope, and both refusal paths. It does not cover the tree walk, the workspace document parse, the declared-member resolution, the member-manifest reads, the folder list built before the nesting phase, or the transient byte and parse peak inside any single `load_manifest` call. The retained member record and its error string are in scope; the 150 MB and 160 MiB padded-child peaks above are not.

The `folders` list, one `Path` per entry, and the declared `Workspace` document, when one exists, remain resident for the whole phase. The scan is capped at 10,000 folders, and the declared merge can add up to 10,000 members, so the merged list is at most 20,000 entries. Neither the list nor the document is in `B`: `R` charges the key cache, not the pre-existing `Path` objects, and no model term charges the document. Every measured absolute peak in section 5.4 includes both, and the 200 claim is made on the measured absolute peak, not on the formula alone. The resident sizing method is a static object estimate for `Path` objects only: `sys.getsizeof(Path)` plus one 8-byte list slot per entry, and, where stated, the cached `parts` tuple and its component strings. This estimate is not the guard's size; the guard charges `internal()` for every trie and cache string. flat10k holds 10,000 flat `Path` objects, about 259 B each and about 2.47 MiB for the list. A 63-deep `Path` costs about 499 B, so 10,000 of them are about 4.76 MiB, and about 1,160 B each with their `parts` tuples, or 11.06 MiB. A 710-key list of 63-deep paths is about 0.34 MiB without parts, inside the 0.3 to 0.5 MiB band, and about 0.79 MiB with parts. The boundary-700 and boundary-710 retained depth-10 lists are 2.63 and 2.67 MiB for 710 and 720 keys, about 3.8 KiB per entry (3,884 B, about 3.9 kB decimal). Their derivation is the long CJK boundary component strings held by each `Path`, not short ASCII names: the estimate includes `sys.getsizeof(Path)`, the 8-byte list slot, the cached `parts` tuple and its component strings, so the parts expansion is included. It is consistent with `Q = 1.64 MiB` on boundary-700, which caches one `repr` string per key plus 640 B per key of metadata, the 640 B term of `Q = 640 * n + sum over keys of internal(repr(relative_path))` in section 5.3: both are driven by the same long path text, so the retained list is of the same order as `Q` and is not the 0.34 / 0.79 list-only estimate. The 0.34 and 0.79 MiB figures are list-only estimates for a 710-key 63-deep list with short ASCII components, without and with parts; they do not include long CJK strings. The 2.92 and 2.80 MiB figures are whole scan-phase `VmRSS` deltas (2.91 and 2.95 MiB in the earlier runs and 3.44 and 3.57 MiB in a fresh pair, which is run variance), including the transient sort keys and path construction; they are larger than the retained list and are not the guard's size. The 0.3 to 0.5 MiB figure therefore applies to the 710 63-deep list, not to the boundary scan. The 5 to 7 MiB figure v7 attached to flat10k is the fan's 63-deep list, not the flat list. A 20,000-entry merged list would be about 4.94 MiB flat, about 9.5 MiB at 63-deep and about 22 MiB with parts; no accepted row carries it. No accepted `P > 0` row in the corpus carries a declared document; the declared rows are `P = 0` (unenforced) or refused. A future accepted row that carries a large declared document must charge its resident size as an explicit floor before the claim is made.

The nesting cap is enforced only when the tree has at least one nested pair. Every tree that reaches the nesting decision has exactly one nesting state:

- accepted: `P > 0` and `predicted <= 200.0`. The delivered emission path runs unchanged.
- refused: `P > 0` and `predicted > 200.0`. One fixed 51-byte string replaces the nested block.
- unenforced: `P = 0`. The preflight computes and records its predicted surface but leaves the delivered behaviour unchanged.

A tree refused during construction never reaches the nesting decision and is not in any of the three states. A `P = 0` tree is never accepted or refused by the nesting cap. It can be refused by the separate construction cap in section 2.1, which runs before `P` is known. The unenforced state includes the required 220-invalid-manifest row and the 220 null-artifact row, measured at 1,424.85 / 1,196.82 MiB and 476.13 / 404.07 MiB. Those are explicit exclusions, not cap claims.

### 2.1 Construction-cap decision

The v4 guard recomputed `B` after each key insertion, and `B` includes `Memb` and `Errs`. The required `p0invalid` row has `P = 0`, a small trie (`G = Trie + R = 0.07 MiB`) and `B = 458.32` from members and errors, so a guard on `B` refused a tree the document promised never to refuse. The three-way contradiction (never refused, guard before `P`, construction bound) cannot hold on one quantity.

V11 keeps the separate construction cap on the trie-growth terms only, and checks every increase in `G` at the moment it is made:

- `G = Trie + R`. The per-node `dict` child index is inside the `Trie` charge (the 73 B node and the 160 B edge), so no separate index term is added.
- Refuse when `F0 + 1.20 * G > 200.0`, that is `G > 137.33 MiB` at `F0 = 35.2`. The displayed 137.33 is 137.3333 rounded; the integer limit is 144,004,437 B, from `(200.0 - 35.2) / 1.20` MiB. The value is the same absolute 200.0 convention as the nesting cap, and it is a derived value, not a measured threshold.
- `G` grows at five kinds of write, and every one is checked separately at the moment it is made, before the write is retained: the component write (node 73 B, edge 160 B and string `49 + width * len`, or `76 + width * len`), the anchor write (node 73 B, edge 160 B and string), the single-volume root string, the 8-byte key slot, and the cached relative-path string. The node, edge and string of one component are one write, charged and compared as one sum. A key at an existing component adds only its 8 B slot and its cached path; a key that shares a prefix and adds components writes each new suffix component and then its slot and cached path. No component is charged twice. In the multi-volume form an anchor node, its edge and its string are one anchor write, checked before the first child below that anchor is inserted.
- The guard charges the actual size of the write, not a fixed bound. Actual size is the model `internal(s)` of section 5.3, with the 49 B ASCII or 76 B non-ASCII header; the guard never calls `sys.getsizeof`. A component write is at most 2,337 B after Windows normalization (`73 + 160 + 76 + 4 * 507`): a legal 255-unit component of one emoji plus 253 `İ` lowers to 507 Python characters at width 4. The width-4 legal maximum before lower is 1,325 B (`73 + 160 + 76 + 4 * 254`, one astral plus 253 BMP, 255 UTF-16 units and 254 characters). The width-2 255-`İ` case is 1,329 B (`73 + 160 + 76 + 2 * 510`): 255 `İ` lower to 510 BMP characters, so it is neither the width-4 maximum nor the overall maximum. The all-astral 127 plus 1 case is 821 B (`73 + 160 + 76 + 4 * 128`). These are ceilings for their shapes; the overall post-lower maximum is 2,337 B, and the pre-retention exact-size check uses the actual string, so none is a fixed charge. The single-volume root string is charged like a component string: 50 B for `/` (49 B header plus one character) and 51 B for the drive token `D:` (49 B header plus two characters). The anchor string in the multi-volume form is the same drive token `D:` at 51 B, not the anchor path `D:\` at 52 B and not `parts[0]`, which is `D:\\`. The cached relative path is at most 131,140 B on Windows for mixed Unicode (one astral plus 32,765 BMP, 32,766 characters at width 4, `76 + 4 * 32,766`, 32,767 UTF-16 units). The 65,612 B figure is the astral-heavy 16,383 plus 1 case (`76 + 4 * 16,384`), not the maximum, and 65,610 B is the all-BMP case (`76 + 2 * 32,767`). A POSIX relative path is bounded by a 4,096-byte envelope. On Linux under the `/` root the usable relative path is 4,094 bytes, because `PATH_MAX` 4,096 includes the NUL and the root `/` costs one byte. A measured short mixed-width example is a real Linux tree with a root manifest and an eight-component leaf: the relative path is 1,290 bytes, one emoji plus 1,279 ASCII letters plus seven separators, 1,287 characters at width 4; CPython reported 5,208 B and the model charges `76 + 4 * 1,287 = 5,224 B`; the 16 B gap is a CPython string measurement, not an allocator or header correction. The POSIX model maximum is 16,448 B on the full 4,096-byte envelope: one astral plus 4,092 ASCII at a 4,096-byte relative path is 4,093 characters at width 4, and the 76 B non-ASCII header gives `76 + 4 * 4,093`; the 4,094-byte real case under `/` is smaller. A long mixed path of 4,000 bytes, one emoji plus 3,981 ASCII letters and 15 separators, is 3,997 characters and is charged `76 + 4 * 3,997 = 16,064 B`; CPython reported 16,048 B, so the model is again 16 B above the CPython string measurement. The `surrogateescape` width-2 case is 8,268 B (`76 + 2 * 4,096`) for the 4,096-byte envelope, or 8,264 B (`76 + 2 * 4,094`) for the real 4,094-byte Linux path under `/`; the 8,241 B figure is withdrawn because it applied the 49 B ASCII header to a non-ASCII string. The operative maximum across platforms is still the Windows 131,140 B, so the attempted-write bound and the construction cap do not move.
- The check order is: compute the exact size of the one write, compare `G + write` with 144,004,437 B, and insert and add only if the sum fits. A crossing refuses, the write is discarded and is never retained, so retained `G` never exceeds the limit. The attempted write can be at most 131,140 B over and is not part of the retained payload; no overshoot is added to the construction ceiling.
- The worked fixture has the workspace at `/`, so the key-space root depth is 0 and the trie root is `/`. Its root string is `/`, charged 50 B. It is 1,003 keys, each a distinct chain of 500 components. The first component of each chain is a distinct 12-character ASCII name, so `C = 501,500` is literal and no `node_modules` node is shared. Of the remaining components, 592 are shortened to one character, all in the first 1,002 chains; the final key has seven 3-character components. The component-character total is `1,003 * 12 + 2 * (500,497 - 592 - 7) + 592 + 3 * 7 = 1,012,445`. The component-only base is `73 + 233 * 501,500 + 49 * 501,500 + 1,012,445 + 50 = 142,435,568` B. Without the 50 B root string the same sum is 142,435,518 B, so the root charge is isolated by the 50 B difference. The first 1,002 cached paths are 1,560,524 B (49,098 B of headers plus 1,511,426 characters), and their key slots are 8,016 B. So `G = 142,435,568 + 1,560,524 + 8,016 = 144,004,108` B after the last component, 329 B under the 144,004,437 B limit. The final key's 8 B slot takes `G` to 144,004,116 B. Its cached path is 1,565 B (49 B header plus a 1,516-character path), which takes `G` to 144,005,681 B, 1,244 B over. A guard that charges only the component writes sees 142,435,568 B and passes; the full guard's cached-path check is the one that catches the crossing. The construction test must call the production insert and guard, not a parallel calculator, or a formula test can pass while the implementation charges a different amount.
- The v7 replay, before the root-string charge, is the reference the working shape extends: 8,197 shortened components, component characters 1,004,840, component-only base 142,427,913 B, first 1,002 paths 1,552,919 B, `G = 143,988,848` B after the last component, 143,988,856 B after the slot and 143,990,421 B after the final path, 14,016 B under. Charging the 50 B root string and replacing 8,197 shortened components with 592 restores 7,605 characters, which appear once in the component strings and once in the first 1,002 paths, so the base rises by 7,655 B (7,605 characters plus the 50 B root string), the path subtotal rises by 7,605 B, and `G` rises by 15,260 B to the v11 figure. The `node_modules` sharing contradiction is removed: the v11 first components are distinct 12-character names, and the old shared spelling is not part of the fixture.
- The refusal is the fixed 52-byte text `discovery path index exceeds the construction budget`, appended at the point of the crossing. Exit is 2 through `Discovery.exit_code`. The member list is complete, earlier errors are unchanged, and no nested block exists.
- The cap may refuse a huge trie even at `P = 0`. The required `p0invalid` row passes because its `G` is 0.07 MiB. A `P = 0` tree with a huge resolved trie, such as 10,000 declared members through distinct depth-500 chains with no root manifest (`C` about 5 million, `G` about 1,369 MiB), is construction-refused.

Why this choice: deferring the guard until after the count lets the trie grow without bound before `P` is known, which defeats the base-term purpose. A non-cap construction refusal would be an arbitrary threshold with no claim. The construction cap is one running sum over every `G` write, fires before the count, and preserves the `P = 0` nesting claim exactly. It is a second new public refusal, and its 137.33 MiB value is derived from the 200.0 convention, not measured. The single write that crosses is discarded before retention, so retained `G` is bounded by 137.3333 MiB; this is a construction cap on `G`, not an output cap, and the attempted write is not part of the retained payload.

The 200 MiB nesting claim covers accepted trees and refused trees whose post-refusal payload is within the cap. It does not cover construction-refused trees, unenforced `P = 0` trees, or a nesting-refused tree whose retained members and earlier errors keep the post-refusal payload above the cap. The refusal removes only the nested block; `Memb` and earlier errors are unchanged and can exceed 200 and 300 MiB.

The 300 MiB process budget is claimed only for a tree whose measured upstream residual `U`, a delta above `F0`, and whose predicted nesting delta `N = 1.20 * max(L_text, L_json, L_init)` satisfy `F0 + U + N <= 300.0`. The upstream allowance is `U <= 100 MiB`, a delta, not an absolute. V4 wrote `U + N <= 300` and called the sum a double count of `F0`; that was wrong. `U` and `N` are both deltas above `F0`, so the absolute estimate is `F0 + U + N`, and v4's inequality omitted the floor by 35.2 MiB. V11 states the floor. For a refused tree `N` uses the post-refusal terms `L_*_ref`; for a `P = 0` tree it uses the emitted terms. The old v4 clause that required a tree to have no `P = 0` load-error payload is replaced by the exact inequality and by the retained-payload condition: a tree is inside the 200 claim only when its emitted prediction, `predicted_ref` after a refusal, is at or below 200.0. The condition is absolute. The 150 MB and 160 MiB padded-child shapes pass the nesting preflight at about 35 to 36 MiB because the padded manifest bytes are transient and outside the counted payload; they are not covered by the 200 MiB cap or the 300 MiB claim and are recorded as upstream counterexamples.

Out of scope and queued as its own unit with its own design gate: the upstream `load_workspace`, `_resolve_members`, declared-member, folder-list and per-manifest load residual. Candidate mitigations such as a streaming document parse, a declared-component cap, a per-manifest byte cap or a resolve-only component store are not designed here and authorize no code.

## 3. Design

### 3.1 A component trie with a hash child index

The resolved map becomes a component trie:

- Each node is one distinct resolved path component. It holds a parent index, a child index and a key slot. The slot is `-1` when the node is not a discovered folder key.
- There is one synthetic root for the key space when there is more than one volume. It is a node (73 B) and is never a discovered key. Its children are the volume anchors: each drive (`C:`, `D:`) or UNC share (`\\server\share`). A volume anchor is a node (73 B) plus its edge from the synthetic root (160 B), and its string is charged separately. Below an anchor are that volume's components. The anchor may be a key, so a manifest at `D:\` is a key and `D:\child` is its child. For one volume the anchor folds into the root: the root node is the volume root, may be a key, and `V = 0`; its root string is charged once. A junction that resolves outside the workspace root contributes its above-root components, so the trie is keyed from the volume anchor, not from `discover`'s root. No component above the synthetic root exists, so the space is finite and shared across keys.
- The child index is a per-node `dict[str, int]`. Lookup is a hash lookup, not a linear scan over 10,000 siblings. The v1 linear child lookup is removed. The build is O(C) hash inserts and O(C) node appends, charged as the 73 B node plus the 160 B edge in section 5.
- A resolved path is inserted component by component. The resolved `Path` is transient. Only the component strings and the nodes are retained.
- The key slot list is in first-insertion order of the distinct resolved keys. A second insertion of the same resolved key updates the node's folder index to the later folder, so the survivor is the last folder, while the slot order stays the first insertion. This reproduces the delivered dict: last value wins, first key order.
- The relative-path cache is one string per folder key, keyed by folder index. The survivor's string is used in text. It is written at key insertion, during trie construction, so it is part of `G` and is checked by the construction guard before the count.

Why: the delivered map holds one `Path` per key and each `Path` holds one string object per component. At 10,000 keys and resolved depth 10,000 the map and cache are recorded at 1.2 to 1.4 GiB by a labelled synthetic projection, before any message exists. The trie shares prefixes and retains one node per distinct component, so the same shape is bounded by components plus the relative-path characters.

The trie and cache are charged as they are built. Each write that increases `G` is one check: compute the exact size of that one write, compare `G + write` with 144,004,437 B, and insert and add only if the sum fits. The five kinds are the component write, the anchor write, the root string, the key slot and the cached path; a component's node, edge and string are a single write, not three. If the cap is crossed, that write is discarded, the 52-byte construction refusal is appended, and the build returns before the next write. The count pass and the nesting cap run only after the trie is complete.

### 3.2 The seam and the two passes

The nesting phase uses one seam:

`_ancestor_slots(key_slot)` yields the key slots of the ancestor nodes, nearest first, by following trie parent links.

1. Count pass: one seam call per distinct resolved key. For every yielded ancestor slot at or above zero, increment `hits[outer]`, increment `P`, and add the storage, escape and framing lengths to the totals. No message string and no pair index is allocated. The pass fills `Q`, the count metadata: the relative path's `repr`, its length, the storage width, the UTF-8 length, the JSON-escaped length and the ASCII flag. The relative-path string itself is already in `R` from the trie build.
2. Emission pass: only on acceptance. One more seam call per key. For every hit, append the inner slot to the outer's bucket. After the buckets are filled, render the strings in outer-major order.

The structural pin covers all three nesting paths: construction refusal makes 0 seam calls, count refusal makes exactly n calls, and acceptance makes exactly 2n calls. Parent-link steps, not calls, are the per-pass total: 0 on construction refusal, the sum of trie depths on count refusal, and twice the sum of trie depths on acceptance. No other ancestor loop or `Path.parents` access exists in the phase. The two passes are O(nD + P) seam operations, where D is resolved depth; that is a count of seam work, not a running-time proof, since the delivered flat 10,000 baseline was 1,048.9 s. The construction refusal runs before the count and makes 0 seam calls.

The count metadata `Q` is released immediately after the count pass returns and before the pair index or any bucket is allocated. The relative-path cache and the trie persist because emission needs them. The released cache is charged as `Q` in the count-phase term, so the peak is `max(B + Q, B + I + ...)`, and it cannot sit on top of the serialization peak.

### 3.3 Order and collapse

Emission iterates the key slot list in first-insertion order for the outer, then each bucket in the order the emission pass filled it for the inner, which is key-slot order. That is the delivered outer-major, inner-major order. A collapsed key keeps its first slot, uses the last folder as the value, and counts once in `P`. The survivor naming is unchanged. The member list is a separate order: it follows `folders` order, not trie slot order, and the duplicate errors precede the nested block in `result.errors`.

### 3.4 Key equality: the delivered `Path`, not casefold or normcase

The trie key must reproduce the delivered `Path` comparison exactly. `resolved = {folder.resolve(): folder ...}` uses the path class's hash and equality. On Windows that comparison is `component.lower()` (`str.lower`) through `PurePath._str_normcase` in the delivered Python, not `ntpath.normcase` and not `str.casefold`. On POSIX it is exact string comparison.

- Windows component key: `part.lower()`, `str.lower`, applied to each component. Never `ntpath.normcase`: on Windows it calls `LCMapStringEx` with `LCMAP_LOWERCASE`, which maps one UTF-16 unit to one unit, so `normcase('İ')` becomes `'i'` and loses the combining dot. Never `str.casefold`: it expands `ß` to `ss`, merging a pair the delivered `Path` keeps distinct.
- The `İ`/`i̇` case: `'İ'.lower()` is `'i'` plus U+0307, which is `'i̇'`, so `PureWindowsPath('İ') == PureWindowsPath('i̇')` is True in the delivered comparison. A root manifest, `ai̇` with a manifest, `aİ` with a manifest and a junction `b` to `aİ` give `n = 2`, `P = 1` delivered, because `b` resolves to `aİ` and collapses with `ai̇`. The `normcase` trie gives `n = 3`, `P = 2`.
- The `İ`/`i` sibling case: `'İ'.lower()` is `'i̇'`, which differs from `'i'`, so the two siblings stay distinct under the delivered comparison: `n = 3`, `P = 2` with the root. `normcase` maps both to `'i'` and gives `n = 2`, `P = 1`.
- The `Strasse` fixture has the root, `Strasse`, `Straße`, `Strasse/child` and `Straße/child`. Delivered `lower` keeps `strasse` and `straße` distinct: root-counted `n = 5`, `P = 6`; without the root, `n = 4`, `P = 2`. `casefold` merges the pair and gives `n = 3`, `P = 3` root-counted, `n = 2`, `P = 1` without the root. V5 printed `P = 2` root-counted, which is the without-root value and was wrong.
- POSIX and macOS component key: the exact component string. macOS `resolve()` does not canonicalize case, and `_is_case_insensitive()` is False there because `posixpath.normcase` is the identity, so the casefold branch in `_resolve_members` never fires on macOS. A declared case-variant pair is refused only when both spellings select the same manifest inode (`workspace.py:393-397`); with two distinct manifests it is not refused, and the trie keeps the two exact components distinct, `m = n`. In practice a scanned tree sees one directory entry, and the exact-component trie matches the delivered comparison. No casefold is applied to the trie key, and none is needed.

On POSIX legal trees, `m = n`: the scanner skips symlink entries, and `_member_folder` refuses a member path with a symlink component, so a declared member cannot alias a scanned folder. The mass mechanism that makes `m > n` is the scanned Windows junction (a reparse point, not `S_ISLNK`), which `Path.resolve()` canonicalizes to a folder already in the list. Windows 8.3 short names and trailing-dot or trailing-space spellings can also resolve to a folder already in the list, but they are not the mass mechanism, are not used to build the counted shape, and their scanner behaviour is not measured. Case variants do not create `m > n`: `folders = sorted(set(folders), ...)` collapses them before `m` is counted, so they reduce `m` and `n` together. V5 called 8.3 and trailing-dot forms equal mechanisms with junctions; that wording is withdrawn.

### 3.5 Member and key counts, the alias manifest and the last manifest

Let `m` be the number of `DiscoveredMember` records that `discover` appends, one per folder in `folders` after the set and the declared merge. Let `n` be the number of distinct resolved keys after collapse. They are equal on every scanned-only row and on every POSIX legal tree. They can differ on a Windows alias tree: 10,000 folder entries can collapse to 710 resolved keys through scanned junctions, so `m = 10,000`, `n = 710`.

The model charges `8m`, `512m`, the exact member strings and the `896m` JSON token at `m`, and charges keys, `P`, `I` and `R` at `n`. A shape made of two declared members that resolve to one folder is refused by `_resolve_members`, and a symlink component is refused by `_member_folder`; the exposing alias is a Windows junction, whether the alias entry reached `folders` by scanning or by declaration. The Windows junction tree is legal because a junction is not a symlink. It is labelled a construction in section 6 and is not measured.

A folder collapse does not imply a duplicate manifest. Each folder's manifest is `member.manifest` when its relative path is declared, otherwise `runevidence.json` (`workspace.py:579` and `:595-597`). A declared real folder can select `alternate.json` while a scanned junction to the same resolved folder selects `runevidence.json`. The folder keys collapse in `resolved`, but the duplicate pass keys on the manifest file's `(st_dev, st_ino)` at `:599-610`; the two manifests are different inodes, so the pass emits no duplicate error for that pair. The 9,290-error construction therefore holds only when every alias of a folder selects that folder's manifest, which is the all-scanned junction case. A declared alias that selects a different manifest removes one repeat, so the same 10,000/710 shape emits 9,289. Charge the errors the duplicate pass actually emits: one per same-inode repeat, and 0 for a two-entry shape whose two entries select distinct manifests. The shape table labels the 9,290 figure with that condition.

The alias layout is 9,290 distinct 64-character ASCII alias names, each a folder entry that resolves through a scanned junction to the boundary-700 target leaf. The target leaf's relative path is 859 characters, and all 9,290 aliases sort before it. The duplicate pass iterates `folders` in sorted order, so the first-seen spelling is the sorted-first alias; it is stored in `seen` and is the survivor named first in every error. Every alias selects the target's `runevidence.json`, so the inode repeats 9,290 times and the pass emits 9,290 duplicate errors. The first 9,289 name two 64-character paths and are 157 characters each (20 + 66 + 5 + 66). The last names the first alias and the 859-character leaf, and is 952 characters (20 + 66 + 5 + 861); it contains CJK, so at width 2 it is charged 1,989 B (9 B slot + 76 B header + 2 * 952), not 1,010 B. At a 9 B list slot and a 49 B ASCII header, each 157-character error is 215 B, so the duplicate-error storage is 9,289 * 215 + 1,989 = 1,999,124 B, which is 1.9065 MiB (about 1.91). Each alias member record is 512 B fixed, 8 B slot, 113 B path, about 118 B for the 69-character scanned id, and about 121 B for the manifest and schema-version strings, about 872 B. The 872 B is a rounded allowance: the exact `internal()` sum for the stated strings is 868 B, and 872 is the conservative charge used here. At 872 B per record the 9,290 aliases add 8,100,880 B, which is 7.7256 MiB and prints as 7.73, not 7.72. `B` is therefore about 30.55 (boundary-700's 20.92 plus 7.73 and 1.91). The member JSON adds about 2.84 MiB and the duplicate JSON adds about 1.47 MiB. The earlier combined member-plus-error JSON projection was about 4.24 MiB; the corrected split is about 4.31 MiB (2.84 + 1.47). Both are combined member-plus-error deltas, not member-only; a member-only reading of 4.24 would give about 222.7, which is wrong. The serializer emits the members in `folders` order, not trie slot order, and the duplicate errors precede the nested block in `result.errors`; the first-seen alias is the survivor in the duplicate errors, while a collapsed key's nested message names the last folder as the survivor. From boundary-700 (`B = 20.92`, `L_json = 126.74`, `L_init = 135.75`), the member, error and JSON terms give `B` about 30.55, `L_text` about 32.2, `L_json` about 153.5, `L_init` about 151.0, so the prediction is about 219.4. The rounded inputs give 219.40 (`35.2 + 1.20 * 153.50`), while 219.36 comes from the approximate 153.47. The `L_json` cell is 153.50 from the rounded inputs, and the 153.47 figure is approximate because the member and error charges are rounded to two decimals before the sum. The old 147.1 / 211.7 cells are a lower bound: they charge one member copy and omit the 896m token and duplicate-error terms. The 9,290/9,289/0 counts and the inode assumptions hold. The earlier `B = 45.2` is withdrawn, and the 0.90 MiB duplicate-error charge is withdrawn: the full error charge is about 1.91 MiB, not 0.90.

The last `LoadedManifest` is released before the resolved map. At the end of the per-manifest member loop, discover drops its last reference to `loaded` (rebind to `None`, or `del` guarded for the case where no load succeeded) before the duplicate pass and before `resolved` is built. `manifest.py:206` is the class and `:209` is the `source_bytes` field, the exact snapshot that was parsed, so the last successful load keeps the whole file alive until the frame is destroyed. With the release, the 160 MiB padded fixture's `VmRSS` drops from 196.02 MiB at the loop stop to 36.88 MiB after the release in the same process, and the 180 MiB variant from 215.93 to 35.74 MiB. The bytes are freed by reference counting; no explicit `gc.collect()` is required. `VmHWM` would keep the pre-release peak and is not the metric. The read and parse transient inside `load_manifest` remains upstream.

## 4. Exact count

For each hit, the delivered text is:

`nested manifest: {inner!r} is inside {outer!r}`

The count pass caches per key the relative path string (already in `R`), its `repr`, the repr length, the storage width (1, 2 or 4 bytes per character), the UTF-8 length, the JSON-escaped length, and an ASCII flag. The fixed prefix is 17 bytes (`nested manifest: `), the separator is 11 bytes (` is inside `), so the message length is `28 + len(repr(inner)) + len(repr(outer))`.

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
| Process floor `F0` | 35.2 MiB | fresh child: 10.7 MiB pre-import, 34.95 to 35.14 MiB after `import runevidence.rungraph_cli`, 35.07 MiB empty `discover --json`; the v5 runs measured 35.3 to 35.9 MiB |
| Trie node | 73 B | empty dict 64 B plus two array slots 9 B |
| Child edge | 160 B | marginal dict entry at one to four children |
| Root node | 73 B | same 73 B node constant, charged once for the synthetic or folded volume root |
| Volume anchor | 233 B | 73 B node plus 160 B edge, plus its string; 233 B per anchor |
| String header, ASCII | 49 B | compact `str` with allocator rounding |
| String header, non-ASCII | 76 B | BMP and astral compact `str` |
| String width | 1, 2 or 4 B per char | ASCII, BMP, astral |
| Member record, fixed | 512 B | deep size minus string payload is about 360 B on flat10k and fan10k; the measured per-member total including strings is 380 B (flat10k), 632 B (mid fixtures) and 926 B (fan10k). The model charges 512 B plus the exact strings, so it exceeds the 380 and 632 totals and approaches the 926 fan total; 512 B is a conservative fixed allowance, not a measured record size |
| Member JSON token | 896 B | measured 8.12 MiB of encoder overhead on flat10k, 851 B per member, rounded up |
| Key slot | 8 B | one slot per distinct key; no list overallocation is charged on top |
| Error list slot | 9 B | 1.125 overallocated 8 B slot |
| Error JSON token | 64 B | per emitted array-item separator |
| Pair index | 4 B per pair, 1.06 overalloc | measured `array('i')`, 4.205 B per slot at 19,999 |
| Bucket overhead | 64 B per outer | empty `array` object |
| Count metadata | 640 B per key plus the repr | repr cache plus lengths, widths, flags and hit slot |
| Margin | 1.20 | raw under-prediction max 1.104 on the v5 whole-run fan `--json` row; 1.102 on the v4 fresh run and 1.097 on an independent run |

`internal(s) = header(width(s)) + width(s) * len(s)` is the retained model size used everywhere in this document and the only size the guard charges. `sys.getsizeof` appears only in the resident `Path` estimate of section 2, where the measured mixed POSIX path differs from the model by a 16 B CPython string-measurement gap.

Every supported `G` write and its bound, charged before the write is retained:

| Write | Bound | Basis |
| --- | --- | --- |
| Component node | 73 B | the node constant |
| Component edge | 160 B | the edge constant |
| Component string, width-4 legal maximum | 1,325 B total with node and edge (`73 + 160 + 76 + 4 * 254`) | one astral plus 253 BMP, 255 UTF-16 units and 254 characters; the maximum before lower |
| Component string, width-2 255-`İ` | 1,329 B total (`73 + 160 + 76 + 2 * 510`) | 255 `İ` lower to 510 BMP characters at width 2; not the overall maximum |
| Component string, legal all-astral | 821 B total (`73 + 160 + 76 + 4 * 128`) | 127 astral plus one BMP, 255 UTF-16 units |
| Component string, after Windows normalization | 2,337 B total (`73 + 160 + 76 + 4 * 507`) | 253 `İ` plus one emoji, 255 UTF-16 units, 507 lowered characters; the overall post-lower maximum |
| Root or anchor string | 50 B for `/`, 51 B for the drive token `D:` | charged like a component string; the anchor string is `D:`, not `D:\`; the synthetic root has no string |
| Key slot | 8 B | `R = 8 * n + ...` |
| Cached relative path, mixed maximum | 131,140 B (`76 + 4 * 32,766`) | one astral plus 32,765 BMP, 32,766 characters, 32,767 UTF-16 units |
| Cached relative path, astral-heavy | 65,612 B (`76 + 4 * 16,384`) | 16,383 astral plus one BMP; not the maximum |
| Cached relative path, all-BMP | 65,610 B (`76 + 2 * 32,767`) | Windows 32,767-UTF-16-unit path |
| Cached relative path, POSIX model maximum | 16,448 B (`76 + 4 * 4,093`) | one astral plus 4,092 ASCII at a 4,096-byte relative path, 4,093 characters at width 4; 76 B non-ASCII header |
| Cached relative path, POSIX long mixed | 16,064 B (`76 + 4 * 3,997`) | 4,000-byte path: one emoji, 3,981 ASCII letters and 15 separators, 3,997 characters; CPython reported 16,048 B, a 16 B string-measurement gap |
| Cached relative path, POSIX `surrogateescape` | 8,268 B (`76 + 2 * 4,096`) | 4,096-byte non-UTF-8 path decoded to 4,096 BMP characters at width 2; 8,264 B for the real 4,094-byte Linux path under `/` (`76 + 2 * 4,094`) |
| Cached relative path, POSIX measured mixed | 5,224 B (`76 + 4 * 1,287`) | 1,290-byte relative path: one emoji, 1,279 ASCII letters and seven separators; CPython reported 5,208 B, a 16 B string-measurement gap |

Derived caps, not measured. Neither value is an allocator measurement, so neither sits under the measured basis column:

| Cap | Value | Derivation |
| --- | --- | --- |
| Nesting threshold | 200.0 MiB | new absolute cap on `predicted = F0 + 1.20 * max(L_text, L_json, L_init)` |
| Construction cap | 137.33 MiB displayed (137.3333), integer 144,004,437 B | `(200.0 - 35.2) / 1.20`; `G = Trie + R` |

The v2 1.90 JSON factor and 1.15 margin are retired. They were ratios of the old length model, not measurements of the serializer. V11 charges the serializer's actual copies in section 5.3 and keeps a 1.20 margin that is measured against the raw data term.

### 5.2 One baseline convention

All predictions and measurements are absolute MiB above the same floor, `F0 = 35.2 MiB`, the measured post-import `VmHWM` of the real CLI in a fresh child. The prediction is `F0 + 1.20 * max(L_text, L_json, L_init)`; the measurement is the post-reset `VmHWM` after the CLI returns. The delta column in the apparatus is diagnostic only and is never compared with a prediction. The `init` join and the `--json` payload are both measured against this one absolute surface. No small-shape exemption is needed, because the accept prediction is the maximum term, not each term separately.

### 5.3 Formula

Let:

- `n` = discovered folder keys after collapse, including the root key when the root holds a manifest.
- `m` = discovered member records, one per folder in `folders`.
- `C` = distinct resolved components retained below the volume anchors, excluding the synthetic root and the anchor nodes.
- `V` = volume or share anchors other than the single folded root. `V = 0` for one volume, including when the root is a key; a multi-volume tree has one synthetic root (73 B) and `V` anchor nodes and edges.
- `internal(s) = header(width(s)) + width(s) * len(s)`, the retained size of a compact `str`, with the 49 B ASCII or 76 B non-ASCII header. This is the model actual size and the only size the guard charges; `sys.getsizeof` is used only for the resident `Path` estimate in section 2.
- `Trie = 233 * (C + V) + 73 + sum over components, anchor strings and the single-volume root string of internal(string)`. `V = 0` for one volume, so the root node is the volume root and the formula reduces to `233 * C + 73 + sum`; the root string is included once. `V >= 1` adds one synthetic root (the 73 B term) and `V` anchor nodes and edges at 233 B each. The 233 B per anchor is node 73 B plus edge 160 B. The anchor strings, for example `C:`, `D:` or `\\server\share`, are charged like component strings. The synthetic root has no string.
- `R = 8 * n + sum over keys of internal(relative_path)`.
- `Memb = 8 * m + 512 * m + sum over members of internal(path, id, schema_version, error, manifest)`.
- `e` = number of strings in `result.errors` after the phase; on acceptance `e = earlier + P`, on a nesting refusal `e = earlier + 1`.
- `Errs = 9 * e + sum over errors of internal(error)`.
- `B = Trie + R + Memb + Errs`. This is the retained payload; `G = Trie + R` is the construction payload.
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

For a nesting refusal, replace `e` with `earlier + 1` and use the post-refusal payload: `B_ref = Trie + R + Memb + Errs(earlier + 1)` (the 51-byte string is one of those errors, with its slot and internal size). Then `O_json_ref`, `K_ref` and `O_init_ref` are the exact lengths of the same envelope and payload with the refusal string in the nested block's position, and:

- `L_text_ref = max(B_ref + Q, B_ref)`.
- `L_json_ref = max(B_ref + Q, B_ref + 2 * O_json_ref + 896 * m + 64 * (earlier + 1))`.
- `L_init_ref = max(B_ref + Q, B_ref + K_ref + 2 * O_init_ref)`.
- `predicted_ref = F0 + 1.20 * max(L_text_ref, L_json_ref, L_init_ref)`.

The run peak on a refusal is the maximum of the count phase and the emitted payload, so the `B_ref + Q` terms are kept even though `Q` is released before the return. A refused tree is inside the 200 claim only when `predicted_ref <= 200.0`.

For a construction refusal, the retained payload is `B_construct = Trie + R + Memb + Errs(earlier + 1)` with the 52-byte string, but the run returns before the count, so no `Q`, `I` or serializer copy exists. The claim is the construction condition `F0 + 1.20 * G <= 200.0`; the emitted payload is charged separately and is not claimed unless the same `predicted_ref` formula, with the 52-byte string and `B_construct`, is at or below 200.0.

Why two copies of the output: `json.dumps(..., indent=2)` builds the indent encoder's chunk list, one chunk string per token, and then joins it into the returned string, so the peak is `2 * O` plus token overhead. The delivered `print` then encodes one full copy `O` after the chunk list has been released, so the peak is still `2 * O`, not `3 * O`. Measured `dumps` allocation divided by output is 2.00 to 2.14 on content-dominated rows and 5.37 on the member-dominated flat 10k row, which is why the member token term exists. `print` encode allocation is 1.00 times the output on every row.

Why `L_init` is neither 1K nor 2K: the join itself is one copy `K` at the composed width, then the error envelope is serialized at `2 * O_init`. For ASCII `O_init` is about `K`, so the total is close to `3K`; for CJK it is about `2.8K` because the escape triples the bytes. V2's `2K` and its `M` term are both wrong. V3's `896n + 64e` is also wrong for `init`: `init` never serializes the members or the error list, it only joins the errors and serializes the envelope. V11 charges `K + 2 * O_init` only. The member and error tokens remain in `L_json`, where the members and errors are serialized.

The count pass is `B + Q`. `Q` is released before `I` and before any serializer copy, so the accepted peak is the maximum of the count phase and the serialization phase. The nesting refusal allocates no pair index, no message and no serializer copy; it keeps `B_ref` and appends the 51-byte string. The error charge is `9e`, the 1.125 overallocated 8 B list slot. The v3 prose's 17e was an accidental 8 + 9 double count; the 64e JSON token is separate and appears only in `L_json`, where the errors are serialized.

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
| p65 refused | 66 / 0 | 135.36 | 270.77 | 135.36 | 0.01 | 67.67 | 67.67 | 135.35 |

Table values are printed rounded to two decimals and ratios to three. The arithmetic uses unrounded inputs, so a printed column may differ from a hand sum by 0.01; no rounded value feeds a decision. The p65 predicted value is 522.628 and prints as 522.63, not 522.62. The 20,000 row's predicted value is 2,779.6 and prints as 2,780 where the column is whole. The v3 cjk575 row printed 44.99 in the `init join` column. That is the UTF-8 output length, not the retained join; the retained join at width 2 is 31.08. V11 uses the retained width everywhere. The `dumps` column is an allocation, not an output length: on the null-artifact row the output is 142.25 MiB and `dumps` is 286.54 MiB, about 2.01 times the output. The 286.54 is not an output and must not be doubled again.

Fresh-child absolute results on the same rows, in MiB, are: flat600cjk `--json` 37.31, text 36.67, `init` 37.07; flat2000apos 40.26 and 38.69; astral420 49.93 and 50.56; boundary-700 167.65 and 177.48 (v5 re-run); boundary-710 170.06 and 179.28 (v5 re-run, uncapped); cjk575 265.09 and 287.52; p0invalid 1,424.85 and 1,196.82 (v5 re-run); p65 refused 457.52 and 387.77. The whole-run fan and flat10k rows used the delivered CLI with only the O(n^2) nested loop replaced in-process by an order-identical O(nD) loop; no source file was edited. The replacement was verified byte-identical to the delivered output on boundary-700 (md5 `9b15a6fa295e71df6ca6b1f8bd16f65a`, 54,935,105 bytes). The fresh whole-run peaks are flat10k `--json` 56.90, `init` 54.28, text 54.45; fan10k `--json` 1,034.42, `init` 1,160.95, text 386.97. The fan's largest absolute measured surface is `init` 1,160.95 MiB, not the text 386.97; the falsifier compares absolute peaks, never a delta. The v4 run recorded 56.41 / 54.20 / 54.20 and 1,032.48 / 1,159.43 / 386.90; the runs agree within 2.0 MiB.

### 5.5 Predicted versus measured

Predicted and measured are both absolute MiB on the `F0` surface. The accept prediction is `F0 + 1.20 * max(...)`; the ratio is the accept prediction over the largest measured surface for that row. The deciding term is shown because it selects the boundary.

| Fixture | n / m | P | B | L_text | L_json | L_init | max | predicted | measured | ratio |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| flat600cjk | 600 / 600 | 599 | 0.95 | 1.99 | 2.33 | 1.41 | 2.33 | 38.00 | 37.31 / 37.07 | 1.018 |
| flat2000apos | 2,000 / 2,000 | 1,999 | 2.33 | 3.66 | 5.18 | 3.66 | 5.18 | 41.41 | 40.26 / 38.69 | 1.029 |
| astral420 | 421 / 421 | 2,505 | 3.10 | 4.13 | 13.76 | 13.60 | 13.76 | 51.71 | 49.93 / 50.56 | 1.023 |
| flat10k | 10,000 / 10,000 | 9,999 | 11.44 | 18.09 | 25.42 | 18.09 | 25.42 | 65.71 | 56.90 / 54.28 | 1.155 |
| boundary-700 | 710 / 710 | 7,045 | 20.92 | 22.56 | 126.74 | 135.75 | 135.75 | 198.10 | 167.65 / 177.48 | 1.116 |
| boundary-710 | 720 / 720 | 7,145 | 21.22 | 22.88 | 128.54 | 137.68 | 137.68 | 200.42 | 170.06 / 179.28 | 1.118 |
| cjk575 | 575 / 575 | 8,505 | 35.27 | 37.06 | 223.12 | 244.71 | 244.71 | 328.85 | 265.09 / 287.52 | 1.144 |
| fan10k | 10,000 / 10,000 | 627,984 | 313.56 | 322.81 | 904.85 | 1,097.88 | 1,097.88 | 1,352.66 | 1,034.42 / 1,160.95 / 386.97 | 1.165 |
| p0invalid | 220 / 220 | 0 | 458.32 | 459.34 | 1,374.78 | 1,145.45 | 1,374.78 | 1,684.94 | 1,424.85 / 1,196.82 | 1.183 |
| p65 refused | 66 / 66 | 65 -> 0 | 135.41 | 136.42 | 406.19 | 338.43 | 406.19 | 522.63 | 457.52 / 387.77 | 1.142 |

Every accepted row, and every refused row with a would-be `P > 0`, is at or above its measurement and at or below 1.3 on the largest measured surface. The p65 row's would-be `P` is 65; its terms and measurement are the post-refusal payload, which emits no nested block. The largest deciding-surface ratio is 1.165 on fan `init`; flat10k `--json` is 1.155. The p0invalid 1.183 is an unenforced `P = 0` row and is outside the cap. The v3 1.184 claim is not the largest ratio in the record: the v3 cjk575 row's own inputs give 1.206, and the v3 whole-run fan `init` prediction gives 1.219. Those two are why v3's 1.184 claim was false. The margin itself is calibrated on the raw data term, `(measured - F0) / L`, whose maximum on the whole-run rows is 1.104 (fan `--json` on the v5 run; 1.102 on the v4 fresh run and 1.097 on an independent run). All are below the 1.20 margin. The predicted/measured ratios include the additive `F0` and are diagnostics, not the calibration.

The astral row is the units correction. V4 used `L_init = 14.03`, which does not reproduce from its own inputs. With `B = 3.10`, `K = 1.58` and `O_init = 4.46`, `L_init = 3.10 + 1.58 + 2 * 4.46 = 13.60`, so the max is `L_json = 13.76`, predicted 51.71, and the largest measured surface is `init` 50.56, ratio 1.023. The 14.03 is retired.

The cjk575 row is the other units correction. V3 printed `B = 35.30`, `K = 44.99`, `O_init = 89.18` and `L_init = 245.75`. Those printed inputs do not reproduce: with the printed `K` and the spurious `896n + 64e`, `L_init = 35.30 + 44.99 + 2 * 89.18 + 1.01 = 259.66`, predicted `init` 346.79 and ratio 1.206. The printed 245.75 used the retained width `K = 31.08`; it was internally inconsistent with the table's 44.99. V11 keeps one unit and the spurious term removed: `L_init = 35.27 + 31.08 + 2 * 89.18 = 244.71`, predicted `init` 328.85, ratio 1.144. The 1.206 figure is the v3 row's true arithmetic, not a v11 row.

The null-artifact row is the 912.0 retraction. The v2 record reported 192.64 MiB before output and 286.54 MiB of output. The 286.54 is the `dumps` allocation, about 2.01 times the 142.25 MiB output. V3 charged it as an output and doubled it; the recorded derivation is `1.15 * (192.64 + 2 * 286.54 + 27.3) = 912.0`. The 27.3 is the v2 record's combined member, index and framing term for the 1.1 million artifacts of that shape, about 26 B per artifact; v2 never broke it into measured allocator terms and v11 does not re-derive it. It is shown only to identify what the withdrawn 912.0 contained. Because 286.54 is an allocation and the 1.15 factor is retired, 912.0 is withdrawn. With `O_json = 142.25` and the structural 2*O charge, `L_json = 142.43 + 284.50 + 0.20 = 427.13`, predicted 547.76, measured 476.13, ratio 1.150. With `L_init = 142.43 + 71.10 + 2 * 71.10 = 355.74`, predicted 462.09, measured 404.07, ratio 1.143. If the old convention is kept and the 286.54 dumps figure is divided by the retired 1.90 factor to recover an implied `O = 150.8`, the prediction is about 568.22; that convention is shown only to retire it.

## 6. Shapes

All values in MiB. `L_text`, `L_json` and `L_init` are the data terms from section 5.3; `max` is their maximum; `predicted` adds `F0` and the 1.20 margin. Labels: M measured fresh child, E measured emitter stage, C construction, A arithmetic, P projection.

| Shape | n / m | P | Basis | B | L_text | L_json | L_init | max | predicted | Outcome |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Flat, root manifest | 10,000 / 10,000 | 9,999 | M, E | 11.44 | 18.09 | 25.42 | 18.09 | 25.42 | 65.71 | accepted |
| 10,000 depth-63 fan | 10,000 / 10,000 | 627,984 | M whole run, E | 313.56 | 322.81 | 904.85 | 1,097.88 | 1,097.88 | 1,352.66 | refused |
| 20,000 doubling | 20,000 / 20,000 | 1,255,968 | C, reachable by declaration | 635.5 | 642.0 | 1,817 | 2,287 | 2,287 | 2,780 | refused |
| 575 CJK fan | 575 / 575 | 8,505 | M | 35.27 | 37.06 | 223.12 | 244.71 | 244.71 | 328.85 | refused |
| Boundary, accepted | 710 / 710 | 7,045 | M | 20.92 | 22.56 | 126.74 | 135.75 | 135.75 | 198.10 | accepted |
| Boundary, refused | 720 / 720 | 7,145 | M, uncapped; A for post-refusal | 21.22 | 22.88 | 128.54 | 137.68 | 137.68 | 200.42 | refused; post-refusal payload 48.41 (A), inside the 200 claim |
| POSIX deep declared, refused | 20,000 / 20,000 | 1,287,920 | C, byte mean P | 645.4 | 652.8 | 1,909.4 | 2,356 | 2,356 | 2,862 | refused by bytes |
| POSIX deep declared, accepted | 20,000 / 20,000 | 0 | M upstream 343.64; P | 45 | 46 | 82.9 | n/a | 82.9 | 134.7 | unenforced; residual outside |
| Windows junction fan | 10,000 / 10,000 | 49,995,000 | C, P | n/a | >= 203.77 | not computed | not computed | >= 203.77 | >= 279.72 | refused before index |
| Windows alias, m > n | 710 / 10,000 | 7,045 | C, scanned junctions | 30.55 | 32.2 | 153.5 | 151.0 | 153.5 | 219.4 | refused; 9,290 alias duplicate errors when every alias selects that folder's manifest |
| 220 invalid manifests | 220 / 220 | 0 | M, required row | 458.32 | 459.34 | 1,374.78 | 1,145.45 | 1,374.78 | 1,684.94 | unenforced; passes the construction cap at G 0.07 |
| 220 null artifacts | 220 / 220 | 0 | M, v2 shape | 142.43 | 143.44 | 427.13 | 355.74 | 427.13 | 547.76 | unenforced |
| P=0 alias construction | 10,000 / 10,000 | 0 | C, no root manifest, depth 500 | n/a | n/a | n/a | n/a | G 1,369 | construction-refused at the 137.33 MiB cap | refused before the count |
| P=65 refused payload | 66 / 66 | 65 | M, refusal substituted | 135.41 | 136.42 | 406.19 | 338.43 | 406.19 | 522.63 | refused; residual six |
| Delivered 10,000 deep | 10,000 / 10,000 | n/a | P, synthetic `PurePath` | n/a | 1.2 to 1.4 GiB | n/a | n/a | n/a | replaced by the trie | not modelled |

Notes:

- The flat row's text is 9,999 messages of 38 characters. `P = n - 1` because the root is the only ancestor key. The serializer surfaces are measured; the whole-run peak is measured with the fast loop and byte-identical stdout.
- The fan row uses the fixture with 10,000 keys: the root, 62 chain manifests and 9,937 leaves at depth 63. `C = 10,004` absolute: 9,999 fan components (62 chain names plus 9,937 leaf names) plus the five workspace-prefix components; the root `.` is not a fan component. The five prefix components add 1,165 B of node and edge charge and 1,432 B with their string headers and 22 characters, below the two-decimal table resolution. The measured serializer surfaces are 272.21 MiB JSON output, 581.61 MiB dumps allocation, 261.44 MiB init join and 522.89 MiB init dumps allocation. The whole-run peaks are 1,034.42 `--json`, 1,160.95 `init` and 386.97 text. The predicted whole-run peak is 1,352.66, ratio 1.165 against `init`.
- The 20,000 row is arithmetic on a shape the 10,000-manifest and 10,000-folder caps forbid for a scanned tree. It is reachable by declaration: a workspace document can declare 10,000 members, and 10,000 scanned folders plus 10,000 declared folders exceed the scanned caps while staying within the member cap. It is refused by a wide margin and no test relies on it. The POSIX refused construction is the root manifest, manifests at depths 1 to 63, 9,936 leaves at depth 64, and 10,000 declared siblings under an ignored child of a depth-64 leaf: 637,920 plus 650,000 is 1,287,920 pairs. It is a construction, not a measurement. The refusal is by `L_init` and `L_json`, not by `P`; `P` is below 2^31, so the index still fits.
- The POSIX accepted row has `P = 0`, so it is unenforced by the nesting cap. Its 343.64 MiB is the recorded upstream declared-member residual, outside the guarantee. The predicted nesting surface is about 134.7 MiB. The recorded members payload of 17.1 MB is 16.3 MiB, or 1.67 KiB per member, not 1.71 KiB; the model computes the member JSON exactly and carries no 17.1 MiB constant.
- The junction row is `P <= n(n-1)/2 = 49,995,000`. `I = 1.06 * 4 * 49,995,000 + 64 * 10,000 = 212,618,800 B = 202.77 MiB`, so `L_text >= 203.77 MiB` and `predicted >= 279.72 MiB`, and the run is refused before the index is allocated; the construction cap may refuse earlier. The 19.6 GiB text projection from v2 is retained only as the reason the row is not modelled. Windows only, unmeasured.
- The Windows alias row is the boundary-700 key shape plus 9,290 scanned-junction aliases. `m = 10,000`, `n = 710`, `P = 7,045`. The target leaf is 859 characters and all 9,290 aliases are 64-character ASCII names that sort before it. The duplicate pass emits 9,289 errors of 157 characters and one of 952; the 157-character errors cost 215 B each and the CJK 952-character error costs 1,989 B, about 1.91 MiB of error storage; the member JSON adds about 2.84 MiB and the duplicate JSON about 1.47 MiB. The earlier projection was about 4.24 MiB combined, and the corrected split is about 4.31 MiB (2.84 + 1.47), not a member-only 4.24; a member-only reading gives about 222.7. With `B = 30.55`, `L_json` is 153.50 on the rounded inputs (about 153.5, approximately 153.47), `L_init` about 151.0, and the row refuses at about 219.4 MiB. The rounded inputs give 219.40 (`35.2 + 1.20 * 153.50`), while 219.36 comes from the approximate 153.47. The old 147.1 / 211.7 cells are a lower bound that charges one member copy and omits the 896m token and duplicate-error terms; the 45.2 and 228.9 in v6 assumed 1,000-character alias paths, and the 0.90 MiB error charge is withdrawn. The 9,290 is conditional: it is the count when every alias of a folder selects that folder's manifest, so the duplicate pass sees 10,000 - 710 same-inode repeats. If a declared alias selects `alternate.json`, the manifest inode differs, the pass emits no error for that pair, and the same shape emits 9,289; a two-entry shape with two manifests emits 0. The duplicate pass names the first-seen (sorted-first) spelling, while nesting names the last folder for a collapsed key; the duplicate errors precede the nested block, and the members are serialized in `folders` order, not trie slot order. The alias member payload and tokens are charged at `m`, so this row refuses at about 219.4 MiB, earlier than a charge at `n` would. It is a construction, not a measurement, and Windows only.
- The 220-invalid-manifest row is the required `P = 0` row. The v3 fixture is 220 folders with 5,000 three-field invalid artifact entries each, 240,168,280 error characters retained twice. It measures 1,424.85 MiB on `--json` and 1,196.82 MiB on `init`, and predicts 1,684.94 MiB. Its trie is `G = 0.07 MiB`, so it passes the construction cap and is unenforced, not refused. It is an explicit exclusion, not a cap claim. The 220 null-artifact row is the v2 shape: 220 manifests of 5,000 null artifacts. It measures 476.13 MiB on `--json` and 404.07 MiB on `init`; the output is 142.25 MiB. It predicts 547.76 and 462.09. The 912.0 figure is retracted.
- The P=0 alias construction is 10,000 declared members through distinct depth-500 chains, with a workspace document but no root manifest. `C` is about 5 million and `G` about 1,369 MiB, so `F0 + 1.20 * G` is far above 200 and the 52-byte construction refusal fires before the count even though `P = 0`. It is a construction and the guard test is synthetic; no 5-million-directory tree is materialized. The P=65 row is 65 invalid sibling manifests, each with 5,000 three-field invalid artifacts, and a valid root. The would-be `P` is 65. The 65 load errors retain 70,958,745 characters; the v4 record printed 70,958,810, which is 65 characters more, one per error, and the v5/v7/v8/v9/v10 fixture is self-consistent at 65 x 1,091,673. After the 51-byte substitution the payload measures 457.52 MiB on `--json` and 387.77 MiB on `init`, and predicts 522.63. It is a measured refused row, but its post-refusal payload is above 200, so it is residual six and outside both claims. Its trie is `G = 0.02 MiB`, so it is not construction-refused.
- The delivered 10,000-deep base is a labelled synthetic `PurePath` projection. The trie replaces it; the number is kept as the reason the trie exists, not as a measured allocation.

## 7. Refusal and surfaces

### 7.1 The nesting refusal

If `predicted > 200.0 MiB` and `P > 0`, `discover` appends exactly one string to `result.errors` and returns before the emission pass:

```
nested manifest output exceeds the discovery budget
```

It is 51 ASCII bytes. It does not name P, the threshold or the shape. P is not named because the text must be fixed for every refused tree and because the refusal may not allocate a size-dependent string. The text is the public cause in the workspace error table; no finding code is added. The cap is on the predicted peak, not on the raw text.

Position: after the root, load, walk, no-manifests, per-manifest load and duplicate passes, at the point where the nested block would begin, after the count pass and the decision. It replaces the whole nested block, not one message inside it. The duplicate pass iterates `folders` in sorted order, keys on `(st_dev, st_ino)`, sets `entry.duplicate = True` for a repeated inode and appends one `duplicate manifest` error for each repeat. The member list, every earlier error byte and the duplicate order are unchanged. Exit is 2 through `Discovery.exit_code`. The JSON shape is unchanged: `errors` carries the one string, `members` is the same list, and `exit_code` is 2. The existing payload keys `format`, `version`, `root`, `members`, `errors` and `exit_code` are unchanged.

On a refusal, the emitted error count is `earlier + 1`, not `earlier + P`. The preflight prediction uses the would-be nested payload to decide; the refused payload is smaller only in the nested block. The model charges the 51-byte string's internal size and token, not P nested messages, and it keeps `Memb` and the earlier errors. A refused tree can therefore exceed 200 MiB: the P=65 row is 457.52 MiB on `--json` and 387.77 MiB on `init`. The 200 claim covers a refused tree only when `predicted_ref <= 200.0`. Boundary-710 is refused and its post-refusal payload projects 48.41 MiB, inside the claim; that 48.41 is an arithmetic projection from the model (A), not a measured peak, and the row's measured pre-refusal peak is 179.28 MiB on `init`. P=65 is refused and predicts 522.63, outside the claim.

### 7.2 The construction refusal

If `F0 + 1.20 * G > 200.0` at any write that increases `G`, `discover` appends exactly one string to `result.errors` and returns before the count pass:

```
discovery path index exceeds the construction budget
```

It is 52 ASCII bytes. It does not name C, the cap or P. Position: after the one write that crosses the cap and before the next write and before the count pass. That write is a component write (node, edge and string together), an anchor write (node, edge and string together), the single-volume root string, a key slot write or the final cached relative path. The member list is complete, every earlier error is unchanged, and no nested block exists. Exit is 2. The JSON shape is unchanged. A construction refusal can fire at `P = 0`; that is the one exception to the "`P = 0` is never refused" sentence, which is scoped to the nesting cap. The required p0invalid row passes because `G` is 0.07 MiB. The document does not claim that a pre-count refusal is a 51-byte nesting refusal: a 51-byte text requires the count to have run and the nesting decision to have been made.

The check order is the same as section 2.1: compute the exact size of the one write, compare `G + write` with 144,004,437 B, and insert and add only if it fits. A crossing discards that write, so retained `G` never exceeds the limit. In the worked fixture the final key's 8 B slot is retained at 144,004,116 B; the 1,565 B cached path is computed, the sum 144,005,681 B crosses, the path is not retained, and the 52-byte text is appended.

### 7.3 Accepted surfaces

On acceptance, the emission pass writes the same messages as the delivered loop, in the same order, byte for byte. The predicted peak is at most 200.0 MiB, so the accepted worst surface of the nesting phase is at most 200.0 MiB on the measured surfaces before platform variance. The guarantee includes `rungraph discover --json`. The exact escaped lengths feed `L_json`, the structural copies are charged in section 5.3, and `_print_json` at `src/runevidence/rungraph_cli.py:60-61` is unchanged.

### 7.4 init, the joined text and --check

`init` calls the same `discover`. Without `--force`, a refusal becomes `_error("init", "discovery", "; ".join(result.errors) or "no manifests found")`. The joined message contains the refusal text after any earlier discovery errors, so the 51-byte equality holds only when there are no earlier errors. With an earlier error the message is the earlier text, `"; "`, then the 51 or 52 bytes, exit 2, and no workspace is written. The `rungraph-init` payload shape is unchanged. `init --force` keeps its current meaning: it ignores discovery errors and writes when members exist. The refusal is an output-budget refusal, not an invalidity refusal, so this is preserved, not widened.

`--check` keeps the delivered expression: discovery runs first, then checks for every member that loads. The check key is `item.path` (`src/runevidence/rungraph_cli.py:94` and `:111`), so the per-member `check` field is keyed and read by the member path, not by id or folder. The exit is 1 if any check found errors, otherwise the discovery exit. A refused run with a check error therefore exits 1, as any discovery error does today; without a check error it exits 2. The check phase reloads each member manifest and runs the check suite after discovery, so it is outside the 200 MiB output guarantee; the cap covers the discovery payload and its serialization, not the per-member check allocations. Accepted runs are identical.

## 8. Apparatus

No discover scale vector exists. `tests/test_scale_memory.py` has no discover row. The 343.92 MiB, 343.64 MiB, 319.81 MiB and the old v2 478.65 MiB record came from in-process post-reset `VmHWM` probes, not from the harness.

The measurement method is one fresh Linux child:

1. The parent prepares the fixture and writes the spec. The child does no fixture work after the reset.
2. The child writes `5` to `/proc/self/clear_refs` and verifies the reset by reading `VmHWM` and `VmRSS` back.
3. Before importing the package the child records the fresh `VmHWM`; after `import runevidence.rungraph_cli` it records the post-import `VmHWM`. That second value is `F0`.
4. The child runs the real CLI, `rungraph discover --json`, `rungraph discover` or `rungraph init`, with stdout to a file or `/dev/null`.
5. The child records the absolute post-reset `VmHWM` and the delta over `F0`. The report exposes `predicted`, `P` and `F0` separately, so a low peak cannot hide an under-prediction and a high P cannot hide a low peak.

The design authorizes one Linux-only advisory scale vector with explicit scope: `discover-flat-10k`, `discover-fan-10k`, `discover-cjk-575`, `discover-astral-420`, `discover-boundary-accepted-cjk` (boundary-700), `discover-boundary-refused-cjk` (boundary-710), the `P = 0` `discover-invalid-220` row, the `P = 0` null-artifact row, the `discover-refused-p65` row, the `discover-last-manifest-160` and `discover-last-manifest-180` prenest rows, and the five upstream residual rows. Each nested row records both `--json` and `init`; the fan and flat10k rows also record text. The `discover-p0-alias-construction` row is a unit test, not a memory vector, because it would need about five million directories.

The absolute 300 MiB assertion is scoped to boundary-700, the largest accepted `P > 0` row, on both `--json` and `init`. It is not asserted on p0invalid, the P=65 refused row or the POSIX accepted residual, which are unenforced or outside the claim. The vector uses the existing child and reset helper and the uncapped test-only reference emitter for refused shapes. The baseline is the fresh-child post-import `VmHWM` named above, `F0 = 35.2 MiB`, and it is printed in every report. It is advisory like the other scale rows.

Measurements, emitter stages, constructions and projections are kept separate. The measured surface table is E, with the v5 absolute peaks in section 5.4 as M. The shapes table labels every row M, E, C, A or P. The fan and flat10k whole-run rows are M with an order-identical loop substitution, not E alone; the substitution was verified byte-identical on boundary-700 (md5 `9b15a6fa295e71df6ca6b1f8bd16f65a`, length 54,935,105). The P=65 row is M with the 51-byte refusal substituted for the nested block. The last-manifest rows are M at the loop stop, with and without the release, recorded as `VmRSS` samples. The construction row is C, and the 1,003-key depth-500 crossing is A. No construction or projection is presented as a measurement.

## 9. Preserved behavior

For every accepted run:

- Every existing error byte and order: root not a folder, workspace load, scan depth or limit, `no manifests found`, per-manifest load, `duplicate manifest`, `nested manifest`. The nested block is byte-identical to `main`.
- The member dataclass and every field: `path`, `id`, `stable`, `loads`, `schema_version`, `error`, `duplicate`, `manifest`.
- The `discover --json` member object and every field: `path`, `id`, `stable`, `loads`, `schema_version`, `duplicate`, `error`, `check`. `manifest` is not in the JSON payload; `check` is added by `cmd_discover` and keyed by `item.path`.
- The `init` member document: `id`, `path`, `manifest`, with duplicate members omitted.
- Every cap: 10,000 manifests, 10,000 scanned folders, the 20,000-entry merged folder list from 10,000 scanned plus up to 10,000 declared members, depth 64, 16 MiB workspace, 10,000 members, claims and relationships.
- Text output, `--json` output, exit codes, the `init` payload and the collapsed-key order: first resolved key insertion order for iteration, last folder for the survivor and the text.
- `--check` exit parity, including the check-error precedence and the `item.path` check key. The check phase itself is outside the cap.
- No writes, locks, temp files or network access in `discover`.

For a nesting-refused run, only the nested block changes: one fixed 51-byte string in its position, members and earlier errors unchanged, exit 2. For a construction-refused run, no nested block is emitted and one fixed 52-byte string is appended, members and earlier errors unchanged, exit 2. No other behaviour is touched. A `P = 0` tree is unenforced by the nesting cap, but can be construction-refused.

## 10. Tests and verification

| Area | Test | Expected | Fails before |
| --- | --- | --- | --- |
| Count | Flat root fixture | P = n-1 = 9,999; h = 1 | yes |
| Count | 10,000 depth-63 fan | P = 627,984; C = 10,004 absolute (9,999 fan plus five prefix); text = 260.24 MiB by the fixture byte sum | yes |
| Count | JSON bytes | `O_json` equals the `json.dumps` length of the rendered payload | yes |
| Count | Non-ASCII and apostrophe | escaped lengths, width and join match the rendered strings | yes |
| Members | 710 keys plus 9,290 scanned junction aliases | `8m` / `512m` / `896m` charged at m = 10,000, keys at n = 710; target leaf 859 characters; 9,289 duplicate errors of 157 characters and one of 952; the CJK 952-character error costs 1,989 B at width 2; member records at 872 B (868 B exact under `internal()`) add 7.73 MiB; 2.84 MiB member JSON and 1.47 MiB duplicate JSON; 9,290 duplicate errors when every alias selects that folder's manifest, 9,289 with one declared `alternate.json`, 0 for a two-entry shape with two manifests; B about 30.55 and predicted about 219.4; the rounded inputs give 219.40 (`35.2 + 1.20 * 153.50`), and 219.36 comes from the approximate 153.47; members in folders order, duplicate errors before the nested block | yes |
| Members | POSIX legal trees | `m = n`; no alias duplicate errors | yes |
| Accept | Flat fixture | full errors list and members byte-identical to `main` | no, regression |
| Refuse | Fan | one 51-byte error, position after duplicates, members unchanged, exit 2 | yes |
| Construction | Synthetic P=0 trie | `G` crosses 137.33 MiB; one 52-byte error; 0 seam calls; exit 2; p0invalid passes at `G = 0.07` | yes |
| Construction | 1,003 keys at depth 500, workspace at `/` | component characters 1,012,445; component-only base 142,435,568 B including the 50 B `/` root string, and 142,435,518 B without it, so the 50 B root charge is isolated; first 1,002 paths 1,560,524 B and slots 8,016 B; `G = 144,004,108` B, 329 B under 144,004,437 B; a guard that checks components only passes; the final 8 B slot is 144,004,116 B; the final 1,565 B cached path (49 B header, 1,516 characters) crosses to 144,005,681 B, 1,244 B over; the 52-byte text fires before the count; the test drives the production insert and guard, not a parallel calculator | yes |
| Construction | v7 replay reference | 8,197 shortened components, 1,004,840 characters, base 142,427,913 B, paths 1,552,919 B, `G = 143,988,848` B after the last component, 143,988,856 B after the slot and 143,990,421 B after the final path, 14,016 B under; the working shape adds 7,655 B of base (7,605 characters plus the 50 B root string) and 7,605 B of paths, 15,260 B in `G` | yes |
| Construction | Write bounds | the width-2 255-`İ` component costs 1,329 B; the width-4 legal component costs 1,325 B; the all-astral component costs 821 B; the overall post-lower maximum is 2,337 B; a 32,767-UTF-16-unit path costs 131,140 B mixed, 65,612 B astral-heavy or 65,610 B all-BMP; a measured 1,290-byte mixed POSIX path costs 5,224 B (CPython reported 5,208 B, a 16 B string-measurement gap), the 4,000-byte long mixed path costs 16,064 B (CPython reported 16,048 B, the same 16 B gap), the 4,096-byte POSIX model maximum is 16,448 B, and a 4,096-byte `surrogateescape` path costs 8,268 B (8,264 B for the real 4,094-byte Linux path under `/`), each with the 76 B non-ASCII header; the root string is 50 B for `/` and the drive token `D:` is 51 B, not `parts[0]` or `D:\` at 52 B; the 8 B key slot and the 9 B error slot are separate; an attempted write is discarded before retention | yes |
| Construction | Multi-root | workspace `C:\work`, a scanned junction to `D:\`, manifests at `C:\work`, `D:\` and `D:\child`: synthetic root, `C:` and `D:` anchors, `V = 2`, `C = 2`, 1,005 B before strings plus 209 B of anchor and component strings; gives n = 3, P = 1; with manifests only at `D:\` and `D:\child` the map is V = 0, C = 1, n = 2, P = 1 and does not exercise the formula; a trie rooted at the workspace root loses the pair | yes |
| Construction | Single-volume root key | `discover D:\` with `D:\runevidence.json` and `D:\a\runevidence.json`: `V = 0`, the root node is the `D:\` key, `n = 2`, `P = 1`; a root that is never a key loses the pair | yes |
| Base | Distinct deep junction fan (over the construction cap) | 52-byte construction text, not 51; zero count calls; index not allocated | yes |
| Boundary | boundary-700 and boundary-710 | 198.10 accepted with the exact list; 200.42 refused with one string; the 48.41 post-refusal payload is an A projection | yes |
| P=0 | invalid-220 and null artifacts | predicted 1,684.94 and 547.76; no nesting refusal; measured; unenforced | yes, model |
| P=0 | P=0 alias construction | G about 1,369 MiB; 52-byte construction refusal before the count | yes |
| Refused | P=65 | 51-byte substitution; predicted 522.63; measured 457.52 / 387.77; residual six, outside the 200 claim; the 70,958,745 count is 65 characters under the v4 70,958,810 | yes |
| Cache | Count metadata release | `Q` is allocated during the count pass and released before `I`; peak is `max(B+Q, B+I+...)` | yes |
| JSON | Accepted and refused | accepted bytes identical to `main`; refused `errors` is one string | yes |
| init | Refused without force | envelope `discovery`, message equals the 51 or 52 bytes, exit 2, no file; with an earlier error the joined message is earlier text, `"; "`, then the refusal | yes |
| init | Refused with force | writes the same members as today, exit 0 | no, preserved |
| --check | Refusal plus check error | exit 1; without check error, exit 2; check phase outside the cap | yes |
| Last manifest | 160 and 180 MiB padded last manifest | `VmRSS` at the loop stop below 50 MiB after the release, sampled in the same process; control above 180 and 200 MiB; output byte-identical to `main` | yes |
| Pin | Seam calls and parent-link steps | 0 construction refusal, n count refusal, 2n acceptance; 0, sum of trie depths, twice it | yes |
| Pin | Slot order | outer key-slot order, inner bucket fill order; match `Path` iteration | yes |
| Pin | No ancestor walk | source grep over the nesting phase for `.parents`, plus a patch of `Path.parents` installed only around the seam and restored before `relative_to` | yes |
| Trie | Collapse | first key position kept, last folder wins, `P` counted once | yes |
| Trie | Windows differential, Strasse | delivered `lower` root-counted n=5 / P=6, without root 4/2; `casefold` 3/3 and 2/1; `STRASSE` and `strasse` collapse; `Strasse` and `Straße` stay distinct | yes |
| Trie | Windows differential, İ | `İ`/`i̇` junction: delivered n=2 / P=1. `İ`/`i` siblings: delivered n=3 / P=2. The `normcase` contrast is a Windows-only row using the LCMapStringEx one-unit mapping; on Linux `ntpath.normcase` is `str.lower` and the row asserts the delivered values only | yes |
| Trie | POSIX and macOS | exact component equality; macOS case variants stay distinct, `m = n`, no casefold; `_is_case_insensitive` is false on macOS | yes |
| Differential | 25 random trees, collapse, deep fan | full error list, member fields and order identical to `main` | yes |
| Scale | boundary-700 | absolute `VmHWM` under 300 MiB on `--json` and `init`; the only row with the absolute assertion | yes |
| Scale | fan reference emitter | predicted at least the uncapped reference absolute peak; refusal before emission | yes |
| Scale | refused P=65 | measured 457.52 / 387.77, recorded as residual six, not a cap claim | yes |
| Docs | Contract test | current suite green; implementation updates the guide, the error table and the Discovery test plan with both causes | no |

The corrected Windows rows were re-verified on Linux as a `PureWindowsPath` key simulation, not on a Windows host: delivered `str.lower` gives the Strasse 5/6 root-counted and 4/2 without the root, `casefold` gives 3/3 and 2/1, and the `İ`/`i̇` junction gives 2/1. The `normcase` column is cited from the Windows `LCMapStringEx` one-unit mapping; on Linux `ntpath.normcase` falls back to `str.lower` and cannot reproduce it, so the `normcase` expectation is scoped to a Windows test. The construction crossing is re-derived arithmetically and reproduced by the replay above: 144,004,437 - 144,004,108 = 329 B, the 8 B slot leaves 321 B, and 1,565 - 321 = 1,244 B over. The v7 replay and the v11 working shape differ by exactly 7,605 restored characters in the component strings, 7,605 in the first 1,002 paths and the 50 B root string, which is the 15,260 B difference in `G`. No Windows host or 1,003-key fixture was materialized for v11, so those rows remain A, not M.

The first falsifier is the count-only fan: a prediction below the uncapped reference emitter's absolute peak on the same `F0` surface, not below its delta, repeats the v1 error, and a preflight that allocates the message list or the 4P index removes the design's advantage. The second is boundary-700 on the real `--json` and `init` paths: a measured absolute peak at or above 300 MiB fails the guarantee, and a measured peak above the row's prediction fails the over-prediction check; a measured accepted peak at or above 200.0 fails the cap. The boundary pair records the over-prediction ratio; a ratio above 1.3 on the largest measured surface of an accepted row blocks acceptance.

## 11. Docs impact

The implementation, after the gate, must change:

- `docs/rungraph-workspace.md:33-34`: the `discover` exit sentence. Add the 200 MiB nesting cap, the 137.33 MiB construction cap and both fixed refusals.
- `docs/rungraph-workspace.md:192`: the exit table `discover` row. Add both cause texts to the exit 2 row.
- `docs/rungraph-workspace.md:231-238`: the limits section. Add the caps, the two fixed texts, the retained-payload condition and the six residuals, including the P=65 refused payload.
- `docs/rungraph-workspace-rfc.md:110-140`: the Discovery section. Add the preflight, both caps, both refusal positions, the `P = 0` nesting exclusion and the construction exception.
- `docs/rungraph-workspace-rfc.md:478`: the exit table `discover` row. Add both cause texts to the exit 2 row.
- `docs/rungraph-workspace-rfc.md:516`: the error note. Add the public causes as prose. The causes are the full 51 and 52-byte texts, not shorter labels.
- `docs/rungraph-workspace-rfc.md:552-556`: the Discovery verification plan. Add the construction crossing, the write bounds, the multi-root and single-volume-root cases and both refusal rows.

Neither public page currently claims that `discover` is uncapped, so a no-cap removal is a no-op. V11 replaces it with the positive change: add both caps to the limits sentence and to both exit rows. No schema, cache, export or flag page changes. The public error table row is prose, not a new finding code.

## 12. Risks and residuals

- The trie must reproduce `Path` equality exactly: Windows component `str.lower`, junctions and 8.3 names, POSIX byte decoding, macOS `resolve()` without case canonicalization. A mismatch changes which keys collapse or nest. No casefold and no `ntpath.normcase` is used anywhere. Differential tests on Linux and Windows block this. Measurement is Linux only; Windows and macOS are unmeasured, and the alias shape is bounded by construction, not measured.
- The multi-root form is a new construction surface: one synthetic root with `V` anchors, the 233 B per anchor (73 B node plus 160 B edge) and the anchor strings charged. The single-volume form is `V = 0` with the root node as the volume root, the root string charged once (50 B for `/`, 51 B for the drive token `D:`), and the root may be a discovered key (`D:\` with `D:\child` gives `n = 2`, `P = 1`); a root that is never a key would lose the pair. A test with manifests only on `D:` is `V = 0`, `C = 1`, `n = 2`, `P = 1` and does not exercise the multi-anchor formula; the multi-root test adds the `C:\work` manifest, giving `V = 2`, `C = 2`, `n = 3`, `P = 1`. The differential test pins both the multi-root and the single-volume root-key cases.
- The construction guard checks before retaining, so retained `G` never exceeds 144,004,437 B. The attempted write can be at most 131,140 B over and is discarded; there is no additive overshoot to the 137.3333 MiB cap. The component write is at most 2,337 B, the root or anchor string 50 or 51 B, and the cached path at most 131,140 B on Windows or 16,448 B on POSIX (`76 + 4 * 4,093`: one astral plus 4,092 ASCII at a 4,096-byte relative path is 4,093 characters at width 4, with the 76 B non-ASCII header), so the largest possible attempted write is still the Windows mixed-path maximum. A future platform with a longer path bound must re-derive the attempted-write bound.
- The six residuals are outside the guarantee and are counted, not fixed: five upstream (the 343.64 MiB declared-member load, the 319.81 MiB whitespace-padded manifest, the 321.50 / 321.45 MiB 150 MB padded child, the 354.92 MiB 160 MiB whitespace child, and the `P = 0` load-error payloads at 1,424.85 / 1,196.82 and 476.13 / 404.07) and one design residual (the refused-path payload at 457.52 / 387.77). A tree can pass the nesting cap with `P = 0` and still exceed 300 MiB upstream. The 300 claim is `F0 + U + N <= 300` with `U <= 100` MiB delta; it excludes every residual above.
- The last-manifest source snapshot is closed by the loop-reference release: `VmRSS` 196.02 to 36.88 MiB on the 160 MiB fixture and 215.93 to 35.74 MiB on the 180 MiB variant, before and after the release in one process. `VmHWM` cannot show the fall and is not the metric. The read and parse transient inside `load_manifest` remains upstream, and a future loop that keeps the last object alive reopens the residual.
- The serializer charges are measured on one Linux host and one Python build. A measured accepted row outside 1.3 on its largest surface reopens the constants. The small `init` term on flat600cjk is 37.07 measured against `F0 + 1.20 * L_init = 36.89`, a 0.18 MiB gap from the fixed command overhead not in `B`; the accept prediction is the max term (38.00) and covers it. Long or non-ASCII component names raise the text, JSON, join and escaped-init terms; the model counts them, and the corpus includes CJK, apostrophe and astral names, with the astral `L_init` at 13.60, not 14.03. A future change that makes `init` the deciding term on a sub-2 MiB row must add a fixed command constant.
- The cap is on `predicted`, not on the measurement, so a tree near the boundary can be refused although its measured output would fit: boundary-710 predicts 200.42 and measures 179.28 on `init`. The cap-measured band is `200.0 - 179.28 = 20.72 MiB`; the over-prediction is `200.42 - 179.28 = 21.14 MiB`. V4 quoted 21.36 and 20.94 on a run with `init` 179.06; those are the same two quantities, not two bands. The cost is bounded by the 1.20 margin and the boundary granularity.
- The accepted ceiling is `max(L_text, L_json, L_init) <= 137.33 MiB` under the 1.20 margin and `F0 = 35.2`, not an `L_init` ceiling. Boundary-700 is 135.75, with 1.58 MiB of data-term headroom and 1.90 MiB of predicted headroom. Boundary-710 is 137.68, over by 0.35 MiB of data term and 0.42 MiB of predicted term at `F0 = 35.2`; the exact overage is `1.20 * 137.68 + F0 - 200.0`, which is 0.46 at `F0 = 35.24`. The repr and count metadata `Q` is 1.64 MiB on boundary-700 but is released before the serialization peak, so it does not consume this headroom.
- The preflight doubles ancestor work on accepted runs. It is still O(nD + P) seam operations, but depth shapes can take seconds to tens of seconds. No wall cap is added. The 4P index is 32-bit; the fan is 627,984 and the junction ceiling is 49,995,000, both below 2^31, and a future cap change must revisit this.
- Refusing a legal tree is a behaviour change. It is the public cost of the budget and is authorized by the gate, not hidden in the docs. The Windows alias shape is charged at `m`, so it refuses earlier than a charge at `n` would, not later. The construction cap can also refuse a legal `P = 0` tree whose resolved trie is huge, such as a Windows junction tree with millions of distinct components; that is a second new public behaviour, with its own 52-byte cause, and the nesting claim for `P = 0` is unaffected.
- `init` is the largest measured surface on astral420, boundary-700/710, cjk575 and fan10k, so the cap refuses some trees that would fit `--json` alone. On flat600cjk, flat2000apos and flat10k, `--json` is larger. The deciding term is the maximum, not `init` unconditionally.
- `--check` and `init --force` are outside the cap: the check phase reloads manifests and runs checks after discovery, and `--force` writes when members exist even after a refusal. The cap is an output-budget cap on the discovery payload, not a gate on those paths.
- The resident `folders` list and declared document are outside `B` and inside every measured peak. flat10k holds 10,000 flat `Path` objects, about 2.47 MiB; the 63-deep fan holds about 4.76 MiB, or 11.06 MiB with parts; a 710-key list of 63-deep paths is about 0.34 MiB without parts and about 0.79 MiB with parts. The boundary-700 and boundary-710 fixtures are depth 10; their whole scan-phase `VmRSS` delta is about 2.92 and 2.80 MiB (2.91 and 2.95 MiB in the earlier runs and 3.44 and 3.57 MiB in a fresh pair), including transient sort keys and path construction, and the retained list is 2.63 and 2.67 MiB. The retained figure is about 3.8 KiB per entry (3,884 B) from the long CJK boundary component strings, estimated with `sys.getsizeof(Path)`, the 8-byte slot, the cached `parts` tuple and its component strings, so the parts expansion is included; it is the same order as `Q = 1.64 MiB` on boundary-700, which caches one `repr` string per key plus 640 B per key of metadata, the 640 B term of `Q = 640 * n + sum over keys of internal(repr(relative_path))` in section 5.3. The 0.34 MiB without parts and 0.79 MiB with parts are a separate list-only estimate for a 710-key 63-deep list with short ASCII components. The scan cap is 10,000 folders, while the declared merge makes the list at most 20,000 entries. No accepted `P > 0` row carries a declared document; a future accepted row that does must charge the document as a floor. This is a scope statement, not a model term, and it is the weakest part of the 200 claim on a declared tree.
- The POSIX cached-path ceiling is 16,448 B (`76 + 4 * 4,093`), not the withdrawn 8,241 B or 4,145 B. The measured short mixed path is 5,208 B in CPython and 5,224 B (`76 + 4 * 1,287`) in the model, so the model is conservative by a 16 B CPython string measurement; the measured long mixed path is 16,048 B in CPython and 16,064 B (`76 + 4 * 3,997`) in the model. The `surrogateescape` width-2 case is 8,268 B (`76 + 2 * 4,096`) at the 4,096-byte envelope and 8,264 B (`76 + 2 * 4,094`) at the real 4,094-byte Linux path under `/`. The operative attempted-write bound stays the Windows 131,140 B, and no cap moves. A future platform whose path bound or string header differs must re-derive the POSIX case.

## 13. Follow-up upstream unit

The upstream residual is a separate unit with its own design gate. It covers the workspace document parse, `_resolve_members`, the declared-member folder list, the `Path` objects created before the nesting phase, and the transient byte and parse peak of discover's per-manifest `load_manifest` loop. It must measure the five upstream rows in section 1, including the 150 MB and 160 MiB padded child manifests at 321.50 / 321.45 and 354.92 MiB, and propose a construction or byte bound for the post-load map and the per-manifest read. The sixth residual, the P=65 refused payload, is a design residual already measured in section 6, not an upstream row. This RFC carries six residuals: five upstream plus that one. The upstream unit covers the five and does not widen this RFC, and no part of it may be implemented under this gate.

## 14. Gate questions

| # | Gate question | V13 answer |
| --- | --- | --- |
| 1 | Approve the narrowed guarantee: the retained members and errors plus the trie, count, nesting and serialization phase, with the per-manifest load transient, the 343.64 MiB declared-member residual, the 319.81 MiB padded-manifest residual, the 321.50 / 321.45 and 354.92 MiB padded-child peaks, the `P = 0` load-error payloads at 1,424.85 / 1,196.82 and 476.13 / 404.07, and the 457.52 / 387.77 MiB refused payload outside it, and the upstream unit queued separately? | Yes. The guarantee starts after the per-manifest loop and covers only its retained output. All six residuals are counted in sections 1, 12 and 13. The 300 condition is `F0 + U + N <= 300` with `U <= 100` MiB delta and the retained-payload condition `predicted_ref <= 200.0` for refused trees. The resident folder list is stated in section 2: 10,000 flat `Path` objects are about 2.47 MiB, the 63-deep fan is about 4.76 MiB (11.06 MiB with parts), a 710-key 63-deep list is 0.34 MiB without parts and 0.79 MiB with parts, the boundary fixtures are depth 10 with a whole scan-phase `VmRSS` delta of about 2.92 and 2.80 MiB (2.91 and 2.95 MiB in the earlier runs; the fresh scan-phase deltas are 3.44 and 3.57 MiB) and a retained list of 2.63 and 2.67 MiB, about 3.8 KiB per entry (3,884 B) from the long CJK boundary component strings, estimated with `sys.getsizeof(Path)`, the slot, the cached `parts` tuple and its component strings, so the parts expansion is included; it is the same order as `Q = 1.64 MiB`, and the 0.34 / 0.79 MiB figures are the separate list-only 63-deep estimate, and the merged list is capped at 20,000 entries. No accepted `P > 0` row carries a declared document, and a future one must charge a floor. |
| 2 | Approve the component trie with a per-node dict child index as the construction bound for the post-load resolved map and cache, with a separate construction cap on `G = Trie + R` and no resolved-depth cap inside `discover`? | Yes. The trie bounds the post-load map, reproduces first-key order and last-folder survival, keys each component on Windows `str.lower` and POSIX exact equality, and charges one synthetic root (73 B), `V` anchors at 233 B each plus their strings, and `C` components: `Trie = 233(C + V) + 73 + sum`, with the single-volume root string charged once. For one volume `V = 0`, the root is the volume root and may be a key; `discover D:\` with `D:\` and `D:\a` manifests gives `n = 2`, `P = 1`. The construction cap checks all five writes one at a time, including anchor strings, the root string and the final cached relative path; the 1,003-key depth-500 working shape is 144,004,108 B after the last component, 329 B under, and the 1,565 B cached path takes it to 144,005,681 B, 1,244 B over, where a component-only guard passes. It may refuse a huge trie at `P = 0`; p0invalid passes at `G = 0.07`. A depth cap inside `discover` is rejected because the memory is already allocated upstream. |
| 3 | Approve the 200 MiB nesting threshold on the predicted absolute peak, including `discover --json` and the `init` join, as a new public cap, with accepted / refused / unenforced states and a refused-tree claim only when the post-refusal payload is within the cap? | Yes. The nesting cap is enforced only when `P > 0`, and every `P = 0` tree is unenforced by it. A tree refused during construction never reaches the nesting decision and is outside the three states. A refused tree is inside the 200 claim only when `predicted_ref <= 200.0`; the P=65 row is the measured counterexample, and boundary-710's 48.41 is an arithmetic projection, not a measurement. |
| 4 | Approve the 51-byte nesting text and the 52-byte construction text, the nesting refusal after the count and the construction refusal before it, exit 2, members and JSON shape unchanged, no P or C in the texts, and the joined-with-earlier-errors case? | Yes. Both texts are fixed and unparameterised. The nesting refusal is after the duplicate pass and the count; the construction refusal is at the first `G` write that crosses, which is one component write, one anchor write, the root string, a key slot or the final cached relative path. The deep-junction test expects the 52-byte construction text and zero count calls; the 51-byte text requires the count. The joined case is measured separately, and the refused emitted error count is `earlier + 1` for both. |
| 5 | Approve the model constants: the 35.2 MiB absolute floor, member charges at `m` and key charges at `n`, `L_init = B + K + 2*O_init`, the released `Q`, the 1.20 margin with raw max 1.104 and the 1.3 rule on the largest measured surface? | Yes. The member record is reconciled with the measured 360 B fixed and the 380 / 632 / 926 B totals; the v3 spurious init term is removed; the astral `L_init` is 13.60; the cjk575 row uses the retained join width; and the margin is backed by the raw max 1.104, not the predicted/measured 1.26 or 1.184. Actual size for the guard is the model `internal()` with the 49 B and 76 B headers; `sys.getsizeof` appears only in the resident `Path` estimate of section 2. The cached path is 131,140 B mixed maximum, 65,612 B astral-heavy and 65,610 B all-BMP on Windows, the POSIX model maximum is 16,448 B (`76 + 4 * 4,093`); the short mixed path is 5,208 B measured by CPython and 5,224 B modelled (`76 + 4 * 1,287`), the long mixed path is 16,048 B measured by CPython and 16,064 B modelled (`76 + 4 * 3,997`), and the `surrogateescape` width-2 case is 8,268 B (`76 + 2 * 4,096`) or 8,264 B (`76 + 2 * 4,094`, the real Linux path under `/`), which are model values with no CPython measurement, each with the 76 B non-ASCII header. The width-4 legal component is 1,325 B, the width-2 255-`İ` component is 1,329 B, the all-astral component is 821 B and the overall post-lower maximum is 2,337 B; the root string is 50 B for `/` and the drive token `D:` is 51 B; the key slot is 8 B and the error list slot is 9 B. The two caps are derived, not measured, and are listed separately. The accepted ceiling is on `max(L_text, L_json, L_init)`. |
| 6 | Approve the corrected shapes table with measured, emitter, construction, arithmetic and projection labels, the required `P = 0` rows, the P=65 refused row, the Windows alias `m > n` row with its conditional duplicate errors, the P=0 alias construction, and the uncapped reference emitter for refused shapes? | Yes. Every row is labelled and no row is presented as a measurement it is not. The 912.0 null-artifact figure is retracted to 476.13 / 404.07 measured and 547.76 / 462.09 predicted. The alias shape is a scanned-junction construction with 64-character relative paths and an 859-character target leaf; the 45.2 `B` and 0.90 error charge are withdrawn, the corrected `B` is about 30.55, `L_json` 153.50 on the rounded inputs (about 153.5, approximately 153.47), `L_init` about 151.0 and predicted about 219.4; the rounded inputs give 219.40 (`35.2 + 1.20 * 153.50`), while 219.36 comes from the approximate 153.47, and the 9,290 duplicate errors are conditional on every alias selecting its folder's manifest. The 872 B rounded per-record basis (868 B exact under `internal()`) gives 7.73 MiB, and the final CJK 952-character error is charged 1,989 B, so the duplicate-error storage is about 1.91 MiB. The earlier combined member-plus-error JSON delta is about 4.24 MiB and the corrected split is about 4.31 MiB, not a member-only delta; a member-only reading gives about 222.7. The 147.1 / 211.7 cells are a lower bound. Members are in folders order and duplicate errors precede the nested block. POSIX legal trees have `m = n`. |
| 7 | Confirm the Linux-only advisory scale vector with non-ASCII `--json` and `init` boundary rows, the P=65 refused row, the last-manifest prenest rows, the absolute 300 MiB check scoped to boundary-700 only, and the exposed `F0` baseline? | Yes. The vector is advisory, Linux only, and records the absolute peak, the delta and `F0`. The 300 assertion is on boundary-700, the largest accepted `P > 0` row, not on p0invalid, the P=65 row or the POSIX accepted residual. The P=0 alias construction, the 1,003-key construction crossing and the write bounds (including the mixed-width and `surrogateescape` POSIX cases) are unit tests, not memory vectors. The last-manifest rows record `VmRSS` before and after the release in one process. The fan falsifier compares absolute peaks, and the fan's largest absolute surface is `init` 1,160.95 MiB. |
| 8 | Confirm `init --force` continues to write after a budget refusal, `init` without `--force` returns the joined text, `--check` is outside the cap with exit parity, no finding code is added, no schema, cache, export, flag, writer, release or authority changes, and no implementation starts before the full gate closes? | Yes. All of these are preserved or newly recorded, and no implementation starts before the gate closes. The `normcase` contrast is a Windows-only test row, the macOS casefold mechanism is corrected, and the Discovery test plan at `docs/rungraph-workspace-rfc.md:552-556` gains the refusal rows. The construction test drives the production insert and guard path, not only a parallel calculator. The POSIX path ceiling is stated at the 5,208 B short mixed path measured by CPython and the 5,224 B model (`76 + 4 * 1,287`), the 16,048 B long mixed path measured by CPython and the 16,064 B model (`76 + 4 * 3,997`), and the 16,448 B model maximum (`76 + 4 * 4,093`), with the `surrogateescape` width-2 case at 8,268 B (`76 + 2 * 4,096`) or 8,264 B (`76 + 2 * 4,094`, the real Linux path under `/`), which are model values with no CPython measurement, each with the 76 B non-ASCII header, and the operative 131,140 B Windows bound unchanged. |

## 15. Constraints

- P7 hold, verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation remain NO-GO pending a separately reviewed design and independent adjudication."
- The 300 MiB budget constant `PEAK_BUDGET_MB = 300.0` at `tests/test_scale_memory.py:33` is unchanged. The 200 MiB nesting threshold is an additional output cap and the 137.33 MiB construction cap is an additional construction cap on retained `G`, not on output.
- No schema, cache format, export format, flag, release, writer or authority change.
- The declared-member merge is out of scope.
- This document authorizes no implementation. The next step is the full design gate.

## 16. Implementation notes (as built)

The preflight is delivered in `src/runevidence/workspace.py` (`_PathIndex`,
`_preflight`, `_pair_buckets`) with tests in `tests/test_discover_preflight.py` and
`tests/test_scale_memory.py`. The 200.0 MiB nesting threshold, the 137.33 MiB
construction cap, the 144,004,437 B integer limit, the two fixed refusal texts and
the accepted-run output are unchanged from the design. The notes below record where
the implementation is more exact than the frozen proposal.

### 16.1 The pair index is charged at its exact CPython allocation

Section 5.3 charges `I = 1.06 * 4 * P + 64 * n`. The delivered preflight replaces
that term with the allocation the emission pass actually makes: one packed
`array('i')` per outer, held in a pre-sized outer list. The charge is

`I_built = 56 + 8 * n + sum over buckets of (80 + 4 * capacity(count))`

where `capacity(count)` is the slot count CPython's `array_resize` reaches after
`count` appends, including a bucket that stays empty. The growth points are 4, 8,
16, 25, 34, 44, 54, 65, 77, 89, 102, ..., from
`newsize + (newsize >> 4) + (3 if size < 8 else 7)`. The 80 B is the `array`
object, its data block is 4 B per allocated slot, and the outer list is the exact
56 B object plus 8 B per slot. The charge is summed from `hits` before `hits` is
released and before the emission pass allocates the buckets. This is an RFC erratum,
not a cap change: the threshold and the margin are unchanged.

The charge equals `sys.getsizeof` on the shipped rows:

| Shape | n | P | Pair-index bytes |
| --- | --- | --- | --- |
| 454 chains of 22 | 9,988 | 104,874 | 1,425,616 |
| 909 chains of 22 | 19,998 | 209,979 | 2,854,316 |
| 400 chains of 25 | 10,000 | 120,000 | 1,481,656 |
| 11 nested directories | 11 | 55 | 1,344 |
| 5,000 one-entry buckets | 10,000 | 5,000 | 960,056 |
| one 19,999-entry bucket plus 20,000 slots | 20,000 | 19,999 | 1,844,080 |

The unit suite asserts each total against `sys.getsizeof` of the real `array`
objects and the real outer list. The 1,344 B row is the whole index for 11 nested
directories: 1,200 B of arrays plus 144 B of list, against the old 1,289.20 B
charge. The 5,000-bucket row is 880,000 B of arrays and data blocks plus an
80,056 B list. Two earlier terms are superseded: the design's
`1.06 * 4 * P + 64 * n` and the interim flat 96 B per outer both undercharged
short-bucket chains. The capacity sequence is pinned to CPython for counts 0 to
20,000. The boundary rows at 700 and 710 leaves run the same charge inside the
full preflight and split at 198.83 accepted and 201.16 refused.

### 16.2 The key slot and the cached path are one guarded write

Section 2.1 lists the 8 B key slot and the cached relative-path string as separate
`G` writes. The implementation makes them one write: for a new key,
`_record_key` computes `internal(relative_path)`, tests `G + 8 + path_bytes`
against 144,004,437 B, and only then appends the slot, the cached path and the
folder. A crossing discards the path and the 8 B slot together, so no half-record
is retained. A repeat of an existing key is a replacement write charged at the
difference between the new and old cached paths, and a refused replacement keeps
the old path and folder.

This is output-equivalent. A key is emitted only from a complete slot and cached
path pair; a retained slot without a path cannot be rendered in the text or the
`init` join, so it is not a state that can be emitted. Discarding both leaves
exactly the keys that fit the cap, and the refused key is never emitted. Retained
`G` at refusal is 8 B lower than the design's state: the 1,003-key depth-500
fixture retains 144,004,108 B after the last component, the design's final 8 B slot
would take it to 144,004,116 B, and the combined 8 B slot plus 1,565 B path would
take it to 144,005,681 B. The write is refused, so the slot is not retained, the
final key is absent from `index.paths`, `n` stays 1,002 and the last node's slot
stays `-1`. The 52-byte text is appended before the count.

### 16.3 The boundary as built

The delivered unit suite builds a synthetic boundary pair: a root key, a 9-deep
84-CJK chain and 700 or 710 87-character CJK leaves, giving `n = 710` / `P = 7,045`
and `n = 720` / `P = 7,145`. The delivered model predicts 198.83 MiB accepted and
201.16 MiB refused, with a 48.41 MiB post-refusal projection. These are A
predictions on that synthetic fixture, not fresh-child measurements. The frozen
v13 rows for the measured 859-character boundary fixture remain 198.10 and 200.42
predicted with 167.65 / 177.48 and 170.06 / 179.28 MiB measured. The synthetic
fixture is not that measured fixture, and the pair index is charged exactly, so the
predictions move while the accept/refuse split does not.

Accepted runs are output-equivalent to the delivered loop. The unit suite compares
the full errors list with the delivered O(n^2) loop on a fixed tree and on 25
random trees, and the accepted boundary scale row asserts 7,045 nested messages,
no refusal string and exit 2. The emission order, survivor naming, member order and
JSON shape are unchanged.

### 16.4 The measured scale rows

The discover rows in `tests/test_scale_memory.py` are fresh-child, post-reset
measurements unless labelled otherwise. M, E and A follow section 6.

| Row | Label | As-built assertion |
| --- | --- | --- |
| `discover-boundary-json` and `-init` | M | accepted; `P = 7,045`; absolute peak at or below 200.0 MiB; 7,045 nested messages; no refusal; exit 2 |
| `discover-boundary-710-json` and `-init` | M | refused; `P = 7,145`; predicted above 200.0, post-refusal prediction at or below 200.0; one 51-byte refusal; exit 2 |
| `discover-fan` | M | refused before emission; `P = 627,984`; absolute peak at or below 300.0 MiB; one 51-byte refusal; output under 16 MiB; exit 2 |
| `discover-fan-reference` | E | uncapped reference emitter; `P = 627,984`; peak above 200.0 and at or below the prediction |
| `discover-p65-json` and `-init` | M | refused; `P = 65`; post-refusal prediction above 200.0; the local fixture predicts 529.32 against the RFC's 522.63 (A); the JSON run carries 66 errors with the refusal last, and the `init` message ends with the joined refusal |
| `discover-last-manifest-160` and `-180` | M | `VmRSS` probe; the last `LoadedManifest` is dead at the start of the duplicate pass; released below 50 MiB and control above 150 MiB |

The p65 gap is dependency text in the local validation error, not a model change, and
the test keeps a 10 MiB tolerance. The fan row compares the capped run with the
uncapped reference emitter row; the reference is the falsifier, not a cap claim.

### 16.5 Exactness and the 1.20 margin

The exact basis for the pair index is the requested allocation reported by
`sys.getsizeof`, not an allocator size class: the `array` object is 80 B, its data
block is 4 B per allocated slot, and the pre-sized outer list is 56 B plus 8 B per
slot. The string model remains `internal(s)` from section 5.1, with the 49 B ASCII
or 76 B non-ASCII header and one, two or four bytes per character. The measured
16 B CPython string gap is inside the 1.20 margin, so the margin covers the
difference and no cap moves. The 200.0 MiB threshold, the 144,004,437 B integer
limit and the 300.0 MiB process budget are unchanged.

### 16.6 The two refusal texts

The delivered texts are byte-for-byte the design's:

```
nested manifest output exceeds the discovery budget
discovery path index exceeds the construction budget
```

They are 51 and 52 ASCII bytes, fixed and unparameterised. The nesting refusal is
appended after the count and the duplicate pass and replaces the whole nested block.
The construction refusal is appended at the crossing write before the count, and no
nested block exists. Both exit 2, keep the member list and every earlier error, and
are joined by `init` after any earlier discovery error. `--check` exits 1 when a
check found errors, otherwise the refusal's 2. `init --force` still writes when
members exist.
