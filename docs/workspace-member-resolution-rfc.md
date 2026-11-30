# Workspace member resolution: bounded containment scan

Status: DESIGN PROPOSAL, v3. Nothing is implemented by this document. It is
based on source review of `main` at `2fe49ad14b7b034d5894a948757ec1045741eb80`.

## 0. Changes in this version

v3 replaces the v2 single pre-pass with a two-phase scan. The first phase
resolves member 0 and checks it against every later member in declaration order,
which reproduces the delivered resolve and refusal order, including a resolve
failure in a later member and an outer-0 nesting refusal. The second phase uses
the resolved map for outers at index at least 1. The count stays `4N` inside
`_resolve_members` (`6N` through `load_workspace` on Windows), and the v3
prototype is measured at 2,000 and 10,000 members. v3 also replaces the Windows
drive fixture with one that works on Python 3.10 through 3.14, corrects the
root-member claim, fixes the CI run identifier and the test expectations, and
states which scale outcomes were measured with v2.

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
46436417313. This host needs 90.151 s at 2,000 members, so a runner 2.7x slower
crosses the bound.

The delivered 10,000 runtime is arithmetic, not a measured run. Extrapolating 4x per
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
root. A root member is normally an outer of every other member, but it can be an
inner: a Windows drive-prefixed member such as `<drive>:/base` can load through
the alias-check spelling at a folder inside the root while its scan spelling
resolves to a key that is a parent of the workspace root. Both the delivered and
v3 scans then refuse the root member as nested inside that member. The validator
gap for drive-prefixed components is pre-existing and out of scope. A non-strict
`Path.resolve()` can also raise `RuntimeError` on a symlink loop in 3.12, not
only `OSError`; the delivered `:411` and `:415` calls are unprotected in that
respect.

## 3. Proposed algorithm

The change is confined to `_resolve_members`. The first loop keeps its order and
every refusal. The nesting scan becomes two phases: resolve and check the outer
declared first in declaration order, then use the resolved map for outers at
index at least 1:

```python
members = document.members
resolved: list[Path] = []
if members:
    resolved.append((root / members[0].path).resolve())
    for index in range(1, len(members)):
        path = (root / members[index].path).resolve()
        resolved.append(path)
        if path != resolved[0] and resolved[0] in path.parents:
            raise WorkspaceError(
                f"member {members[index].id!r} is nested inside member {members[0].id!r}"
            )
index_of: dict[Path, int] = {}
for index, path in enumerate(resolved):
    index_of.setdefault(path, index)
best = None
for inner_index, inner_path in enumerate(resolved):
    for parent in inner_path.parents:
        outer_index = index_of.get(parent)
        if outer_index is not None and outer_index != inner_index and outer_index > 0:
            if best is None or (outer_index, inner_index) < best:
                best = (outer_index, inner_index)
if best is not None:
    raise WorkspaceError(
        f"member {members[best[1]].id!r} is nested inside member {members[best[0]].id!r}"
    )
```

The split exists for error precedence. A single pre-pass resolves every member
before any nesting comparison, so a later member whose scan spelling fails to
resolve (a Windows drive-prefixed path on some versions) raises before an
earlier outer-0 nesting refusal that the delivered scan would have reported
first. The delivered scan resolves member 0 and then each inner in declaration
order, checking each against member 0 as soon as it resolves. The outer-0 phase
does exactly that, with the same resolve order and check order, so a resolve
failure and an outer-0 nesting refusal win in the same sequence as delivered. If
no outer-0 violation exists, every member has been resolved, exactly as the
delivered scan resolves every inner during its outer-0 pass, so no later resolve
can introduce a new failure. The map scan then finds the earliest pair with
outer index at least 1, which is the delivered first hit for those outers.

The first loop still completes first, so every duplicate, alias, inode,
outside-root and symlink refusal keeps its precedence and text. The index is
keyed by exactly the paths the delivered scan compares, so a map hit is the same
predicate as `outer_path in inner_path.parents`. The ancestor walk finds every
containing outer, including one inner inside two outers, and the minimum discards
the later outer like the outer-major loop. `setdefault` is first-write-wins: if
two delivered paths compare equal under `Path` equality, the earliest
declaration wins, which is the delivered outer-major first hit. The strict `<`
comparison keeps the earliest inner on a tie. The `outer_index > 0` filter is
explicit; the outer-0 phase has already excluded outer 0.

Cost is `O(N * D)` map lookups and ancestor steps, with `D` the resolved path
depth, bounded by the filesystem path length and not by `N`. `_resolve_members`
performs exactly `4N` resolves: `2N` inside `_member_folder`, `N` at `:402`, and
`N` in the scan, member 0 plus each later member. Measured with a counting
wrapper, that is 2,000 at 500 members and 8,000 at 2,000. `load_workspace`
performs `6N` on Windows, adding the `2N` protected-path fallback resolves, so
12,000 at 2,000 members.

The v3 prototype was re-measured at 2,000 and 10,000 members with the two-phase
scan in place, one process per run, `perf_counter` around a `load_workspace`
mirror over the same fixture builder the scale vectors use:

| Members | Wall (s) | Outer-0 pass (s) | Map scan (s) | Resolves (`4N`) |
| --- | --- | --- | --- | --- |
| 2,000 | 0.224 (0.22 to 0.25 across runs) | 0.048 | 0.025 | 8,000 |
| 10,000 | 1.256 (1.26 to 1.47 across runs) | 0.276 | 0.127 | 40,000 |

The outer-0 pass costs one extra ancestry check per member relative to a pure
resolve pre-pass. The resolve counts are exact `4N`; the 10,000 entry was
measured with a counting wrapper, not extrapolated. Memory is one list and one
dict of `N` delivered paths; an isolated probe retained about 5 MB for 10,000
keys and the index.

## 4. Equivalence argument

Every refusal and message is unchanged in class and text. The two-phase scan
runs after the first loop, so the inode and folder-alias checks (`:397-400`,
`:405-406`) still run first, and duplicates are refused before the index is
built. The outer-0 phase resolves member 0 and each later member in declaration
order, checking each against member 0 as it resolves; that is the delivered
outer-0 pass, including its resolve and refusal order. The map phase covers
outers at index at least 1. The delivered equal-path clause `inner_path !=
outer_path` corresponds to `outer_index != inner_index`, but the operative guard
is that `parents` never contains the path itself, so `outer_index != inner_index`
is unreachable for distinct parent lists. A root member is
not always an outer: with a Windows drive-prefixed member whose scan key is a
parent of the workspace root, the root member is an inner, and the v3 algorithm
refuses it exactly as the delivered scan does. Where the delivered loop selects
the root member as an outer, the v3 scan selects it too.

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

A folder changed between the outer-0 pass and the map scan can add or remove a
nesting refusal relative to the delivered per-pair observations. The security
boundary is unchanged: `read_member_manifest` re-walks every component with
`O_NOFOLLOW`, and on Windows the protected path fallback applies.

Equivalence was measured over 27 outcomes: 25 adversarial fixtures in one
matrix, plus a 2,000-member flat workspace and a 1,000-member nested workspace
at scale. The fixtures cover hardlink and folder duplicates, symlink and `..`
aliases inside and outside the root, case aliases, direct and deep nesting,
several independent violations, a member inside two members, root members in
both declaration orders, missing folders, files used as folders, symlink loops
and manifest symlinks. The 25-fixture matrix was rerun with the v3 scan and
matched 25 of 25. The two scale outcomes had been measured with v2; they were
re-measured with v3 and matched as well, which is expected because the POSIX
resolves are identical. All 27 outcomes matched on exception class, exact text
and member ids. Three error-precedence cases were then added: a later resolve
failure after an outer-0 nesting refusal, a later resolve failure with no
outer-0 violation, and a later resolve failure before a late-outer refusal. The
v3 scan matched the delivered outcome in all three. The v2 single pre-pass
matched two of three: it raised the later resolve failure instead of the
outer-0 nesting refusal in the first case.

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
   reports `m0` inside `m1`. A scan that records only each inner's nearest
   containing member and then selects the minimum pair reports `m2` inside `m1`
   and fails.
4. The scan does not stop at the nearest ancestor: `a`, `a/b/c`, `a/b` reports
   `m1` inside `m0`. A scan that stops at the nearest ancestor and raises on that
   hit reports `m1` inside `m2` and fails.
5. The earliest inner wins for a shared outer: `a/c`, `a/b`, `a` reports `m0`
   inside `m2`. This pins the minimum pair over declaration order. A scan that
   selects the maximum pair, swaps the pair order, or raises on the first hit in
   path order reports a different pair and fails. The strict `<` versus `<=`
   comparison cannot be observed here, because candidate pairs are distinct and
   the inner index increases across the outer-major walk.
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
   asserts `count(10) == 40` (the exact `4N`), `count(10) < 100`,
   `count(40) <= 2 * count(20) + 4` and `count(20) < 20 * 20`. The v3 function
   makes exactly `4N`: 40, 80 and 160. The delivered function makes `N^2 + 3N`:
   130 at 10, 460 at 20 and 1,720 at 40, so it fails all three assertions. A
   `load_workspace` variant sees `4N` on POSIX and `6N` on
   Windows (60, 120 and 240); the same bound accepts both, because
   `240 <= 2 * 120 + 4`.
10. A case-only alias is refused when the alias check is active. The test
    attempts folders `a` and `A` with distinct manifests `one.json` and
    `two.json`, and skips with a reason if the host is case-insensitive: the
    second folder cannot be created, or both spellings reach one entry by
    `os.path.samefile`. On a case-sensitive host it monkeypatches
    `_is_case_insensitive` to return true and asserts `members 'm0' and 'm1'
    resolve to the same folder`. Dropping the alias casefold makes both members
    load, so the test fails. The host's own `_is_case_insensitive()` is not
    assumed; macOS can be case-insensitive while returning false.
11. Windows drive-prefixed spelling, skipped with a reason on non-Windows and
    not run here. The root contains `probe_a` and `probe_a/y`, each with a
    manifest, and the manifest names are distinct so the inode check does not
    fire. Members are `<drive>:/probe_a` and `probe_a/y`, where `<drive>` is the
    root's drive letter (shown as `C:` for a `C:` root). No working-directory
    change is used. On Python 3.10, 3.12, 3.13 and 3.14,
    `root.joinpath(*PurePosixPath("<drive>:/probe_a").parts)` reaches
    `root/probe_a`, which exists, so `_member_folder` loads it. `joinpath` is
    lexical and does not consult the working directory: the same-drive join rule
    keeps the root's path, and the scan spelling stays absolute. The delivered
    scan and the v3 outer-0 phase resolve `(root / "<drive>:/probe_a")` to
    `<drive>:/probe_a`, which is not an ancestor of `root/probe_a/y`, so both
    members load. A scan that reused the alias-check resolve would see
    `root/probe_a` and refuse, so the fixture pins the delivered expression. The
    member validator currently accepts drive-prefixed components; that
    pre-existing gap is out of scope.
12. Windows equality collision, skipped with a reason on every platform. The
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
macOS CI. The v3 prototype measures 0.224 s at 2,000 members on this host by the
method in section 3, so the 240 s bound is expected to pass with a wide margin;
it will be confirmed with the repository's own child harness, not a standalone
timing. Every number written into `docs/scale-measurement.md` must come from
that harness at delivery: the page measures a fresh child and a delta over a
reset `VmHWM`, a different method from the wall times in section 1.

## 7. Risks and open questions

- **Resolve race.** A swap between the outer-0 pass and the map scan can add or
  remove a nesting refusal relative to the delivered per-pair observations. The
  security boundary is unchanged: `read_member_manifest` re-walks every component
  with `O_NOFOLLOW`, and on Windows the protected path fallback applies. No
  mitigation is warranted; one would reintroduce a per-pair resolve.
- **Case-insensitive filesystems.** `_is_case_insensitive()` is false on macOS
  even where APFS is case-insensitive, so the alias check does not refuse a
  case-only alias there. On POSIX a `Path` equality collision still needs
  byte-identical resolved paths, and on Windows lower-equality implies casefold
  equality. A real case-insensitive POSIX volume is not measured.
- **Windows path semantics.** The scan resolves the delivered expression, so
  drive-prefixed components behave exactly as in the delivered scan. The Windows
  fixture in section 6 covers the difference from the alias-check path. Not
  measured on Windows here; Windows CI covers it. The validator gap for
  drive-prefixed components is pre-existing and out of scope.
- **`discover()`** keeps its own quadratic loop at `:592-600`, out of scope.
- **Memory.** One list and one dict of `N` delivered paths, about 5 MB for
  10,000 keys and the index in an isolated probe. The per-member manifest read
  dominates the remaining load time.
- **The 240 s margin.** Expected, not measured as a design result. The evidence
  is the prototype above and its method; the implementation must carry a fresh
  harness measurement.

## 8. Documentation and delivery

`docs/scale-measurement.md` needs its V3-load row and its F-S1 bullet rewritten
from harness measurements at delivery: the linear scan, the before and after
numbers, the new margin to 240 s, and the statement that the delivered 10,000
runtime remains arithmetic unless the opt-in vector is run. The V3-load-cap and
coverage rows are filled once the opt-in run is recorded. `docs/qualification.md` counts move only
after a fresh green CI run. No budget changes in this slice. Delivery is one
documentation PR, then one implementation PR.

## 9. Non-goals

The nesting loop in `discover()` (`:592-600`). The per-member `root.resolve()`
inside `_member_folder` (`:348`). Any timeout, operation deadline or CI budget
change, any schema, format, flag, version or release change, and any new public
behaviour, refusal or message.
