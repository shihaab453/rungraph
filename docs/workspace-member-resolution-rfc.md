# Workspace member resolution: bounded containment scan

Status: DESIGN PROPOSAL, v1. Nothing is implemented by this document. It is
based on source review of `main` at `2fe49ad14b7b034d5894a948757ec1045741eb80`.

## 0. Changes in this version

First version. It records the measured cost of the nested-member scan, proposes
one bounded replacement, argues equivalence over every delivered refusal and
message order, lists the tests and mutation probes, and separates what must be
re-measured at delivery.

## 1. Problem and measured evidence

`_resolve_members` (`src/runevidence/workspace.py:387-418`) compares every
ordered pair of members to refuse a member nested inside another. The inner path
is resolved once per ordered pair at `:415` and the outer path once per outer
iteration at `:411`, so the total is quadratic in the member count; at the
10,000-member cap (`MAX_MEMBERS`, `:30`) that is about 100,000,000 ordered pairs.

Measured with the delivered `load_workspace` on one Linux host (Ubuntu 24.04,
4 vCPU, CPython 3.12):

| Members | Wall (s) | Nested scan share | Nested `resolve()` calls |
| --- | --- | --- | --- |
| 500 | 5.721 | 99.4% | 250,500 |
| 1,000 | 22.879 | 99.6% | 1,001,000 |
| 2,000 | 90.151 | 99.8% | 4,002,000 |

At 2,000 members the nesting scan is 93.820 s of a 93.984 s instrumented load.
Inside it, `resolve()` costs 49.205 s (52.4%) and the ancestry comparisons cost
44.121 s (46.9%). The comparison needs no filesystem access: `_PathParents` is
a `Sequence`, so `outer_path in inner_path.parents` builds one `Path` per
ancestor per pair. The 4,002,000 nested resolves are 2,000 outer plus 3,998,000
inner, plus 2,000 at `:402` and 4,000 in `_member_folder`.

`docs/scale-measurement.md` records the same shape at 4.9 s, 19.4 s and 78.3 s
for 500, 1,000 and 2,000 members, about 4x per doubling. The advisory scale job
fails on `test_v3_load` at its 240 s operation deadline: this host needs 90.151 s
at 2,000 members, so a runner 2.7x slower crosses the bound.

The 10,000-member figure is arithmetic, not a measured run. Extrapolating 4x per
doubling gives 2,253.8 s from this host (`90.151 * 25`) and 1,957.5 s from the
recorded 78.3 s (`78.3 * 25`). The opt-in vector's 2,700 s operation deadline is
a bound, not a measurement, and the run remains opt-in.

## 2. Current algorithm and exact semantics

The delivered loop is outer-major, then inner in declaration order:

```python
for outer in document.members:                 # :410
    outer_path = (root / outer.path).resolve() # :411
    for inner in document.members:             # :412
        if inner is outer: continue            # :413
        inner_path = (root / inner.path).resolve()  # :415
        if inner_path != outer_path and outer_path in inner_path.parents:  # :416
            raise WorkspaceError(f"member {inner.id!r} is nested inside member {outer.id!r}")
```

The refusal is the first hit, so the reported pair for several violations is the
minimum by `(outer index, inner index)`, not by inner index alone. `Path.__eq__`
and `Path.__hash__` both use `_str_normcase`
(`/usr/lib/python3.12/pathlib.py:519-529`): exact string equality on POSIX, and
case-insensitive, backslash-normalised equality on Windows. This is not the
casefolded `as_posix()` form at `:402-406`, and the two must not be merged.
`_member_folder` (`:342-372`) already resolves strictly on every load: it
refuses a missing folder, a regular file and a symlink loop (`:345-346`); it
resolves the root and the folder under one `OSError` guard (`:347-351`); it
refuses a folder outside the root (`:352-355`), catching a symlink component
pointing outside; and its `os.lstat` walk refuses any symlinked declared
component (`:358-370`), including a link to a sibling inside the root.

The nesting loop resolves the same folders again and discards the results. Every
accepted spelling gives the same path from
`root.joinpath(*PurePosixPath(member.path).parts).resolve()` at `:402` and
`(root / member.path).resolve()` at `:411` and `:415`, measured for `a`, `a/`,
`a//b`, `a/./b`, `./a`, `.`, `a/b/`, `a/././b` and `a/b//`; a member with path
`"."` loads at the root and is an ancestor of every other member.

## 3. Proposed algorithm

The change is confined to `_resolve_members`. The first loop keeps its order and
every refusal. The resolved folder that `:402` already computes for the alias
check is kept in a list, and the pair loop becomes one index and one ancestor
walk per member:

```python
resolved: list[Path] = []
for member in document.members:                 # first loop, unchanged
    folder = _member_folder(root, member)       # then manifest and inode checks
    folder_real = folder.resolve()              # the existing :402 call
    normalized = folder_real.as_posix()         # ... existing alias check ...
    resolved.append(folder_real)
index_of = {path: index for index, path in enumerate(resolved)}
best = None
for inner_index, inner_path in enumerate(resolved):
    if best is not None and best[0] == 0:
        break                                  # index 0 is minimal
    for parent in inner_path.parents:
        outer_index = index_of.get(parent)
        if outer_index is not None and outer_index != inner_index:
            if best is None or (outer_index, inner_index) < best:
                best = (outer_index, inner_index)
if best is not None:
    outer = document.members[best[0]]
    raise WorkspaceError(f"member {document.members[best[1]].id!r} is nested inside member {outer.id!r}")
```

No new resolve is added: `folder_real` is the object `:402` already computes,
the alias check runs on `normalized` exactly as delivered, and the total stays
`3N`.

The index uses the same `Path` objects the delivered comparison builds, so a map
hit is the same predicate as `outer_path in inner_path.parents`. The ancestor
walk finds every containing outer, including one inner inside two outers, and
the minimum discards the later outer like the outer-major loop. The `best[0] ==
0` break is optional.

Cost is `O(N * D)` map lookups and ancestor steps, with `D` the resolved path
depth, bounded by the filesystem path length and not by `N`. Resolves per load
are exactly `3N`: `2N` inside `_member_folder` plus `N` at `:402`. There is no
resolve, and no other filesystem access, in the scan; memory is one list and one
dict of `N` entries.

## 4. Equivalence argument

Every refusal and message is unchanged in class and text. The inode and
folder-alias checks (`:397-400`, `:405-406`) still run first, so duplicates are
refused before the index is built. The equal-path guard is kept by
`outer_index == inner_index`: `parents` never contains the path itself, and the
test preserves the delivered `inner_path != outer_path` clause. A root member
has no parents, so it is never an inner, but it is a parent of every other
member and is selected as outer where the delivered loop selects it.

Case handling is unchanged: the alias check keeps its `casefold`, and the
containment comparison keeps raw resolved `Path` equality and hashing. On a
case-insensitive filesystem a case-only alias is refused by the existing alias
check before the index is built. On a case-sensitive filesystem, this host
included, a case-only alias loads two distinct folders, and the fixture matched
there. The optional test in section 6 is skipped where the filesystem is
case-sensitive, so the casefold refusal itself was not exercised on this host.
The two forms could disagree only on a character with equal `.lower()` and
different `.casefold()`, and none exists among the 1,114,112 code points.
Duplicates that would collide in the index cannot reach it.

The only behavioural difference is that a folder changed between the first loop
and the scan is observed once instead of repeatedly. The delivered second
resolve at `:411` and `:415` was already unprotected and could surface a raw
`OSError` rather than a `WorkspaceError`. Removing that second observation
cannot add a first one; the component `lstat` walk and the `O_NOFOLLOW` manifest
read still run.

Equivalence was measured over 27 adversarial fixtures: hardlink and folder
duplicates, symlink and `..` aliases inside and outside the root, case aliases,
direct and deep nesting, several independent violations, a member inside two
members, root members in both declaration orders, missing folders, files used
as folders, symlink loops and manifest symlinks. All 27 matched on exception
class, exact text and member ids.

## 5. What stays identical

The insertion order of `loaded`, and therefore of the loaded member list. Both
call sites, `load_workspace` (`:438`) and `apply_patch` (`:830`). `MAX_MEMBERS`
and every other cap. No schema, document format, CLI flag, exit code or output
change.

## 6. Verification plan

Tests added to `tests/test_workspace.py` beside the cases at `:101`, `:112` and
`:125`:

1. The earliest declared outer wins: `x`, `y`, `y/z`, `x/z` reports `m3` inside
   `m0`, not `y/z` inside `y`.
2. A member inside two members names the earlier outer: `a/b/c`, `a/b`, `a`
   reports `m2` inside `m1`.
3. A root member contains every other member, in both declaration orders.
4. Two members at the same folder with distinct manifests, the only fixture that
   reaches the folder-alias refusal without the inode refusal first.
5. A trailing-slash alias does not evade the folder check.
6. A bounded resolve-count test over flat workspaces of 20 and 40 members,
   asserting linear growth such as `count(40) <= count(20) + 3 * 20 + 2`, not a
   fixed constant, so it survives a change to `_member_folder`.
7. An optional case-insensitive test, skipped when `_is_case_insensitive()` is false.

Mutation probes that must each kill a test: remove the containment check,
reverse the pair selection, drop the alias casefold, drop the inode check.

Then run the focused workspace tests, the full default suite on CPython 3.12,
the 3.10 minimum-dependency suite, the scale suite's V3-load against its
existing 240 s bound, the opt-in 10,000-member V3-load-cap, and Windows and
macOS CI. The 240 s bound has a large measured margin at 2,000 members on the
measurement host and will be confirmed with the repository's own child harness,
not a standalone timing. Every number written into `docs/scale-measurement.md`
must come from that harness at delivery: the page measures a fresh child and a
delta over a reset `VmHWM`, a different method from the wall times in section 1.

## 7. Risks and open questions

- **Resolve race.** Reusing the first observation removes a second observation
  of the same path, so a folder swapped between the loops no longer produces a
  second raw `OSError`. The security boundary is unchanged: the component
  `lstat` walk and the manifest's `O_NOFOLLOW` walk still refuse a folder that
  changes after its checks. No mitigation is warranted; one would reintroduce a
  per-member resolve.
- **Case-insensitive filesystems.** Not measured on this host. On such a
  filesystem a case-only alias is refused by the existing alias check before the
  index is built; on this case-sensitive host the fixture loaded two distinct
  folders and matched. The optional test is skipped where the filesystem is
  case-sensitive, so the casefold refusal was not exercised here.
- **Windows path semantics.** `Path.parents` includes the drive root and
  `Path.resolve()` canonicalises existing components, so the index keys are the
  delivered objects. Not measured here; Windows CI covers it.
- **`discover()`** keeps its own quadratic loop at `:592-600`, out of scope.
- **The `best[0] == 0` shortcut.** An optimisation with both paths exercised; a
  version without it is equally correct.
- **Memory.** One list and one dict of `N` resolved paths, under 2 MB at 10,000
  members. The per-member manifest read dominates the remaining load time.

## 8. Documentation and delivery

`docs/scale-measurement.md` needs its V3-load row and its F-S1 bullet rewritten
from harness measurements at delivery: the linear scan, the before and after
numbers, the new margin to 240 s, and the statement that 10,000 remains
arithmetic unless the opt-in vector is run. The V3-load-cap and coverage rows are
filled once the opt-in run is recorded. `docs/qualification.md` counts move only
after a fresh green CI run. No budget changes in this slice. Delivery is one
documentation PR, then one implementation PR, then the gate record.

## 9. Non-goals

The nesting loop in `discover()` (`:592-600`). The per-member `root.resolve()`
inside `_member_folder` (`:348`). Any timeout, operation deadline or CI budget
change, any schema, format, flag, version or release change, and any new public
behaviour, refusal or message.
