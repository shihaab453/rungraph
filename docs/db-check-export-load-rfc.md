# db-check and db-export load (design RFC): direction A, scoped

Status: design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at `5255dd4099e7f43ec089df2095967c7bb55688ba` (`5255dd4`). It changes no source, test, schema, cache, export, flag, writer, release or authority. The comparison base for delivered behavior is `194ebf470ef9d3a1489338d6f57b1f3581746661` (`194ebf4`); `git diff --name-only 194ebf4 5255dd4 -- src/` is empty.

Scope of this document: direction A, scoped to `db-check` and `db-export` and nothing else. It is a smaller unit than R, and R is its precedent. It adds no cap, refusal, text, exit code, field, flag, schema, cache format, export format, writer, release, authority or public API. No number below is a bound. Every measured, indicative, arithmetic or directional label is stated where the number appears.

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

Add `LoadedWorkspace` and `_load_workspace_core` to the existing `from .workspace import (...)` block at `src/runevidence/rungraph_cli.py:16-27`. Replace only the loader call in each route. `cmd_db_export` (`:553-575`) becomes, at `:555-558`:

```
    try:
        root, path, document, members = _load_workspace_core(Path(args.root))
    except WorkspaceError as exc:
        return _error("db-export", "workspace", str(exc))
    loaded = LoadedWorkspace(root=root, path=path, document=document, members=members)
```

`cmd_db_check` (`:578-590`) becomes, at `:579-582`:

```
    try:
        root, path, document, members = _load_workspace_core(Path(args.root))
    except WorkspaceError as exc:
        return _error("db-check", "workspace", str(exc))
    loaded = LoadedWorkspace(root=root, path=path, document=document, members=members)
```

Everything else in both functions is unchanged: the `except OSError` and `except (OSError, sqlite3.Error)` handling, the `NoAbsenceClaim` and `ValueError` handling, the JSON and text emission, and the exit codes. The core raises the same `WorkspaceError` texts in the same order as the corresponding part of `load_workspace`, so the `WorkspaceError` arm is unchanged.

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

### 4.1 Byte-identical definition

For every row that completes at `194ebf4`, byte-identical means:

- identical raw stdout bytes and raw stderr bytes, and an identical exit code, for `db-check`, `db-check --json`, `db-export`, and `db-export --json`;
- identical cache bytes written by `db-export`, compared as raw bytes, including the SQLite header and every page;
- identical `db-check` payload bytes, including key order, because `_print_json` (`rungraph_cli.py:60-61`) is untouched;
- identical delivered refusal texts and exit 2, including `EXPORT_MEMBER` (`workspace_db.py:91`) and the other export target refusals.

The comparison is by subprocess against the pinned `194ebf4` tree, as in R's base-source arm, on the same absolute fixture path. Uncaught tracebacks are excluded, for the reason in section 4.4.

### 4.2 The export target refusal still resolves

`_refuse_export_target` (`workspace_db.py:106-113`) still iterates the resolved map and still compares `output` with `item.manifest_path` at `:112`. Eager and complete member resolution therefore stays: a declaration whose folder or manifest is missing, a symlinked folder, a symlinked manifest, two declarations naming the same inode or folder, and a nested member are all still refused before the export writes anything. `EXPORT_SYMLINK`, `EXPORT_DOCUMENT`, `EXPORT_MEMBER`, the overwrite refusal and the staged write path are unchanged.

The delivered test that pins the member path refusal is `tests/test_workspace_db.py::test_workspace_db_export_refuses_its_inputs` (`tests/test_workspace_db.py:440`), which asserts `db-export: refusing to write the cache over an input member manifest.` and that both input files are unchanged. `tests/test_workspace_db.py::test_workspace_db_export_refuses_a_hard_link_to_an_input` (`:462`) pins the same path through a hard link. Both must pass unmodified.

### 4.3 The document digest position

`export_workspace` reads `loaded.path.read_bytes()` at `workspace_db.py:130`, after `_refuse_export_target` (`:118`) and `_guard_export_target` (`:119`). `check_workspace` reads it at `:202`, after the database is found and opened. The core returns the same `path` object that `load_workspace` returned, so both reads stay at the same position and hash the same bytes. A test pins this by counting reads of the document path: one read from the core, plus one digest read for a successful check or export, and no digest read when the target is refused.

### 4.4 No member read, and the removed crash path

After the change, the two routes make no `read_member_manifest` call and no `parse_manifest_source` call. The loop's three caught families (`ManifestLoadError`, `OSError`, `ValueError`) cannot occur on these routes because they only arose inside that loop. A member whose folder or manifest is missing, symlinked, duplicated or nested is still refused by `_resolve_members` exactly as today. A manifest that is present but fails a content read or parse is ignored by both routes before and after, because neither route reads `item.manifest` or `item.error`.

On the base, the loop can raise an exception outside those three families, such as `MemoryError` or `RecursionError`, from a very large or deeply nested manifest. That escapes `load_workspace` and the route. After the change it is unreachable on `db-check` and `db-export`, so a shape that crashed on the base may now complete. This is disclosed and is not part of the contract. Byte-identical applies to rows that complete at `194ebf4`; a row that runs out of memory on the base is outside the parity contract.

## 5. Memory statement

For `db-check` and `db-export`, retained memory is O(document + resolved members) and independent of manifest size. The document term is the read, decode, parse and validated `Workspace`, capped by `MAX_WORKSPACE_BYTES` and unchanged. The resolved-members term is one `Member` reference and two `Path` objects per declaration, plus the resolution bookkeeping, and is unchanged. The only per-member manifest allocation on these routes is the loop that is removed, so no `Manifest` model and no manifest source bytes are retained after the core returns. No numeric bound is claimed.

The full-set residual stays open and is not changed by this unit: 1x for `validate`, `graph`, `report` and `impact`, and 2x for `_author` and `report --baseline`, because `_author` keeps the loaded set alive while `apply_patch` re-resolves and re-parses, and `--baseline` loads a second workspace. At the indicative 1.396 MiB per member, the 10,000-member arithmetic is 13,960 MiB at 1x and 27,920 MiB at 2x. That is arithmetic on the indicative figure, not a measurement, not a bound, and no 10,000-member row exists for any route.

The five row routes are a separate measured increment. Each is admitted only after its own parity measurement and its own reduction measurement, because retained rows rather than retained models can dominate them. None is admitted by analogy to `db-check`.

## 6. Falsifiers and measurement plan

### 6.1 The counter

Patch `workspace.read_member_manifest` and `manifest.parse_manifest_source` with counters, run `db-check` and `db-export` through `rungraph_cli.main` on a declared tree, and assert both counters are zero on both routes. The same run asserts `load_workspace` was not called, by patching it with a raising counter. These are call-site pins, not a whole-process grep.

### 6.2 The same-route control

A control run on the same tree with the loop body disabled isolates the loop from the rest of the route. It separates "the loop is gone" from "the process got cheaper for another reason". The control is a measurement aid only and is not shipped as a mode or a flag.

### 6.3 Byte identity

The differential suite of section 7 compares raw stdout, raw stderr, exit code, cache bytes and the `db-check` payload against `194ebf4` on the same absolute fixture path.

### 6.4 The slope

At a fixed document size, the peak delta on `db-check` and `db-export` must not grow with member count. A delta that still scales with N means the model is not the dominant term and direction A is falsified for that route.

### 6.5 Acceptance

Acceptance is three fresh-child runs per route per revision, with reset proof, on the canonical heavy fixture at `194ebf4` and on the final head. `db-check` and `db-export` must each land in the core-plus-document class near the 8.07 MiB `discover` row. Parity alone is not acceptance: a unit that preserves output and does not reduce the class is not this unit's success. The three runs report baseline, absolute `VmHWM`, delta and wall time, and the record keeps all three.

### 6.6 The scale vector, deadlines and opt-in guard

Add one additive test-support vector, `declared_db`, in `tests/scale_vectors.py`, reusing `build_declared_heavy` (`tests/scale_vectors.py:469`) for the fixture. Its spec carries `route` in `{"db-check", "db-export"}` and, for export, a fresh `output` path. The child's operation calls `rungraph_cli.main` with that route, sends stdout to a temporary sink, and reports exit code, `read_member_manifest`, `parse_manifest_source`, output bytes and source root. A `db-check` cache is built once in the parent before the child is launched, outside the measured operation, and its provenance is recorded.

Each row gets `prepare_budget_s = 30` and `operation_deadline_s = 120`, with the delivered child allowance `prepare + 10 + op + 30 = 190` s. Both rows are opt-in under the existing `RUNEVIDENCE_SCALE_DECLARED_LOAD=1` guard in `tests/test_scale_memory.py:805-811`; no new environment variable and no production flag is added. The rows are record-only: they assert the report shape, the reset gap, the exit code and the row's facts, and they do not read `PEAK_BUDGET_MB` or `RATIO_BUDGET`.

## 7. Tests

### 7.1 A new differential module

Add `tests/test_db_check_export_load.py`, default-suite and not scale-marked, plus the additive vector and rows of section 6.6. The module covers:

- raw stdout, raw stderr and exit code for `db-check`, `db-check --json`, `db-export` and `db-export --json`, compared as bytes against `194ebf4`;
- cache bytes written by `db-export`, compared as raw bytes;
- the `db-check` JSON payload, compared as bytes including key order;
- the export member refusal: output set to a member manifest and to a hard link of one, asserting `EXPORT_MEMBER`, exit 2 and unchanged input bytes;
- the document digest position: one core read plus one digest read on success, and no digest read when the target is refused, using a counted `Path.read_bytes`;
- the zero-read counter of section 6.1, on both routes;
- the AST or source pin of section 7.2.

The differential arm against `194ebf4` uses `RUNEVIDENCE_DIFF_BASE` and runs each side's CLI in its own subprocess at the same absolute fixture path, as R's base-source arm does. It asserts the base tree's `rev-parse HEAD` is `194ebf4` before comparing, so a wrong or moved base fails instead of passing. Unset locally, the base arm skips; in CI the materialization step sets the variable and a skip cannot go green.

### 7.2 The source pin

An AST test parses `src/runevidence/rungraph_cli.py` and asserts that the `cmd_db_check` and `cmd_db_export` function bodies contain a call to `_load_workspace_core`, contain no call to `load_workspace`, contain no call to `read_member_manifest` or `parse_manifest_source`, and contain no loop over the member mapping. A companion pin asserts `inspect.signature(load_workspace)` still takes one `target`, that `LoadedWorkspace` still has exactly `root`, `path`, `document` and `members`, and that `_load_workspace_core` is still module-private and not re-exported.

### 7.3 No delivered assertion changed

Every delivered row in `tests/test_workspace_db.py`, including `test_workspace_db_export_refuses_its_inputs` and `test_workspace_db_export_refuses_a_hard_link_to_an_input`, stays as delivered. The new module and the `declared_db` vector and rows are additive. If a delivered test changes because of this unit, implementation stops and reports it before proceeding.

### 7.4 The default-suite budget

The new default module is a design target of under 90 s on `ubuntu-latest` and under 120 s on `windows-latest`, inside the existing 10-minute job timeout. It declares at most 50 members with manifests and depth 10. The 1,000-member heavy rows run only under the opt-in guard of section 6.6, so the default advisory selection and its recorded allocation do not change.

## 8. Queued residuals

Each of these needs its own design and its own gate. None is part of this unit and none may be folded into its implementation.

- The five row routes: `compare`, `matrix`, `runs`, `stats`, `leaderboard`, with their own parity and reduction measurements.
- The full-set routes: `validate`, `graph`, `report`, `report --baseline`, `impact` and `_author`, including the second workspace and the second member set.
- Any per-manifest byte cap or refusal before parse. It is new public behavior and must agree on text between `read_member_manifest` and `load_manifest`.
- Rows B to E from the earlier residual set, with their unverified provenance, and the padded and retained-error shapes.
- The pre-cap document parse: the whole document is read before the 16 MiB check, and decode, parse and validation run before `_resolve_members`.
- The write-side asymmetry: `save_workspace` and `canonical_document` have no byte or component gate, and `apply_patch` resolves before saving.
- The ReFS style infrastructure items (filesystem feature interaction, clone and sparse behavior), if a future measurement needs them. They are not touched here.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A copied body instead of the core | The AST pin asserts `_load_workspace_core` is called and no read, parse or resolve sequence is repeated in the two function bodies |
| An accidental public seam | No signature change, no new type, no new keyword, and a pin that `_load_workspace_core` stays private and unexported |
| A consumer that reads `item.manifest` | The code read shows none; the new module asserts the route output is byte-identical and the counter proves no parse ran |
| The export path refusal regresses | `test_workspace_db_export_refuses_its_inputs` and its hard-link sibling stay delivered and unmodified, and the new module adds the same rows against the base |
| The removed `MemoryError` or `RecursionError` path is mistaken for behavior | Section 4.4 discloses it, and the parity contract is scoped to rows that complete on the base |
| Measurement host variance | Base and head are measured in the same session, on the same host, filesystem and absolute fixture path, with three fresh children and reset proof |
| The 1,000-member fixture is costly | The rows are opt-in, record-only and run once on the final head, with a 120 s operation deadline and a 190 s child allowance |
| A parity-only unit is accepted without a reduction | Section 6.5 states that parity alone is not acceptance and names the core-plus-document class |

## 10. Acceptance criteria for the design gate

- One shared core: both routes call the existing `_load_workspace_core`, with one body, no copied sequence, no public parameter, no second public loader and no new public type.
- No public change: `load_workspace` and `LoadedWorkspace` are unchanged in signature, return type and shape, and no cap, refusal, text, flag, schema, cache, export, writer, release or authority changes.
- Byte-identical is defined and testable for stdout, stderr, exit, cache bytes and the `db-check` payload, against `194ebf4`, for every row that completes on the base.
- The zero-read counter is a call-site pin: zero `read_member_manifest` and zero `parse_manifest_source` on both routes.
- Three fresh-child runs with reset proof are planned on the final code at `194ebf4` and on the head, and both routes land in the core-plus-document class near the 8.07 MiB `discover` row.
- No bound claim: every number is labelled measured, indicative, arithmetic or directional, the 1.396 MiB per member is the indicative mean and not a constant, and the 13,960 and 27,920 MiB figures are arithmetic.
- Constants stay verbatim: `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`, `MAX_WORKSPACE_BYTES`, `MAX_MEMBERS`, `NESTING_BUDGET_MB = 200.0` and `CONSTRUCTION_LIMIT_BYTES = 144_004_437`.
- No delivered test assertion is modified or weakened, and the new module, vector and rows are additive.
- The full three-seat design gate (Opus, Sol and DeepSeek, with Gemini excluded) closes before any implementation starts.
