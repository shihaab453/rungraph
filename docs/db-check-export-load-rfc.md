# db-check and db-export load (design RFC): direction A, scoped

Status: design proposal, documentation only, v3. Nothing is implemented by this document. It is written against `main` at `5255dd4099e7f43ec089df2095967c7bb55688ba` (`5255dd4`). It changes no source, test, schema, cache, export, flag, writer, release or authority. The comparison base for delivered behavior is `194ebf470ef9d3a1489338d6f57b1f3581746661` (`194ebf4`); `git diff --name-only 194ebf4 5255dd4 -- src/` is empty.

Scope of this document: direction A, scoped to `db-check` and `db-export` and nothing else. It is a smaller unit than R, and R is its precedent. It adds no cap, refusal, text, exit code, field, flag, schema, cache format, export format, writer, release, authority or public API. No number below is a bound. Every measured, indicative, arithmetic or directional label is stated where the number appears. The implementation scope includes two edits to `.github/workflows/ci.yml`: the second pinned base in section 7.5, and raising the test job from 12 to 15 minutes for the measured reason in sections 7.4 and 7.5. No other workflow change is in scope.

## 0. Changes in this version

v3 folds the earlier items into one text: the corrupt-cache row is corrected to the delivered `table-missing` parity output, a separate injected open-failure row pins `database-unreadable` and digest order, the test job gains a measured timeout raise, manifest-size invariance uses per-row three-run medians against the same-route control band, and the anchors, counts and uncaught-class wording are corrected. No mechanism, scope or non-goal changes.

## 1. Summary and scope

### 1.1 The two call sites

`db-export` at `src/runevidence/rungraph_cli.py:553` calls `load_workspace` at `:556`, then `export_workspace` (`src/runevidence/workspace_db.py:116`). `db-check` at `src/runevidence/rungraph_cli.py:578` calls `load_workspace` at `:580`, then `check_workspace` (`src/runevidence/workspace_db.py:193`). Those are the only two routes in this unit.

`load_workspace` (`src/runevidence/workspace.py:464-475`) first calls the existing private core `_load_workspace_core` (`:441-461`), which returns the root, the document path, the validated `Workspace` and the resolved member mapping from `_resolve_members` (`:388-438`). It then runs the member manifest loop at `:468-474`: for every member it calls `read_member_manifest` (`:470`), parses through `parse_manifest_source` (`:471`), and stores a `Manifest` model and a digest on `LoadedMember.manifest` and `LoadedMember.manifest_digest` (`:269-275`). Nothing on the two routes in scope releases that mapping until the route ends.

### 1.2 The change

At the two call sites, call `_load_workspace_core` instead of `load_workspace`, keep the returned document, root, path and resolved member mapping, and construct the existing `LoadedWorkspace` from them at the call site. No member manifest loop runs on either route. `check_workspace` still receives the document and the document path. `export_workspace` still receives the document, reads the document digest from `loaded.path`, and uses each resolved member's `manifest_path` for the export target refusal. The member content read is removed; the resolved member map is retained because the refusal needs it.

No public parameter, no second public loader, no `document_only` keyword, and no change to `load_workspace` or to `LoadedWorkspace`.

### 1.3 Non-goals

The five row routes (`compare`, `matrix`, `runs`, `stats`, `leaderboard`) are not in this unit. The full-set routes (`validate`, `graph`, `report`, `report --baseline`, `impact`, `_author`) are not in this unit. There is no cap, refusal, refusal text, schema, cache format, export format, flag, writer, release or authority change. `P7` is untouched. `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`, `MAX_WORKSPACE_BYTES` (16 MiB), `MAX_MEMBERS` (10,000), `NESTING_BUDGET_MB = 200.0` and `CONSTRUCTION_LIMIT_BYTES = 144_004_437` are unchanged.

### 1.4 R is the precedent

R (`docs/discover-declared-load-rfc.md`) moved `discover` onto the same private core and removed one duplicated member read. This unit reuses that core with no edit to it and removes the same loop on two routes whose consumers never read a parsed member. It is smaller than R: one shared core already exists, the call-site change is two functions, and no new loader, tuple contract or route-side indexing rule is introduced.

## 2. Problem and evidence

### 2.1 The retained work

`load_workspace` reads and parses every member manifest at `workspace.py:468-474` and retains one `Manifest` model and one digest per member. That is the work this unit removes on two routes. The historical pre-R anchor for the same loop is `workspace.py:461-467` at `11432aa`; the line moved when R extracted the core, and the code is the same.

### 2.2 What each consumer actually reads

- `check_workspace` (`workspace_db.py:193-247`) reads `loaded.document` at `:211-223` and the document digest at `:202`. It never reads `loaded.members`, `item.manifest`, `item.manifest_digest` or `item.error`.
- `export_workspace` (`workspace_db.py:116-185`) reads `loaded.document` at `:131-160`, the document digest at `:130`, and `loaded.members` only through `_refuse_export_target` (`:106-113`), which reads `item.manifest_path` at `:112`. It never reads `item.manifest`, `item.manifest_digest` or `item.error`.
- The `m.manifest` expressions at `workspace_db.py:137` and `:211` are fields of a document `Member` (the manifest file name string), not the parsed `LoadedMember.manifest` model. No code in `workspace_db.py` reads the parsed model.

### 2.3 Evidence, every figure labelled

The canonical heavy fixture is 1,000 declared members at depth 1, paths `member-%05d`, 59,000-byte dense schema 0.3 manifests, a compact 38,087-byte document, and `P = 0` (`docs/scale-measurement.md:303-309`).

| Quantity | Value | Label |
| --- | --- | --- |
| Old `discover` route peak delta at the pre-R commit | 1,393.18 MiB | Measured, one run, indicative |
| `db-check` peak delta on the heavy fixture | 1,391.75 MiB | Indicative, one run |
| `validate` peak delta on the heavy fixture | 1,400.35 MiB | Indicative, one run |
| `discover` peak delta after R at `194ebf4` | 8.07 MiB | Measured, the target class (`docs/scale-measurement.md:324-326`) |
| `read_member_manifest` calls, `discover` pre-R to post-R | 1,000 to 0 | Measured on the same row |

The 1,391.75 MiB `db-check` and 1,400.35 MiB `validate` figures are one indicative run each, not three-run medians and not constants. The 1,393.18 MiB figure is a one-run measurement of the old `discover` route on the same fixture, not a measurement of `db-check` or `db-export`.

### 2.4 The per-member figure

The 1.396 MiB per member figure is the indicative mean of the two 1,000-member runs above: `(1391.75 + 1400.35) / 2 / 1000 = 1.39605` MiB. It is not a constant and it is not measured for `db-export`. It describes this dense 59 KB shape only, and it is used below only for labelled arithmetic.

## 3. Mechanism

### 3.1 The exact call-site edits

Add `LoadedWorkspace` and `_load_workspace_core` to the existing `from .workspace import (...)` block at `src/runevidence/rungraph_cli.py:16-27`. Replace only the loader call in each route. `cmd_db_export` (`:553-575`) becomes, in full:

```
def cmd_db_export(args: argparse.Namespace) -> int:
    """Export a workspace to a derived SQLite cache; rows 8, 9 and 12 print the envelope only."""
    try:
        root, path, document, members = _load_workspace_core(Path(args.root))
    except WorkspaceError as exc:
        return _error("db-export", "workspace", str(exc))
    except OSError:
        return _error("db-export", "workspace", EXPORT_WRITE_FAILED)
    loaded = LoadedWorkspace(root=root, path=path, document=document, members=members)
    try:
        data = export_workspace(loaded, args.output, force=args.force)
    except NoAbsenceClaim as exc:
        return _error("db-export", "workspace", str(exc))
    except UnicodeError:
        return _error("db-export", "workspace", EXPORT_WRITE_FAILED)
    except ValueError as exc:
        return _error("db-export", "workspace", str(exc))
    except (OSError, sqlite3.Error):
        return _error("db-export", "workspace", EXPORT_WRITE_FAILED)
    if args.json:
        _print_json(data)
    else:
        print(f"Wrote {data['path']} ({data['counts']['members']} members).")
    return EXIT_OK
```

The `except OSError` arm stays attached to the core call, not to `export_workspace`, and `LoadedWorkspace` is constructed after both arms. The core can still raise `OSError` from `_resolve_members`, because the folder and manifest `lstat` calls sit there and the base route caught the same `OSError` at the same place. `cmd_db_check` (`:578-590`) becomes the same shape at `:579-582`:

```
    try:
        root, path, document, members = _load_workspace_core(Path(args.root))
    except WorkspaceError as exc:
        return _error("db-check", "workspace", str(exc))
    loaded = LoadedWorkspace(root=root, path=path, document=document, members=members)
```

Everything else in both functions is unchanged: the `NoAbsenceClaim`, `UnicodeError`, `ValueError` and `(OSError, sqlite3.Error)` handling around the consumer, the JSON and text emission, and the exit codes. The core raises the same `WorkspaceError` texts in the same order as the corresponding part of `load_workspace`.

The function bodies of `cmd_db_check` and `cmd_db_export` contain no `read_member_manifest` call, no `parse_manifest_source` call and no loop over `loaded.members` or over the core's member mapping.

### 3.2 What each consumer receives

| Call site | Receives | Reads |
| --- | --- | --- |
| `check_workspace` | `LoadedWorkspace` with the core's document, path and resolved members | document (`:211-223`) and `loaded.path` digest (`:202`) |
| `export_workspace` | the same `LoadedWorkspace` | document (`:131-160`), `loaded.path` digest (`:130`), and each member's `manifest_path` in the refusal (`:112`) |

The resolved members keep `member`, `folder` and `manifest_path`. They carry `manifest = None`, `manifest_digest = None` and `error = None`, which no consumer on either route reads. Resolution still runs in full, in declaration order, with the same refusals as today.

### 3.3 Forbidden shapes

- A copied body inside `cmd_db_check` or `cmd_db_export` that repeats the read, cap, parse, validate and resolve sequence instead of calling `_load_workspace_core`. The core exists and two copies would drift on refusal order.
- A public `document_only` or `manifests=False` parameter on `load_workspace`, a second public loader, or a new public type or dataclass.
- Making `_load_workspace_core` public, adding it to a public docs page, or re-exporting it from `runevidence/__init__.py`.
- Passing `LoadedMember` objects whose `manifest` is a stub, a sentinel or a lazy proxy. The consumers read neither the model nor the digest, so the fields stay `None` as the core returns them.

## 4. Behavior preservation

### 4.1 Byte identity and the state it is scoped to

The parity contract covers rows that complete at `194ebf4` while both trees see equivalent filesystem and database state: the same document bytes, the same member and folder bytes, the same names, modes, sizes, symlink targets and inode identities, and the same cache file bytes. Under that condition, byte-identical means:

- identical raw stdout bytes and raw stderr bytes, and an identical exit code, for `db-check`, `db-check --json`, `db-export`, and `db-export --json`;
- identical cache bytes written by `db-export`, compared as raw bytes, including the SQLite header and every page;
- identical `db-check` payload bytes, including key order, because `_print_json` (`rungraph_cli.py:60-61`) is untouched;
- identical delivered refusal texts and exit 2, including `EXPORT_MEMBER` (`workspace_db.py:91`) and the other export target refusals.

Two things differ and are not output. The first is atime on the member folders and manifests, because the removed protected read touched them and the head does not. The second is the side effect of that protected walk itself, the descriptor set it opened while it ran and the extra Windows read-only reopen. Neither is part of stdout, stderr, exit or the cache bytes, and neither is asserted.

The comparison is by subprocess against the pinned `194ebf4` tree, on the same absolute fixture path. Uncaught tracebacks are excluded, for the reason in section 4.4.

### 4.2 The export target refusal still resolves

`_refuse_export_target` (`workspace_db.py:106-113`) still iterates the resolved map and still compares `output` with `item.manifest_path` at `:112`. Eager and complete member resolution therefore stays: a declaration whose folder or manifest is missing, a symlinked folder, a symlinked manifest, two declarations naming the same inode or folder, and a nested member are all still refused before the export writes anything. `EXPORT_SYMLINK`, `EXPORT_DOCUMENT`, `EXPORT_MEMBER`, the overwrite refusal and the staged write path are unchanged.

The delivered tests that pin the member path refusal are `tests/test_workspace_db.py::test_workspace_db_export_refuses_its_inputs` (`tests/test_workspace_db.py:440`), which asserts the refusal text and that both input bytes are unchanged, and `tests/test_workspace_db.py::test_workspace_db_export_refuses_a_hard_link_to_an_input` (`:462`), the same path through a hard link. Both must pass unmodified, and the new module repeats both rows against the base.

### 4.3 The document digest position

`export_workspace` calls `_refuse_export_target` (`workspace_db.py:118`), then `_guard_export_target` (`:119`), then raises the overwrite refusal at `:121` before reading `loaded.path.read_bytes()` at `:130`. `check_workspace` checks that the database file exists (`:195`), opens it (`:198-201`), then reads the digest at `:202`. The core returns the same `path` object that `load_workspace` returned, so both reads stay at the same position and hash the same bytes.

A test pins this three ways and needs a real open failure, not only a missing path. On success it counts exactly two reads of the document path, one in the core and one for the digest. On a guard failure, an existing output without `--force`, it counts one read, because the refusal raises at `:121` before `:130`. On an injected open failure, a child that patches `runevidence.workspace_db.sqlite3.connect` to raise `sqlite3.OperationalError` in both the base and head processes, it asserts the `database-unreadable` text, exit 2, and one read, because `check_workspace` returns at the connect arm at `:198-201` before the digest at `:202`. A missing `--db` path is a separate row: `check_workspace` returns `database-not-found` at `:196`, also before the digest.

### 4.4 No member read, ignored manifests, and the removed crash class

After the change, the two routes make no `read_member_manifest` call and no `parse_manifest_source` call for a member manifest. The loop's three caught families (`ManifestLoadError`, `OSError`, `ValueError`) cannot occur on these routes because they only arose inside that loop. A member whose folder or manifest is missing, symlinked, duplicated or nested is still refused by `_resolve_members` exactly as today.

A manifest that is present but fails a content read or parse is ignored by both routes before and after, because neither route reads `item.manifest` or `item.error`. The conflict fixtures that reach the removed loop's caught arms are therefore differential rows that assert unchanged stdout, stderr and exit: invalid JSON, a schema-invalid document, a deeply nested document, and an unreadable manifest.

On the base, the loop can raise any exception outside those three families, and the uncaught class is the `MemoryError` class: a resource exhaustion such as `MemoryError` from a very large document is the example, not the whole list, and anything else the reader or the validator can raise outside the three caught families escapes the same way. `parse_manifest_source` converts `RecursionError` to `ManifestLoadError`, so a deeply nested manifest is caught by the loop rather than raised past it and is not an example of the uncaught class. Each uncaught exception escapes `load_workspace` and the route. After the change the exceptions from the removed member loop are no longer reachable from `db-check` or `db-export`, so a shape that crashed on the base inside that loop may now complete. The document read is unchanged on this unit's declared base: both routes still call `_load_workspace_core`, which reaches `path.read_bytes()` at `workspace.py:447` on this document's declared `5255dd4` base, so the document-read `MemoryError` remains there. The bounded seam specified by `docs/pre-cap-read-rfc.md` and delivered in the pre-cap read feature removes it on the head, and this unit itself does not remove it. This is disclosed and is not part of the contract: only rows that complete on the base are in the parity contract.

## 5. Memory statement

The structural claim is scoped to the load phase and the workspace state it retains. On `db-check` and `db-export` that state is O(document + resolved members). The document term is the retained `Workspace` model, capped by `MAX_WORKSPACE_BYTES`. The transient read bytes, the JSON parse tree and the validation input are released once the model is built. The resolved-members term is one `LoadedMember` per declaration, each holding a `Member` reference and two `Path` objects, and the resolution bookkeeping (`seen_files`, `paths`, the resolved list and its index) is transient. No `Manifest` model and no manifest source bytes are retained after the core returns. No numeric bound is claimed.

Two other phases have their own terms, and neither is changed by this unit. The check phase reads cache rows into per-table sets and builds sorted mismatch lists, so its term is bounded by the cache file, not by a rungraph cap. The export phase classifies an existing output, which reads up to `MAX_AUTHORITY_BYTES` (128 MiB) at `db_export.py:51`.

The full-set residual stays open: 1x for `validate`, `graph`, `report` and `impact`, and 2x for `_author` and `report --baseline`, because `_author` keeps the loaded set alive while `apply_patch` re-resolves and re-parses, and `--baseline` loads a second workspace. At the indicative 1.396 MiB per member, the 10,000-member arithmetic is 13,960 MiB at 1x and 27,920 MiB at 2x. That is arithmetic on the indicative figure, not a measurement and not a bound. A 10,000-member row does exist for `discover`, R's row A, so the arithmetic is illustrative rather than unexercised scale.

The five row routes are a separate measured increment. Each is admitted only after its own parity measurement and its own reduction measurement, because retained rows rather than retained models can dominate them. None is admitted by analogy to `db-check`.

## 6. Falsifiers and measurement

### 6.1 The counters and what they prove

Patch these three names in a child process: `runevidence.workspace.read_member_manifest`, `runevidence.manifest.parse_manifest_source`, and `runevidence.rungraph_cli.load_workspace`. The second is the source module, not the `workspace` module attribute, because `load_workspace` imports the name lazily at call time. The third is the CLI's bound name, not `runevidence.workspace.load_workspace`, because `rungraph_cli` imported it directly at `:16-27`. Patching the wrong attribute is the failure mode this section exists to catch.

A positive control runs on the same tree, the same fixture and the same child harness, calls `load_workspace` directly, and asserts exactly N `read_member_manifest` calls and N `parse_manifest_source` calls for N declared members. Without it, a wrong patch target would satisfy the zero counter vacuously.

The zero claim is scoped to member loading. `db-export` still classifies an existing output by parsing it at `db_export.py:466` when the output looks like a manifest, and `db-check` still reads the `--db` file. Neither is a member load. The guarantee is that no member manifest is loaded, not that no file named like one is read.

### 6.2 The same-route control

The control runs on the base tree at `194ebf4` with the loop body disabled in the child: the child replaces `load_workspace` with a function that calls the core, constructs `LoadedWorkspace` and returns it without the member loop, then runs the route. That is the same route, same consumers, same document, with only the loop removed. It separates "the loop is gone" from "the process got cheaper for another reason".

On the head there is no loop to disable, so the control is the base-with-loop-off row and it is measured on the base only. The control is a measurement aid, never shipped as a mode, a flag or a public parameter.

### 6.3 The differential rows

Both routes are compared by subprocess against a materialized `194ebf4` tree at the same absolute fixture path. The minimum set is: a success row; a cache-drift row, where the cache is valid but one row differs so `db-check` exits 1; a missing-database row, where `--db` does not exist and `database-not-found` is returned with exit 2; a corrupt-cache parity row, where a cache with a corrupted header still opens under SQLite and `db-check` reports the delivered `table-missing` mismatches with exit 1, byte-identical on the base and head; and a loader-refusal row, a declaration that `_resolve_members` refuses. To those are added the manifests that reach the removed loop's caught arms: invalid JSON, schema-invalid, deeply nested, and an unreadable manifest (mode 000 as a non-root POSIX user, skipped elsewhere).

A separate open-failure row injects a connect failure in both the base and head child processes, by patching `runevidence.workspace_db.sqlite3.connect` to raise `sqlite3.OperationalError`. Both sides must print the `database-unreadable` text with exit 2. This row also pins digest order: the child counts reads of the document path, and the open failure must show one read, from the core, with no digest read, because `check_workspace` returns at the `sqlite3.connect` arm (`workspace_db.py:198-201`) before `loaded.path.read_bytes()` at `:202`. The success row shows two reads and the guard-failure case shows one read, as section 4.3 states.

`db-export` uses one absolute output path for both sides in sequence, and the output file is removed between the two runs, so the written cache bytes are compared in the same location and no run sees the other's file. Two export rows depend on that state: a non-existent output, which is the ordinary success write, and a `--force` row over an existing output. The existing-output row also pins the overwrite refusal without `--force` on the base and head. The export member refusal is a row of its own, with the output set to a member manifest and to a hard link of one, asserting `EXPORT_MEMBER`, exit 2 and untouched input bytes.

### 6.4 Manifest-size invariance

The falsifier is not a slope in N. At fixed N = 1,000, the head delta must not grow with manifest size beyond the same-route control band. Three rows carry it: `heavy`, the 59,000-byte dense manifest from `build_declared_heavy`; `heavy-padded`, the same 59,000 bytes with padding rather than rows, from `build_declared_heavy_padded`; and `small`, 1,000 declarations whose member manifest is a minimal valid file of a few dozen bytes. All three rows reuse the exact 38,087-byte `HEAVY_DOCUMENT_BYTES` workspace document (`tests/scale_vectors.py:302`), so only the member manifest size varies.

Each row's delta is the median of its three fresh-child runs, and the head median is compared against the same-route control median with the band rule of section 6.5: the head median must be at most the control median plus the larger of the control's three-run spread and a floor of 8 MiB, or at most 2.0 times the control median. The floor is 8 MiB, near the 8.07 MiB `discover` reference class, and the multiple is 2.0, the same as section 6.5. The `small` row is never compared against the heavy rows; each row is compared only with the control for its own route.

All three rows run under the opt-in guard of section 6.6, so the unit does run them. If a later revision drops the `small` row, the size-invariance claim is carried only by the heavy and heavy-padded contrast plus the structural argument of section 5, and that limitation must be recorded rather than implied.

### 6.5 Acceptance

Acceptance is three fresh-child runs per route per revision, on the base and on the head, with reset proof, on the same host, filesystem and absolute fixture path in one session. Three fresh runs means three distinct invocations with three distinct spec names and three distinct output paths, never one `_measure` call repeated. All three runs are recorded with baseline, absolute `VmHWM`, delta and wall time.

The base row must show 1,000 `read_member_manifest` calls and 1,000 `parse_manifest_source` calls; the head row must show zero of each. The head median delta must be at most the control median delta plus the larger of the control's three-run spread and the 8 MiB floor, or at most 2.0 times the control median. The 8.07 MiB `discover` row is a reference for the class, not the rule. Parity alone is not acceptance: a row that preserves output but does not meet this rule fails acceptance.

### 6.6 The scale vector, deadlines and opt-in guard

Add one additive test-support vector, `declared_db`, in `tests/scale_vectors.py`, reusing `build_declared_heavy` (`tests/scale_vectors.py:469`) and `build_declared_heavy_padded` for the heavy rows and a new small-manifest builder for the third. Its spec carries `route` in `{"db-check", "db-export"}`, the `db` cache path for `db-check`, and the `output` path for `db-export`. The parent builds the cache for a `db-check` row before the child starts, outside the measured operation, from a `LoadedWorkspace` it constructs with `_load_workspace_core`, so the cache never depends on `load_workspace` having run; the parent records the cache's sha256 in the row. The child's operation calls `rungraph_cli.main` with that route, sends stdout to a temporary sink, and reports exit code, `read_member_manifest`, `parse_manifest_source`, output bytes and source root.

The recorder is DB-specific, or it supplies `load_manifest` and `resolve_members` alongside `read_member_manifest`, because the delivered shared recorder prints all three whenever `read_member_manifest` is present and would raise on a partial fact set.

Each row gets `prepare_budget_s = 30` and `operation_deadline_s = 120`, with the delivered child allowance `prepare + 10 + op + 30 = 190` s. The six rows, three fixtures across the two routes, are opt-in under the existing `RUNEVIDENCE_SCALE_DECLARED_LOAD=1` guard in `tests/test_scale_memory.py:805-811`; no new environment variable and no production flag is added. The rows are record-only: they assert the report shape, the reset gap, the exit code and the row's facts, and they do not read `PEAK_BUDGET_MB` or `RATIO_BUDGET`.

## 7. Tests

### 7.1 A new differential module

Add `tests/test_db_check_export_load.py`, default-suite and not scale-marked, plus the additive vector and rows of section 6.6. The module covers every row of section 6.3, the document and digest pins of section 4.3, the counters and positive control of section 6.1, and the AST pin of section 7.2. It shares one head run per scenario across its arms and rebuilds each fixture at the same absolute path before each child, as the delivered differential module does, so a row costs three children instead of four.

### 7.2 API, AST and digest pins

An AST test parses `src/runevidence/rungraph_cli.py` and asserts that the `cmd_db_check` and `cmd_db_export` bodies contain a call to `_load_workspace_core`, contain no call to `load_workspace`, contain no call to `read_member_manifest` or `parse_manifest_source`, and contain no loop over the member mapping.

The same pin resolves the core call's four-name tuple target and requires the `LoadedWorkspace(...)` construction in the same body to pass those exact names, `members=members` included. Without that, an empty mapping would satisfy a pin that only looks for the constructor.

A companion pin asserts that `inspect.signature(load_workspace)` still takes one `target`, that `LoadedWorkspace` still has exactly `root`, `path`, `document` and `members`, that `_load_workspace_core` is still module-private and not re-exported, and that the core is still the function immediately above `load_workspace` in `workspace.py`.

### 7.3 No delivered assertion changed

Every delivered row in `tests/test_workspace_db.py`, including `test_workspace_db_export_refuses_its_inputs` and `test_workspace_db_export_refuses_a_hard_link_to_an_input`, stays as delivered. The new module, the `declared_db` vector and its rows are additive. If a delivered test changes because of this unit, implementation stops and reports it before proceeding.

### 7.4 The default-suite budget

The new default module is a design target of under 90 s on `ubuntu-latest` and under 120 s on `windows-latest`. Both figures are the new module's own wall time with both baselines active, not the whole job. The worst recorded test leg on `5255dd4` is about 671 s of the 720 s cap, and the docs-only head `f6e3713` took 644 s, so a module that meets 120 s would push the slowest leg past the 12-minute cap. This unit therefore raises the test job from 12 to 15 minutes, per section 7.5, and the 15-minute cap covers the full-suite leg plus that increment: about 671 + 120 = 791 s against 900 s, about 109 s of headroom. No scale or operation deadline moves. The module declares at most 50 members with manifests and depth 10. The 1,000-member heavy rows run only under the opt-in guard of section 6.6, so the default advisory selection and its recorded allocation do not change.

### 7.5 The CI baseline

The delivered workflow already pins `RUNEVIDENCE_DIFF_BASE` to `11432aae12882ccb180493e77601bd75a656127b` at `.github/workflows/ci.yml:105-111`, and the delivered discover differential module asserts that exact commit. This unit must not reuse it, move it or touch that test.

Add a second test-only variable, `RUNEVIDENCE_DIFF_BASE_DB`, pinned to `194ebf470ef9d3a1489338d6f57b1f3581746661`. In the CI test job it gets its own fetch, its own worktree at that full SHA, and the same no-fallback HEAD assertion as the delivered step: a failed fetch, a failed worktree add or a mismatched `rev-parse` fails the job rather than skipping. The second materialization step sets `shell: bash` explicitly, as the delivered step does, so its `set -euo pipefail` line and `test` assertion run under the same shell. The new module checks that the base tree's `rev-parse HEAD` is `194ebf4` before comparing, and skips only when the variable is unset locally.

The same workflow edit raises the test job from 12 to 15 minutes: it changes the declared base's `timeout-minutes: 12` at `.github/workflows/ci.yml:37` to 15. The measured reason is the worst recorded test leg of about 671 s at `5255dd4`, the docs-only head `f6e3713` at 644 s, and this module's 120 s Windows target, which together reach about 791 s and leave about 109 s of headroom inside 900 s. No scale or operation deadline moves.

Both arms verify the source they actually import. Each child records `runevidence.__file__`, and the module asserts that the head arm's package resolves under the head `src` and the base arm's under the base worktree `src`, so a `PYTHONPATH` miss cannot compare a tree against itself and call it parity. This workflow edit is part of the implementation scope of this unit.

## 8. Queued residuals

Each of these needs its own design and its own gate. None is part of this unit and none may be folded into its implementation.

- The five row routes: `compare`, `matrix`, `runs`, `stats`, `leaderboard`, with their own parity and reduction measurements.
- The full-set routes: `validate`, `graph`, `report`, `report --baseline`, `impact` and `_author`, including the second workspace, the second member set and the retained-row term.
- Rows B, C, D and E from the earlier residual set, with their unverified provenance, and the padded and retained-error shapes.
- Any per-manifest byte cap or refusal before parse. It is new public behavior and must agree on text between `read_member_manifest` and `load_manifest`.
- The pre-cap document read is delivered by `docs/pre-cap-read-rfc.md` in the pre-cap read feature: the document read is bounded at the seam before the 16 MiB check, and decode, parse and validation run before `_resolve_members`.
- The write-side asymmetry: `save_workspace` (`workspace.py:1302`), `canonical_document` and `apply_patch` can write a document that the loader later refuses, and none has a byte or component gate.
- The `docs/qualification.md` count refresh for this unit, as a separate docs PR after the implementation merges, as the R unit did.
- The ReFS style infrastructure items (filesystem feature interaction, clone and sparse behavior), if a future measurement needs them. They are not touched here.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A copied body instead of the core | The AST pin asserts `_load_workspace_core` is called and no read, parse or resolve sequence is repeated in the two function bodies |
| An accidental public seam | No signature change, no new type, no new keyword, and a pin that `_load_workspace_core` stays private and unexported |
| A consumer that reads `item.manifest` | The code read shows none; the new module asserts byte-identical output and the counter proves no member parse ran |
| The export path refusal regresses | The two delivered refusal tests stay unmodified, and the new module repeats both rows, hard link included, against the base |
| The removed crash class is mistaken for behavior | Section 4.4 discloses that the class is broader than memory errors and scopes parity to rows that complete on the base |
| A wrong patch target passes vacuously | The positive control calls `load_workspace` on the same tree and asserts N reads and N parses |
| Measurement host variance | Base, control and head run in one session, on the same host, filesystem and absolute fixture path, with three fresh children and reset proof |
| A parity-only unit is accepted | Section 6.5 states the control-relative rule and says parity alone fails acceptance |
| The 1,000-member fixture is costly | The rows are opt-in, record-only, and run three times per route on the base and head, with a 120 s operation deadline |

## 10. Acceptance criteria for the design gate

- One shared core: both routes call the existing `_load_workspace_core`, with one body, no copied sequence, no public parameter, no second public loader and no new public type.
- No public change: `load_workspace` and `LoadedWorkspace` are unchanged in signature, return type and shape, and no cap, refusal, text, flag, schema, cache, export, writer, release or authority changes.
- Byte identity is defined for stdout, stderr, exit, cache bytes and the `db-check` payload, against `194ebf4`, for rows that complete on the base under equivalent filesystem and database state.
- The counters are call-site pins on the named targets, with a positive control that proves the targets are real, and the zero claim is scoped to member loading.
- Three fresh-child runs per route per revision are planned with reset proof, the base row shows 1,000 reads and 1,000 parses, the head row shows zero, and the head median meets the control-relative rule.
- Manifest-size invariance at N = 1,000 uses each row's three-run median against the same-route control median on `heavy`, `heavy-padded` and `small`, with the larger of the control spread and the 8 MiB floor, or the 2.0 multiple, as the band, and all three rows reuse the 38,087-byte document.
- No bound claim: every number is labelled measured, indicative, arithmetic or directional, the 1.396 MiB per member is the indicative mean and not a constant, and the 13,960 and 27,920 MiB figures are arithmetic.
- Constants stay verbatim: `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`, `MAX_WORKSPACE_BYTES`, `MAX_MEMBERS`, `NESTING_BUDGET_MB = 200.0` and `CONSTRUCTION_LIMIT_BYTES = 144_004_437`.
- No delivered test assertion is modified or weakened, including the delivered discover differential test and its `11432aa` assertion, and the new module, vector and rows are additive.
- The CI workflow gains only the second pinned base, `RUNEVIDENCE_DIFF_BASE_DB`, with the same no-fallback assertion and an explicit `shell: bash` step, and the test job timeout rises from 12 to 15 minutes for the measured reason in sections 7.4 and 7.5, with no scale or operation deadline moved.
- The full design gate closes before any implementation starts, on this text and no earlier revision.
