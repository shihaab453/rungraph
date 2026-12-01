# Discover declared-manifest load (design RFC): direction R

Status: design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at `11432aae12882ccb180493e77601bd75a656127b` (`11432aa`). It changes no source, test, schema, cache, export, flag, writer, release or authority.

Scope of this document: the successor design for R and nothing else. R is a measured reduction of one duplicated load, not a bound. It adds no cap, refusal, text, exit code, field, flag, schema, cache, export, writer, release or authority change, and no public API.

## 1. Summary and scope

### 1.1 The problem

`discover` at `src/runevidence/workspace.py:1158` calls `load_workspace(root)` at `:1168` and keeps only `.document`. It discards the rest of the `LoadedWorkspace` on the same line. `load_workspace` has already read and parsed every declared member manifest into `item.manifest` in its loop at `:461-467`, and `discover` then reads each declared manifest again itself at `:1207-1218` through `load_manifest`.

So a declared workspace pays, for every declared member manifest:

1. one protected descriptor read through `read_member_manifest` (`:286`, walk at `:300`), one parse through `parse_manifest_source` (`src/runevidence/manifest.py:406`), and one retained `Manifest` model plus digest on a live `LoadedMember` (`:464-465`), all inside `load_workspace`, and
2. one plain read and parse through `load_manifest` (`src/runevidence/manifest.py:373`, read at `:400`), which is the read whose result `discover` actually uses.

The first read is retained for the whole load: every `LoadedMember` in the mapping holds its manifest model until `load_workspace` returns, and `discover` throws all of it away at `:1168`. The second read is transient, one manifest at a time.

### 1.2 The measured consequence, labelled directional

A legal 62 KB workspace document that declares 1,000 members, each with a valid 59 KB manifest, has been reported at about 1.4 GiB in `discover`, and `discover` exits 0 on that shape. The figure is **directional only**. Nothing in this document is a measurement. The final implementation must produce the real numbers on the final code with the canonical fixture set in section 7; the 1.4 GiB expectation is not carried into that plan.

### 1.3 Scope

- Routes in scope: `discover` (text and `--json`), `--check`, and `init` including `init --dry-run` and `init --force`, all of which go through `discover` (`src/runevidence/rungraph_cli.py:77` and `:129`).
- Change in scope: `discover` stops calling the full `load_workspace` at `:1168` and calls one private core that does not load member manifests. `load_workspace` keeps its signature, its `LoadedWorkspace` shape, its exception mapping and its member manifest loop.
- R is a measured reduction of one phase: the declared member manifest read, parse and retention inside `load_workspace`, on the `discover` call only. It is not a bound and not a cap.

### 1.4 Non-goals

No new cap, refusal, refusal text, exit code, JSON field, flag, schema, cache, export, writer, release or authority change. No public API and no second public loader entry point. No `manifests=False` parameter. No global 300 MiB claim, no `U <= 100 MiB` claim and no `F0 + U + N` claim: R does not restore a whole-process bound. No change to `P7`, to `PEAK_BUDGET_MB = 300.0` (`tests/test_scale_memory.py:33`), to the 2.5x input bound (`:34`), to `NESTING_BUDGET_MB = 200.0` (`src/runevidence/workspace.py:504`) or to `CONSTRUCTION_LIMIT_BYTES = 144_004_437` (`:511`). No new dependency.

## 2. Why not a declared-component cap

A declared-component preflight cap is a different design and is not re-litigated here. Two facts explain the divergence:

- The delivered preflight RFC already labels the deep declared shape accepted. `docs/discover-preflight-budget-rfc.md:332` is the row `POSIX deep declared, accepted`, with outcome `unenforced; residual outside`. A `K` cap near 1,000,000 declared components would newly refuse that exact shape, so a successor cannot both inherit the row and add the cap.
- A `K`-only charge cannot see the cost R removes. It counts path parts, so it misses the document decode and validation that run before any component check, component width, and above all the retained manifest models at `:461-467` that a small document with small paths still pays.

The component-cap alternative was withdrawn because it would refuse the delivered accepted deep declared row and could not bound the document parse or the retained manifest models. The direction is final and this document does not reopen it.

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
| Member manifest loop and its three caught families, `:461-467` | `load_workspace` | `load_workspace` only, verbatim |
| `LoadedWorkspace` construction, `:468` | `load_workspace` | `load_workspace` only, verbatim |
| The call at `:1168` | `load_workspace(root).document` | `_load_workspace_core(root)[2]` |
| Everything else in `discover`, `:1158-1260` | `discover` | unchanged |

`_resolve_members` itself (`:388-438`) is not edited. `read_member_manifest` (`:286-340`), `_member_folder` (`:343-372`) and `_manifest_path` (`:375-385`) are not edited. `save_workspace` (`:1302`) and `canonical_document` (`:1271`) are not edited.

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
- for `init`, `init --dry-run` and `init --force`, identical payload bytes on both streams, identical written `rungraph.json` bytes, identical backup bytes and identical exit codes;
- with the normalization of section 4.6.4 where a root path is embedded, or no normalization at all when both runs see the same absolute root.

Uncaught tracebacks are excluded from byte identity: they carry frame addresses and source lines, and section 4.5 states exactly when they can differ.

### 4.2 The refusal order

The core is the same code in the same order, so the order is:

1. Document read: `cannot read {path}: ...`, `:446-447`.
2. Document byte cap: `workspace document is larger than 16777216 bytes`, `:448-449`. The whole file is read into `bytes` first, so the check follows the read and precedes decode.
3. JSON decode and parse: `workspace document is not valid JSON: ...`, `:451-453`.
4. Two parse-hook refusals raised inside `json.loads` and not caught by that wrapper, so they are emitted without the `not valid JSON` prefix: `duplicate JSON key 'x'` from `_no_duplicate_keys` (`:65-71`) and `non-finite JSON number 'NaN' is not allowed` from `_no_constants` (`:74-75`).
5. Validation: `invalid workspace document: ...`, `:454-457`, including the `MAX_MEMBERS` sentence from `:250-251`.
6. `_resolve_members`, in declaration order: member folder (`:347`), manifest path (`:380`), same manifest inode (`:399-401`), same folder (`:407`), first-declared nesting (`:421-423`), remaining-outer scan (`:435-437`).

Every text is the existing template at the cited line. No text is added, edited or reordered, and no new `WorkspaceError` site is introduced. `discover` still catches `WorkspaceError` at `:1170-1172` and returns with the current member list empty, exactly as today.

Paired faults pin precedence:

- a document over 16 MiB of invalid bytes proves the byte cap precedes JSON;
- a declared member with no folder proves the folder check precedes the manifest check;
- two declarations that name the same folder and manifest prove the same-inode check precedes the same-folder check;
- three declarations `a`, `a/b`, `a/b/c` prove the first-declared nesting text (`a/b` inside `a`) precedes the outer scan.

### 4.3 discover's own path

These stay exactly as delivered and are not edited by R:

- `_iter_manifest_folders` at `:1172-1177`, including its three caps.
- The declared merge and the `sorted(set(...))` order at `:1179-1185`, including the ignored-folder rule.
- The empty discovery refusal at `:1186-1188`.
- The per-folder loop at `:1191-1218`: sorted folder order, `load_manifest(folder / manifest_name)` at `:1212`, `loads`, `schema_version`, `entry.error`, and the `f"{rel}: {exc}"` error at `:1217`.
- The release of the last `LoadedManifest` before the duplicate pass at `:1219-1221`.
- The duplicate pass at `:1222-1241`, keyed on `(st_dev, st_ino)`.
- Trie construction at `:1245-1250` and the construction refusal, `discovery path index exceeds the construction budget`, exactly 52 ASCII bytes.
- `_preflight` at `:1251` and both refusals at `:1252-1256`, including `nested manifest output exceeds the discovery budget`, exactly 51 ASCII bytes.
- `Discovery.exit_code` (`:490-492`) and the `--json`/text payload.

### 4.4 init's document

`cmd_init` (`src/runevidence/rungraph_cli.py:129`) builds the member document at `:139-149` from `result.members`: `id`, `path` and `manifest` only, with duplicates omitted. `discover` supplies the same member list after R, so the document, its order, `save_workspace` bytes, the `.bak` copy at `:166-171` and every `init` error are unchanged. `init --force` still writes when members exist, and `init` without `--force` still joins errors with `"; "` at `:133`.

`init --force` after a loader refusal is the same path as today: `discover` returns with an empty member list and one error, `--force` skips the exit-code gate, and `:135-136` reports `no manifests found`, exit 2, with no write and no backup. Section 8.2 compares stdout and stderr for every `init` variant, not only the payload.

### 4.5 Exception parity for the removed loop

The removed loop catches `ManifestLoadError`, `OSError` and `ValueError` into `item.error` (`:467`). `discover` never reads `LoadedMember.error`: the mapping returned by the core is discarded with the indexed temporary, `discover`'s own `entry.error` at `:1216` belongs to `DiscoveredMember`, and no caller receives the core's mapping. Therefore no outward exception, text or exit code can disappear for those three families.

Precision on everything else:

- An exception outside those three families, such as `MemoryError`, is not caught today and escapes `load_workspace`, then `discover`. After R that allocation does not happen on the `discover` route, so the escape is unreachable there.
- A non-family exception from the shared parse still escapes at the surviving read, but later and with a different traceback. Today an uncaught helper exception is exit 1 with a traceback because the CLI does not catch it; it is not an undocumented exit code.
- Byte identity excludes uncaught tracebacks for that reason.

Parity inputs must actually reach the removed loop. Missing and symlinked manifests short-circuit in `_manifest_path` before the loop and cannot test it. The inputs that do reach it are: `chmod 000` (an `OSError`), invalid JSON, a schema-invalid manifest, a manifest past the supported validation recursion depth, non-UTF-8 bytes, and a manifest snapshot over 50 MiB.

### 4.6 Differential proof

The implementation PR must include a differential suite, not only new unit tests.

#### 4.6.1 In-process pre-R mode, the CI mechanism

Cross-platform committed goldens are removed as the CI mechanism. A golden cannot represent Windows line endings, Windows paths, platform I/O message text or versioned pydantic diagnostics without becoming a platform matrix of its own.

CI instead proves R against pre-R in the same process at the same absolute path. The head's `discover` is run twice on one fixture: once unpatched, and once with `workspace._load_workspace_core` replaced by a wrapper that calls the full `load_workspace` and returns its four fields. The wrapper restores the real core for the duration of the call, because `load_workspace` itself now calls `_load_workspace_core`:

```
def _pre_r_core(target):
    workspace._load_workspace_core = _real_core
    try:
        loaded = load_workspace(target)
    finally:
        workspace._load_workspace_core = _pre_r_core
    return loaded.root, loaded.path, loaded.document, loaded.members
```

The wrapper runs the head's unchanged `load_workspace` body, including the member manifest loop, and `discover` still indexes `[2]`. This reproduces pre-R behavior without a copied body and without recursion. Both runs capture raw stdout and stderr through `contextlib.redirect_stdout` and `redirect_stderr`, plus the exit code. `--json` runs compare the captured JSON bytes. For `init` and `init --force`, the test snapshots the fixture tree before each run, restores it between runs, and compares the written `rungraph.json` bytes and the backup bytes as well. Both runs see the same absolute path, so no normalization is involved. This runs on Linux and on Windows and proves the routes against pre-R on every CI platform.

#### 4.6.2 Local live diff

The live diff against the `11432aa` source stays. It runs the same fixture at the same absolute path, once with `PYTHONPATH` pointing at the `11432aa` `src` and once at the head `src`, and is recorded in the PR. For `init` and `init --force` the fixture is built twice, once per revision, because the first run writes `rungraph.json` and a `.bak` and changes the second run's tree and backup name.

#### 4.6.3 Goldens, if any survive

If a small golden remains, it is capped in bytes. Above a stated size the artifact is recorded as `sha256` plus length instead of committed bytes; boundary-700's text output is 54,935,105 bytes, so it cannot be a committed golden. Every capture pins the exact command and the capture commit, which must be `11432aa`, so a golden cannot be regenerated from the head.

#### 4.6.4 Normalization

`init` derives `id` and `name` from `root.name` (`rungraph_cli.py:142-143`) and both streams embed `str(result.root)` and the backup name (`:101`, `:187`). Every fixture root therefore uses a fixed basename, or every `init` row passes `--id` and `--name`. If a normalization survives, it uses one boundary-safe token that cannot occur in a fixture name and covers both the raw form and the JSON-escaped form (Windows separators are doubled inside JSON strings). Same-root comparisons make normalization unnecessary and are preferred.

#### 4.6.5 Windows and macOS

Windows rows use real junctions through the existing helper at `tests/conftest.py:176` and `:193`, and keep their current skips. Windows byte identity is proved by the same-root self-comparison on Windows, never by a Linux golden. macOS is unmeasured and no row claims it.

#### 4.6.6 Default suite size

`boundary-700`, `boundary-710`, `flat10k` and `fan10k` move to the scale suite. The default differential suite uses small refusal-seam cases instead, at or below 200 members and depth 50.

## 5. I/O semantics

`discover` now makes one protected load attempt per resolved declaration, not one read per declared manifest in the naive sense: the removed work is one `read_member_manifest` call, one `parse_manifest_source` call and one retained model per resolved declaration, attempted inside `load_workspace`. The surviving read is `discover`'s own `load_manifest` at `:1212`. That is a real I/O semantic change and it is stated, not incidental.

Consequences:

- One fewer protected load attempt per resolved declaration, so one fewer descriptor walk, one fewer parse and one fewer retained model.
- `discover --check` re-reads each loadable manifest at `rungraph_cli.py:89` for the checks. It therefore goes from three reads per loadable manifest to two and is a control row, not a gain row.
- A declaration spelled `./a` with a custom manifest keeps a delivered divergence. `load_workspace` filters the `.` part and loads the custom manifest, while `discover` looks up the normalized relative path `a`, misses the `./a` key and selects the default `runevidence.json`. R preserves that divergence. The N-read assertion is therefore scoped to canonical declared paths whose spelling equals the normalized relative path.
- One fewer window in which a concurrent mutation between the two reads can be observed. Today the protected read at `:463` and the plain read at `:1212` can see different bytes for the same path; after R only the `:1212` read decides the outward result. The removed window is not a guarantee anyone documented, and it is closed, not widened.
- The surviving read is the one whose result `discover` already used. No refusal is weakened: every error the removed read can raise is either caught into `item.error` (the three families of section 4.5) or, outside them, already escaped today.
- Access time: a read can update a file's atime. The surviving read still does, and atime is not part of any contract. Under `relatime` a second read inside the window does not change it anyway.
- No delivered test counts `read_member_manifest`. `tests/test_discover_preflight.py:963` and `tests/scale_vectors.py:1224` count `load_manifest`, which belongs to `discover`'s own loop and does not change. Any new count is added by the implementation.
- No delivered test output may change. If a delivered suite changes because of R, the implementation stops and reports it before proceeding.

## 6. Memory statement, honest

Phases in `discover`, in order, with what R does to each:

| # | Phase | What is allocated | R effect |
| --- | --- | --- | --- |
| 1 | Document read, `:445` | the whole document read into `bytes` before the cap check, up to the file size | unchanged |
| 2 | Byte cap, `:448-449` | none; the check follows the read and precedes decode | unchanged |
| 3 | Decode and parse, `:451` | decoded `str`, then the JSON parse tree | unchanged |
| 4 | Validation, `:455` | the `Workspace` model | unchanged |
| 5 | `_resolve_members`, `:388-438` | one `folder` and one `manifest_path` `Path` per member, `seen_files`, `paths`, the `resolved` list, `index_of`, the `parents` scan; the whole-run peak on row A is reached here | unchanged; the peak stays here |
| 6 | Member manifest read, parse and retention, `:461-467` | one snapshot and decoded `str` transient per member, plus one retained `Manifest` model and digest on every `LoadedMember` at once | **removed on the `discover` route only** |
| 7 | Folder scan and merged folder list, `:1121-1185` | one `Path` per manifest folder, the merged list up to 20,000 entries | unchanged |
| 8 | `discover`'s per-folder `load_manifest`, `:1212` | one snapshot, decoded `str`, parse tree and model at a time; the previous `LoadedManifest` can overlap the next load, and the last is released at `:1221`; failed loads append one `rel: exc` string to `result.errors`, which stays alive through emission | unchanged, now the only declared-manifest read |
| 9 | Duplicate pass, `:1222-1241` | `seen` dict, one `lstat` per folder | unchanged |
| 10 | Trie construction, `:1245-1250` | `_PathIndex`, capped at 144,004,437 B | unchanged |
| 11 | Exact count, `:1251` | `Q`, released before emission | unchanged |
| 12 | Emission, `:1256` | one message at a time; the accumulated `result.errors` strings are still resident | unchanged |
| 13 | `--json` | the payload and its serializer copies | unchanged |
| 14 | `init` join | the joined error text and envelope | unchanged |

Table note: the core's four-tuple is indexed at the call site, not unpacked. `discover` binds `document` from `_load_workspace_core(root)[2]` and the tuple has no other name, so the `members` mapping and every `LoadedMember` it holds are released as soon as the call expression completes, before phase 7 begins. An unpack that binds the mapping to a name, even to `_`, would keep the whole mapping alive to the end of `discover` and defeat the removal in phase 6.

What R does not remove:

- The per-member `Path` retention and the per-member folder construction inside `_resolve_members` (phase 5). They are untouched by R and are the dominant residual on row A, and they set row A's peak before phase 6 runs.
- The document read, decode, parse and validation (phases 1 to 4). The pre-cap parse still happens before any cap could fire.
- The folder scan, the duplicate pass, the trie, the count, the emission, the `--json` copy and the `init` join (phases 7 and 9 to 14).
- The `discover` per-manifest transient (phase 8), which is one manifest at a time and is the only declared-manifest read left.

One secondary effect, disclosed because it is real: `data` and `raw` are now locals of the core, so they become unreachable when the core returns, after `_resolve_members`. Today both stay bound in `load_workspace` through the member loop. Every `load_workspace` route therefore releases the document bytes (up to 16 MiB) and the parse tree before the member loop starts. That can only lower a peak, it is not the target of R, and the control rows in section 7 report it. The release relies on CPython reference counting, exactly as today's temporary `LoadedWorkspace` release does; no explicit `gc.collect()` is required.

No additive claim. R does not justify `F0 + U + N`, does not bound `U` and does not make the 300 MiB budget true for a declared workspace. The upstream residual stays open and queued.

## 7. Measurement plan for the final implementation

### 7.1 One canonical fixture generator

All fixtures are added to the repo test support, in `tests/scale_vectors.py`, next to `build_member_workspace` (`:227`) and `build_document_workspace` (`:250`). One builder function per shape, one `spec.json` per row through `ScaleFixtures.write_spec` (`tests/scale_vectors.py:670`), and a single `tests/test_scale_memory.py` row per fixture. No scratch fixture and no ad hoc script may produce a number that enters the record.

The labels `wide150`, `cjk50`, `d100w2` and `d100w15` are fixed by the table. The final code measures only these.

| Fixture | Exact shape | Axis |
| --- | --- | --- |
| Row A, N = 2,000 / 4,000 / 10,000 | a shared prefix under `node_modules` of 500 two-character ASCII components from the alphabet `0123456789abcdefghijklmnopqrstuvwxyz`, chosen by `divmod(index, 36)`; N declared sibling leaves named `l%06d` (seven characters); member id `m%05d`; each declared path is `node_modules/<500 components>/l%06d`; each leaf holds one valid 0.1 manifest; compact separators `(",", ":")`; P = 0; document bytes 3,092,087 at 2,000, 6,184,087 at 4,000 and 15,460,087 at 10,000; exit 0 | declared `Path` retention, the residual R does not fix |
| `wide150` | 200 declared siblings sharing 150 components of 16 ASCII characters each, named `w%015d`, under `node_modules`, each leaf `l%03d` with one valid manifest; compact document, 518,687 bytes; P = 0; exit 0 | component width in `_resolve_members` |
| `cjk50` | 200 declared siblings sharing 50 components of 16 CJK characters each, component `i` built as `chr(0x4E00 + i*16 + j)` for `j` in 0..15, under `node_modules`, each leaf `l%03d` with one valid manifest; compact document written with `ensure_ascii=False`, 498,687 UTF-8 bytes; P = 0; exit 0 | non-ASCII width in `_resolve_members` |
| `d100w2` | 200 declared siblings sharing 100 components of 2 ASCII digits (`%02d`) under `node_modules`, each leaf `l%03d` with one valid manifest; compact document, 68,687 bytes; P = 0; exit 0 | depth at minimal component width |
| `d100w15` | 200 declared siblings sharing 100 components of 15 ASCII characters (`d%014d`) under `node_modules`, each leaf `l%03d` with one valid manifest; compact document, 328,687 bytes; P = 0; exit 0 | depth at realistic width; the pair with `d100w2` isolates width |
| heavy | 1,000 declared members at depth 1, paths `member-%05d`, each with a valid 59,000-byte dense manifest; compact document, 38,087 bytes; no root manifest; exit 0 | the phase R removes |
| heavy-padded | the same 1,000 members, each with a valid 59,000-byte manifest whose only bulk is one `metadata.pad` string; exit 0 | padded-string control, retained bytes only |
| doc-ascii | one document of exactly 15,600,000 bytes with one real member `member-00000` and its valid manifest; the remainder is one ASCII `metadata.pad` string; exit 0 | document read, decode, parse and validation |
| doc-astral | the same size and shape with an astral `metadata.pad` string written with `ensure_ascii=False`; exit 0 | the same, at 4 bytes per character |
| `v3-load` | the delivered `scale_fixtures.workspace(2_000)` row (`tests/test_scale_memory.py:217`); runs `load_workspace` directly | control for all `load_workspace` routes |
| `v3-load-cap` | the delivered `workspace(10_000)` row under `RUNEVIDENCE_SCALE_WORKSPACE_FULL=1` (`tests/test_scale_memory.py:278-294`); runs `load_workspace` directly | control at the member cap |
| `v3-doc-load` | the delivered 16 MiB document row (`tests/test_scale_memory.py:247`); runs `load_workspace` directly | control for the document-only path |

Every width and depth row uses 200 sibling members under one shared prefix, so the scan skips the prefix at `node_modules` and only the declarations make the members visible. Without that prefix placement the depth rows are refused by `MAX_DEPTH = 64` (`workspace.py:37`, `:1127-1128`) before they can be attribution rows. With it, the scan never descends and every row exits 0.

Heavy manifest recipe, exact: `schema_version` `0.3`; `project` `{"id":"p","name":"P"}`; `runs` `[{"id":"r","name":"R"}]`; `artifacts` `[]`; one `results` entry `{"id":"r","run_id":"r","name":"R","value":1.0,"metadata":{"rows":[...]}}`; `rows` is a list of exactly 7,200 dicts, each `{"i":0}`; compact separators; then 1,217 ASCII spaces inserted immediately after `"metadata":{`, which brings the file to exactly 59,000 bytes. The builder asserts the byte count, the 7,200 dicts and the last dict value. The padded control keeps the same 59,000 bytes but puts them in one `metadata.pad` string, so it retains roughly its own bytes; the canonical row's magnitude is measured, not assumed to be 1.4 GiB.

Document rows, exact: both start from the same 147-byte compact base document with `"metadata":{"pad":""}` and one real member. doc-ascii adds 15,599,853 `x` characters. doc-astral adds 3,899,963 U+1F600 characters (15,599,852 UTF-8 bytes) plus one ASCII `x` for the 1-byte remainder, so the total is 15,600,000 bytes either way. Each builder asserts `len(raw) == 15_600_000`. The JSON string is encoded at code points and never splits a 4-byte UTF-8 sequence.

The child runs under `RLIMIT_AS = 2,500,000 KiB` (`tests/scale_harness.py:43`), so an expanding heavy row is capped by the delivered address-space ceiling and a breach is a recorded failure, not an OOM on the host.

### 7.2 Procedure

1. The parent builds the fixture and writes `spec.json` before launch, then starts one fresh child through `scale_harness.run_child` (`tests/scale_harness.py:240`). No fixture work happens in the child after the reset.
2. The child records the post-import `VmHWM` as the baseline, writes `5` to `/proc/self/clear_refs` (`tests/scale_harness.py:152`) and verifies the reset by reading `VmHWM` and `VmRSS` back; the gap must be inside `RESET_TOLERANCE_KB = 512` (`:47`). A failed reset fails the row, it does not skip.
3. Run exactly one operation: the row's CLI command, or `load_workspace` for the v3 controls, with stdout captured or discarded as the row needs.
4. Three runs per row per revision, in the same session, on the same host and filesystem.
5. Report, per run: baseline, absolute post-reset `VmHWM`, delta over baseline, wall time, exit code, and the row's stdout byte length. Report the median and the spread, and keep all three runs in the record.
6. Phase attribution: call counters (`read_member_manifest`, `load_manifest`, `_resolve_members` entry) plus in-process `VmHWM` and `VmRSS` samples at the loop boundary. `VmHWM` is the attribution quantity; a sample at a boundary is a stage high-water mark since that child's reset, never a whole-run peak, and it is labelled as such.
7. Baseline and head are measured in the same session. The `11432aa` source is measured at the same absolute fixture path with a separate `PYTHONPATH` pointing at its `src`; the baseline is the post-reset `VmHWM` on each side. Only rows produced by the final code count. No scratch or other provisional number may be substituted, compared or averaged in.

### 7.3 Expected result and the pass condition

- Heavy canonical: the removed phase retains one parsed model per member, so this row is expected to fall. The magnitude is measured, and no 1.4 GiB target is asserted. The padded control is reported separately and is not evidence for the canonical row.
- Row A: the stock record reaches the resolve-stage sample at 378.3 MiB absolute (387,332 KiB) inside `_resolve_members`, before `discover`'s manifest phase, while a different child's whole-run peak is about 370.0 MiB (379,176 KiB). The 8 MiB difference is inside the 1.7 to 10.0 MiB per-point run spread. Removing the manifest loop changes call counts, wall time and retained models, but the whole-run peak is expected unchanged within the spread. If a fall appears, report it without a minimum. Do not require a fall.
- The row A pass condition is: no rise beyond the run spread, the row stays linear (the three medians fit one slope with R^2 at or above 0.99 and the per-point cost does not increase with N), and phase 6 removal is proved three ways: the `read_member_manifest` counter is zero in `discover`; the wall time is recorded as a supporting signal, clear on the heavy row and not allowed to rise on row A; and a loop-boundary release probe finds the members mapping released at `_iter_manifest_folders`.
- `wide150`, `cjk50`, `d100w2`, `d100w15`: expected unchanged; they are attribution and regression controls for the resolve phase, at exit 0.
- `doc-ascii` and `doc-astral`: expected unchanged; they show the pre-cap parse is untouched.
- `v3-load`, `v3-load-cap`, `v3-doc-load`: expected unchanged or slightly lower, because `data` and `raw` are released before the member loop (section 6). A rise on any control blocks acceptance until explained.

No row is presented as a bound. No pass condition requires a fall.

### 7.4 Scale rows are record-only

Every new row in this plan is `scale`-marked and record-only. A record-only row:

- does not call `_assert_report` and does not read or compare `PEAK_BUDGET_MB` or `RATIO_BUDGET`;
- asserts only the report shape, `outcome == "ok"`, the reset gap, the exit code and the row's facts;
- records the delta and the absolute peak without a pass or fail threshold;
- keeps the 10,000-member rows behind `RUNEVIDENCE_SCALE_WORKSPACE_FULL=1`.

The delivered v3 rows keep their existing assertions; the new record-only rule applies to the new rows.

### 7.5 Wall clock and default-suite budget

The row A series is about 110 minutes for both revisions at three runs, dominated by the 10,000-member point at about 11 minutes per child. That cost is accepted once for the final head and is not a per-push job.

The default suite stays at or below 200 declared members and depth 50, inside the 120 s `ubuntu-latest` and 180 s `windows-latest` budgets in `.github/workflows/ci.yml:31`.

## 8. Test plan

### 8.1 The new differential suite

One new module, `tests/test_discover_declared_load.py`, default-suite (not scale-marked), plus the `tests/scale_vectors.py` builders of section 7.1. The implementation adds them; this document only specifies them. The default module asserts behavior and I/O counts, not memory.

The new module changes the test counts recorded in `docs/qualification.md`, so those counts go stale on merge. The refresh is queued as a separate docs PR after merge and is not part of R.

### 8.2 Comparisons

| Target | Cases | Comparison |
| --- | --- | --- |
| `discover` text | accepted flat tree, declared tree, ignored folder, root member, no document | stdout, stderr, exit, member order, error order, byte for byte |
| `discover --json` | the same trees plus a true-key-order payload | JSON bytes byte for byte |
| `discover --check` | a clean member, a member with a check error, a refused tree, and one tree with both a check error and a discovery error | stdout, stderr, exit; check exit 1 wins over discovery exit 2 |
| `init` | fresh root, existing document without `--force`, `--dry-run` text and `--json` | stdout, stderr, payload, no write, written bytes, exit |
| `init --force` | with members and with a discovery error, with and without a prior document, including after a loader refusal | stdout, stderr, payload, written bytes, `.bak` bytes, exit; the loader refusal is `no manifests found`, exit 2, no write and no backup |
| no manifests found | empty root, and a root where every manifest is declared under an ignored folder but absent | `no manifests found`, exit 2, no write |
| accepted fixtures | flat600cjk, flat2000apos, astral420, a small 12-leaf boundary seam and a small flat seam | full output and exit identical to `11432aa` |
| delivered refused controls | small seam versions of the over-cap, CJK and fan refusals | one fixed refusal in the same position, members and earlier errors unchanged, exit 2 |
| refusals | bad JSON, over-cap document, invalid document (unknown field, duplicate key, non-finite, `MAX_MEMBERS`), an unreadable document (`chmod 000`), missing folder, symlink component, same manifest inode, same folder, nested member, duplicate manifests, and the four paired precedence faults of section 4.2 | text, order, exit, and the point of return |
| declared plus scanned `P > 0` | a declared tree that also has a bad manifest in a scanned folder, producing earlier errors before the nested block | the full error list, including the `rel: exc` entry, identical |
| Windows rows | case-variant member pair, drive-prefixed declared path, real junction alias through `tests/conftest.py:176` and `:193` | same-root self-comparison on `windows-latest` (`.github/workflows/ci.yml:36`), no Linux golden |

Every row runs on Linux; the Windows-only rows run through the existing `windows-latest` matrix entry and keep their current skips. No row claims a macOS measurement.

### 8.3 I/O and API pins

- Exactly one read per canonical declared manifest in `discover`: patch `workspace_module.read_member_manifest` with a counter and assert zero calls during `discover` and N calls during `load_workspace` on the same tree. Patch `workspace_module.load_manifest` and assert N calls per `discover` run. The counts are scoped to canonical paths because of the `./a` divergence in section 5.
- Zero `load_workspace` calls in `discover`, asserted by patching `workspace_module.load_workspace` with a raising counter and running the accepted and refused rows.
- The core is private: assert the name starts with `_`, that no public doc page names it, and that no module re-exports it.
- The indexed form is pinned by AST, not by name text. The only `_load_workspace_core` call in `discover` is the value of a `Subscript` whose slice is the constant `2`; the call node is not an assignment target, and the tuple it returns is never bound to a name. The subscript's value (the document) may be assigned. A bound tuple fails the AST pin even if every name in it is `_`.
- A runtime release pin backs the AST pin. Wrap `_resolve_members` to capture a `weakref.ref` to every `LoadedMember` in the returned mapping, run `discover`, and at `_iter_manifest_folders` call `gc.collect()` and assert every weakref is dead. A bound or retained mapping keeps them alive and fails.
- `load_workspace` is unchanged: `inspect.signature` still takes one `target`, the return is `LoadedWorkspace`, its fields are exactly `root`, `path`, `document`, `members`, and the members mapping is fully populated with manifests and digests on success.
- The removed loop's exception parity uses the section 4.5 inputs (`chmod 000`, invalid JSON, schema-invalid, recursion depth, non-UTF-8, over 50 MiB). Missing and symlinked manifests are asserted separately as pre-loop `_manifest_path` refusals, not as parity cases.

### 8.4 Runtime budget

The new default suite must finish in under 120 s on `ubuntu-latest` and under 180 s on `windows-latest` inside the existing 10-minute job timeout. Its largest fixture is capped at 200 declared members and depth 50. The row A points, the heavy rows, the document rows and `v3-load-cap` are scale-only and opt-in as in section 7.4.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A copied body instead of one core, so `discover` and `load_workspace` drift | The differential suite pins both routes on the same tree, and an AST pin asserts `discover` contains no `path.read_bytes()`, no `json.loads` and no `Workspace.model_validate`, plus one indexed `_load_workspace_core` call |
| Behavior drift in an error text or its order | The refusal table of section 4.2 is asserted line by line, including the two unprefixed parse-hook refusals, and the differential rows compare the full error list, not just the first entry |
| An accidental public API (`manifests=False`, a public core, a new dataclass) | Section 3.4 is asserted: signature pin, name pin, docs pin, no new type in the diff |
| Assuming `discover` reads a field it does not | The exception-parity rows and the `LoadedMember.error` reader grep (section 4.5) are tests, and the implementation PR states the grep result |
| A test that assumed two reads and is edited quietly | The I/O pin of section 8.3 asserts the counts; any change to a delivered test is listed in the PR body with its reason, and no delivered output may change |
| A later edit reintroduces the four-name unpack and retains the members mapping | The AST pin plus the weakref release pin fail if the mapping survives `_load_workspace_core`, so the removed phase cannot come back silently |
| Treating a fall on row A as the goal | Section 7.3 states the peak is reached in `_resolve_members`, accepts no rise beyond the spread, and does not require a fall |
| A reviewer accepting a bound claim | Sections 1.4, 6 and 7.3 forbid it, and the PR body repeats that R is a measured reduction |
| Performance regression from the helper call | The helper adds one call and one four-tuple per load; the v3 controls must stay within the three-run spread, and `discover` saves one parse and one retained model per declared manifest |
| The 10,000-member fixture costs a long time per run, about 11 minutes, because of the O(depth squared) `.parents` scans | The row is scale-only and opt-in, uses the existing 2,700 s operation deadline (`tests/test_scale_memory.py:278-294`), and is run once on the final head rather than on every push |
| The released `data` and `raw` change a control row's peak | Section 6 discloses it, section 7.2 requires a same-session baseline, and a rise blocks acceptance |
| A golden silently regenerated from the head | Goldens are capped, large ones become `sha256` plus length, and every capture pins the command and the `11432aa` capture commit |

## 10. Queued residuals

Each of these needs its own design gate. None is part of R and none may be folded into the implementation.

- Rows B, C, D and E from the earlier residual set, with their numbers and their unverified provenance. Row B's 319.81 MiB label is unresolved and must be re-measured before any use.
- The heavy-manifest residual for the other `load_workspace` routes. `init` runs `discover`, so it gains R. `validate`, `graph`, `report`, `impact`, `compare`, `matrix`, `db-check`, `runs`, `stats`, `leaderboard` and `db-export` still call the full `load_workspace` and still retain one manifest model per member. Two specific routes belong here: `_author` at `src/runevidence/rungraph_cli.py:684`, which every patch route uses, and the baseline load at `src/runevidence/workspace_consumers.py:423`, which loads a second full workspace.
- Row A path retention inside `_resolve_members`, and the trie direction that would bound it. The 2,000 / 4,000 / 10,000 rows keep it visible.
- The work before any per-member check: the whole document is read at `:445` before the 16 MiB check at `:448`, and decode, parse and validation at `:451-457` run before `_resolve_members` at `:458`. The byte cap bounds the bytes after the read, not the read itself.
- Any per-manifest byte cap. It is new public behaviour on its own and must agree on text between `read_member_manifest` and `load_manifest`.
- Write-side asymmetry: `save_workspace` (`:1302`) has no byte gate and no component gate, and `canonical_document` (`:1271`) checks neither, so `init` and `apply_patch` can write a document the loader later refuses at `:448`. `apply_patch` also resolves the patched document before saving (`:1486`), so an over-cap list pays a full `_resolve_members` and is written anyway.
- The `--force` refusal text, which is untested: `init --force` after a loader refusal is inferred from `:132-135` and reports `no manifests found` only because `:1172` returns with empty members. Section 8.2 adds the comparison, but the text is still not separately pinned.
- The `db-export` side, which reads through `load_workspace` and therefore keeps the declared-manifest retention. It gains only the earlier release of `data` and `raw`, not the phase R removes. `db-import` is unaffected.
- The `docs/qualification.md` count refresh after the new default-suite module lands. It is a separate docs PR after merge.

## 11. Acceptance criteria for the design gate

- The design gate closes with no unresolved blocker on the mechanism. The verification plan in sections 4.6, 7 and 8 is the revised plan presented for re-gate.
- The mechanism is one shared private core with one body. No copied sequence, no public parameter, no second public entry point, no new public type.
- Byte-identical is defined (section 4.1), testable, and backed by a differential plan that runs on the final code (sections 4.6 and 8). No cross-platform committed golden is the CI mechanism.
- No bound claim anywhere: no global 300 MiB claim, no `U <= 100 MiB` claim, no additive `F0 + U + N` claim. R is a measured reduction and the residual stays open.
- `P7`, `PEAK_BUDGET_MB = 300.0`, the 2.5x bound, `NESTING_BUDGET_MB = 200.0` and `144_004_437` B are untouched, as are both refusal texts and exit 2.
- No public behavior change on any route: same output, same errors, same order, same exit codes, same written and backup bytes.
- No delivered test is edited. No new scale row asserts `PEAK_BUDGET_MB` or `RATIO_BUDGET`.
- Row A is accepted on no rise beyond the run spread and on linearity, never on a required fall. The heavy row's magnitude is measured, not targeted.
- The runtime release pin of section 8.3 is an acceptance criterion, not an optional extra.
- The measurement plan and the differential plan are executable as written on the final code, with one canonical fixture generator in the repo test support.
- The implementation PR is separate, starts only after this gate closes, and carries no scope beyond sections 3, 4, 5 and 8.
