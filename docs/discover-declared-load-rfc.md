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

The bounded read in this sketch is the design in `docs/pre-cap-read-rfc.md`, and its implementation
lands in the pre-cap read feature. The current code still calls `path.read_bytes()` at the seam, so
this sketch is the target shape, not the delivered one.

One new module-private function in `src/runevidence/workspace.py`:

```
def _load_workspace_core(
    target: Path,
) -> tuple[Path, Path, Workspace, dict[str, LoadedMember]]:
    root = target if target.is_dir() else target.parent
    path = root / WORKSPACE_FILENAME if target.is_dir() else target
    try:
        data = _read_document(path)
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
2. Document byte cap: `workspace document is larger than 16777216 bytes`, `:448-449`. The bounded read stops at cap + 1 bytes, so the cap check runs at the end of that read and precedes decode. That bounded read is the design in `docs/pre-cap-read-rfc.md` and is not yet implemented; the current code still reads the entire file at the seam.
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

- `_iter_manifest_folders`, defined at `:1121-1155`, including its three caps, and `discover`'s call at `:1174` with the `try`/`except` around it at `:1173-1177`.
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

`init --force` after a loader refusal is the same path as today: `discover` returns with an empty member list and one error, `--force` skips the exit-code gate, and `:135` reports `no manifests found`, exit 2, with no write and no backup. `:133` carries the matching message on the non-`--force` path, and `:136` is only the path assignment that follows. Section 8.2 compares stdout and stderr for every `init` variant, not only the payload.

### 4.5 Exception parity for the removed loop

The removed loop catches `ManifestLoadError`, `OSError` and `ValueError` into `item.error` (`:467`). `discover` never reads `LoadedMember.error`: the mapping returned by the core is discarded with the indexed temporary, `discover`'s own `entry.error` at `:1216` belongs to `DiscoveredMember`, and no caller receives the core's mapping. Therefore no outward exception, text or exit code can disappear for those three families.

Precision on everything else:

- An exception outside those three families, such as `MemoryError`, is not caught today and escapes `load_workspace`, then `discover`. After R that allocation does not happen on the `discover` route, so the escape is unreachable there.
- A non-family exception from the shared parse still escapes at the surviving read, but later and with a different traceback. Today an uncaught helper exception is exit 1 with a traceback because the CLI does not catch it; it is not an undocumented exit code.
- Byte identity excludes uncaught tracebacks for that reason.

Parity inputs must actually reach the removed loop. Missing and symlinked manifests short-circuit in `_manifest_path` before the loop and cannot test it. The inputs that do reach it are: an injected `OSError` at the manifest read, invalid JSON, a schema-invalid manifest, a manifest past the supported validation recursion depth, non-UTF-8 bytes, and a manifest snapshot over 50 MiB.

The `OSError` family is proved through an explicit read seam, not through a permission bit: patch `read_member_manifest` to raise `OSError` for one member, run `discover` on a real declared tree whose manifest file is present and valid, and assert the outward output is unchanged. `discover`'s own `load_manifest` reads the real file, so an error that the removed loop catches into `item.error` cannot change stdout, stderr, the member list or the exit code. The test also asserts the seam fired N times, so the loop really ran. `chmod 000` is not used: it is not portable and it may not fail for the process owner.

### 4.6 Differential proof

The implementation PR must include a differential suite, not only new unit tests.

#### 4.6.1 Pre-R mode in a child process, the CI mechanism

Cross-platform committed goldens are removed as the CI mechanism. A golden cannot represent Windows line endings, Windows paths, platform I/O message text or versioned pydantic diagnostics without becoming a platform matrix of its own.

CI instead proves the loop removal against pre-R in a fresh child process at the same absolute path. Each side is one `subprocess.run` of the head's CLI with `stdout=subprocess.PIPE` and `stderr=subprocess.PIPE`, and the test compares `completed.stdout`, `completed.stderr` and `completed.returncode` **as bytes**. Nothing is decoded, so the CLI's real encoding and newline translation are exercised. A `StringIO` or `contextlib.redirect_stdout` capture compares Unicode and never touches either, so it is not used.

The entry point is named explicitly: each side runs `cmd_discover` (`src/runevidence/rungraph_cli.py:77`) through the CLI entry point in its own subprocess, not the library `discover()` function. The library call prints nothing and returns no exit code, so it cannot produce the bytes or the return code this comparison is built on. The `init` rows run `cmd_init` (`:129`) the same way.

The pre-R side is the same child source with a `--pre-r` switch that installs the wrapper before dispatch. The real core is captured before the wrapper replaces it, because the wrapper calls the full `load_workspace` and `load_workspace` itself now calls `_load_workspace_core`; without the capture the wrapper either recurses or raises `NameError`:

```
_real_core = workspace._load_workspace_core


def _pre_r_core(target):
    workspace._load_workspace_core = _real_core
    try:
        loaded = load_workspace(target)
    finally:
        workspace._load_workspace_core = _pre_r_core
    return loaded.root, loaded.path, loaded.document, loaded.members
```

The wrapper restores the real core for the duration of the `load_workspace` call and reinstalls itself afterwards. It runs the head's unchanged `load_workspace` body, including the member manifest loop, and `discover` still indexes `[2]`. Both sides run in their own process, so each run gets a fresh fixture: the accepted and refused rows rebuild the tree for the second run, and the `init`, `init --dry-run` and `init --force` rows rebuild it too, because the first run writes `rungraph.json` and a `.bak`. The test also compares the written `rungraph.json` bytes and the backup bytes as raw bytes. Both children see the same absolute root, so no normalization is involved.

The wrapper proves that removing the loop changes nothing for every route row, on every platform the suite runs on. It cannot detect drift inside the moved core, because both runs use the head's core. Core-move drift is covered by the base-source arm of section 4.6.2, which compares the whole output against `11432aa` on Linux, Windows and macOS, and the refusal texts are also asserted as independent literals. The wrapper's claim is scoped to the loop removal only.

#### 4.6.2 The base-source arm, in CI and locally

The comparison against `11432aa` is a CI arm, not a local-only check. The workflow step and the test support ship in the implementation PR.

CI materializes the pinned base at the fixed path `${{ runner.temp }}/rungraph-base` before `pytest` runs. The step sets `shell: bash` so the path expression and quoting resolve the same on Linux, Windows and macOS, and it names the full 40-character commit ID because `git fetch` cannot resolve an abbreviated SHA on the remote:

```yaml
- name: Materialize the pinned base
  shell: bash
  run: |
    git fetch --no-tags --depth=1 origin 11432aae12882ccb180493e77601bd75a656127b
    git worktree add --detach "${{ runner.temp }}/rungraph-base" 11432aae12882ccb180493e77601bd75a656127b
```

The default `actions/checkout` history does not contain `11432aae12882ccb180493e77601bd75a656127b`, so the explicit fetch is the step that makes the base available; `--depth=1` of the pinned commit is enough. The remote is public, so the fetch needs no stored credential and `persist-credentials: false` stays as it is. A failed fetch or a `HEAD` mismatch fails the job with no fallback: no skips, no silent downgrade to the wrapper arm. The test reads one variable, `RUNEVIDENCE_DIFF_BASE`; the job exports it as `${{ runner.temp }}/rungraph-base`, the same path the worktree was materialized at, for the pytest step, and a local run sets the same variable to a checkout of the base commit.

Each side is one subprocess at the same absolute fixture path. Base: `PYTHONPATH=<base>/src python -m runevidence.rungraph_cli <args>`. Head: `PYTHONPATH=<head>/src python -m runevidence.rungraph_cli <args>`. The subprocess `cwd` is outside both source trees, so neither side wins through `sys.path[0]`. The module has the `if __name__ == "__main__"` entry at the end of `rungraph_cli.py` and the console script `rungraph` maps to the same `main`, so this is exact.

The arm compares raw stdout, raw stderr, exit code, written `rungraph.json` bytes and backup bytes. For `init` and `init --force` the fixture is built or restored between the two runs, because the first run writes the document and a `.bak`.

The base stays pinned to `11432aae12882ccb180493e77601bd75a656127b` even after `main` moves; the arm never follows `HEAD`. The test re-derives the base tree's commit with `git -C <base> rev-parse HEAD` and asserts it is `11432aae12882ccb180493e77601bd75a656127b` before comparing, so a stale, moved or wrong worktree fails instead of passing. Dependencies are identical on both sides because the base is one docs-only commit behind the head, so the only difference in the compared trees is `src`.

Locally the same test runs with `RUNEVIDENCE_DIFF_BASE` pointing at a base worktree, and there is no separate Linux-only live diff. Unset locally, the base arm skips and the wrapper arm still runs. In CI the variable is set unconditionally by the materialization step, so a skipped base arm cannot go green there, and a set but invalid base path is a failure, not a skip.

This arm is the only proof of byte identity against `11432aa`. The in-process wrapper of section 4.6.1 remains the loop-removal proof, and it is not a base comparison.

#### 4.6.3 Goldens, if any survive

If a small golden remains, it is capped in bytes. Above a stated size the artifact is recorded as `sha256` plus length instead of committed bytes; boundary-700's text output is 54,935,105 bytes, so it cannot be a committed golden. Every capture pins the exact command and the capture commit, which must be `11432aa`, so a golden cannot be regenerated from the head.

#### 4.6.4 Normalization

`init` derives `id` and `name` from `root.name` (`rungraph_cli.py:142-143`), so an embedded absolute root is the only fixture-dependent text. The two JSON streams both carry the resolved document path: `discover --json` embeds `str(result.root)` at `:101`, and `init --json` embeds the document path at `:185` and, additionally, the backup name at `:187`. The text forms do not embed the root in the same places: the `init` text prints the path at `:194` and no backup, while the `discover` text prints relative member paths and no root at all. Every fixture root therefore uses a fixed basename, or every `init` row passes `--id` and `--name`. If a normalization survives, it applies to the JSON path and backup strings and uses one boundary-safe token that cannot occur in a fixture name and covers both the raw form and the JSON-escaped form (Windows separators are doubled inside JSON strings). Same-root comparisons make normalization unnecessary and are preferred.

#### 4.6.5 Windows and macOS

Windows rows use real junctions through the existing helper at `tests/conftest.py:176` and `:193`, and keep their current skips. The base-source arm of section 4.6.2 runs on Windows and macOS as well as Linux, so each Windows and macOS row is a real comparison against `11432aa` and the earlier transfer argument is replaced by that comparison. macOS is the single 3.12 `macos-latest` include entry (`.github/workflows/ci.yml:46`) and claims no macOS-only row; Windows is the required matrix entry at `:36`. What the wrapper still adds on each platform is loop removal under that platform's path, encoding and newline semantics, and on its own it is still not a base comparison.

#### 4.6.6 Default suite size

The default differential suite stays at or below 200 declared members and depth 50, with the one declared exception of section 8.2: the declaration-only `members-over-cap` row, which reads no manifest. That is a size limit set by this plan, not a code cap: `MAX_MEMBERS` is 10,000 at `src/runevidence/workspace.py:31`. Every row carries a `rungraph.json`, because a flat tree never calls the core and cannot test R.

`boundary-700`, `boundary-710`, `flat10k` and `fan10k` are not carried into this plan. They have no `rungraph.json`, so `discover` never reaches the core on them and they prove nothing about R. They stay covered by the delivered preflight record; if they run at all under this plan they are scale-only and record-only.

## 5. I/O semantics

`discover` today makes one protected load attempt per resolved declaration, attempted inside `load_workspace`; after R it makes zero. The surviving read is `discover`'s own `load_manifest` at `:1212`. A protected attempt is not always a read and a parse: `_member_folder` (`:343`) and `_manifest_path` (`:375`) run before `read_member_manifest` and can stop the attempt on a missing folder, a missing manifest or a containment refusal, before any byte is parsed. When the attempt does proceed, the removed work is one `read_member_manifest` call, one `parse_manifest_source` call and one retained model per resolved declaration. That is a real I/O semantic change and it is stated, not incidental.

Consequences:

- One fewer protected load attempt per resolved declaration: one fewer descriptor walk, one fewer parse where the attempt reached the parse, and one fewer retained model.
- `discover --check` re-reads each loadable manifest at `rungraph_cli.py:89` for the checks. For a declared manifest it therefore goes from three reads to two and is a control row, not a gain row. The three-to-two statement applies to declared manifests only: a scanned member was never read by `load_workspace`, so it stays at two reads and is unchanged.
- A declaration spelled `./a` with a custom manifest keeps a delivered divergence. `load_workspace` filters the `.` part and loads the custom `custom.json`, while `discover` looks up the normalized relative path `a`, misses the `./a` key and selects the default `runevidence.json`. R preserves that divergence. The N-read assertion is therefore scoped to canonical declared paths whose spelling equals the normalized relative path.
- One fewer window in which a concurrent mutation between the two reads can be observed. Today the protected read at `:463` and the plain read at `:1212` can see different bytes for the same path; after R only the `:1212` read decides the outward result. The removed window is not a guarantee anyone documented, and it is closed, not widened.
- The surviving read is the one whose result `discover` already used. No refusal is weakened: every error the removed read can raise is either caught into `item.error` (the three families of section 4.5) or, outside them, already escaped today.
- Access time: a read can update a file's atime. The surviving read still does, and atime is not part of any contract. Under `relatime` a second read inside the window does not change it anyway.
- No delivered test counts `read_member_manifest`. `tests/test_discover_preflight.py:963` and `tests/scale_vectors.py:1224` count `load_manifest`, which belongs to `discover`'s own loop and does not change. Any new count is added by the implementation.
- No delivered test output may change. If a delivered suite changes because of R, the implementation stops and reports it before proceeding.

## 6. Memory statement, honest

Phases in `discover`, in order, with what R does to each:

| # | Phase | What is allocated | R effect |
| --- | --- | --- | --- |
| 1 | Document read, `:445` | the document read into `bytes` at the seam, at most cap + 1 bytes, refused at the read | unchanged |
| 2 | Byte cap, `:448-449` | none; the check follows the read and precedes decode | unchanged |
| 3 | Decode and parse, `:451` | decoded `str`, then the JSON parse tree | unchanged |
| 4 | Validation, `:455` | the `Workspace` model | unchanged |
| 5 | `_resolve_members`, `:388-438` | one `folder` and one `manifest_path` `Path` per member, `seen_files`, `paths`, the `resolved` list, `index_of`, the `parents` scan; the whole-run peak on row A is set here (section 7.3) | unchanged; the peak stays here |
| 6 | Member manifest read, parse and retention, `:461-467` | one snapshot and decoded `str` transient per member, plus one retained `Manifest` model and digest on every `LoadedMember` at once | **removed on the `discover` route only** |
| 7 | Folder scan and merged folder list, `:1121-1185` | one `Path` per manifest folder, the merged list up to 20,000 entries | unchanged |
| 8 | `discover`'s per-folder `load_manifest`, `:1212` | one snapshot, decoded `str`, parse tree and model at a time; the previous `LoadedManifest` can overlap the next load, and the last is released at `:1221`; failed loads append one `rel: exc` string to `result.errors`, which stays alive through emission | unchanged, now the only declared-manifest read |
| 9 | Duplicate pass, `:1222-1241` | `seen` dict, one `lstat` per folder | unchanged |
| 10 | Trie construction, `:1245-1250` | `_PathIndex`, capped at 144,004,437 B | unchanged |
| 11 | Exact count, `:1251` | `Q`, released before emission | unchanged |
| 12 | Emission, `:1256` | one message at a time; the accumulated `result.errors` strings are still resident | unchanged |
| 13 | `--json` | the payload and its serializer copies | unchanged |
| 14 | `init` join | the joined error text and envelope | unchanged |

Design marker: phase 1's bounded read is the design in `docs/pre-cap-read-rfc.md` and is not yet implemented; the current code still reads the entire file at the seam.

Table note: the core's four-tuple is indexed at the call site, not unpacked. `discover` binds `document` from `_load_workspace_core(root)[2]` and the tuple has no other name, so the `members` mapping and every `LoadedMember` it holds are released as soon as the call expression completes, before phase 7 begins. An unpack that binds the mapping to a name, even to `_`, would keep the whole mapping alive to the end of `discover` and defeat the removal in phase 6.

Order note: the document is read, then the 16 MiB cap runs at the end of that read, then decode, then validation, then member checks. The cap bounds the read itself: the read stops at cap + 1 bytes, and the check runs at the end of that read. No member or manifest cap runs before the document parse, because no member folder, manifest path or manifest byte is touched until validation and `_resolve_members` have run.

What R does not remove:

- The per-member `Path` retention and the per-member folder construction inside `_resolve_members` (phase 5). They are untouched by R and are the dominant residual on row A, and they set row A's peak before phase 6 runs.
- The document read, decode, parse and validation (phases 1 to 4), in that order and with the byte cap between the read and decode.
- The folder scan, the duplicate pass, the trie, the count, the emission, the `--json` copy and the `init` join (phases 7 and 9 to 14).
- The `discover` per-manifest transient (phase 8), which is one manifest at a time and is the only declared-manifest read left.

One secondary effect, disclosed because it is real: `data` and `raw` are now locals of the core, so they become unreachable when the core returns, after `_resolve_members`. Today both stay bound in `load_workspace` through the member loop. Every `load_workspace` route therefore releases the document bytes (up to 16 MiB) and the parse tree before the member loop starts. That can only lower a peak, it is not the target of R, and the control rows in section 7 report it. The release relies on CPython reference counting, exactly as today's temporary `LoadedWorkspace` release does; no explicit `gc.collect()` is required.

No additive claim. R does not justify `F0 + U + N`, does not bound `U` and does not make the 300 MiB budget true for a declared workspace. The upstream residual stays open and queued.

## 7. Measurement plan for the final implementation

### 7.1 One canonical fixture generator

All fixtures are added to the repo test support, in `tests/scale_vectors.py`, next to `build_member_workspace` (`:227`) and `build_document_workspace` (`:250`). One builder function per shape, one `spec.json` per row through `ScaleFixtures.write_spec` (`tests/scale_vectors.py:670`), and a single `tests/test_scale_memory.py` row per fixture. No scratch fixture and no ad hoc script may produce a number that enters the record. The labels `wide150`, `cjk50`, `d100w2` and `d100w15` are fixed by the table; no row carries a second label.

| Fixture | Exact shape | Axis |
| --- | --- | --- |
| Row A, N = 2,000 / 4,000 / 10,000 | a shared prefix under `node_modules` of 500 two-character ASCII components from the alphabet `0123456789abcdefghijklmnopqrstuvwxyz`, chosen by `divmod(index, 36)`; N declared sibling leaves named `l%06d` (seven characters); member id `m%05d`; each declared path is `node_modules/<500 components>/l%06d`; each leaf holds one valid 0.1 manifest; compact separators `(",", ":")`; P = 0; document bytes 3,092,087 at 2,000, 6,184,087 at 4,000 and 15,460,087 at 10,000; exit 0 | declared `Path` retention, the residual R does not fix |
| `wide150` | 200 declared siblings sharing 150 components of 16 ASCII characters each, named `w%015d`, under `node_modules`, each leaf `l%03d` with one valid manifest; compact document, 518,687 bytes; P = 0; exit 0 | component width in `_resolve_members` |
| `cjk50` | 200 declared siblings sharing 50 components of 16 CJK characters each, component `i` built as `chr(0x4E00 + i*16 + j)` for `j` in 0..15, under `node_modules`, each leaf `l%03d` with one valid manifest; compact document written with `ensure_ascii=False`, 498,687 UTF-8 bytes; P = 0; exit 0 | non-ASCII width in `_resolve_members` |
| `d100w2` | 200 declared siblings sharing 100 components of 2 ASCII digits (`%02d`) under `node_modules`, each leaf `l%03d` with one valid manifest; compact document, 68,687 bytes; P = 0; exit 0 | depth at minimal component width |
| `d100w15` | 200 declared siblings sharing 100 components of 15 ASCII characters (`d%014d`) under `node_modules`, each leaf `l%03d` with one valid manifest; compact document, 328,687 bytes; P = 0; exit 0 | depth at realistic width; the pair with `d100w2` isolates width |
| heavy | 1,000 declared members at depth 1, paths `member-%05d`, each with a valid 59,000-byte dense manifest; compact document, 38,087 bytes; no root manifest; exit 0 | the phase R removes |
| heavy-padded | the same 1,000 members at depth 1, paths `member-%05d`, each with a valid 59,000-byte manifest shaped like heavy's but with the `metadata` object of `results[0]` replaced by `{"pad": "<filler>"}`, so the `rows` list is gone and the filler is the only bulk; exit 0 | padded-string control, retained bytes only |
| doc-ascii | one document of exactly 15,600,000 bytes with one real member `member-00000` and its valid manifest; the remainder is one ASCII `metadata.pad` string; exit 0 | document read, decode, parse and validation |
| doc-astral | the same size and shape with an astral `metadata.pad` string written with `ensure_ascii=False`; exit 0 | the same, at 4 bytes per character |
| `v3-load` | the delivered `scale_fixtures.workspace(2_000)` row (`tests/test_scale_memory.py:217`); runs `load_workspace` directly | control for all `load_workspace` routes |
| `v3-load-cap` | the delivered `workspace(10_000)` row under `RUNEVIDENCE_SCALE_WORKSPACE_FULL=1` (`tests/test_scale_memory.py:278-294`); runs `load_workspace` directly | control at the member cap |
| `v3-doc-load` | the delivered 16 MiB document row (`tests/test_scale_memory.py:247`); runs `load_workspace` directly | control for the document-only path |

Every byte count in this table assumes workspace id `"study"`, workspace name `"Study"` and member ids `m%05d`, exactly what `build_member_workspace` (`tests/scale_vectors.py:227`) already writes. A different id, name or id width changes every count, so each builder asserts its stated byte total rather than a computed one.

Every width and depth row uses 200 sibling members under one shared prefix, so the scan skips the prefix at `node_modules` and only the declarations make the members visible. Without that prefix placement the depth rows are refused by `MAX_DEPTH = 64` (`workspace.py:37`, `:1127-1128`) before they can be attribution rows. With it, the scan never descends and every row exits 0.

Heavy manifest recipe, exact: `schema_version` `0.3`; `project` `{"id":"p","name":"P"}`; `runs` `[{"id":"r","name":"R"}]`; `artifacts` `[]`; one `results` entry `{"id":"r","run_id":"r","name":"R","value":1.0,"metadata":{"rows":[...]}}`; `rows` is a list of exactly 7,200 dicts, each `{"i":0}`; compact separators. Then 1,217 ASCII spaces are inserted immediately after `"metadata":{`, which brings the file to exactly 59,000 bytes. The builder asserts the byte count, the 7,200 dicts and the last dict value. heavy-padded uses the same envelope and the same 59,000 bytes, but `metadata` is `{"pad": "<filler>"}`: the `pad` key sits directly in the `results[0]` `metadata` object where `rows` sits in the canonical manifest, and the filler is one string of `59,000 - len(envelope)` ASCII characters. The padded control retains roughly its own bytes; the canonical row's magnitude is measured, not assumed to be 1.4 GiB.

Document rows, exact: both start from the same 147-byte compact base document with `"metadata":{"pad":""}` and one real member. doc-ascii adds 15,599,853 `x` characters. doc-astral adds 3,899,963 U+1F600 characters (15,599,852 UTF-8 bytes) plus one ASCII `x` for the 1-byte remainder, so the total is 15,600,000 bytes either way. Each builder asserts `len(raw) == 15_600_000`. The JSON string is encoded at code points and never splits a 4-byte UTF-8 sequence.

The child runs under `RLIMIT_AS = 2,500,000 KiB` (`tests/scale_harness.py:43`), so an expanding heavy row is capped by the delivered address-space ceiling and a breach is a recorded failure, not an OOM on the host.

### 7.2 Procedure

1. The parent builds the fixture and writes `spec.json` before launch, then starts one fresh child through `scale_harness.run_child` (`tests/scale_harness.py:240`). Every new vector's child-side `prepare` is a no-op over the already-built root: it builds nothing, runs no `discover` and runs no `load_workspace`. The single measured operation is the first and only load in that child.
2. The child writes `5` to `/proc/self/clear_refs` (`tests/scale_harness.py:152`), reads `VmHWM` and `VmRSS` back, and requires the gap to be inside `RESET_TOLERANCE_KB = 512` (`:47`). The baseline is the post-reset `VmHWM` returned by that read (`tests/scale_harness.py:395-397`), not a post-import reading. A failed reset fails the row, it does not skip.
3. Run exactly one operation: the row's CLI command, or `load_workspace` for the v3 controls, with stdout captured or discarded as the row needs.
4. Three runs per row per revision, in the same session, on the same host and filesystem.
5. Report, per run: baseline, absolute post-reset `VmHWM`, delta over baseline, wall time, exit code, and the row's stdout byte length. Report the median and the spread, and keep all three runs in the record.
6. Phase attribution uses six named probe fixtures, one per sample point: `probe-a10k-resolve` and `probe-a10k-scan` on row A at 10,000, `probe-heavy-resolve` and `probe-heavy-scan` on heavy, and `probe-control-resolve` and `probe-control-scan` on heavy-padded, the retained-bytes control. The seam is explicit, not a probe that observes from outside: each probe child is an ordinary row child whose preparation is a no-op, so after that preparation it calls `scale_harness.reset_peak()` and `scale_harness.read_vm()` itself, records the post-reset baseline, arms its own operation timer only after the reset, and takes one sample inside `operation()`: after `_resolve_members` returns (the resolve sample) or at entry to `_iter_manifest_folders` (the scan sample). It returns baseline, sample and peak for the row to record. The delivered `mode == "probe"` branch (`tests/scale_harness.py:376-382`) runs inside the preparation timer, before the reset and before any operation timer is armed, so that branch is **not** the mechanism: a probe built on it is timed and bounded by the preparation budget, not by an operation deadline. A sample at a boundary is a stage high-water mark since that child's reset, never a whole-run peak, and it is labelled as such. Call counters (`read_member_manifest`, `load_manifest`, `_resolve_members` entry) ride on the same probe children. Whole-run peaks come only from the uninstrumented row children, which stay uninstrumented.
7. The child selects its source tree through one additive test-support override, because `tests/scale_harness.py` `child_environment()` (`:234-237`) overwrites `PYTHONPATH` with `PROJECT_PATHS` derived from `__file__`, so a `PYTHONPATH` set by the parent never reaches the child. The mechanism is a `RUNEVIDENCE_SCALE_SOURCE_ROOT` variable read by `child_environment()`: when it is set, the override prepends `<root>/src` and `<root>/packages/runevidence-tensorboard/src` ahead of `PROJECT_PATHS`; when it is unset, the environment is exactly today's. The row records which tree it used. The rejected alternative is running the head's tests from an `11432aa` worktree with a pinned fixture root: it needs a second checkout, a fixture root both trees see, and it adds moving parts without adding evidence. That rejection is about the memory rows only; the byte-comparison arm of section 4.6.2 runs each revision's own CLI in its own subprocess and shares no test runner between the sides.
8. Baseline and head are measured in the same session, on the same host, filesystem and absolute fixture path, with one revision per invocation as in section 7.5. The baseline is the post-reset `VmHWM` on each side. Only rows produced by the final code count. No scratch or other provisional number may be substituted, compared or averaged in.

The override and the new `tests/scale_vectors.py` builders are additive test-support edits. The "no delivered test is edited" rule forbids changing a delivered assertion or test body; it does not forbid adding a helper branch, a probe or a builder. The override is inert unless its variable is set, so no delivered row changes behavior.

### 7.3 Expected result and the pass condition

- Heavy canonical: the removed phase retains one parsed model per member, so this row is expected to fall. The magnitude is measured, and no 1.4 GiB target is asserted. The padded control is reported separately and is not evidence for the canonical row.
- Row A: judged on post-reset deltas, median against median. A run's delta is its post-reset `VmHWM` minus its own post-reset baseline, and the 10,000-member baseline delta spread is 9.26 MiB. Absolute peaks are context only, never the pass condition: the recorded 10,000-member baseline median is 388,012 KiB (378.9 MiB) and the three uninstrumented runs range from about 370.3 to 379.5 MiB. The whole-run median sits 680 KiB above the 387,332 KiB resolve-stage sample inside `_resolve_members`, and the low run's 379,176 KiB (370.3 MiB) is the minimum of three runs, not the representative peak. Removing the manifest loop changes call counts, wall time and retained models, and the peak is set in `_resolve_members`, so no fall is expected and none is required. If a fall appears, report it without a minimum.
- The row A pass condition uses one rule at each of 2,000, 4,000 and 10,000: the head median delta does not rise above the baseline median delta by more than that point's baseline delta spread, defined as the maximum minus the minimum across the three baseline runs at that point. Linearity is a second condition: the three median deltas fit one slope with R^2 at or above 0.99.
- Phase 6 removal is proved by the counter and the release probe together: the `read_member_manifest` counter is zero in `discover`, which proves removal, and every `LoadedMember` weakref is dead at `_iter_manifest_folders`, which proves non-retention on the head. The release probe alone does not prove phase removal, because `11432aa` also releases the members mapping by scan entry. Wall time is recorded as a supporting signal and judged by the same spread rule.
- `wide150`, `cjk50`, `d100w2`, `d100w15`: expected unchanged; they are attribution and regression controls for the resolve phase, at exit 0, judged against the baseline's three-run spread at the same point.
- `doc-ascii` and `doc-astral`: expected unchanged; they show the read, the 16 MiB cap, decode, parse and validation sequence is untouched, judged by the same spread rule.
- `v3-load`, `v3-load-cap`, `v3-doc-load`: expected unchanged or slightly lower, because `data` and `raw` are released before the member loop (section 6). Each is judged by the same spread rule.

No row is a bound. No pass condition requires a fall.

### 7.4 Scale rows are record-only

Every new row in this plan is `scale`-marked and record-only. A record-only row:

- does not call `_assert_report` and does not read or compare `PEAK_BUDGET_MB` or `RATIO_BUDGET`;
- asserts only the report shape, `outcome == "ok"`, the reset gap, the exit code and the row's facts;
- records the delta and the absolute peak without a pass or fail threshold.

Every new row is also opt-in. The row A series, the heavy rows, the document rows, the four attribution controls and the six named probes of section 7.2 step 6 are all skipped unless `RUNEVIDENCE_SCALE_DECLARED_LOAD=1` is set, using the delivered `skipif` pattern. Without it the advisory job's default `python -m pytest -m scale` selection runs none of them, so its documented 3,770 s allocation is unchanged. `v3-load-cap` keeps its own `RUNEVIDENCE_SCALE_WORKSPACE_FULL=1` guard. No production flag and no public option is added; both variables are test support. The delivered v3 rows keep their existing assertions; the new record-only rule applies to the new rows.

### 7.5 Budgets, wall clock and the default suite

Each new row gets one preparation budget and one operation deadline, in seconds, in the delivered harness's units:

| Row | `prepare_budget_s` | `operation_deadline_s` | Child allowance |
| --- | --- | --- | --- |
| Row A, 2,000 | 30 | 240 | 310 |
| Row A, 4,000 | 30 | 480 | 550 |
| Row A, 10,000 | 30 | 900 | 970 |
| heavy | 30 | 120 | 190 |
| heavy-padded | 30 | 120 | 190 |
| doc-ascii | 30 | 120 | 190 |
| doc-astral | 30 | 120 | 190 |
| `wide150` | 30 | 60 | 130 |
| `cjk50` | 30 | 60 | 130 |
| `d100w2` | 30 | 60 | 130 |
| `d100w15` | 30 | 60 | 130 |
| probe `probe-a10k-resolve` | 30 | 900 | 970 |
| probe `probe-a10k-scan` | 30 | 900 | 970 |
| probe `probe-heavy-resolve` | 30 | 300 | 370 |
| probe `probe-heavy-scan` | 30 | 300 | 370 |
| probe `probe-control-resolve` | 30 | 300 | 370 |
| probe `probe-control-scan` | 30 | 300 | 370 |

The child allowance is the delivered formula, `prepare + 10 + op + 30` (`docs/scale-measurement.md:138`). The 10,000-member point is measured at about 660 s per child, so its 900 s deadline is a 1.36x margin; 2,000 and 4,000 scale with N, at about 132 s and 264 s. The 10,000 probe samples are not covered by a 60 s probe allocation: the recorded row A resolve phase alone is 458.84 s at 10,000 members, so `probe-a10k-resolve` and `probe-a10k-scan` each get 900 s, the same deadline as their whole-run row. The heavy probes get 300 s against the heavy row's 120 s operation, and the control probes on heavy-padded get the same 300 s. Each probe child arms its operation timer after its own reset, as section 7.2 step 6 requires.

The new rows are grouped into invocations so that each invocation's worst-case sum stays under the job's 4,800 s (80 minutes, `.github/workflows/ci.yml:97-100`). One revision per invocation, three runs per row:

- Group A, four load-shape rows: `760 x 3 = 2,280 s`.
- Group B, four attribution controls: `520 x 3 = 1,560 s`.
- Group C, row A 2,000 and 4,000: `860 x 3 = 2,580 s`.
- Group D, row A 10,000: `970 x 3 = 2,910 s`.
- Group E, `probe-heavy-resolve` and `probe-heavy-scan`: `740 x 3 = 2,220 s`.
- Group F, `probe-control-resolve` and `probe-control-scan`: `740 x 3 = 2,220 s`.
- Group G, `probe-a10k-resolve`: `970 x 3 = 2,910 s`.
- Group H, `probe-a10k-scan`: `970 x 3 = 2,910 s`.

The two 10,000 probes cannot share a group: `970 + 970 = 1,940 s` per run is 5,820 s over three runs, which is above 4,800 s, so each probe gets its own invocation. The largest group is 2,910 s of 4,800 s. Each group runs once for the baseline source and once for the head source, so the full opt-in set is sixteen invocations for the new rows, plus six for the v3 controls, and the new-row worst case is 19,590 s per revision, about 5.4 hours, accepted once for the final head. Group A for both revisions would be 4,560 s and group B 3,120 s, so either would fit the job limit alone, but the remaining slack is too thin to cover setup and collection. One revision per invocation is therefore the rule. Parent fixture build time sits outside the child allowance and is paid once per session. The default advisory selection is unchanged at 3,770 s of 4,800 s because no new row runs without the opt-in variable. The `docs/scale-measurement.md` allocation table predates these rows, so a refresh of that page is queued in section 10.

The three v3 controls are scheduled separately and are not part of the groups above: `v3-load`, `v3-load-cap` and `v3-doc-load` each get their own invocation per revision, three invocations per revision, each keeping the delivered row's own deadline and child allowance. They are listed in the record separately from the new rows, and the record states which of the three were used, because `v3-load-cap` additionally needs `RUNEVIDENCE_SCALE_WORKSPACE_FULL=1` and a skipped control is not evidence.

The row A series is about 110 minutes for both revisions at three runs, dominated by the 10,000-member point at about 11 minutes per child. With the two 10,000 probes the row A family is about 5.2 hours for both revisions. That cost is accepted once for the final head and is not a per-push job. The full series, all three points at 2,000, 4,000 and 10,000, is gated for final qualification; the 10,000 point alone is not a substitute.

The default suite stays at or below 200 declared members and depth 50, apart from the declaration-only `members-over-cap` row of section 8.2. This plan's own runtime target for the new default module is under 120 s on `ubuntu-latest` and under 180 s on `windows-latest`, inside the job's 10-minute timeout (`.github/workflows/ci.yml:31`); the two target figures are a design target, not a CI-enforced budget.

## 8. Test plan

### 8.1 The new differential suite

One new module, `tests/test_discover_declared_load.py`, default-suite (not scale-marked), plus the `tests/scale_vectors.py` builders of section 7.1. It carries both arms of section 4.6: the pre-R wrapper comparison of 4.6.1, and the base-source comparison of 4.6.2, which is the default path in CI. The implementation adds them; this document only specifies them. The default module asserts behavior and I/O counts, not memory.

The scale rows are added to `tests/test_scale_memory.py` and use the additive source override and the new builders of sections 7.1 and 7.2. Those are additions to test support, not edits to a delivered test. Their budgets are in section 7.5.

The new module changes the test counts recorded in `docs/qualification.md`, so those counts go stale on merge. The refresh is queued as a separate docs PR after merge and is not part of R.

### 8.2 Comparisons

| Target | Cases | Comparison |
| --- | --- | --- |
| `discover` text | accepted flat tree, declared tree, ignored folder, root member, no document | stdout, stderr, exit, member order, error order, byte for byte |
| `discover --json` | the same trees plus a true-key-order payload | JSON bytes byte for byte |
| `discover --check` | a clean member, a member with a check error, a refused tree, and one tree with both a check error and a discovery error | stdout, stderr, exit; the mixed-error row names the `rungraph-discover` payload and asserts exit 1 in both the returned exit code and the payload's `exit_code` field, so check exit 1 wins over discovery exit 2 |
| `init` | fresh root, existing document without `--force`, `--dry-run` text and `--json` | stdout, stderr, payload, no write, written bytes, exit |
| `init --force` | with members and with a discovery error, with and without a prior document, including after a loader refusal | stdout, stderr, payload, written bytes, `.bak` bytes, exit; the loader refusal is `no manifests found`, exit 2, no write and no backup |
| no manifests found, `discover` | empty root, and a root where every manifest is declared under an ignored folder but absent from disk | `discover`: `no manifests found` on the empty root, and the delivered `member ... manifest ... does not exist` refusal from `_manifest_path` (`workspace.py:380`) on the ignored-folder root, exit 2, no write |
| no manifests found, `init --force` | the same two roots | `init --force`: `no manifests found`, exit 2, no write and no backup |
| accepted declared rows | declared-cjk, declared-apos, declared-astral at 200 declared members each, a small 12-leaf declared boundary seam, and a small flat seam as a no-core control | full output and exit identical to `11432aa` |
| delivered refused controls | small seam versions of the over-cap, CJK and fan refusals | one fixed refusal in the same position, members and earlier errors unchanged, exit 2 |
| refusals | bad JSON, over-cap document, invalid document (unknown field, duplicate key, non-finite), a document path that is a directory named `rungraph.json`, an injected `OSError` from `read_member_manifest`, missing folder, symlink component (POSIX-only), same manifest inode, same folder, nested member, duplicate manifests, and the four paired precedence faults of section 4.2 | text, order, exit, and the point of return |
| `MAX_MEMBERS` refusal | `members-over-cap`: a declaration-only fixture with 10,001 declared members, no member folder and no manifest file on disk | `invalid workspace document: ...` carrying `at most 10000 members are allowed` (`workspace.py:250-251`), exit 2, no member check and no manifest read |
| declared plus scanned `P > 0` | a declared tree that also has a bad manifest in a scanned folder, producing earlier errors before the nested block | the full error list, including the `rel: exc` entry, identical |
| Windows rows | case-variant member pair, drive-prefixed declared path, real junction alias through `tests/conftest.py:176` and `:193` | base-source comparison against `11432aa` on `windows-latest` (`.github/workflows/ci.yml:36`), raw bytes, no Linux golden |

The Windows rows in the last table row keep their current skips and now carry a real base comparison, because section 4.6.2 runs on `windows-latest` (`.github/workflows/ci.yml:36`), `macos-latest` (`:46`) and Linux. Every other row runs on all three. The POSIX-only symlink row is the single platform exception, and the macOS entry is one 3.12 combination, so it claims no macOS-only row.

The `members-over-cap` row is the one deliberate exception to the 200-declaration default-suite limit of section 4.6.6. Validation refuses at `workspace.py:250-251` before `_resolve_members` runs, so the row is cheap by construction: it declares 10,001 members, has no member folder and no manifest file on disk, reads no manifest and parses no manifest, and its only cost is one compact declaration document of about 680 KB read, decoded and validated. It therefore needs 10,001 declarations to reach the refusal and cannot be made smaller. It runs in the default `tests/test_discover_declared_load.py` module, is excluded from the 200-member budget, and carries its own 120 s operation deadline instead of that budget.

Two portability notes on the refusals row. The symlink row asserts POSIX symlink refusal semantics and is marked POSIX-only with the existing `skipif(os.name == "nt")` pattern (`tests/test_workspace.py:369`, `:439`, `:451`, `:479`), so it does not run on Windows and no Windows equivalent is claimed here. The document read failure does not depend on a symlink or on a permission bit: it names a directory as `rungraph.json`. The refusal itself is portable, but the exception behind it is not: on POSIX the read raises `IsADirectoryError` and the text carries `Is a directory`, while on Windows the same read raises `PermissionError` and the text carries the platform's own message. The row therefore asserts only what is portable on both platforms: the delivered `cannot read <path>:` prefix, exit 2, and the error's position and order in the list. The suffix is pinned on POSIX as `Is a directory`, or derived from the platform's own `strerror` (`os.strerror(errno.EISDIR)` on POSIX, `os.strerror(errno.EACCES)` on Windows), and no test asserts the exception class across platforms. No `chmod` is introduced.

flat600cjk, flat2000apos and astral420 are not used in this module. They exceed the plan's 200-member default-suite limit and, more importantly, they have no `rungraph.json`, so `discover` never calls the core and they cannot test R. The declared variants keep their axes within the limit: `declared-cjk` uses 15-CJK-character leaf names, `declared-apos` uses apostrophes in leaf names, and `declared-astral` uses astral leaf names, each with 200 declared members, one valid manifest per leaf, and a compact document written with `ensure_ascii=False` where the name needs it. The delivered flat rows stay in the delivered preflight record and, if rerun, are scale-only.

### 8.3 I/O and API pins

- Exactly one read per canonical declared manifest in `discover`: patch `workspace_module.read_member_manifest` with a counter and assert zero calls during `discover` and N calls during `load_workspace` on the same tree. Patch `workspace_module.load_manifest` and assert N calls per `discover` run. The counts are scoped to canonical paths because of the `./a` divergence in section 5.
- Zero `load_workspace` calls in `discover`, asserted by patching `workspace_module.load_workspace` with a raising counter and running the accepted and refused rows.
- The core is private: assert the name starts with `_`, that no public doc page names it, and that no module re-exports it.
- The indexed form is pinned by AST, not by name text. The only `_load_workspace_core` call in `discover` sits in a `Subscript` node's `value`, and that subscript's index is the constant `2`; the call node is not an assignment target, and the tuple it returns is never bound to a name. The subscript expression (the document) may be assigned. A bound tuple fails the AST pin even if every name in it is `_`.
- A runtime release pin backs the AST pin. Wrap `_resolve_members` to capture a `weakref.ref` to every `LoadedMember` in the returned mapping, run `discover`, and at `_iter_manifest_folders` call `gc.collect()` and assert every weakref is dead. A bound or retained mapping keeps them alive and fails.
- `load_workspace` is unchanged: `inspect.signature` still takes one `target`, the return is `LoadedWorkspace`, its fields are exactly `root`, `path`, `document`, `members`, and the members mapping is fully populated with manifests and digests on success.
- The removed loop's exception parity uses the section 4.5 inputs (an injected `OSError` at `read_member_manifest`, invalid JSON, schema-invalid, recursion depth, non-UTF-8, over 50 MiB). Missing and symlinked manifests are asserted separately as pre-loop `_manifest_path` refusals, not as parity cases. The symlink assertion is POSIX-only and carries the existing `skipif(os.name == "nt")` pattern (`tests/test_workspace.py:369` and similar); no Windows equivalent is claimed. The document read failure uses a directory named `rungraph.json` and asserts the portable part only: the `cannot read <path>:` prefix, exit 2, and the error's position and order. On POSIX the suffix is pinned to `Is a directory`; on Windows the suffix comes from the platform's own `strerror` for `EACCES`, and neither the suffix literal nor the exception class is asserted across platforms. No `chmod` is used anywhere in this plan. The read seam asserts the outward output is unchanged and that the patch fired once per declaration, so the caught family is exercised without depending on file permissions.

### 8.4 Runtime budget

The new default suite must finish in under 120 s on `ubuntu-latest` and under 180 s on `windows-latest`, both design targets inside the existing 10-minute job timeout (`.github/workflows/ci.yml:31`). Its largest fixture that declares members with manifests is held to 200 declared members and depth 50, the plan's default-suite size limit; the one exception is the declaration-only `members-over-cap` row of section 8.2, which reads no manifest and carries its own 120 s deadline. The row A points, the heavy rows, the document rows, the four attribution controls, the six named probes and `v3-load-cap` are scale-only and opt-in as in sections 7.4 and 7.5.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A copied body instead of one core, so `discover` and `load_workspace` drift | The differential suite pins both routes on the same tree, and an AST pin asserts `discover` contains no `path.read_bytes()`, no `json.loads` and no `Workspace.model_validate`, plus one indexed `_load_workspace_core` call |
| Behavior drift in an error text or its order | The refusal table of section 4.2 is asserted line by line, including the two unprefixed parse-hook refusals, and the differential rows compare the full error list, not just the first entry |
| An accidental public API (`manifests=False`, a public core, a new dataclass) | Section 3.4 is asserted: signature pin, name pin, docs pin, no new type in the diff |
| Assuming `discover` reads a field it does not | The exception-parity rows and the `LoadedMember.error` reader grep (section 4.5) are tests, and the implementation PR states the grep result |
| A test that assumed two reads and is edited quietly | The I/O pin of section 8.3 asserts the counts; any change to a delivered test is listed in the PR body with its reason, and no delivered output may change |
| A later edit reintroduces the four-name unpack and retains the members mapping | The AST pin plus the weakref release pin fail if the mapping survives `_load_workspace_core`, so the removed phase cannot come back silently |
| Treating a fall on row A as the goal | Section 7.3 states the peak is set in `_resolve_members`, accepts no rise beyond the baseline's three-run spread, and does not require a fall |
| A published bound claim | Sections 1.4, 6 and 7.3 forbid it, and the implementation PR repeats that R is a measured reduction |
| Performance regression from the helper call | The helper adds one call and one four-tuple per load; the v3 controls must stay within the baseline's three-run spread at the same point, and `discover` saves one parse and one retained model per declared manifest |
| The 10,000-member fixture costs a long time per run, about 11 minutes, because the `.parents` scans are O(n * depth): about 5.02M parent visits at 10,000 members at row A's depth | The row is scale-only and opt-in, uses its own 900 s operation deadline and the opt-in guard of section 7.4, and is run once on the final head rather than on every push |
| The released `data` and `raw` change a control row's peak | Section 6 discloses it, section 7.2 requires a same-session baseline, and a rise beyond the baseline's three-run spread is investigated and reported |
| A golden silently regenerated from the head | Goldens are capped, large ones become `sha256` plus length, and every capture pins the command and the `11432aa` capture commit |
| The baseline is measured from the wrong source tree | Section 7.2 step 7 replaces `PYTHONPATH` with an explicit source-root override, and every row records the selected tree; a row without it fails |
| A base-source arm that silently compares `HEAD` with `HEAD` | The materialization step fails the job rather than skipping, the arm asserts the base worktree's `rev-parse HEAD` is `11432aa`, and it asserts the two `PYTHONPATH` roots are different paths |

## 10. Queued residuals

Each of these needs its own design. None is part of R and none may be folded into the implementation.

- Rows B, C, D and E from the earlier residual set, with their numbers and their unverified provenance. The recorded C to E figures stay queued and outside R: the padded-manifest shapes at 321.50 MiB (`discover --json`) and 321.45 MiB (`init`), the larger padded child at 354.92 MiB, and the retained-error shape at 1,424.85 MiB (`--json`) and 1,196.82 MiB (`init`). Row B's 319.81 MiB label is unresolved and must be re-measured before any use.
- The heavy-manifest residual for the other `load_workspace` routes. `init` runs `discover`, so it gains R. `validate`, `graph`, `report`, `impact`, `compare`, `matrix`, `db-check`, `runs`, `stats`, `leaderboard` and `db-export` still call the full `load_workspace` and still retain one manifest model per member. Two specific routes belong here: `_author` at `src/runevidence/rungraph_cli.py:684`, which every patch route uses, and the baseline load at `src/runevidence/workspace_consumers.py:423`, which loads a second full workspace.
- Row A path retention inside `_resolve_members`, and the trie direction that would bound it. The 2,000 / 4,000 / 10,000 rows keep it visible.
- The work before any per-member check: the document read at `:445` is bounded to cap + 1 bytes and the 16 MiB check at `:448` runs at the end of that read, and decode, parse and validation at `:451-457` run before `_resolve_members` at `:458`. The byte cap bounds the read itself. That bound is the design in `docs/pre-cap-read-rfc.md` and is not yet implemented; the current code still reads the entire file at the seam.
- Any per-manifest byte cap. It is new public behaviour on its own and must agree on text between `read_member_manifest` and `load_manifest`.
- Write-side asymmetry: `save_workspace` (`:1302`) has no byte gate and no component gate, and `canonical_document` (`:1271`) checks neither, so `init` and `apply_patch` can write a document the loader later refuses at `:448`. `apply_patch` also resolves the patched document before saving (`:1486`), so an over-cap list pays a full `_resolve_members` and is written anyway.
- The `--force` refusal text, which is untested: `init --force` after a loader refusal is inferred from `:132-135` and reports `no manifests found` only because `:1172` returns with empty members. Section 8.2 adds the comparison, but the text is still not separately pinned.
- The `db-export` side, which reads through `load_workspace` and therefore keeps the declared-manifest retention. It gains only the earlier release of `data` and `raw`, not the phase R removes. `db-import` is unaffected.
- The `docs/scale-measurement.md` refresh. Its allocation table predates the new rows of section 7.5, so its budgets, its vector list and its 3,770 of 4,800 s sum need updating once the rows exist. It is a separate docs PR after the implementation, not part of R.
- The `docs/qualification.md` count refresh after the new default-suite module lands. It is a separate docs PR after merge.

## 11. Acceptance criteria

- No unresolved blocker remains on the mechanism. Sections 4.6, 7 and 8 are the verification plan.
- The mechanism is one shared private core with one body. No copied sequence, no public parameter, no second public entry point, no new public type.
- Byte-identical is defined (section 4.1), testable, and backed by a differential plan that runs on the final code (sections 4.6 and 8), including the base-source arm against `11432aa` on Linux, Windows and macOS with a materialization step that fails the job rather than skipping. No cross-platform committed golden is the CI mechanism, and no live diff is local-only.
- No bound claim anywhere: no global 300 MiB claim, no `U <= 100 MiB` claim, no additive `F0 + U + N` claim. R is a measured reduction and the residual stays open.
- `P7`, `PEAK_BUDGET_MB = 300.0`, the 2.5x bound, `NESTING_BUDGET_MB = 200.0` and `144_004_437` B are untouched, as are both refusal texts and exit 2.
- No public behavior change on any route: same output, same errors, same order, same exit codes, same written and backup bytes.
- No existing delivered test assertion is modified or weakened. New rows, builders and the source-override seam are additive, including the source override of section 7.2 step 7 and the new `tests/scale_vectors.py` builders. No new scale row asserts `PEAK_BUDGET_MB` or `RATIO_BUDGET`.
- Row A is accepted on no rise beyond the baseline's three-run spread and on linearity, never on a required fall. The heavy row's magnitude is measured, not targeted.
- The runtime release pin of section 8.3 is an acceptance criterion, not an optional extra.
- The measurement plan, its budgets and the differential plan are executable as written on the final code, with one canonical fixture generator in the repo test support.
- The implementation PR is separate and carries no scope beyond sections 3, 4, 5 and 8.
