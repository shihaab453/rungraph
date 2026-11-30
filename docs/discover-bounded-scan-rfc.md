# Workspace discovery: bounded nesting scan

Status: DESIGN PROPOSAL, v1. Nothing is implemented by this document. It is based on the source at
`main` `268c4d2be92efb00833812dd6040c5735b8a06ff`.

## 0. Changes in this version

v1 is the first version. It replaces the ordered-pair loop at `src/runevidence/workspace.py:613-619` with
one resolved-key map, one ancestor walk per folder, an outer-major bucketed emission that keeps the
delivered order, and a per-folder relative-path cache. Every error, its text and position, every cap, and
the rest of discovery stay unchanged. Section 6 lists the exact-order tests and the growth guard; section
8 records the measurement page change.

## 1. Problem and measured evidence

`discover` (`src/runevidence/workspace.py:530-620`) builds one flat map of resolved folders at `:612`,
then compares every ordered pair of its keys at `:613-619`. At n folders that is n(n-1) comparisons,
each asking whether the outer key is in the inner path's ancestors with `outer in inner.parents`. That
test builds one `Path` per ancestor per pair, so the cost is quadratic in folders and linear in depth.

Measured with the delivered `discover` on one Linux host (Ubuntu 24.04, 4 vCPU, CPython 3.12, ext4), one
flat folder per member with one manifest each, plus a depth-64 spine with leaf children:

| Shape | Folders | Pairs or errors | Wall (s) | Per pair (microseconds) |
| --- | --- | --- | --- | --- |
| flat | 500 | 249,500 pairs | 2.708 | 10.49 |
| flat | 1,000 | 999,000 pairs | 10.214 | 10.05 |
| flat | 2,000 | 3,998,000 pairs | 40.694 | 10.09 |
| flat | 5,000 | 24,995,000 pairs | 260.621 | 10.39 |
| flat | 10,000 | 99,990,000 pairs | not run | n/a |
| depth 64 | 500 | 29,484 errors | 37.533 | 147.7 |
| depth 64 | 2,009 | 124,551 errors | killed at 300 s | n/a |

The flat doubling is 3.77x and 3.98x up to 2,000; 5,000 is 2.5x folders for 6.40x wall, which is 4x per
doubling within noise. Per-pair figures subtract a matching prototype's linear part.

Depth changes the cost: 500 shallow folders cost 2.708 s, 500 depth-64 folders 37.533 s. Per-pair cost is
14.7x the flat figure, since `Path.parents` grows with depth, so a flat extrapolation is a lower bound.

Two figures are arithmetic, not measurements. At the 10,000 cap the loop compares 99,990,000 ordered pairs,
so the scan alone is about 1,005 to 1,040 s at the flat rate, roughly 17 minutes, and about 4.1 hours at the
depth-64 rate. Neither run was performed, and no CI result is claimed for them.

## 2. Current algorithm and exact semantics

The nesting phase runs after the member loop (`:563-590`) and the duplicate pass (`:591-610`), so its
errors are appended last. Its state is one dict:

```python
    resolved = {folder.resolve(): folder for folder in folders}      # :612
    for outer in resolved:                                         # :613
        for inner in resolved:                                     # :614
            if inner != outer and outer in inner.parents:          # :615
                result.errors.append(f"nested manifest: "          # :616
                    f"{resolved[inner].relative_to(root).as_posix()!r} is inside "
                    f"{resolved[outer].relative_to(root).as_posix()!r}")
```

Four properties define the contract. First, `resolved` is one dict comprehension, so it keeps the first
insertion position of a key and the last folder object that produced that key. Second, iteration is
outer-major in map key order, then inner in map key order. Third, the message names the map value, the
folder object, for both operands, not the key; `inner != outer` compares keys, so a key is never paired
with itself, and on a collapsed key the survivor is the last folder and the text names it. Fourth,
`relative_to(root).as_posix()` is evaluated twice per emitted error at `:617-618`, inside the innermost
loop, and that call walks the path from its root, so the output term costs one walk per operand per
error on top of the pair scan.

The other errors are unchanged: the root refusal `f"{root} is not a folder"` at `:534`; the `load_workspace`
text at `:543`; the walk text at `:548`; `no manifests found` at `:559`; `f"{rel}: {exc}"` per unreadable
manifest at `:589`; and one duplicate text at `:608`, `f"duplicate manifest: {seen[key]!r} and {rel!r}"`,
which sets `duplicate=True` on the later member at `:605-607`. The caps are `MAX_DISCOVERY_MANIFESTS` and
`MAX_DISCOVERY_FOLDERS` at 10,000 each (`:34`, `:35`) and `MAX_DEPTH` at 64 (`:36`). `Discovery.exit_code`
(`:488-490`) stays 2 when the list is non-empty. `cmd_discover` prints members then errors in list order
(`src/runevidence/rungraph_cli.py:77-78`, `:124-126`), and `cmd_init` joins the same strings with `"; "`
(`:131-133`), so the list is public.

## 3. Proposed algorithm

The change is confined to the nesting phase. The member loop and the duplicate pass are untouched, and the
pair loop becomes one ancestor walk per resolved folder with a bucketed emission:

```python
    keys = list(resolved)
    rel_of = {key: resolved[key].relative_to(root).as_posix() for key in keys}
    index_of = {key: index for index, key in enumerate(keys)}
    found = [[] for _ in keys]
    for inner_index, inner_key in enumerate(keys):
        for parent in inner_key.parents:
            outer_index = index_of.get(parent)
            if outer_index is not None and outer_index != inner_index:
                found[outer_index].append(inner_index)
    for outer_index, inners in enumerate(found):
        for inner_index in inners:
            result.errors.append(
                f"nested manifest: {rel_of[keys[inner_index]]!r} "
                f"is inside {rel_of[keys[outer_index]]!r}"
            )
```

`rel_of` holds one `relative_to` result per unique resolved key, built from the same folder object and
root that the delivered message uses, so it replaces the two calls per emitted error. `index_of` is a
second map over the same key objects, so a hit is the same predicate as `outer in inner.parents`, with the
same `Path.__hash__` and `Path.__eq__`. The inner loop walks each key's ancestors once and records the
outer index it finds. Emission walks buckets in key order, and each bucket holds inner indices in ascending
order because the inner loop runs in key order. That is the delivered outer-major, then folder order.

The scan is `O(n * D)` map lookups and path constructions, where `D` is the number of ancestors of the
resolved key. For folders found by the walk, `D` is the root's own components plus at most 64 relative
components, because `:499-500` refuses depth 65, so the term is effectively linear in folders for every
scanned tree. A declared member under an ignored folder is added after the walk and never saw that cap,
so the general bound stays `O(n * D)`. Emission is `O(P)`, the number of nested pairs, which is the
length of the public error list. The total is `O(n * D + P)`.

`P` is not linear in the worst legal case: a depth-64 spine with a large fan emits one error per ancestor
per leaf, so the 2,009 folder fan produced 124,551 errors. For scanned folders the cap bounds `P` by about
64n, but a declared member under ignored folders can exceed that, and the list is the delivered contract.
The design bounds the scan, not the output.

## 4. Equivalence argument

The map is built by the same comprehension on the same single `folder.resolve()` call per folder, so the
collapsed-key case is identical: the key keeps its first position and the value is the last folder. The
key map and `index_of` use the same `Path` objects, so equality and hashing are the same predicate as the
delivered membership test.

Order is preserved: each bucket fills during a walk of the keys in insertion order, so its inner indices
ascend, and buckets are emitted in key order, so the outer index ascends. That is the delivered sequence. A
parent key appears at most once in a path's `parents`, so each pair is recorded once.

Message values are preserved by construction: each cached string is the expression delivered evaluates at
`:617-618`, `resolved[key].relative_to(root).as_posix()`, once per key instead of twice per error. On a
collapsed key the value is still the last folder, so the text names the survivor. The guard
`outer_index != inner_index` reproduces `inner != outer` for the equal-key case. The duplicate pass, the
empty-root return and every earlier error run before the scan, so their texts, order and short circuits are
untouched. Zero-device or zero-inode filesystems behave as before because the duplicate key stays
`(st_dev, st_ino)`. Symlink behaviour is unchanged: the walk still skips symlinked directory entries at
`:512` and `:518-519`, `discover` still resolves each folder once, and a symlinked manifest is still
followed at `:523`.

Equivalence was measured over 23 outcomes: the 21 fixtures `flat_two`, `direct_child`, `deep_descendant`,
`parent_three_children`, `member_in_two`, `mixed_order`, `root_member`, `root_only`, `no_manifest_folder`,
`symlink_alias`, `symlink_outside`, `manifest_symlink`, `duplicate_hardlink`, `collapsed_fake`,
`declared_stable`, `declared_ignored`, `declared_parent`, `declared_missing`, `empty_root`, `chain` and
`depth_66`, plus `star500` and `deepfan500`. Each comparison covers the exit code, the full error list in
order, the root and every member field, with zero differences. The root passed as a symlink gave the same
resolved root and errors. The collapsed key has no natural fixture on POSIX: the walk skips symlinked
entries, directories cannot be hardlinked, and a bind mount keeps distinct resolved paths. It is
exercised with a patched `Path.resolve` mapping one folder onto another, and both implementations emit
the same text naming the survivor.

## 5. What stays identical

The members list, in the same order, with the same fields. The errors list, with the same strings in the
same order: load, then duplicate, then nested. Every cap boundary, including the three `10_000` limits
and `MAX_DEPTH = 64`. The CLI text and JSON shape of `rungraph discover`, its exit code, the `init`
refusal join and the exclusion of duplicate members. The `--check` pass after discovery. The tree walk,
the declared-member merge, the sort, the manifest loading and the duplicate detection.

## 6. Verification plan

Tests added beside `tests/test_workspace.py:413` and `:422`, which today assert only `any(...)`, each
checking an exact list:

1. Flat, star and chain trees.
2. Direct nesting and a deep descendant.
3. A parent with several children, in folder order.
4. A member inside two members, both containing pairs.
5. A root folder with children, messages naming `.`.
6. A symlinked entry skipped; a symlinked manifest loading.
7. A hardlink duplicate before the nested text.
8. A collapsed key with a patched `Path.resolve`, naming the survivor.
9. Declared ignored and missing members, an empty root and the depth cap.

One structural guard replaces a wall clock. Build 16 and 32 flat folders, patch `pathlib.PurePath.__eq__`
with a counter, run `discover` on each, and assert `large < 2.5 * small`. The measured counts are 177 and
353 for the anchored scan, a ratio of 1.99, and 1,873 and 7,329 for the delivered loop, a ratio of 3.91,
so the threshold separates them without depending on host or filesystem.

A prototype of the scan and the per-folder cache was measured on the same host, warm cache, one process per
size: 500 flat 0.093 s against 2.708 delivered, 1,000 0.180 against 10.214, 2,000 0.376 against 40.694,
5,000 1.008 against 260.621 and 10,000 1.779 against arithmetic only. The star trees were 0.402 s at 2,000
and 1.043 s at 5,000, and the depth-64 trees 0.679 s at 500 and 3.148 s at 2,009, against 37.533 s and a
300 s kill.

Warm growth is 1.93x from 500 to 1,000, 2.09x to 2,000 and 1.76x from 5,000 to 10,000, with no quadratic
term. These are one host's numbers, not CI.

At delivery the same cases are re-measured through the repository's child harness, which reads a `VmHWM`
delta after `clear_refs`. That method differs from the in-process timing above, so its numbers are
recorded separately, and the before and after values go into `docs/scale-measurement.md`.

## 7. Risks and open questions

- **Map key versus folder key.** The message must name the survivor's path on a collapsed key, as the
  delivered code does, so the cache value comes from `resolved[key]`, not from the key alone. A key on a
  case-insensitive filesystem can differ in case from the folder that produced it.
- **Output order.** Buckets fill in ascending inner order and are emitted in outer order. A change to
  either loop breaks the sequence; the exact-list tests pin it.
- **Output memory at the cap.** A 10,000 folder depth-64 fan was not measured. Its list could approach
  the workspace budget, and the contract reports every pair.
- **Depth-dependent per-pair cost.** The delivered figure varies by 14.7x between a shallow root and the
  depth cap, so a flat extrapolation is a lower bound. The design removes the pair term, not the walk.
- **Inherently large output.** For some legal trees the list is quadratic in folders, and the scan bound
  cannot make it small. Windows, macOS, a case-insensitive volume and an inode-zero filesystem are not
  measured here.

## 8. Documentation and delivery

`docs/scale-measurement.md` records the fix as an observation in section 9, after the F-S4 bullet at
`:409-412`, and its limit row at `:336` ("Scan depth, folders, files") stops saying "not measured" only if
the harness supports that. The observation carries the before numbers and the new measurement, noting that
10,000 folders is arithmetic unless harnessed. `docs/qualification.md` counts move only after a fresh green
CI run, and `docs/rungraph-workspace.md` needs no change: no cap, exit code, public shape or budget moves.

## 9. Non-goals

No cap, timeout, schema, format, flag, output, exit code or CLI change. The tree walk, manifest loading,
duplicate detection, `_resolve_members`, the scale budgets and any new discovery feature are out of scope,
as is any change to the number or wording of reported errors, including the nested, duplicate, empty-root
and depth messages.
