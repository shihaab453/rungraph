# Full-set decomposition (design RFC): direction A, shared cores and per-route phases

Status: design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at
`c699c1277def97aa15eba313b0901631b5f376f8` (`c699c12`). It changes no source, test, schema, cache, export, flag,
writer, release or authority. No number below is a bound. Every figure carries its label where it appears, and section
2 labels each figure by source. This revision folds the six design-gate limitations on the `c85e1b6` text: shared cores
instead of copied bodies, the `report --baseline` residual, private names, the graph-skip premise and its pin, the test
plan, and a decidable stop rule. The full design gate closes before any implementation starts.

## 1. Summary and scope

This is one RFC for direction A with the amended fold: one private compact per-member index, built during one streamed
member pass, plus one shared private core per delivered function. Each core reads a per-member view. The delivered
public functions become thin adapters that build a model-backed view; the indexed routes pass an index-backed view to
the same cores. There are no copied route bodies.

The index serves `validate`, `report` without `--baseline`, `impact`, and `graph` except `graph --detail --format
json`. `_author` drops its first member set and keeps an id-indexed patch set. `report --baseline` and `graph --detail
--format json` are pre-declared residuals and keep the delivered path. `graph --format dot` ignores `--detail`, so dot
is an indexed route with or without the flag. The object-dense regime is a pre-declared residual shape, not a route.

The change is a private seam and a call-site change. `load_workspace` (`src/runevidence/workspace.py:464`) and
`LoadedWorkspace` (`:278-283`) keep their signature, return type and shape, and `_load_workspace_core` (`:441`) stays
private and unexported. No public parameter, no second public loader and no new public type are added. The index type
is module-private and carries no model. The resolved member map still comes from the core in declaration order, so every
presence, resolution and refusal decision is the delivered one.

There is no cap, refusal, refusal text, exit-code change, flag, schema, cache, export, writer, release, authority or
public API change. Delivered `discover`, `db-check`, `db-export` and row-route behavior does not change.
`PEAK_BUDGET_MB = 300.0` and `RATIO_BUDGET = 2.5` stay verbatim, and no sentence in this document extends the
four-family 300 MiB or 2.5x claim.

Every admitted route must pass correctness parity and the single admission band of section 7; a route that fails keeps
`load_workspace` and is a residual, and no route inherits another route's admission. The private direction records are
not cited as paths; each figure they supply is reproduced below with its label.

## 2. Evidence

The canonical heavy fixture is 1,000 declared members at depth 1, paths `member-%05d`, 59,000-byte dense schema 0.3
manifests, a 38,087-byte document and `P = 0`: each manifest holds `results[0].metadata.rows` with 7,200 `{"i": 0}`
dicts plus padding, and the fixture is legal on every cap and exits 0.

| Quantity | Value | Label |
| --- | --- | --- |
| `validate` delta at 1,000 members | 1,400.35 MiB | Indicative, one run (`docs/db-check-export-load-rfc.md:53`) |
| `_author` path delta at 1,000 members | 2,779.99 MiB | Indicative, one run, direction round |
| `report --baseline` | about 2.8 GiB | Directional, two live sets argued from `workspace_consumers.py:519`, not measured |
| One heavy manifest, retained and peak during parse | 1.571 MiB retained; 2.483 MiB peak | Probe, same apparatus |
| Share of the retained model in `metadata.rows` | about 84 percent | Probe, same apparatus |
| One heavy member, target comparison projection | 1.321 MiB | Probe, in-process, one member |
| Target projections at 1,000 members | about 1.29 GiB | Arithmetic, 1.321 MiB times 1,000 |
| `graph --detail --format json`, per member and at 1,000 | 1.319 MiB per member; about 2.6 GiB | Probe per member plus arithmetic |

The probe says 84 percent of the retained model is `metadata.rows`, which the graph and state cores never read. That is
an inference from one shape and one probe, not a route measurement, and section 7 must confirm it. The `graph --detail
--format json` line is output bound: the route dumps every field of every object, including metadata, for every node
(`workspace_consumers.py:17-37,50-53`), so it keeps the full model and one dump per object. It is the only non-indexed
graph path; dot never reads `--detail`.

The object-dense gap is why the regime is a residual shape. On a shape with many objects per member and little
metadata, the index is O(objects) while the metadata saving is small, so the index approaches the model it replaces.
No figure is offered because no route measurement exists; section 7 records the rich-object arm with its withdrawal
rule.

## 3. Mechanism

### 3.1 The private module and the view protocol

Add one module-private module, `src/runevidence/_workspace_index.py`. Every helper in it is named with a leading
underscore, it is not re-exported from `runevidence/__init__.py`, and it is not documented on a public page. The module
holds the `_MemberView` protocol, the frozen `_MemberIndex`, the builder `_member_index`, the streamed generator
`_streamed_indexes`, the collector `_index_members` and the model adapter `_model_views`.

The cores read only the attributes below, so both views satisfy the same protocol:

| Attribute | Exact content |
| --- | --- |
| `member`, `manifest_path` | the document `Member` and resolved `Path`; the read helper reads `id`, `path`, `manifest` and `manifest_path` |
| `readable` | `None` when the read or parse failed, `True` when a model was parsed |
| `error` | `str(exc)` from a caught read or parse failure, else `None` |
| `schema_version` | the parsed `manifest.schema_version`, else `None` |
| `digest` | the protected read digest, set only when read and parse both succeeded |
| `project` | `(project.id, getattr(project, "name", project.id))` |
| `runs` | source-order `(run.id, getattr(run, "name", run.id))`, a present `None` kept as `None` |
| `artifacts` | source-order `(artifact.id, artifact.run_id, getattr(artifact, "name", artifact.id))` |
| `results` | source-order `(result.id, result.run_id, result.artifact_id, result.name)` |
| `evidence` | source-order `(evidence.id, evidence.claim, tuple(evidence.supports), tuple(evidence.contradicts))` |
| `relationships` | source-order `(source, target, type)` with the `RelationshipType` enum, not its string |
| `objects` | `(id, kind)` in source order project, runs, artifacts, results, evidence, first occurrence wins |
| `duplicates` | `frozenset` of ids seen more than once across those five lists |

`_model_views` derives exactly these attributes from the retained `LoadedMember` and its `Manifest`, using the same
`_objects_and_duplicates` helper as `_member_index`, so the model view and the index view cannot drift.

The readable flag is the exact unreadable test: `readable is None` means no model, and `True` with empty `runs`,
`artifacts`, `results` and `evidence` tuples means a readable member with no objects. Truthiness is never used. A
digest exists exactly when `readable is True`, matching `LoadedMember.manifest_digest` (`workspace.py:274,472`); the
error text matches `LoadedMember.error` (`:275,474`). Labels follow `getattr(obj, "name", obj.id)` exactly, so a
present `Run.name` of `None` stays `None` and evidence, which has no `name`, uses its id.

### 3.2 The streamed index builder

One private generator mirrors the delivered `_streamed_manifests` (`workspace_consumers.py:268-282`):

```
def _streamed_indexes(root, members):
    from .manifest import ManifestLoadError, parse_manifest_source
    from .workspace import read_member_manifest
    for item in members.values():
        source = None
        try:
            source, digest = read_member_manifest(root, item)
            manifest = parse_manifest_source(item.manifest_path, source).manifest
        except (ManifestLoadError, OSError, ValueError) as exc:
            source = None
            yield item, _failed_index(item, str(exc))
            continue
        index = _member_index(item, manifest, digest)
        yield item, index
        del manifest, source, digest
```

The swallow tuple is exactly `(ManifestLoadError, OSError, ValueError)`, the same tuple as `load_workspace`
(`workspace.py:473`); `source` is `None` again on the except path, so no source bytes cross the skip. The failure arm
yields `readable=None`, the error text, empty tuples and no digest, which is the delivered `item.error` state. The
success arm yields the index and only then deletes the model, source and digest, so the model dies before the next
read. The collector `_index_members` stores `indexes[item.member.id]` and deletes `item` and `index` each iteration,
so it retains indexes, never models.

The generator makes exactly one read and one parse per resolved member, in declaration order. The resolved
`LoadedMember` objects keep `manifest = None`, `manifest_digest = None` and `error = None`; every indexed consumer
reads the index instead.

### 3.3 Shared cores and thin adapters

There is one private core per function, not an indexed reproduction:

| Core | Module | Public adapter |
| --- | --- | --- |
| `_build_graph_core` | `workspace_graph.py` | `build_graph(loaded)` |
| `_claim_states_core` | `workspace_graph.py` | `claim_states(loaded, graph, findings, failed)` |
| `_run_member_checks_core` | `workspace_graph.py` | `run_member_checks(loaded, directory_artifacts=)` |
| `_report_data_core` | `workspace_consumers.py` | `report_data(loaded, graph, states, checks, ...)` |

Each core takes `document` and a `Mapping[str, _MemberView]` in declaration order, plus only the arguments the
delivered body already takes. The public function keeps its exact signature, builds `_model_views(loaded)`, and calls
the core:

```
def build_graph(loaded):
    return _build_graph_core(loaded.document, _model_views(loaded))
```

`claim_states` and `run_member_checks` mirror that adapter; the latter passes `root` and the view map, and calls
`read_member_manifest(root, view)` because the view carries the same `member` and `manifest_path` attributes that
helper reads. `_report_data_core` receives `document` and the view map. `report_data` computes the baseline itself,
above the core, so no index view can reach `baseline_diff` (section 3.6). The 28 existing call sites in `tests/` keep
calling the public functions, so they exercise the shared cores through the model adapter; no delivered call site is
rewritten to the index, and no delivered assertion changes.

The cores preserve the delivered order. `_build_graph_core` emits the member node in declaration order, then project,
runs, artifacts, results and evidence nodes in source order with `contains` edges, then result, artifact, relationship
and evidence edges, then workspace claim nodes, claim references and workspace relationship edges, then provenance
conflicts and cycles. A duplicate member keeps its member node, is marked ambiguous, and adds no object nodes.
`_claim_states_core` emits member evidence states in member and evidence order, then workspace claims in document
order. `_run_member_checks_core` emits findings per member in declaration order, with the failure path
(`ManifestLoadError` findings or one `member_check_failed`, then one `claim_at_risk` per evidence id) in manifest
order. `_report_data_core` emits member, claim and impact rows in the delivered order.

The reference lookup reads `view.objects` for the id to kind map and `view.duplicates` for ambiguity, so
`_claim_ref_target` treats a member absent from the map, a member with `readable is None` and an ambiguous member as
unresolved, exactly as the delivered membership and `manifest is None` checks do at `workspace_graph.py:204-217`.

### 3.4 Route phases

Add `_indexed_loaded` plus `_validate_phases`, `_report_phases`, `_impact_phases` and `_graph_phases` in
`src/runevidence/rungraph_cli.py`. `_indexed_loaded` calls `_load_workspace_core`, `_index_members`, and assembles the
delivered `LoadedWorkspace` from the core four-tuple with the resolved map unchanged. Each phase calls the cores with
the index view:

- `validate`: core, index, `_build_graph_core`, `_run_member_checks_core`, `_claim_states_core`,
  `_report_data_core`. Read and parse count is N for the index plus N for the check re-read, which is today's 2N.
- `report` without `--baseline`: the same five phases.
- `impact`: core, index, graph core, check core, state core, then the unchanged `impact_data`. Impact reads no model
  after the index, and its states still come from the check findings.
- `graph` except detail JSON: core, index, `_build_graph_core` only. The check and state phases are not run. Dot with
  or without `--detail` takes this path because dot ignores the flag.
- `graph --detail --format json`: the delivered `_loaded` path, because it needs the full model for the dump.

The graph-skip premise is not that `graph_data` reads only the graph. It is that `claim_states` writes into the graph
only by repeating `_build_graph_core`'s own calls on the same references, so those writes are idempotent. Section 6
pins that in process.

### 3.5 The `_author` change

`_author` (`rungraph_cli.py:694-723`) replaces `load_workspace` at `:696` with `_load_workspace_core` and constructs
the delivered `LoadedWorkspace` from the four-tuple. The first member set is never read by `apply_patch`, so it is
dropped. `apply_patch` (`workspace.py:1459`) still re-resolves the patched document at `:1493` and still reads and
parses every member once in the loop at `:1496-1501`, because an unreadable member must still refuse with the
delivered `member <id>: <exc>` patch error.

The loop changes from storing `item.manifest` to extracting ids. `_manifest_index` (`:1403-1416`) is called per
member, the model is released at the end of the iteration, and two id-indexed maps are retained: `ids[member_id]` and
`duplicates[member_id]`, both sets of ids. `_validate_refs` (`:1419-1456`) takes those two maps instead of the member
map with retained models. Its checks, order and texts are unchanged: unknown claim, unknown member, duplicate ids,
unresolved id, for claims first and relationships second, in document order. The patch id sets are the only
member-derived state that survives the loop.

The I/O order changes and must be named. Today the first set reads every member, then `apply_patch` reads the document
at `:1471`, checks the digest at `:1477`, validates, resolves and reads every member again. After the change the core
reads the document, `apply_patch` reads it again and checks the digest, and only then does the single member loop run,
so the stale-document refusal moves ahead of every member read. stdout, stderr and exit do not change, and the second
stale check under the lock at `:1505` stays.

### 3.6 The `report --baseline` residual

`report --baseline` is pre-declared as a residual. When `--baseline` is set, `cmd_report` keeps the delivered
`_loaded` plus `report_data(..., baseline_root=)` path, not the index. `baseline_diff`
(`workspace_consumers.py:509-585`) is unchanged, including the `WorkspaceError` swallow at `:521-523` and the
existence guard at `:518`.

Three reasons make it a residual:

1. Whole-object equality compares `_projection` dumps on both sides. To share the index parse the target pass would
   retain one full projection per member, 1.321 MiB each, about 1.29 GiB at 1,000 members (arithmetic), so the route
   cannot pass the heavy-against-heavy-padded band.
2. `baseline_diff` is called inside `report_data` and reads `item.manifest` from the target set. With indexed members
   its `current` projection would silently be `[]`, so the diff would report every object as removed.
3. The "3N" rule is unsound because it assumed the baseline member count equals the target count. The actual read
   count is 2N + N_b: the target load and check pass plus the baseline load, where N_b is the baseline member count.

`report_data` keeps its public signature and the `baseline` key. `_report_data_core` emits the delivered envelope with
`"baseline": None`; `report_data` replaces that value with `baseline_diff(loaded, baseline_root)` only on the
delivered `loaded` path when `baseline_root is not None`. The core never sees a baseline root, so an index view cannot
reach it silently.

### 3.7 Forbidden shapes

- A copied read, cap, parse, resolve or index body inside a route, or a second graph, state, check or report body next
  to the core, including a `_build_graph_indexed`, `_claim_states_indexed`, `_run_member_checks_indexed`,
  `_report_data_indexed` or `baseline_diff_indexed` variant. Two copies drift on refusal order and view fields.
- A public `manifests=False`, `index_only` or `projections` parameter on `load_workspace`, a second public loader, or a
  new public dataclass, enum or module export.
- Making `_load_workspace_core`, `_MemberView`, `_MemberIndex`, `_streamed_indexes` or `_index_members` public, or
  re-exporting any of them from `runevidence/__init__.py`.
- Retaining a parsed `Manifest`, a stub, a sentinel or a lazy proxy in a `LoadedMember`, or re-parsing a member per
  graph node. The index holds scalars, tuples and the relationship enum only.
- Deriving a label, duplicate set or relationship type from a different rule than section 3.1.

## 4. Behavior

### 4.1 Byte-identical definition

For every route and flag combination that completes on `c699c12` and does not exhaust resources, the head must be
byte-identical in raw stdout, raw stderr, exit code and ordering at the same absolute fixture path. "Raw" means bytes,
so encoding and newline translation are exercised. The fixture tree is hashed before and after each child and must be
unchanged; these routes write no files except `_author`, which the existing write path and the dry-run hash cover.

The comparison preserves:

- the core-first refusal order (document read, `MAX_WORKSPACE_BYTES` check, JSON decode and hooks, validation,
  `_resolve_members`, then member reads) and the presence checks: `readable is None` skips object nodes in the graph,
  skips the member in claim states, yields `schema_version=None` and the error text in the report, and yields
  `baseline-missing` for a baseline member that did not load;
- the evidence claim text from `evidence.claim`, the label fallback, the readable `None` versus empty distinction, the
  `RelationshipType` enum, object order, duplicate order, the two-phase state order and the graph node and edge order;
- the failure-path findings and the report, claim and impact row order of section 3.3, plus the resolved map including
  ids, `member`, `folder` and `manifest_path` in declaration order, and JSON key order through `_print_json`.

### 4.2 The digest mismatch

A manifest that changes between the index pass and the check pass produces the delivered `member <id> manifest changed
after the workspace loaded; re-run` text as a check finding, not a refusal. On `validate` and `report` the error
finding makes the report exit 1. On `impact` the finding exists and the route exits 0 when the source node resolves.
Non-detail `graph` and dot do not run the check phase, so they emit no finding and exit 0; `graph --detail --format
json` keeps the check phase on the delivered `_loaded` path and exits 0. No new refusal text, exit 2 or exit code is
introduced. The finding code is `member_check_failed`; the accompanying `claim_at_risk` findings are unchanged.

### 4.3 I/O changes

| Route | Today at N members | After |
| --- | --- | --- |
| `validate` | load N plus checks N, 2N reads and 2N parses | index N plus checks N, 2N reads and 2N parses |
| `report` without `--baseline` | 2N | 2N |
| `impact` | 2N | 2N |
| `graph`, JSON no detail, or dot with or without `--detail` | load N plus checks N, 2N | index N, 1N reads and 1N parses |
| `graph --detail --format json` | 2N plus the dump pass | unchanged, residual |
| `report --baseline` | 2N plus the baseline load, 2N + N_b | unchanged, residual, 2N + N_b |
| `_author` | load N plus patch N, 2N | patch N, 1N, with the stale-document check moved ahead of every member read |

The reduced I/O class is the first retained set on `_author` and the check phase on non-detail graph and dot.
`validate`, `report` and `impact` keep 2N because the digest contract requires a fresh read of every member after the
index pass. `report --baseline` keeps the delivered 2N + N_b and is a residual.

### 4.4 The removed resource-exhaustion class

On the base, `load_workspace` can raise an exception outside its three caught families, such as `MemoryError` from
retaining one parsed model per member; the exception escapes the route. After the change those allocations do not
occur on the index routes, so a shape that crashed on the base may complete. `parse_manifest_source` converts
`RecursionError` to `ManifestLoadError`, so a deeply nested manifest is still caught. Byte identity is scoped to runs
that complete on the base and do not exhaust resources, and section 7 defines how a base child out of memory is
recorded. The check phase still parses one member at a time, so the per-manifest parse transient is not removed.

## 5. Memory statement

The structural statement is per route, not per process and not a bound. The remaining terms are:

1. The document and resolved members: the retained `Workspace` capped by `MAX_WORKSPACE_BYTES`, plus one
   `LoadedMember` per declaration holding a `Member` reference and two `Path` objects.
2. The index: O(objects), one entry per object plus the per-member fields of section 3.1. It is unbounded here. On the
   heavy shape it is small because the object count is small; on the object-dense shape it is the residual of section
   2.
3. One parse transient up to `MAX_FILE_BYTES` (50 MiB), about 820 MiB arithmetic at the cap from the delivered 37 MiB,
   600,000-result probe. The transient is one model plus its source bytes, released after each yield.
4. The graph: O(objects plus edges), built from the index.
5. The findings: per member, from the check phase, including the failure-path findings.
6. The states: one `ClaimState` per evidence record and per workspace claim.
7. The check reports: one `run_checks` report per readable member, retained in `checks["reports"]`.
8. The output: the emitted JSON or text bytes and the serializer's transient copies.
9. The residuals: the `graph --detail --format json` dump list, one full object dump per node, and the `report
   --baseline` target projections, about 1.29 GiB at 1,000 members.
10. The patch id sets: `_author` retains one id set and one duplicate set per member inside `apply_patch`, and no
    model after each iteration.

The claim is per route and measured. `graph --detail --format json`, `report --baseline` and the object-dense regime
are residuals. Nothing in this document bounds these terms, and no sentence extends the four-family 300 MiB or 2.5x
claim in `docs/scale-measurement.md` to these routes.

## 6. Tests

Add `tests/test_full_set_decomposition.py`, default-suite and not scale-marked, with additive rows only. A second
opt-in scale module carries the near-cap and 1,000-member arms. No delivered assertion is changed or weakened.

- Differential rows per admitted route against `c699c12` on Linux, Windows and macOS at the same absolute fixture
  path. Each side is a subprocess of its own tree's CLI, compared on raw stdout, raw stderr, exit code, the ordered I/O
  trace and tree hashes. The base variable `RUNEVIDENCE_DIFF_BASE_FULL_SET` holds the absolute worktree path only; the
  base SHA `c699c1277def97aa15eba313b0901631b5f376f8` is pinned in the CI step that fetches and creates that worktree,
  which also asserts the worktree `HEAD` equals the SHA before any child runs. There is no fallback, so a missing path
  or a mismatched `HEAD` fails the row. The matrix includes `graph --detail --format json` and both dot cases, so the
  detail path is compared even though it is the residual route, and even that path builds its graph through the core.
- A test-side child bootstrap, `tests/full_set_child_bootstrap.py`, owns the digest-mismatch hook and the I/O trace.
  It installs one wrapper on `runevidence.workspace.read_member_manifest` before the CLI is imported, then rebinds
  every import-time binding of that name: `runevidence.workspace`, `runevidence.workspace_graph`,
  `runevidence._workspace_index`, and any other `from .workspace import read_member_manifest` site. An AST assertion
  compares the rebound module set to the AST-found import sites on that revision, so a new import site fails the row
  instead of escaping the trace. No environment-variable hook ships in `src`: the base has none, and a
  manifest-mutating hook in `src` would be a writer. The bootstrap mutates a fixture only on the mismatch arm.
- A digest-mismatch row that changes one manifest between the index pass and the check pass, on base and head at the
  equivalent seam. It asserts the delivered finding text, the `member_check_failed` code, the per-route exits (1 for
  `validate` and `report`, 0 for `graph` and `impact`), unaffected dot output, and unchanged stdout for the no-finding
  non-detail graph case.
- A claims-rich fixture with workspace claims and relationships citing readable, failed, ambiguous and absent
  members, plus claim chains, cycles and context citations (a citation to a run, artifact or project). This is where
  `readable is None` replaces the delivered `manifest is None`, so the row asserts identical graph nodes, edges,
  ambiguity, states and labels against the base, including the ambiguous-member and failed-member skips.
- An in-process graph-skip pin on a fixture with unresolved, unknown-member, unknown-claim, duplicate-member,
  failed-member and claim-cycle references. It compares `graph_data` after `_build_graph_core` alone with `graph_data`
  after the check and state cores on the same document and views, and asserts identical nodes, edges, context, cycles,
  unresolved entries and labels, so the repeated graph writes are shown idempotent rather than assumed.
- The flag matrix: `validate` and `report` in text, `--json`, `--markdown` where the route has it, `--strict` and
  `--directory-artifacts`; `graph` in JSON and dot with and without `--fail-on-unresolved`, and detail JSON as its own
  row; `impact` on one resolving node (exit 0) and one unresolved node (exit 2); `_author` with all four commands
  (`patch`, `member`, `claim`, `relationship`) with and without `--dry-run`. Every row compares bytes and tree hashes.
  The impact digest row asserts the at-risk claim labels, not the finding text, so a changed message cannot hide a
  changed label set.
- A completeness test that pins every field of section 3.1 against the model on a fixture with all object kinds: the
  presence checks, `evidence.claim`, the `None` versus empty readable flag, the label fallback (a run with no name
  keeps `None`; an evidence label is its id), the relationship enum identity, the preserved `result.artifact_id` and
  `artifact.run_id` `None` values, the first-wins `objects` order and the duplicate set.
- The retention pin in the shape of the delivered row-route module: at every index parse entry, zero earlier
  `Manifest` referents are live; at every check parse entry, zero earlier index-build models are live; a positive
  `load_workspace` control on the same fixture shows a live referent at the second parse; a negative control retains
  every parsed model in one list and the fixed-N `tracemalloc` band rejects it; every index-build referent is dead
  after the route returns. The pin runs with `gc.disable()` and never calls `gc.collect()`.
- A failed/duplicate fixture (one invalid manifest, one member with duplicate ids, one readable member with empty
  collections) asserts byte identity, the `load_error` text, the report exit, the graph ambiguity and the state skip.
- A rich-object fixture at small N with many objects and little metadata, and a near-cap fixture with one member near
  the 50 MiB protected read cap. The rich-object row asserts output identity and records the index size relation under
  the withdrawal rule of section 7; the near-cap row is opt-in and record-only with no memory threshold.
- A one-member control and an empty-document control. The one-member workspace exercises the smallest non-empty member
  map. The empty-document control is the zero-byte `rungraph.json` refusal, because `Workspace._counts`
  (`workspace.py:246-265`) refuses an empty member list; it asserts the delivered `workspace document is not valid
  JSON` refusal, exit 2 and unchanged output.
- Two AST pins. The first forbids the indexed phases and the shared graph, state and report cores from reaching any
  manifest-reading helper: `read_member_manifest`, `parse_manifest_source`, `load_manifest` or `load_workspace`, and
  from holding a `.manifest` attribute. The allowed readers are `_streamed_indexes`, `_run_member_checks_core` and
  the `_model_views` adapter, and the pin asserts that set exactly, so a new reader fails. Checking for `item.manifest`
  alone is not enough, because a core could import a reader without naming that attribute. The second forbids the same
  functions from constructing or annotating a `Manifest`.

## 7. Measurement and the stop rule

Three fresh-child runs per route per revision, base `c699c12` and head, in one session on the same host, filesystem
and absolute fixture path. Each child performs one route operation, sends stdout to a sink, resets `VmHWM` through
`/proc/self/clear_refs`, and records the absolute peak, delta, wall time, exit code, output bytes, counters and trace.
Reset proof is a gap within the delivered 512 KiB tolerance; a failed reset fails the row.

Fixtures: heavy, heavy-padded, rich-object, near-cap and small failed/duplicate, plus the one-member and empty-document
controls, with heavy and heavy-padded at 250 and 1,000 members and the same 59,000 bytes. Heavy against heavy-padded is
the discriminator for retained metadata, because both sides have the same object counts and manifest bytes.

Byte parity is the correctness gate and cannot admit a route by itself. The band, with the explicit head-below-base
heavy check, is the only admission test. For route R, with `H_head` the head heavy median delta, `P_head` the head
heavy-padded median delta and `H_base` the base heavy median delta:

- the band passes when `H_head <= P_head + max(spread(P_head), 8 MiB)` or `H_head <= 2.0 * P_head`;
- the head-below-base check passes when `H_head < H_base`.

A route is measured only when byte parity holds, and admitted only when the band and the head-below-base heavy check
pass; a failure keeps `load_workspace` and is a residual, and no route inherits a claim by analogy, by parity alone or
from another route. All three runs are recorded, the median is the middle run, and no probe is a bound.

The rich-object arm has one defined withdrawal rule: if the head rich-object median exceeds the base rich-object
median plus the larger of the base three-run spread and 8 MiB, the route's admission is withdrawn. The phase split is
record-only: per-stage high-water marks are recorded for diagnosis and neither admit nor withdraw a route. The near-cap
arm is also record-only, and the one-member and empty controls are absolute sanity checks, not the band.

If a base child at 1,000 members runs out of memory on this host, by a nonzero exit, a kill or a missing peak, the row
fails and is recorded with its exit, signal and fixture; it never skips or becomes a pass. The same applies to a head
child, and a route with no valid base comparator is not admitted.

If bytes, order or exit differ on a route that completes on the base, the route keeps `load_workspace`. If the
completeness or field-to-consumer rows fail, implementation stops and the affected route keeps `load_workspace`;
replacing the index with per-route projections is a separate design, not an in-unit fallback.

## 8. Queued residuals

Each item needs its own design and its own gate. None is part of this unit and none may be folded into its
implementation.

- `report --baseline`, with its target projections, its 2N + N_b read count and its whole-object equality.
- `graph --detail --format json`, which dumps every field of every object including metadata, plus the report-text,
  JSON-emission and detail-dump output-bound terms.
- The object-dense regime, where the index is O(objects) and the metadata saving is small.
- Rows B to E from the earlier residual set, with their provenance still unresolved.
- The pre-cap document parse and any per-manifest byte cap or refusal before parse, the second of which is new public
  behavior.
- The write-side asymmetry at `save_workspace`, `canonical_document` and `apply_patch`, where a writer can produce a
  document the loader later refuses.
- The discover coverage gaps recorded in the delivered discover work.
- The matrix cell term, where cells are groups times distinct metric names.
- The `runs --metadata` emitter, with its alias and emitter term.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A core drifts from the delivered body | One shared core per function, adapters only build the view, and the 28 delivered call sites still run through the adapters |
| An index field slips or a consumer reads a field not in the view | The view table is exhaustive for the shipped consumers, the completeness row pins every field, the enum is stored as itself and duplicates as a frozenset, and the AST pin forbids every core and phase from reaching a manifest reader |
| Object, evidence or relationship order drifts | The views keep source order per kind and first-wins resolution; the differential rows compare raw bytes and the completeness row compares ordered lists |
| A present run name of `None` becomes the id | The label rule is `getattr(obj, "name", obj.id)`, the completeness row pins the `None` case, and no route re-derives a label |
| The readable flag is read by truthiness | The only unreadable test is `readable is None`; the claims-rich row pins an unreadable member against a readable member with empty tuples |
| The non-detail graph skip hides a state write | The in-process pin compares `graph_data` after the graph alone with `graph_data` after checks plus states on unresolved, unknown-member, unknown-claim, duplicate, failed and cycle references |
| The baseline route silently becomes an index route | It is pre-declared residual and keeps the delivered `_loaded` and `report_data(..., baseline_root=)` path; the core can never see a baseline root |
| The rich-object arm is claimed by implication | It has one explicit withdrawal rule; the phase split and near-cap are record-only |
| A base child is out of memory | The row fails and is recorded with exit, signal and fixture; it never skips |
| Claim overreach | Admission is per route and measured, the residuals are named, every figure is labelled, and no sentence extends the 300 MiB or 2.5x claim |

## 10. Acceptance criteria

- One private index, one private view protocol and one shared private core per delivered function, all built on
  `_load_workspace_core`, with the public functions as thin adapters and no public parameter or new public type.
- No public change: no cap, refusal, refusal text, flag, schema, cache, export, writer, release, authority or public
  API; `load_workspace` and `LoadedWorkspace` unchanged, and the core and index private.
- Byte identity is defined for raw stdout, stderr, exit, ordering, unchanged input bytes and I/O traces, for rows that
  complete on the base and do not exhaust resources.
- The exact view of section 3.1 and its pins are implemented: presence, `evidence.claim`, the `None` versus empty
  readable flag, the label fallback, the relationship enum, `None` cross references, and object, duplicate and state
  order.
- `_author` drops the first set and keeps only the patch id sets; `report --baseline` and `graph --detail --format
  json` stay on the delivered path.
- Per-route admission by the band and the head-below-base heavy check only; `report --baseline`, `graph --detail
  --format json` and the object-dense shape are residuals; no route inherits a claim.
- No cap and no extension of the four-family 300 MiB or 2.5x claim; `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`,
  `MAX_WORKSPACE_BYTES`, `MAX_MEMBERS`, `NESTING_BUDGET_MB = 200.0`, `CONSTRUCTION_LIMIT_BYTES = 144_004_437` and
  `MAX_FILE_BYTES` stay verbatim.
- No delivered assertion is changed or weakened and all new tests are additive; the full available-seat design gate
  closes before implementation starts, on this text and no earlier revision, with Opus and DeepSeek and with Sol if
  the seat is available.
