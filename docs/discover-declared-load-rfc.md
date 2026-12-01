# Discover declared-manifest load (design RFC): direction R

Status: design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at `11432aae12882ccb180493e77601bd75a656127b` (`11432aa`). It changes no source, test, schema, cache, export, flag, writer, release or authority.

Direction: R, chosen unanimously by the direction panel on 2026-12-01. The private record is `progress/UPSTREAM-RESIDUAL-DIRECTION-DECISION.md` (166 lines, dated against `11432aa`). It authorizes no design or code; this document is the design and the full three-seat gate comes next.

Scope of this document: the successor design for R and nothing else. R is a measured reduction of one duplicated load, not a bound. It adds no cap, refusal, text, exit code, field, flag, schema, cache, export, writer, release or authority change, and no public API.

## 1. Summary and scope

### 1.1 The problem

`discover` at `src/runevidence/workspace.py:1158` calls `load_workspace(root)` at `:1168` and keeps only `.document`. It discards the rest of the `LoadedWorkspace` on the same line. `load_workspace` has already read and parsed every declared member manifest into `item.manifest` in its loop at `:461-467`, and `discover` then reads each declared manifest again itself at `:1207-1218` through `load_manifest`.

So a declared workspace pays, for every declared member manifest:

1. one protected descriptor read through `read_member_manifest` (`:286`, walk at `:300`), one parse through `parse_manifest_source` (`src/runevidence/manifest.py:406`), and one retained `Manifest` model plus digest on a live `LoadedMember` (`:463-465`), all inside `load_workspace`, and
2. one plain read and parse through `load_manifest` (`src/runevidence/manifest.py:373`, read at `:400`), which is the read whose result `discover` actually uses.

The first read is retained for the whole load: every `LoadedMember` in the mapping holds its manifest model until `load_workspace` returns, and `discover` throws all of it away at `:1168`. The second read is transient, one manifest at a time.

### 1.2 The measured consequence, labelled directional

The direction record records a legal 62 KB workspace document that declares 1,000 members, each with a valid 59 KB manifest, at about 1.4 GiB in `discover`, and `discover` exits 0 on that shape. The figure is **directional only**. The decision record section 4 records that the three seats' scratch fixtures and scratch numbers disagreed, with examples including 1,467.62 and 1,402.72 MiB on the heavy shape. No scratch number from either direction round is evidence of record, and nothing in this document is a measurement. The final implementation must produce the real numbers on the final code with one canonical fixture set (section 7).

### 1.3 Scope

- Routes in scope: `discover` (text and `--json`), `--check`, and `init` including `init --dry-run` and `init --force`, all of which go through `discover` (`src/runevidence/rungraph_cli.py:77` and `:129`).
- Change in scope: `discover` stops calling the full `load_workspace` at `:1168` and calls one private core that does not load member manifests. `load_workspace` keeps its signature, its `LoadedWorkspace` shape, its exception mapping and its member manifest loop.
- R is a measured reduction of one phase: the declared member manifest read, parse and retention inside `load_workspace`, on the `discover` call only. It is not a bound and not a cap.

### 1.4 Non-goals

No new cap, refusal, refusal text, exit code, JSON field, flag, schema, cache, export, writer, release or authority change. No public API and no second public loader entry point. No `manifests=False` parameter. No global 300 MiB claim and no `U <= 100 MiB` claim: R does not restore a whole-process bound. No change to `P7`, to `PEAK_BUDGET_MB = 300.0` (`tests/test_scale_memory.py:33`), to the 2.5x input bound (`:34`), to `NESTING_BUDGET_MB = 200.0` (`src/runevidence/workspace.py:504`) or to `CONSTRUCTION_LIMIT_BYTES = 144_004_437` (`:511`). No new dependency.

## 2. Why not a declared-component cap

A declared-component preflight cap (direction B in the memo) is not this design and is not re-litigated here. Two facts from the record are enough to explain the divergence:

- The delivered RFC already labels the deep declared shape accepted. `docs/discover-preflight-budget-rfc.md:332` is the row `POSIX deep declared, accepted`, with outcome `unenforced; residual outside`. A `K` cap near 1,000,000 declared components would newly refuse that exact shape, so a successor cannot both inherit the row and add the cap.
- A `K`-only charge cannot see the cost R removes. It counts path parts, so it misses the document decode and validation that run before any check, component width, and above all the retained manifest models at `:461-467` that a small document with small paths still pays.

The full round, including B1 to B5 and why an amended B would be a family of caps rather than one, is in `progress/UPSTREAM-RESIDUAL-DIRECTION-DECISION.md` sections 3 and 6. The direction is final and this document does not reopen it.

## 3. Mechanism

### 3.1 The private core

One new module-private function in `src/runevidence/workspace.py`:

```
def _load_workspace_core(
    target: Path,
) -> tuple[Path, Path, Workspace, dict[str, LoadedMember]]:
    root = target if target.is_dir() else target.parent
    path = root / WORKSPACE_FILENAME if target.is_dir() else target
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise WorkspaceError(f"cannot read {path}: {exc.strerror or exc}") from None
    if len(data) > MAX_WORKSPACE_BYTES:
        raise WorkspaceError(
            f"workspace document is larger than {MAX_WORKSPACE_BYTES} bytes"
        )
    try:
        raw = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_no_constants,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkspaceError(f"workspace document is not valid JSON: {exc}") from None
    try:
        document = Workspace.model_validate(raw)
    except Exception as exc:
        raise WorkspaceError(f"invalid workspace document: {exc}") from None
    loaded = _resolve_members(root, document)
    return root, path, document, loaded
```

It returns a four-tuple, not a dataclass, so no new type is introduced. It is defined immediately above `load_workspace` and is not exported, not documented in either public page and not referenced by any other module.

`load_workspace` becomes the core plus the existing loop, with the same signature, the same return type and the same exception texts:

```
def load_workspace(target: Path) -> LoadedWorkspace:
    root, path, document, loaded = _load_workspace_core(target)
    from .manifest import parse_manifest_source

    for item in loaded.values():
        try:
            source, digest = read_member_manifest(root, item)
            item.manifest = parse_manifest_source(item.manifest_path, source).manifest
            item.manifest_digest = digest
        except (ManifestLoadError, OSError, ValueError) as exc:
            item.error = str(exc)
    return LoadedWorkspace(root=root, path=path, document=document, members=loaded)
```

The loop body, the import position and the three caught families are moved verbatim. `parse_manifest_source` is still imported lazily inside `load_workspace`, after the core returns, so no import order changes.

### 3.2 discover

The only change in `discover` is at `:1166-1172`:

```
    if (root / WORKSPACE_FILENAME).exists():
        try:
            document = _load_workspace_core(root)[2]
            declared = {m.path: m for m in document.members}
        except WorkspaceError as exc:
            result.errors.append(str(exc))
            return result
```

`document` stays bound for the rest of `discover` exactly as today, so retention of the validated model is unchanged. The core returns a four-tuple and `discover` indexes it rather than unpacking it, so nothing holds the tuple once the call expression completes: `root`, `path` and the `members` mapping are free immediately, and the mapping is released before the folder scan. An unpack such as `_, _, document, _ = _load_workspace_core(root)` would bind the mapping to `_` and keep it, together with every `LoadedMember` it holds, alive for the rest of `discover`, which is exactly the retention R exists to remove. The discarded values are the same ones `:1168` discards today through the temporary `LoadedWorkspace`.

### 3.3 What moves and what does not

| Region | Today | After R |
| --- | --- | --- |
| Target handling, `:442-443` | `load_workspace` | `_load_workspace_core`, verbatim, including both `target.is_dir()` calls |
| Document read, `:444-447` | `load_workspace` | core, verbatim |
| `MAX_WORKSPACE_BYTES` check, `:448-449` | `load_workspace` | core, verbatim |
| Decode, duplicate-key parse, non-finite refusal, `:450-453` | `load_workspace` | core, verbatim |
| `Workspace.model_validate` and its wrap, `:454-457` | `load_workspace` | core, verbatim |
| `_resolve_members`, `:458` | `load_workspace` | core, verbatim |
| Member manifest loop and its three caught families, `:459-467` | `load_workspace` | `load_workspace` only, verbatim |
| `LoadedWorkspace` construction, `:468` | `load_workspace` | `load_workspace` only, verbatim |
| The call at `:1168` | `load_workspace(root).document` | `_load_workspace_core(root)[2]` |
| Everything else in `discover`, `:1158-1260` | `discover` | unchanged |

`_resolve_members` itself (`:343-438`) is not edited. `read_member_manifest` (`:286-340`), `_member_folder` (`:343-372`) and `_manifest_path` (`:375-385`) are not edited. `save_workspace` (`:1302`) and `canonical_document` (`:1271`) are not edited.

### 3.4 Forbidden shapes

- A copied body in `discover` that repeats the read, cap, parse, validate and resolve sequence instead of calling the core. Two copies drift, and the drift would show up as a different refusal order on the route that matters most.
- A public `manifests=False` parameter on `load_workspace`, a second public loader, a new public dataclass, or a `document_only` keyword on any existing function. A caller must not be able to ask the shared loader to skip work it promises to do, because every other route expects a fully populated `LoadedWorkspace.members`.
- Making `_load_workspace_core` a public name, adding it to a docstring section of the public pages, or re-exporting it from `runevidence/__init__.py`.

## 4. Behavior preservation

### 4.1 Byte-identical definition

Byte-identical means, against `11432aa`:

- identical stdout bytes, stderr bytes and exit code for `discover`, `discover --json` and `discover --check`;
- identical JSON bytes, including key order, because `_print_json` (`src/runevidence/rungraph_cli.py:60-61`) is untouched;
- identical ordered members and identical ordered errors, including the refusal strings and their positions;
- for `init`, `init --dry-run` and `init --force`, identical payload bytes, identical written `rungraph.json` bytes, identical backup bytes and identical exit codes;
- with one fixed normalization: the fixture root's absolute path is replaced by one fixed token on both sides, because both outputs embed `str(result.root)` (`rungraph_cli.py:101`) and the backup name (`:187`). The normalization is a fixed injective substitution applied after capture, never a broad rewrite.

### 4.2 The refusal order

The core is the same code in the same order, so the order is:

1. Document read: `cannot read {path}: ...`, `:446-447`.
2. Document byte cap: `workspace document is larger than 16777216 bytes`, `:448-449`.
3. JSON decode and parse: `workspace document is not valid JSON: ...`, `:451-453`, including `duplicate JSON key ...` and `non-finite JSON number ...`.
4. Validation: `invalid workspace document: ...`, `:454-457`, including the `MAX_MEMBERS` sentence from `:250-251`.
5. `_resolve_members`, in declaration order: member folder (`:347`), manifest path (`:380`), same manifest inode (`:399-401`), same folder (`:407`), first-declared nesting (`:421-423`), remaining-outer scan (`:435-437`).

Every text is the existing template at the cited line. No text is added, edited or reordered, and no new `WorkspaceError` site is introduced. `discover` still catches `WorkspaceError` at `:1170-1172` and returns with the current member list empty, exactly as today.

### 4.3 discover's own path

These stay exactly as delivered and are not edited by R:

- `_iter_manifest_folders` at `:1174-1177`, including its three caps.
- The declared merge and the `sorted(set(...))` order at `:1179-1185`, including the ignored-folder rule.
- The empty discovery refusal at `:1186-1188`.
- The per-folder loop at `:1191-1218`: sorted folder order, `load_manifest(folder / manifest_name)` at `:1212`, `loads`, `schema_version`, `entry.error`, and the `f"{rel}: {exc}"` error at `:1217`.
- The release of the last `LoadedManifest` before the duplicate pass at `:1219-1221`.
- The duplicate pass at `:1222-1241`, keyed on `(st_dev, st_ino)`.
- Trie construction at `:1245-1250` and the construction refusal.
- `_preflight` at `:1251` and both refusals at `:1252-1256`.
- `Discovery.exit_code` (`:489-491`) and the `--json`/text payload.

### 4.4 init's document

`cmd_init` (`src/runevidence/rungraph_cli.py:129`) builds the member document at `:139-149` from `result.members`: `id`, `path` and `manifest` only, with duplicates omitted. `discover` supplies the same member list after R, so the document, its order, `save_workspace` bytes, the `.bak` copy at `:166-171` and every `init` error are unchanged. `init --force` still writes when members exist, and `init` without `--force` still joins errors with `"; "` at `:133`.

### 4.5 Exception parity for the removed loop

The removed loop catches `ManifestLoadError`, `OSError` and `ValueError` into `item.error` (`:466-467`). `discover` never reads `LoadedMember.error`: the mapping returned by the core is discarded with the indexed temporary, `discover`'s own `entry.error` at `:1216` belongs to `DiscoveredMember`, and no caller receives the core's mapping. Therefore no outward exception, text or exit code can disappear for those three families.

One precision: an exception outside those families, such as `MemoryError` raised while allocating a manifest model, is not caught today and would escape `load_workspace` and then `discover`. After R that allocation does not happen on the `discover` route, so the escape becomes unreachable there. That is a process-level failure with no documented text or exit code, it is not part of the route contract, and no fixture provokes it deterministically. It is recorded here rather than hidden.

### 4.6 Differential proof

The implementation PR must include a differential suite, not only new unit tests. The suite compares the new head against `11432aa` on the same fixtures:

- Preferred live mode: when `RUNEVIDENCE_DIFF_BASE` names a checkout of `11432aa`, the suite runs both trees in sibling subprocesses with the same fixture and `PYTHONPATH` pointing at each `src`, and compares the captured bytes directly.
- CI mode: one golden capture taken from `11432aa`, committed as `<name>.stdout`, `<name>.stderr`, `<name>.exit`, `<name>.json`, `<name>.rungraph.json`, `<name>.bak` plus a `sha256sums` file, with the root normalization of section 4.1. CI regenerates the same artifacts from the head and compares bytes.
- Every comparison is exact. A mismatch fails with the first differing offset and a hexdump window, not a fuzzy assertion.

## 5. I/O semantics

`discover` now reads each declared member manifest once instead of twice: once, in its own `load_manifest` call at `:1212`. That is a real I/O semantic change and it is stated, not incidental.

Consequences:

- One fewer read per declared manifest, so one fewer open, one fewer descriptor walk, one fewer parse and one fewer model on the retained path.
- One fewer window in which a concurrent mutation between the two reads can be observed. Today the protected read at `:463` and the plain read at `:1212` can see different bytes for the same path; after R only the `:1212` read decides the outward result. The removed window is not a guarantee anyone documented, and it is closed, not widened.
- The surviving read is the one whose result `discover` already used. No refusal is weakened: every error the removed read can raise is either caught into `item.error` (the three families of section 4.5) or, outside them, already escaped today.
- Access time: a read can update a file's atime. The surviving read still does, and atime is not part of any contract. Under `relatime` a second read inside the window does not change it anyway.
- No delivered test asserts two reads. `tests/test_discover_preflight.py:963` and the scale probe at `tests/scale_vectors.py:1224` count `load_manifest` calls, which belong to `discover`'s own loop and do not change. Any future or external test that did assume two reads must be changed deliberately in its own commit, with a note in the PR, never silently.
- No delivered test output may change. If a delivered suite changes because of R, the implementation stops and reports it before proceeding.

## 6. Memory statement, honest

Phases in `discover`, in order, with what R does to each:

| # | Phase | What is allocated | R effect |
| --- | --- | --- | --- |
| 1 | Document read, `:445` | up to 16 MiB of `bytes` | unchanged |
| 2 | Decode and parse, `:451` | decoded `str`, then the JSON parse tree | unchanged |
| 3 | Validation, `:455` | the `Workspace` model | unchanged |
| 4 | `_resolve_members`, `:388-438` | one `folder` and one `manifest_path` `Path` per member, `seen_files`, `paths`, the `resolved` list, `index_of`, the `parents` scan | unchanged |
| 5 | Member manifest read, parse and retention, `:459-467` | one snapshot and decoded `str` transient per member, plus one retained `Manifest` model and digest on every `LoadedMember` at once | **removed on the `discover` route only** |
| 6 | Folder scan and merged folder list, `:1121-1185` | one `Path` per manifest folder, the merged list up to 20,000 entries | unchanged |
| 7 | `discover`'s per-folder `load_manifest`, `:1212` | one snapshot, decoded `str`, parse tree and model at a time; the last is released at `:1221` | unchanged, now the only declared-manifest read |
| 8 | Duplicate pass, `:1222-1241` | `seen` dict, one `lstat` per folder | unchanged |
| 9 | Trie construction, `:1245-1250` | `_PathIndex`, capped at 144,004,437 B | unchanged |
| 10 | Exact count, `:1251` | `Q`, released before emission | unchanged |
| 11 | Emission, `:1256` | one message at a time | unchanged |
| 12 | `--json` | the payload and its serializer copies | unchanged |
| 13 | `init` join | the joined error text and envelope | unchanged |

Table note: the core's four-tuple is indexed at the call site, not unpacked. `discover` binds `document` from `_load_workspace_core(root)[2]` and the tuple has no other name, so the `members` mapping and every `LoadedMember` it holds are released as soon as the call expression completes, before phase 6 begins. An unpack that binds the mapping to a name, even to `_`, would keep the whole mapping alive to the end of `discover` and defeat the removal in phase 5.

What R does not remove:

- The per-member `Path` retention inside `_resolve_members` (phase 4). This is untouched by R and is still the dominant residual on row A. Row A is not unchanged: each of its declared members holds one valid small manifest, so row A loses phase 5 as well and is expected to fall by the removed N small manifest reads. The exact magnitude is measured, not predicted.
- The document read, decode, parse and validation (phases 1 to 3). The pre-cap parse still happens before any cap could fire.
- The folder scan, the duplicate pass, the trie, the count, the emission, the `--json` copy and the `init` join (phases 6 and 8 to 13).
- The `discover` per-manifest transient (phase 7), which is one manifest at a time and is the only declared-manifest read left.

One secondary effect, disclosed because it is real: `data` and `raw` are now locals of the core, so they become unreachable when the core returns. Today both stay bound in `load_workspace` through the member loop. Every `load_workspace` route therefore releases the document bytes (up to 16 MiB) and the parse tree before the member loop starts. That can only lower a peak, it is not the target of R, and the control rows in section 7 report it.

No additive claim. R does not justify `F0 + U + N`, does not bound `U` and does not make the 300 MiB budget true for a declared workspace. The upstream residual stays open and queued.

## 7. Measurement plan for the final implementation

### 7.1 One canonical fixture generator

All fixtures are added to the repo test support, in `tests/scale_vectors.py`, next to `build_member_workspace` (`:227`) and `build_document_workspace` (`:250`). One builder function per shape, one `spec.json` per row through `ScaleFixtures.write_spec` (`tests/scale_vectors.py:670`), and a single module `tests/test_scale_memory.py` row per fixture. No scratch fixture, no ad hoc script and no seat-local generator may produce a number that enters the record. The decision record section 4 disqualifies the scratch fixtures precisely because they disagreed; this generator is the answer to that.

The labels `wide150`, `cjk50`, `d100w2` and `d100w15` are inherited from the memo. Their scratch definitions disagreed, so this RFC fixes them to the definitions in the table and the final code measures only these.

| Fixture | Exact shape | Axis |
| --- | --- | --- |
| Row A, N = 2,000 / 4,000 / 10,000 | a shared 500-component prefix of 1-character ASCII folders under `node_modules`, then N declared member folders, one per distinct 12-character ASCII leaf; each declared path spells the whole prefix plus its leaf; each member folder holds one valid small manifest; no root manifest. The prefix sits under `node_modules`, which the scan skips, so only the declaration makes the tree visible (`workspace.py:1179-1185`) | declared `Path` retention, the residual R does not fix |
| `wide150` | one declared member, 150 components of 16 ASCII characters each (about 2.55 KB, inside the POSIX 4,096-byte envelope), one valid manifest | component count and width in `_resolve_members` |
| `cjk50` | one declared member, 50 components of 16 CJK characters each (800 characters, 2.4 KB UTF-8), one valid manifest | non-ASCII width in `_resolve_members` |
| `d100w2` | one declared member, 100 components of 2 ASCII characters, one valid manifest | depth at minimal component width |
| `d100w15` | one declared member, 100 components of 15 ASCII characters, one valid manifest | depth at realistic component width; the pair with `d100w2` isolates width |
| heavy | 1,000 declared members at depth 1, each with one valid manifest of exactly 59,000 bytes (one run, one result, one metadata string padded to size); a small document under 64 KB; no root manifest | the phase R removes |
| doc-ascii | one document of exactly 15,600,000 bytes, one member, the remainder in one ASCII `metadata` string | document read, decode, parse and validation |
| doc-astral | the same size and shape with an astral `metadata` string | the same, at 4 bytes per character |
| `v3-load` | the delivered `scale_fixtures.workspace(2_000)` row (`tests/test_scale_memory.py:217`) | control for all `load_workspace` routes |
| `v3-load-cap` | the delivered `workspace(10_000)` row under `RUNEVIDENCE_WORKSPACE_FULL=1` (`:282`) | control at the member cap |
| `v3-doc-load` | the delivered 16 MiB document row (`:247`) | control for the document-only path |

### 7.2 Procedure

1. The parent builds the fixture and writes `spec.json` before launch, then starts one fresh child through `scale_harness.run_child` (`tests/scale_harness.py:240`). No fixture work happens in the child after the reset.
2. The child records the post-import `VmHWM` as the baseline, writes `5` to `/proc/self/clear_refs` (`tests/scale_harness.py:152`) and verifies the reset by reading `VmHWM` and `VmRSS` back; the gap must be inside `RESET_TOLERANCE_KB = 512` (`:47`). A failed reset fails the row, it does not skip.
3. Run exactly one operation: `rungraph discover`, `rungraph discover --json` or `rungraph init`, with stdout captured or discarded as the row needs.
4. Three runs per row per revision, in the same session, on the same host and filesystem.
5. Report, per run: baseline, absolute post-reset `VmHWM`, delta over baseline, wall time, exit code, and the row's stdout byte length. Report the median and the spread, and keep all three runs in the record.
6. Phase attribution: call counters (`read_member_manifest`, `load_manifest`, `_resolve_members` entry) plus in-process `VmRSS` samples at the loop boundary, as the delivered last-manifest row already does (`tests/test_discover_preflight.py:963`). A `VmRSS` sample at a boundary is a stage sample, never a peak, and it is labelled as such.
7. Baseline and head are measured in the same session. Only rows produced by the final code count. No scratch number, memo number or direction-round number may be substituted, compared or averaged in.

### 7.3 Expected directional result

- Heavy: the decision record's directional finding is that the retained declared manifests dominate, about 1.4 GiB on a legal 62 KB document with 1,000 valid 59 KB manifests, with `discover` exiting 0. R removes that phase, so the row is expected to fall to the document, one per-manifest transient and the folder phase. The exact figure is unknown until measured and no target number is asserted.
- Row A: expected to fall by the removed N small manifest reads, because every declared member has one valid small manifest and phase 5 is removed for all of them. The per-member `Path` retention inside `_resolve_members` is untouched by R and remains the dominant residual on this row. The 2,000 / 4,000 / 10,000 points exist to show that residual is still there and still linear, and the exact fall is measured, not predicted.
- `wide150`, `cjk50`, `d100w2`, `d100w15`: expected unchanged; they are attribution and regression controls for the resolve phase.
- `doc-ascii` and `doc-astral`: expected unchanged; they show the pre-cap parse is untouched.
- `v3-load`, `v3-load-cap`, `v3-doc-load`: expected unchanged or slightly lower, because `data` and `raw` are released before the member loop (section 6). A rise on any control blocks acceptance until explained.

The pass condition for R is qualitative and honest: the heavy row falls by a large margin, row A falls by its removed N small manifest reads and stays linear, every other row is unchanged within the run spread, and no row is presented as a bound.

## 8. Test plan

### 8.1 The new differential suite

One new module, `tests/test_discover_declared_load.py`, default-suite (not scale-marked), plus a `tests/scale_vectors.py` builder for the fixtures of section 7.1 and the golden capture of section 4.6. The implementation adds them; this document only specifies them. The suite does not assert memory; it asserts behavior and I/O counts.

### 8.2 Comparisons

| Target | Cases | Comparison |
| --- | --- | --- |
| `discover` text | accepted flat tree, declared tree, ignored folder, root member, no document | stdout, stderr, exit, member order, error order, byte for byte |
| `discover --json` | the same trees plus a true-key-order payload | JSON bytes byte for byte |
| `discover --check` | a clean member, a member with a check error, a refused tree | stdout, stderr, exit (1 then 2 precedence) |
| `init` | fresh root, existing document without `--force`, `--dry-run` text and `--json` | payload, no write, written bytes, exit |
| `init --force` | with members and with a discovery error, with and without a prior document | payload, written bytes, `.bak` bytes, exit |
| no manifests found | empty root, and a root where every manifest is declared under an ignored folder but absent | `no manifests found`, exit 2, no write |
| accepted fixtures | flat600cjk, flat2000apos, astral420, flat10k, boundary-700 | full output and exit identical to `11432aa` |
| delivered refused controls | boundary-710, cjk575, fan10k | one fixed refusal in the same position, members and earlier errors unchanged, exit 2 |
| refusals | bad JSON, over-cap document, invalid document (unknown field, duplicate key, non-finite, `MAX_MEMBERS`), missing folder, symlink component, same manifest inode, same folder, nested member, duplicate manifests | text, order, exit, and the point of return |
| declared plus scanned `P > 0` | a declared tree that also has a bad manifest in a scanned folder, producing earlier errors before the nested block | the full error list, including the `rel: exc` entry, identical |
| Windows rows | case-variant member pair, drive-prefixed declared path, real junction alias through `tests/conftest.py:176` and `:193` | identical output via the existing Windows CI job (`ubuntu-latest` and `windows-latest`, `.github/workflows/ci.yml:36`) |

Every row runs on Linux; the Windows-only rows run through the existing `windows-latest` matrix entry and keep their current skips. No row claims a macOS measurement.

### 8.3 I/O and API pins

- Exactly one read per declared manifest in `discover`: patch `workspace_module.read_member_manifest` with a counter and assert zero calls during `discover` and N calls during `load_workspace` on the same tree. Patch `workspace_module.load_manifest` and assert N calls per `discover` run, which is the delivered count.
- The core is private: assert the name starts with `_`, that no public doc page names it, and that no module re-exports it.
- The indexed form is required: `discover` binds the document with `_load_workspace_core(root)[2]` and never unpacks the four-tuple, asserted by a source test that the call site has no four-name assignment. The differential suite must not depend on the members mapping surviving the call, because it does not; it compares output, exit codes and I/O counts only.
- `load_workspace` is unchanged: `inspect.signature` still takes one `target`, the return is `LoadedWorkspace`, its fields are exactly `root`, `path`, `document`, `members`, and the members mapping is fully populated with manifests and digests on success.
- The removed loop's exception parity: a declared member with a missing manifest, a symlinked manifest, a 51 MiB manifest and an invalid manifest each produce identical outward output to `11432aa`, because `discover`'s own read decides.

### 8.4 Runtime budget

The new suite must finish in under 120 s on `ubuntu-latest` and under 180 s on `windows-latest` inside the existing 10-minute job timeout (`.github/workflows/ci.yml:31`). Its largest fixture is capped at 200 declared members and depth 50 in the default suite. The 2,000, 4,000 and 10,000 row A points, the heavy row and the 10,000-member control are scale-only, marked `scale`, and the 10,000 rows follow the existing `RUNEVIDENCE_WORKSPACE_FULL=1` opt-in (`tests/test_scale_memory.py:282`).

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A copied body instead of one core, so `discover` and `load_workspace` drift | The differential suite pins both routes on the same tree, and a source test asserts `discover` contains no `path.read_bytes()`, no `json.loads` and no `Workspace.model_validate`, plus one call to `_load_workspace_core` |
| Behavior drift in an error text or its order | The refusal table of section 4.2 is asserted line by line, and the differential rows compare the full error list, not just the first entry |
| An accidental public API (`manifests=False`, a public core, a new dataclass) | Section 3.4 is asserted: signature pin, name pin, docs pin, no new type in the diff |
| Assuming `discover` reads a field it does not | The exception-parity rows and the `LoadedMember.error` reader grep (section 4.5) are tests, and the implementation PR states the grep result |
| A test that assumed two reads and is edited quietly | The I/O pin of section 8.3 asserts one read; any change to a delivered test is listed in the PR body with its reason, and no delivered output may change |
| A later edit reintroduces the four-name unpack and retains the members mapping for the whole of `discover` | Section 8.3 pins the indexed call form and fails if the call site unpacks the tuple, so the removed phase cannot come back silently |
| A reviewer accepting a bound claim | Sections 1.4, 6 and 7.3 forbid it, and the PR body repeats that R is a measured reduction |
| Performance regression from the helper call | The helper adds one call and one four-tuple per load; the controls `v3-load`, `v3-load-cap` and `v3-doc-load` must stay within the three-run spread, and `discover` saves one read and parse per declared manifest, which dominates for large manifests |
| The 10,000-member fixture costs a long time per run, roughly 10 minutes directionally, because of the O(depth squared) `.parents` scans | The row is scale-only and behind `RUNEVIDENCE_WORKSPACE_FULL=1`, it uses the existing 2,700 s operation deadline pattern (`tests/test_scale_memory.py:282`), and it is run once on the final head rather than on every push |
| The released `data` and `raw` change a control row's peak | Section 6 discloses it, section 7.3 requires a same-session baseline, and a fall is expected; a rise blocks acceptance |

## 10. Queued residuals

Each of these needs its own design gate. None is part of R and none may be folded into the implementation.

- Rows B, C, D and E from the memo, with their numbers and their unverified provenance. Row B's 319.81 MiB label is unresolved and must be re-measured before any use.
- The heavy-manifest residual for the other `load_workspace` routes. `init` runs `discover`, so it gains R; `validate`, `graph`, `report`, `impact`, `compare`, `matrix`, `db-check`, `runs`, `stats`, `leaderboard` and `db-export` still call the full `load_workspace` and still retain one manifest model per member. A 59 KB manifest shape is about 1.4 GiB there, directionally.
- Row A path retention inside `_resolve_members`, and the trie direction that would bound it. The 2,000 / 4,000 / 10,000 rows keep it visible.
- The pre-cap document parse, which happens before any cap could fire (`:451` before any check).
- Any per-manifest byte cap. It is new public behaviour on its own and must agree on text between `read_member_manifest` and `load_manifest`.
- Write-side asymmetry: `save_workspace` (`:1302`) has no byte gate and no component gate, and `canonical_document` (`:1271`) checks neither, so `init` and `apply_patch` can write a document the loader later refuses at `:448`. `apply_patch` also resolves the patched document before saving (`:1486`), so an over-cap list pays a full `_resolve_members` and is written anyway.
- The `--force` refusal text, which is untested: `init --force` after a loader refusal is inferred from `:132-135` and reports `no manifests found` only because `:1172` returns with empty members.
- The `db-export` side, which reads through `load_workspace` and therefore keeps the declared-manifest retention. It gains only the earlier release of `data` and `raw`, not the phase R removes. `db-import` is unaffected.

## 11. Acceptance criteria for the design gate

- No unresolved blocker from Opus, Sol or DeepSeek. Each seat is ACCEPT or ACCEPT WITH LIMITATIONS.
- The mechanism is one shared private core with one body. No copied sequence, no public parameter, no second public entry point, no new public type.
- Byte-identical is defined (section 4.1), testable, and backed by a differential plan that runs on the final code (sections 4.6 and 8).
- No bound claim anywhere: no global 300 MiB claim, no `U <= 100 MiB` claim, no additive `F0 + U + N` claim. R is a measured reduction and the residual stays open.
- `P7`, `PEAK_BUDGET_MB = 300.0`, the 2.5x bound, `NESTING_BUDGET_MB = 200.0` and `144_004_437` B are untouched, as are both refusal texts and exit 2.
- No public behavior change on any route: same output, same errors, same order, same exit codes, same written and backup bytes.
- The measurement plan and the differential plan are executable as written on the final code, with one canonical fixture generator in the repo test support.
- The implementation PR is separate, starts only after this gate closes, and carries no scope beyond sections 3, 4, 5 and 8.
