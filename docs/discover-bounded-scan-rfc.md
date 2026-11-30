# Workspace discovery: bounded nesting scan

Status: DESIGN PROPOSAL, v2. Nothing is implemented by this document. It is based on the source at
`main` `268c4d2be92efb00833812dd6040c5735b8a06ff`.

## 0. Changes in this version

v2 keeps the algorithm of v1: one resolved-key map, one ancestor walk per folder, an outer-major
bucketed emission that keeps the delivered order, and a per-folder relative-path cache. It adds the
declare-then-scan maximum of 20,000 folders, separates measured figures from arithmetic, bounds the
output at 65n for every legal tree, replaces the equality counter with an ancestor-visit guard, and
records the verification as one-host in-process timing. Every error, its text and position, every cap,
and the rest of discovery stay unchanged. Section 6 lists the exact-order tests and the growth guard;
section 8 records the measurement page change.

## 1. Problem and measured evidence

`discover` (`src/runevidence/workspace.py:530-620`) builds one flat map of resolved folders at `:612`,
then compares every ordered pair of its keys at `:613-619`. At n folders that is n(n-1) comparisons,
each asking whether the outer key is in the inner path's ancestors with `outer in inner.parents`. That
test builds one `Path` per ancestor per pair, so the delivered scan is quadratic in folders and linear
in the per-pair depth.

`n` is not capped at 10,000. `MAX_DISCOVERY_FOLDERS = 10_000` (`:35`) caps the folders the walk visits,
not the length of the `folders` list. After the walk, the declared-member merge at `:550-557` appends
up to `MAX_MEMBERS = 10_000` (`:30`) declared folders, and `sorted(set(folders), ...)` at `:557`
applies no second cap. A declared member under an ignored folder (`.git`, `.venv`, `node_modules` and
the rest of `IGNORED_DIRS` at `:39-49`) is disjoint from the scanned set, because the walk never
enters those directories at `:514`. The largest legal `folders` list is therefore 10,000 scanned
folders plus 10,000 declared folders: 20,000 keys and 399,980,000 ordered pairs.

Measured with the delivered `discover` on one Linux host (Ubuntu 24.04, 4 vCPU, CPython 3.12, ext4),
one flat folder per member with one manifest each, plus a depth-64 spine with leaf children. Every row
is a scanned-only tree; no declared member was merged.

| Shape | Folders | Ordered pairs | Emitted nested errors | Wall (s) | Per pair (microseconds) |
| --- | --- | --- | --- | --- | --- |
| flat | 500 | 249,500 | 0 | 2.708 | 10.49 |
| flat | 1,000 | 999,000 | 0 | 10.214 | 10.05 |
| flat | 2,000 | 3,998,000 | 0 | 40.694 | 10.09 |
| flat | 5,000 | 24,995,000 | 0 | 260.621 | 10.39 |
| depth 64 | 500 | 249,500 | 29,484 | 37.533 | 147.7 |
| depth 64 | 2,009 | 4,034,072 | 124,551 expected | killed at 300 s | n/a |

Per-pair figures subtract a matching prototype's linear part. The 147.7 microseconds is
`(37.533 - 0.679) / 249,500`, divided by the ordered pairs of the 500-folder tree, not by the 29,484
emitted errors. The same row's flat value is 10.49 microseconds, so the depth ratio is 14.08x. The
2,009 row's 124,551 errors are the prototype's count for that shape, not a delivered result, because
that run was killed at 300 s.

The table is the scanned-only case. Doubling is 3.77x and 3.98x to 2,000, and 5,000
is 2.5x folders for 6.40x wall, which is 4x per doubling within noise. The 10,000 scan-only
extrapolation is 1,048.9 s at the 500-row per-pair value.

| Case (arithmetic, not run) | Folders | Ordered pairs | Flat (s) | Depth 64 (s) |
| --- | --- | --- | --- | --- |
| scanned-only | 10,000 | 99,990,000 | 1,048.9 | 14,769 (4.10 h) |
| legal maximum | 20,000 | 399,980,000 | 4,020 to 4,160 | 59,077 (16.4 h) |

The 10,000 flat figure applies the 500-row 10.49 microseconds; 4,196 s is the same rate at 20,000,
and the 4,020 to 4,160 s range uses the measured 1,000 and 5,000 per-pair rates. At about 64 nested
pairs per folder the 20,000 tree emits about 1.28M errors, and the 65n bound below allows at most
1.30M. None of the 10,000 or 20,000 runs was performed, and no CI result is claimed for them.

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

The other errors are unchanged: the root refusal `f"{root} is not a folder"` at `:534`; the
`load_workspace` text at `:543`; the walk text at `:548`; `no manifests found` at `:559`;
`f"{rel}: {exc}"` per unreadable manifest at `:589`; and one duplicate text at `:608`,
`f"duplicate manifest: {seen[key]!r} and {rel!r}"`, which sets `duplicate=True` on the later member at
`:605-607`. The caps are `MAX_MEMBERS` at 10,000 (`:30`), `MAX_DISCOVERY_MANIFESTS` and
`MAX_DISCOVERY_FOLDERS` at 10,000 each (`:34`, `:35`) and `MAX_DEPTH` at 64 (`:36`).
`Discovery.exit_code` (`:488-490`) stays 2 when the list is non-empty. `cmd_discover` prints members at
`src/runevidence/rungraph_cli.py:122-123` and errors at `:124-125`, and `cmd_init` joins the same
strings with `"; "` at `:133`, so the list is public.

## 3. Proposed algorithm

The change is confined to the nesting phase, plus one helper next to `discover`. The member loop and
the duplicate pass are untouched. The helper is the seam the growth guard wraps:

```python
def _scan_ancestors(key):
    return key.parents
```

The nesting phase then becomes one ancestor walk per resolved folder with a bucketed emission:

```python
    keys = list(resolved)
    rel_of = {key: resolved[key].relative_to(root).as_posix() for key in keys}
    index_of = {key: index for index, key in enumerate(keys)}
    found = [[] for _ in keys]
    for inner_index, inner_key in enumerate(keys):
        for parent in _scan_ancestors(inner_key):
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
second map over the same key objects, so a hit is the same predicate as `outer in inner.parents`, with
the same `Path.__hash__` and `Path.__eq__`. The inner loop walks each key's ancestors once and records
the outer index it finds. Emission walks buckets in key order, and each bucket holds inner indices in
ascending order because the inner loop runs in key order. That is the delivered outer-major, then
folder order.

The scan is `O(n * D)` ancestor visits, where `D` is the number of ancestors of the resolved key. Each
visit constructs and hashes a path whose cost grows with depth. Emission costs one message per recorded
pair, and the total emission cost is the total message bytes, not the pair count.

`n = len(keys)` is at most 20,000 for a run that reaches this phase, and `P` is at most 65n for every
legal tree:

- A scanned folder is at depth 64 or less because `:499-500` refuses 65, so it has at most 64
  ancestors, root included only when the root itself has a manifest. A scanned key therefore records
  at most 64 pairs.
- A declared member cannot be nested inside another declared member. `_resolve_members` refuses that
  at `:409-436` and `discover` returns before the scan when it raises at `:541-544`. A declared member
  under an ignored folder has at most 64 scanned folders as key ancestors, so it adds at most 64
  pairs plus one when the root itself has a manifest. It is never a key ancestor of a scanned folder
  because the walk does not enter ignored directories.
- A declared member outside an ignored folder is either already scanned, which the set at `:557`
  removes, or has no manifest and lies in the walked tree, so its depth is at most 64. A directory the
  walk skipped on `OSError` at `:509-510` can hold a deeper declared member, but then no folder below
  that directory is scanned, so its scanned ancestors still number at most 65.

The list is therefore linear in folders with a factor of at most 65. At the 20,000
legal maximum `P` is at most 1.30M. The delivered loop would produce the same list after 399,980,000
pair checks; the proposed scan produces it after at most 1.3M ancestor visits.

The list is still large. A measured 563-folder depth-64 fan emitted 33,453 errors and 13.76 MB of
message bytes. Scaling by folder count gives about 594k errors at 10,000. At the measured 0.41 kB per
message that is about 244 MB of strings, and a rounded 20x scaling of the same measurement puts the
total near 275 MB, before object and list overhead. The 20,000 legal maximum roughly doubles both,
about 1.2M to 1.28M errors and about 0.5 GB. The `found` buckets add one 8-byte reference per recorded
pair, about 5 MB at 10,000 and 10 MB at 20,000.

The scale harness peak budget is 300 MiB (`PEAK_BUDGET_MB = 300.0` at `tests/test_scale_memory.py:33`).
The 10,000-folder fan sits just under it and the 20,000 case is over. That peak exists today. The
delivered loop reaches the 10,000 peak only after about 4.1 hours and the 20,000 peak after 16.4 hours;
the proposed scan reaches either in seconds. The fix moves the time to the peak, not the peak itself.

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
followed at `:523`. A declared member path with a symlinked component is refused at `:367-370`.

Equivalence was measured over 23 outcomes: the 21 fixtures `flat_two`, `direct_child`, `deep_descendant`,
`parent_three_children`, `member_in_two`, `mixed_order`, `root_member`, `root_only`, `no_manifest_folder`,
`symlink_alias`, `symlink_outside`, `manifest_symlink`, `duplicate_hardlink`, `collapsed_fake`,
`declared_stable`, `declared_ignored`, `declared_parent`, `declared_missing`, `empty_root`, `chain` and
`depth_66`, plus `star500` and `deepfan500`. Each comparison covers the exit code, the full error list in
order, the root and every member field, with zero differences. The root passed as a symlink gave the same
resolved root and errors. On case-sensitive POSIX the collapsed key has no natural fixture: the walk skips
symlinked entries, directories cannot be hardlinked, and a bind mount keeps distinct resolved paths. A
case-insensitive POSIX volume can collapse a declared case variant onto a scanned folder, so the case has a
natural form there. It is exercised here with a patched `Path.resolve` mapping one folder onto another, and
both implementations emit the same text naming the survivor.

## 5. What stays identical

The members list, in the same order, with the same fields. Duplicates stay in `result.members` with
`duplicate=True` set at `:605-607`; they are not removed. The errors list, with the same strings in the
same order: load, then duplicate, then nested. Every cap boundary, including the three `10_000` limits
and `MAX_DEPTH = 64`. The CLI text and JSON shape of `rungraph discover`, its exit code, and the `init`
refusal join. The `--check` pass after discovery. The tree walk, the declared-member merge, the sort, the
manifest loading and the duplicate detection.

## 6. Verification plan

Tests added beside the existing `any(...)` asserts at `tests/test_workspace.py:417` and `:428`, each
checking an exact list:

1. Flat, star and chain trees.
2. Direct nesting and a deep descendant.
3. A parent with several children, in folder order.
4. A member inside two members, both containing pairs.
5. A root folder with children, messages naming `.`.
6. A deep fan, asserting the exact error order: every inner of the first outer in key order, then the
   second outer, and so on.
7. A non-depth-first member order, `a`, `a b`, `a-x/c`, `a/b`, asserting the sorted member order and the
   single nested error for `a/b` inside `a`.
8. A collapsed key with a second outer: `a`, `a/x`, `b`, `b/y`, and `c` resolving to `a` under a patched
   `Path.resolve`. Assert `a/x` inside `c` comes before `b/y` inside `b`, and that the text names `c`.
9. A declared ignored member nested under a scanned member, `a/.git/b` under `a`, which exercises the
   relative-path cache on an ignored-folder path. Assert the exact member paths `a` and `a/.git/b`, both
   `loads=True`, and the single nested error.
10. A symlinked directory entry skipped and a symlinked manifest loaded, with the exact member paths and
    `loads` flags, under `@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink semantics")`.
    Assert members `a` and `m`, both `loads=True`, and no member for the skipped `link` entry.
11. A hardlink duplicate, under `@pytest.mark.skipif(not hasattr(os, "link"), reason="hardlinks
    unavailable")`, asserting the member paths `b` and `c` with `c.duplicate=True`.
12. One fixture that pins load, duplicate and nested in that order: a malformed manifest at `a`, a
    hardlink duplicate at `b` and `c`, and a nested pair at `d` and `d/e`. Assert the exact error list
    and that `a`, `b`, `c`, `d` and `d/e` all remain in `result.members`.
13. Declared ignored and missing members, an empty root and the depth cap.

One structural guard replaces a wall-clock comparison. Add a helper used only by the scan,
`_scan_ancestors(key)`, which returns `key.parents`; the scan consumes it and nothing else does. A test
wraps that helper with a counter and runs `discover` over a flat fixture with no `rungraph.json`, so the
declared-member merge at `:553` cannot add a folder. For n flat folders the proposed scan makes n
ancestor visits and the delivered loop makes n(n-1) membership walks, so the test asserts the exact count
n. With at least 16 folders the two counts separate by more than an order of magnitude. A
`PurePath.__eq__` counter may stay as a secondary guard only on the same no-document fixture, with
`small >= 16`, and it does not catch a regression to string comparison because that path never calls
`PurePath.__eq__`. The host measurements do not cover Windows CI.

A prototype of the scan and the per-folder cache was measured on the same host, warm cache, one process per
size: 500 flat 0.093 s against 2.708 delivered, 1,000 0.180 against 10.214, 2,000 0.376 against 40.694,
5,000 1.008 against 260.621 and 10,000 1.779 against arithmetic only. The star trees were 0.402 s at 2,000
and 1.043 s at 5,000, and the depth-64 trees 0.679 s at 500 and 3.148 s at 2,009, against 37.533 s and a
300 s kill.

Warm growth is 1.93x from 500 to 1,000, 2.09x to 2,000 and 1.76x from 5,000 to 10,000, with no quadratic
term. These are one host's numbers, not CI.

The before and after figures go into `docs/scale-measurement.md` section 9 as one-host in-process timings,
labelled as not harness measurements and set beside the F-S4 distinction. The repository's child harness
has no `discover` vector, and adding one would not cover the file-count or recursive-scan boundaries in the
limit row, so the limit row "Scan depth, folders, files" at `:336` stays "not measured" and adding a scale
vector is a non-goal.

## 7. Risks and open questions

- **Map key versus folder key.** The message must name the survivor's path on a collapsed key, as the
  delivered code does, so the cache value comes from `resolved[key]`, not from the key alone. A key on a
  case-insensitive filesystem can differ in case from the folder that produced it.
- **Output order.** Buckets fill in ascending inner order and are emitted in outer order. A change to
  either loop breaks the sequence; the exact-list tests pin it.
- **Output memory at the cap.** The nested list at 10,000 folders is about 244 to 275 MB of strings and
  about 5 MB of bucket references, and the 20,000 legal maximum is about double. The 10,000 peak sits just
  under the 300 MiB harness budget and the 20,000 peak is over it. Both peaks exist today; the fix makes
  them reachable in seconds instead of hours.
- **Depth-dependent per-pair cost.** The delivered figure varies by 14.08x between a shallow root and the
  depth cap, so a flat extrapolation is a lower bound. The design removes the pair term, not the walk.
- **Inherently large output.** For a legal tree the list is linear in folders with a factor of at most 65,
  so a 20,000 folder tree can emit about 1.3M messages and about 0.5 GB. The scan bound cannot make the
  list smaller because the list is the contract. Windows, macOS, a case-insensitive volume and an
  inode-zero filesystem are not measured here.

## 8. Documentation and delivery

`docs/scale-measurement.md` records the fix as an observation in section 9, after the F-S4 bullet at
`:409-412`, with the in-process before and after timings labelled as not harness measurements. Its limit
row at `:336` stays "not measured" for the reason in section 6. `docs/qualification.md` counts move only
after a fresh green CI run, and `docs/rungraph-workspace.md` needs no change: no cap, exit code, public
shape or budget moves.

## 9. Non-goals

No cap, timeout, schema, format, flag, output, exit code or CLI change. The tree walk, manifest loading,
duplicate detection, `_resolve_members`, the scale budgets, a discover scale vector and any new discovery
feature are out of scope, as is any change to the number or wording of reported errors, including the
nested, duplicate, empty-root and depth messages.
