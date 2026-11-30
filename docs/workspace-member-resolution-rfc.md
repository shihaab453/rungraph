# Workspace member resolution: bounded containment scan

Status: DESIGN PROPOSAL, v2. Nothing is implemented by this document. It is
based on source review of `main` at `2fe49ad14b7b034d5894a948757ec1045741eb80`.

## 0. Changes in this version

v2 replaces the v1 scan's reuse of the alias-check resolve with a pre-pass that
resolves the delivered expression once per member, after the first loop. It
corrects the resolve arithmetic to `N^2` for the delivered scan and `4N` inside
`_resolve_members` (`6N` through `load_workspace` on Windows) for the fix. It
states the Windows equality mechanism, specifies nesting and count fixtures with
their delivered outcomes, and records v2 prototype timings. On POSIX the v2
pre-pass and the v1 alias-check list resolve identically for every accepted
spelling; on Windows they do not, which is why the scan now uses the delivered
expression.

## 1. Problem and measured evidence

`_resolve_members` (`src/runevidence/workspace.py:387-418`) compares every
ordered pair of members to refuse a member nested inside another. The outer path
is resolved once per outer iteration at `:411` and the inner path once per
ordered pair at `:415`, so the scan performs `N + N(N-1) = N^2` resolves; at the
10,000-member cap (`MAX_MEMBERS`, `:30`) that is about 100,000,000 ordered pairs
and 100,000,000 scan resolves.

Measured with the delivered `load_workspace` on one Linux host (Ubuntu 24.04,
4 vCPU, CPython 3.12):

| Members | Wall (s) | Nested scan share | Delivered scan resolves (`N^2`) |
| --- | --- | --- | --- |
| 500 | 5.721 | 99.4% | 250,000 |
| 1,000 | 22.879 | 99.6% | 1,000,000 |
| 2,000 | 90.151 | 99.8% | 4,000,000 |

At 2,000 members the nesting scan is 93.820 s of a 93.984 s instrumented load.
Inside it, `resolve()` costs 49.205 s (52.4%) and the ancestry comparisons cost
44.121 s (46.9%). The comparison needs no filesystem access: `_PathParents` is
a `Sequence`, so `outer_path in inner_path.parents` builds one `Path` per
ancestor per pair. The 4,000,000 scan resolves are 2,000 outer plus 3,998,000
inner. The instrumented phase recorded 4,002,000 because it also counts the
2,000 alias-check calls at `:402`.

Across the whole function the delivered `_resolve_members` performs `N^2 + 3N`
resolves: `2N` inside `_member_folder`, `N` at `:402`, and `N^2` in the scan.
At 2,000 that is 4,006,000. `load_workspace` performs the same `N^2 + 3N` on
POSIX. On Windows, `_DIR_FD` is false
(`src/runevidence/checks/files.py:317-328`), and the protected path fallback
resolves the root and the path per member, adding `2N`, so the delivered
`load_workspace` performs `N^2 + 5N` there.

`docs/scale-measurement.md` records the same shape at 4.9 s, 19.4 s and 78.3 s
for 500, 1,000 and 2,000 members, about 4x per doubling. The advisory scale job
fails on `test_v3_load` at its 240 s operation deadline in runs 46452746550 and
46436437313. This host needs 90.151 s at 2,000 members, so a runner 2.7x slower
crosses the bound.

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
`str(self).lower()` on the Windows flavour. That is not `ntpath.normcase`.
This is not the casefolded `as_posix()` form at `:402-406`,
and the two must not be merged. For the same spelling, `casefold(lower(s)) ==
casefold(s)`, so a lower-equality collision implies a casefold collision; this
is a lemma about strings, including the Final_Sigma context, not a per-code-point
proof.

`_member_folder` (`:342-372`) already resolves strictly on every load: it
refuses a missing folder, a regular file and a symlink loop (`:345-346`); it
resolves the root and the folder under one `OSError` guard (`:347-351`); it
refuses a folder outside the root (`:352-355`), catching a symlink component
pointing outside; and its `os.lstat` walk refuses any symlinked declared
component (`:358-370`), including a link to a sibling inside the root.

The nesting loop resolves `(root / member.path)` again for every outer and every
pair and discards the results. On POSIX, every accepted spelling gives the same
path from `root.joinpath(*PurePosixPath(member.path).parts).resolve()` at `:402`
and `(root / member.path).resolve()` at `:411` and `:415`, measured for `a`,
`a/`, `a//b`, `a/./b`, `./a`, `.`, `a/b/`, `a/././b` and `a/b//`. That identity
does not hold for every accepted spelling on Windows: a drive-prefixed component
such as `C:/a` or `a/C:b` is parsed differently by `joinpath(*parts)` and by the
single `(root / member.path)` string. The scan therefore uses the delivered
expression, not the alias-check path. A member with path `"."` loads at the
root; the root has filesystem parents, but no member can resolve outside the
root, so no member key can be a parent of the root. A non-strict
`Path.resolve()` can also raise `RuntimeError` on a symlink loop in 3.12, not
only `OSError`; the delivered `:411` and `:415` calls are unprotected in that
respect.

## 3. Proposed algorithm

The change is confined to `_resolve_members`. The first loop keeps its order and
every refusal. After it completes, one pre-pass hoists the delivered expression
once per member, in declaration order, and the pair scan becomes one index and
one ancestor walk per member:

```python
resolved = [(root / member.path).resolve() for member in document.members]
index_of: dict[Path, int] = {}
for index, path in enumerate(resolved):
    index_of.setdefault(path, index)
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
    raise WorkspaceError(f"member {document.members[best[1]].id!r} is nested inside member {document.members[best[0]].id!r}")
```

The pre-pass runs after the first loop, so every duplicate, alias, inode,
outside-root and symlink refusal still fires first, with the same text. The
index is keyed by exactly the paths the delivered scan compares, so a map hit is
the same predicate as `outer_path in inner_path.parents`. The ancestor walk
finds every containing outer, including one inner inside two outers, and the
minimum discards the later outer like the outer-major loop. The strict `<`
comparison keeps the earliest inner on a tie. `setdefault` is first-write-wins:
if two delivered paths compare equal under `Path` equality, the earliest
declaration wins, which is the delivered outer-major first hit. The `best[0] ==
0` break is optional.

Cost is `O(N * D)` map lookups and ancestor steps, with `D` the resolved path
depth, bounded by the filesystem path length and not by `N`. `_resolve_members`
performs exactly `4N` resolves: `2N` inside `_member_folder`, `N` at `:402`, and
`N` in the pre-pass. Measured with a counting wrapper, that is 2,000 at 500
members and 8,000 at 2,000. `load_workspace` performs `6N` on Windows, adding
the `2N` protected-path fallback resolves, so 12,000 at 2,000 members.

The v2 prototype was re-measured at 2,000 and 10,000 members with the pre-pass
in place, one process per run, `perf_counter` around a `load_workspace` mirror
over the same fixture builder the scale vectors use:

| Members | Wall (s) | Pre-pass (s) | Ancestor walk (s) | Resolves (`4N`) |
| --- | --- | --- | --- | --- |
| 2,000 | 0.195 | 0.027 | 0.024 | 8,000 |
| 10,000 | 1.069 (1.03 to 1.07 across runs) | 0.148 | 0.120 | 40,000 |

The pre-pass costs one extra resolve per member relative to a scan that reuses
the alias-check list. The resolve counts are exact `4N`; the 10,000 entry is
arithmetic from the measured 4N, not a separate count. Memory is one list and
one dict of `N` delivered paths; an isolated probe retained about 5 MB for
10,000 keys and the index.

## 4. Equivalence argument

Every refusal and message is unchanged in class and text. The pre-pass runs
after the first loop, so the inode and folder-alias checks (`:397-400`,
`:405-406`) still run first, and duplicates are refused before the index is
built. The equal-path guard is kept by `outer_index == inner_index`: `parents`
never contains the path itself, and the test preserves the delivered
`inner_path != outer_path` clause. A root member has no member key among its
filesystem parents, so it is never an inner, but it is a parent of every other
member and is selected as outer where the delivered loop selects it.

Case handling is unchanged: the alias check keeps its `casefold`, and the
containment comparison keeps raw resolved `Path` equality and hashing.
`_is_case_insensitive()` checks `os.path.normcase`, which is true on Windows and
false on macOS, so a case-only alias on a case-insensitive APFS volume is not
refused by the alias check. The equivalence conclusion still holds because on
POSIX a `Path` equality collision requires byte-identical resolved paths, and on
Windows lower-equality implies casefold equality by the lemma in section 2. The
scan uses the delivered spelling, which can differ from the alias-check spelling
on Windows, so `setdefault` remains the conservative earliest-wins rule. For the
same spelling, the casefold alias check is therefore at least as strict as the
lower-equality test. No per-code-point proof is claimed.

A folder changed between the pre-pass and the scan can add or remove a nesting
refusal relative to the delivered per-pair observations. The security boundary
is unchanged: `read_member_manifest` re-walks every component with `O_NOFOLLOW`,
and on Windows the protected path fallback applies.

Equivalence was measured over 27 outcomes: 25 adversarial fixtures in one
matrix, plus a 2,000-member flat workspace and a 1,000-member nested workspace
at scale. The fixtures cover hardlink and folder duplicates, symlink and `..`
aliases inside and outside the root, case aliases, direct and deep nesting,
several independent violations, a member inside two members, root members in
both declaration orders, missing folders, files used as folders, symlink loops
and manifest symlinks. The 25-fixture matrix was rerun with the v2 pre-pass and
matched 25 of 25. On POSIX the first-loop list and the pre-pass resolve
identically for every accepted spelling in the matrix, so the two scale outcomes
carry as well. All 27 outcomes matched on exception class, exact text and member
ids.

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
2. A member nested in two members names the earlier outer: `a/b/c`, `a/b`, `a`
   reports `m0` inside `m1`. The inner is declared first and the earlier outer is
   its immediate parent.
3. The same rule with the immediate parent declared last: `a/b/c`, `a`, `a/b`
   reports `m0` inside `m1`. An implementation that breaks at the nearest
   ancestor reports `m0` inside `m2` and fails.
4. The scan does not stop at the nearest ancestor: `a`, `a/b/c`, `a/b` reports
   `m1` inside `m0`. An implementation that stops at the nearest ancestor
   reports `m2` inside `m0` and fails.
5. The earliest inner wins on a tie: `a/c`, `a/b`, `a` reports `m0` inside `m2`.
   This pins inner declaration order and the strict comparison on ties.
6. A root member contains every other member, in both declaration orders: `.`,
   `x` reports `m1` inside `m0`; `x`, `.` reports `m0` inside `m1`; `.` alone
   loads.
7. Two members at the same folder with distinct manifests are refused with the
   folder text, for example `a` with `one.json` and `a` with `two.json`. This is
   one fixture class that reaches the folder-alias refusal before the scan, not
   the only one.
8. A trailing slash does not evade the scan: outer `a/` and inner `a/b` reports
   `m1` inside `m0`. If a folder-alias test is kept, it uses distinct manifest
   names and asserts the folder text.
9. A bounded resolve count. The test calls `_resolve_members` directly on flat
   workspaces of 10, 20 and 40 members, wraps `Path.resolve` with a counter, and
   asserts `count(40) <= 2 * count(20) + 4` together with `count(20) < 20 * 20`.
   The v2 function makes exactly `4N`: 40, 80 and 160. The delivered function
   makes `N^2 + 3N`: 460 at 20 and 1,720 at 40, so it fails both. A
   `load_workspace` variant sees `4N` on POSIX and `6N` on Windows (60, 120 and
   240); the same bound accepts both, because `240 <= 2 * 120 + 4`.
10. A case-only alias is refused when the alias check is active. The test
    monkeypatches `_is_case_insensitive` to return true, uses folders `a` and
    `A` with manifests `one.json` and `two.json` on a case-sensitive POSIX host,
    and asserts `members 'm0' and 'm1' resolve to the same folder`. Dropping the
    alias casefold makes both members load, so the test fails. A real
    case-insensitive POSIX volume is not measured.
11. Windows drive-prefixed spelling, skipped with a reason on non-Windows. The
    root contains `x/b` and `x/b/y`, each with a manifest. Members are
    `x/<drive>:b` and `x/b/y`, where `<drive>` is the root's drive letter (shown
    as `C:` for a `C:` root), with distinct manifest names so the inode check
    does not fire. The fixture changes the working directory to `root/x` so the
    drive-relative folder is deterministic. `_member_folder` parses the first
    member into `x` and `<drive>:b`; `joinpath` resets at the drive, so the
    folder it checks is `b` under the working directory, which is `x/b`, and it
    loads. The delivered scan and the v2 pre-pass resolve the delivered string
    `(root / 'x/<drive>:b')` literally as `x\<drive>:b`, so neither sees `x/b`
    as a member key and both members load. The test asserts that acceptance,
    which pins the delivered expression and fails if the scan reuses the
    alias-check resolve. The member validator currently accepts drive-prefixed
    components; that pre-existing gap is out of scope.
12. Windows equality collision, skipped with a reason on non-Windows. The
    intended fixture was members `İ`, `i` and `İ/sub` in folders named
    accordingly on NTFS, asserting `m2` inside `m0` to pin `setdefault`
    first-write-wins. The fixture cannot produce the intended collision:
    `'İ'.lower()` is `'i̇'`, not `'i'`, and the lemma in section 2 makes a
    lower-equal, casefold-different pair impossible. The test is recorded as
    skipped with that reason and was not run. `setdefault` is argued, not pinned
    by a built fixture.

Mutation probes that must each kill a test: remove the containment check, stop
at the nearest ancestor, reverse the pair selection, drop the alias casefold,
drop the inode check.

Then run the focused workspace tests, the full default suite on CPython 3.12,
the 3.10 minimum-dependency suite, the scale suite's V3-load against its
existing 240 s bound, the opt-in 10,000-member V3-load-cap, and Windows and
macOS CI. The v2 prototype measures 0.195 s at 2,000 members on this host by the
method in section 3, so the 240 s bound is expected to pass with a wide margin;
it will be confirmed with the repository's own child harness, not a standalone
timing. Every number written into `docs/scale-measurement.md` must come from
that harness at delivery: the page measures a fresh child and a delta over a
reset `VmHWM`, a different method from the wall times in section 1.

## 7. Risks and open questions

- **Resolve race.** A swap between the pre-pass and the scan can add or remove a
  nesting refusal relative to the delivered per-pair observations. The security
  boundary is unchanged: `read_member_manifest` re-walks every component with
  `O_NOFOLLOW`, and on Windows the protected path fallback applies. No
  mitigation is warranted; one would reintroduce a per-pair resolve.
- **Case-insensitive filesystems.** `_is_case_insensitive()` is false on macOS
  even where APFS is case-insensitive, so the alias check does not refuse a
  case-only alias there. On POSIX a `Path` equality collision still needs
  byte-identical resolved paths, and on Windows lower-equality implies casefold
  equality. A real case-insensitive POSIX volume is not measured.
- **Windows path semantics.** The pre-pass resolves the delivered expression, so
  drive-prefixed components behave exactly as in the delivered scan. The
  Windows fixtures in section 6 cover the difference from the alias-check path.
  Not measured on Windows here; Windows CI covers it. The validator gap for
  drive-prefixed components is pre-existing and out of scope.
- **`discover()`** keeps its own quadratic loop at `:592-600`, out of scope.
- **The `best[0] == 0` shortcut.** An optimisation with both paths exercised; a
  version without it is equally correct.
- **Memory.** One list and one dict of `N` delivered paths, about 5 MB for
  10,000 keys and the index in an isolated probe. The per-member manifest read
  dominates the remaining load time.
- **The 240 s margin.** Expected, not measured as a design result. The evidence
  is the prototype above and its method; the implementation must carry a fresh
  harness measurement.

## 8. Documentation and delivery

`docs/scale-measurement.md` needs its V3-load row and its F-S1 bullet rewritten
from harness measurements at delivery: the linear scan, the before and after
numbers, the new margin to 240 s, and the statement that 10,000 remains
arithmetic unless the opt-in vector is run. The V3-load-cap and coverage rows are
filled once the opt-in run is recorded. `docs/qualification.md` counts move only
after a fresh green CI run. No budget changes in this slice. Delivery is one
documentation PR, then one implementation PR.

## 9. Non-goals

The nesting loop in `discover()` (`:592-600`). The per-member `root.resolve()`
inside `_member_folder` (`:348`). Any timeout, operation deadline or CI budget
change, any schema, format, flag, version or release change, and any new public
behaviour, refusal or message.
