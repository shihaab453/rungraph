# Full-set decomposition (design RFC): direction A, private index and per-route phases

Status: design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at
`c699c1277def97aa15eba313b0901631b5f376f8` (`c699c12`). It changes no source, test, schema, cache, export, flag,
writer, release or authority. No number below is a bound. Every figure carries its label where it appears, and section
2 labels each figure by source. The full design gate closes before any implementation starts.

## 1. Summary and scope

This is one RFC for direction A with the amended fold: one private compact per-member index, built during a streamed
member pass, plus one private phase function per route. The index serves `validate`, `report`, `impact` and non-detail
`graph`. `_author` drops its first member set and keeps an id-indexed patch set. `report --baseline` keeps the core
load plus a streamed baseline under the read-parity rule. `graph --detail` and the object-dense regime are
pre-declared residuals, not claimed routes.

The change is a private seam and a call-site change. `load_workspace` (`src/runevidence/workspace.py:464`) and
`LoadedWorkspace` (`:278-283`) keep their signature, return type and shape, and `_load_workspace_core` (`:441`) stays
private and unexported. No public parameter, no second public loader and no new public type are added. The index type
is module-private and carries no model. The resolved member map still comes from the core in declaration order, so
every presence, resolution and refusal decision is the delivered one.

There is no cap, refusal, refusal text, exit-code change, flag, schema, cache, export, writer, release, authority or
public API change. Delivered `discover`, `db-check`, `db-export` and row-route behavior does not change.
`PEAK_BUDGET_MB = 300.0` and `RATIO_BUDGET = 2.5` stay verbatim, and no sentence in this document extends the
four-family 300 MiB or 2.5x claim.

Every admitted route must pass byte parity and a measured reduction. A route that fails either test keeps its
`load_workspace` call in this unit and is recorded as a residual; no route inherits another route's admission. The
private direction records are not cited as paths in this document; each figure they supply is reproduced below with
its label.

## 2. Evidence

The canonical heavy fixture is 1,000 declared members at depth 1, paths `member-%05d`, 59,000-byte dense schema 0.3
manifests, a 38,087-byte document and `P = 0`. Each manifest holds `results[0].metadata.rows` with 7,200 `{"i": 0}`
dicts plus padding. It is legal on every cap and exits 0.

| Quantity | Value | Label |
| --- | --- | --- |
| `validate` delta at 1,000 members | 1,400.35 MiB | Indicative, one run (`docs/db-check-export-load-rfc.md:53`) |
| `_author` path delta at 1,000 members | 2,779.99 MiB | Indicative, one run, direction round |
| `report --baseline` | about 2.8 GiB | Directional, two live sets argued from `workspace_consumers.py:519`, not measured |
| One heavy manifest, retained after parse | 1.571 MiB | Probe, in-process `tracemalloc`, one manifest, one host |
| One heavy manifest, peak during parse | 2.483 MiB | Probe, same apparatus |
| Share of the retained model in `metadata.rows` | about 84 percent | Probe, same apparatus |
| `graph --detail` dumps per member at 1,000 | about 1.319 MiB | Probe, direction round |
| `graph --detail` today at 1,000 | about 2.6 GiB | Arithmetic, 1,400.35 MiB model set plus the dump probe |
| `graph --detail` under an index at 1,000 | about 1.3 GiB of dump objects plus 344 MiB of string | Probe plus arithmetic |
| Object-dense gap | not measured | Directional |

The probe says 84 percent of the retained model is `metadata.rows`, which `build_graph`
(`src/runevidence/workspace_graph.py:117`) and `claim_states` (`:405`) never read. That is an inference from one shape
and one probe, not a route measurement, and section 7 must confirm it. The `graph --detail` line is output bound: the
route dumps every field of every object, including metadata, for every node (`workspace_consumers.py:17-37,50-53`), so
an index-only graph still builds one dump per object at emission.

The object-dense gap is why the regime is a residual. On a shape with many runs, artifacts, results, evidence records
and relationships per member and little metadata, the index is O(objects) while the metadata saving is small, so the
index approaches the model it replaces. No figure is offered for that gap because no route measurement exists; section
7 records the rich-object arm without a claim.

## 3. Mechanism

### 3.1 The private index and its exact fields

Add one module-private module, `src/runevidence/workspace_index.py`, with one private frozen dataclass `_MemberIndex`
and the two private builders below. The module imports only the models, the manifest parser and the workspace reader,
is not re-exported from `runevidence/__init__.py`, and is not documented on a public page.

| Field | Exact content |
| --- | --- |
| `member_id` | the document member id, the map key |
| `path` | `item.member.path`, the declared relative path |
| `error` | `str(exc)` from a caught read or parse failure, else `None` |
| `readable` | `None` when the read or parse failed, `True` when a model was parsed |
| `schema_version` | the parsed `manifest.schema_version`, else `None` |
| `digest` | the protected read digest, set only when read and parse both succeeded |
| `project` | `(project.id, project.name)` |
| `runs` | source-order `(run.id, getattr(run, "name", run.id))`, a present `None` kept as `None` |
| `artifacts` | source-order `(artifact.id, artifact.run_id, getattr(artifact, "name", artifact.id))`, `None` run id preserved |
| `results` | source-order `(result.id, result.run_id, result.artifact_id, result.name)`, `None` preserved |
| `evidence` | source-order `(evidence.id, evidence.claim, tuple(evidence.supports), tuple(evidence.contradicts))` |
| `relationships` | source-order `(source, target, type)` with the `RelationshipType` enum, not its string |
| `objects` | `(id, kind)` in source order project, runs, artifacts, results, evidence, first occurrence wins |
| `duplicates` | `frozenset` of ids seen more than once across those five lists |

The readable flag is the exact unreadable test: `readable is None` means no model, and `True` with empty `runs`,
`artifacts`, `results` and `evidence` tuples means a readable member with no objects. Truthiness is never used. A
digest exists exactly when `readable is True`, matching `LoadedMember.manifest_digest` (`workspace.py:274,472`). The
error text matches `LoadedMember.error` (`:275,474`). The duplicate set matches `_index` first-wins membership
(`workspace_graph.py:66-79`): the duplicate set is a set, and `objects` preserves the first occurrence order so
resolution is unchanged.

Labels follow `getattr(obj, "name", obj.id)` exactly. `Project` has `name`, `Result` has `name`, `Run.name` may be
`None`, and `Artifact` and `EvidenceReference` have no `name`, so their label is the id. An absent run name stays
`None`; it must not become the id. Evidence nodes use the id as their label, which is the delivered fallback.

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
(`workspace.py:473`). `source` starts as `None` and is set to `None` again on the except path, so no source bytes
cross the skip. The failure arm yields an index with `readable=None`, the error text, empty tuples and no digest,
which is the delivered `item.error` state. The success arm builds the index from the parsed model, yields it, and only
then deletes the model, the source and the digest, so the model dies before the next read begins. The collector
`_index_members` iterates the generator, stores `indexes[item.member.id]`, and deletes `item` and `index` at the end
of each iteration. The collector retains indexes, never models.

The generator makes exactly one `read_member_manifest` call and one `parse_manifest_source` call per resolved member,
in declaration order. The resolved `LoadedMember` objects are not written, so they keep `manifest = None`,
`manifest_digest = None` and `error = None`; every route consumer below reads the index instead.

### 3.3 Per-route phase functions

Add `_indexed_loaded` plus `_validate_phases`, `_report_phases`, `_impact_phases` and `_graph_phases` in
`src/runevidence/rungraph_cli.py`. Each phase starts from `_load_workspace_core` and constructs the delivered
`LoadedWorkspace` at the call site:

- `validate`: core, `_index_members`, `build_graph_indexed`, `run_member_checks_indexed`, `claim_states_indexed`,
  `report_data_indexed`. Read and parse count: N for the index plus N for the check re-read, which is today's 2N.
- `report`: the same five phases, plus `baseline_diff_indexed` when `--baseline` is given.
- `impact`: core, index, graph, checks, states, then the unchanged `impact_data`. Impact reads no model after the index,
  and its states still come from the check findings.
- non-detail `graph` (JSON and dot): core, index, `build_graph_indexed` only. The check and state phases are not run
  because `graph_data` (`workspace_consumers.py:40-72`) and the dot emitter read only the graph, so the delivered
  output cannot observe them. Read count falls from 2N to N.

`build_graph_indexed`, `claim_states_indexed` and `run_member_checks_indexed` are private variants that reproduce the
delivered bodies. The delivered `build_graph` (`workspace_graph.py:117-194`), `claim_states` (`:405-523`) and
`run_member_checks` (`:597-625`) stay unchanged for `load_workspace` callers and for `graph --detail`. The variants
preserve node and edge insertion order exactly: the member node, then project, runs, artifacts, results and evidence
nodes in source order with `contains` edges, then result edges, artifact edges, relationship edges and evidence edges,
then workspace claim nodes, claim references and workspace relationship edges, then provenance conflicts and cycles. A
duplicate member keeps its index but is skipped for object nodes and marked ambiguous, exactly as `_index` and
`ambiguous_members` do at `:126-130`. `_claim_ref_target` treats a member absent from the map, a member with
`readable is None` and an ambiguous member as unresolved, exactly as the delivered membership, `manifest is None`
and `ambiguous_members` checks do at `:204-217`.

`run_member_checks_indexed` still reads and parses every readable member afresh. It compares the fresh digest with
`index.digest`; a `None` digest or a mismatch raises the delivered `WorkspaceError` text at `:611-614`. It then parses
for `run_checks` at `:615-618`. On failure it builds findings with `_failed_check_findings`'s delivered shape: the
`ManifestLoadError` findings when the exception carries them, otherwise one `member_check_failed` error, followed by
one `claim_at_risk` error per evidence id in the index. The evidence ids come from `index.evidence`, so no retained
model is needed and the finding order is the manifest order. The check report for each readable member is retained in
`checks["reports"]`, the findings in `checks["findings"]` and the failed set in `checks["failed"]`, all as delivered.

`report_data_indexed` shares one body with `report_data` (`workspace_consumers.py:85-164`) and supplies
`index.schema_version`, `index.error` and `index.path` where the delivered body reads `item.manifest.schema_version`
(`:107`), `item.error` (`:108`) and `item.member.path` (`:106`). One shared body is required so a later field addition
cannot drift between the two adapters.

### 3.4 The `_author` change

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
reads the document, `apply_patch` reads it again at `:1471` and checks the digest at `:1477`, and only then does the
single member loop run. The stale-document refusal therefore moves ahead of every member read. stdout, stderr and exit
do not change. The second stale check under the lock at `:1505` stays.

### 3.5 The `report --baseline` change

`baseline_diff` (`workspace_consumers.py:509-585`) keeps the `WorkspaceError` swallow at `:521-523` and the existence
guard at `:518`. It replaces `load_workspace` at `:519` with `_load_workspace_core`, constructs the delivered
`LoadedWorkspace`, and builds the baseline index with `_index_members`. Per-member read and parse failures are
recorded in the baseline index instead of `LoadedMember.error`, matching the delivered member loop.

The baseline member loop (`:527-560`) matches by id then path exactly as delivered, and reads the baseline
`schema_version` from the baseline index. The comparison stays whole-object equality: `_projection` (`:493-502`)
builds `{"kind", "id", "data": obj.model_dump(mode="json")}` per object, sorted by `(kind, id)`; `_by_key`
(`:505-506`) maps `(kind, id)` to the dumped dict; `added`, `removed` and `changed` (`:554-558`) are the same list
comprehensions over those keys. The baseline projection is built from the baseline member's transient model and is
released after the pair, so one baseline model is resident at a time.

The target projection is the read-count question. If the target index pass also returns each target member's
projection from its transient model, the route is N for the target pass plus N for the check re-read plus N for the
baseline stream: 3N member reads and parses, which equals today's `load_workspace` plus `run_member_checks` plus the
baseline `load_workspace`. If the target projection cannot share the index parse, it costs one extra N, the route is
4N, and total-counter parity fails. Under the read-parity rule that shape is a residual: the route keeps
`load_workspace` in this unit rather than shipping a parity-broken baseline. The retained target projections are named
in section
5. Claims, relationships and removed members stay document based (`:561-571`), unchanged.

### 3.6 Forbidden shapes

- A copied read, cap, parse, resolve or index body inside a route instead of the private phase. Two copies drift on
  refusal order and on the index fields.
- A public `manifests=False`, `index_only` or `projections` parameter on `load_workspace`, a second public loader, or a
  new public dataclass, enum or module export.
- Making `_load_workspace_core`, `_MemberIndex`, `_streamed_indexes` or `_index_members` public, or re-exporting any of
  them from `runevidence/__init__.py`.
- Retaining a parsed `Manifest`, a stub, a sentinel or a lazy proxy in a `LoadedMember`, or re-parsing a member per
  graph node. The index holds scalars, tuples and the relationship enum only.
- Deriving a label, duplicate set or relationship type from a different rule than section 3.1.

## 4. Behavior

### 4.1 Byte-identical definition

For every route and flag combination that completes on `c699c12` and does not exhaust resources, the head must be
byte-identical in raw stdout, raw stderr and exit code, at the same absolute fixture path. "Raw" means bytes, not
decoded text, so encoding and newline translation are exercised. The definition also covers ordering, I/O traces where
the contract is unchanged, and unchanged input bytes: the fixture tree is hashed before and after each child and must
be unchanged. These routes write no files except `_author`, which is covered by its existing write path and by the
input-byte hash for dry runs.

The comparison preserves:

- the core-first refusal order: document read, `MAX_WORKSPACE_BYTES` check, JSON decode and hooks, validation,
  `_resolve_members`, then member reads;
- the presence checks: `readable is None` skips object nodes in the graph, skips the member in claim states, yields
  `schema_version=None` and the error text in the report, and yields `baseline-missing` for a baseline member that did
  not load;
- the evidence claim text from `evidence.claim`, the label fallback, the readable `None` versus empty distinction, the
  `RelationshipType` enum, object order, duplicate order, the two-phase state order (member evidence states in member
  and evidence order, then workspace claims in document order), and the graph node and edge insertion order;
- the failure-path findings: the `ManifestLoadError` findings or one `member_check_failed`, then one `claim_at_risk` per
  evidence id, in manifest order;
- the resolved map, including ids, `member`, `folder` and `manifest_path`, in declaration order, and JSON key order
  through the untouched `_print_json`.

### 4.2 The digest mismatch

A manifest that changes between the index pass and the check pass produces the delivered `member <id> manifest changed
after the workspace loaded; re-run` text as a check finding, not a refusal. On `validate` and `report` the error
finding makes the report exit 1. On `impact` the finding exists and the route exits 0 when the source node resolves.
Non-detail `graph` does not run the check phase, so it emits no finding and exits 0; `graph --detail` keeps the check
phase and still exits 0. No new refusal text, no exit 2 and no new exit code are introduced. The finding code is
`member_check_failed`; the accompanying `claim_at_risk` findings are unchanged.

### 4.3 I/O changes

| Route | Today at N members | After |
| --- | --- | --- |
| `validate` | load N plus checks N, 2N reads and 2N parses | index N plus checks N, 2N reads and 2N parses |
| `report` | 2N | 2N |
| `impact` | 2N | 2N |
| `graph`, no detail, JSON or dot | load N plus checks N, 2N | index N, 1N reads and 1N parses |
| `graph --detail` | 2N plus the dump pass | unchanged, residual |
| `report --baseline` | target N plus checks N plus baseline N, 3N | 3N when the target projection shares the index parse, 4N when it does not |
| `_author` | load N plus patch N, 2N | patch N, 1N, with the stale-document check moved ahead of every member read |

The reduced I/O class is the first retained set on `_author` and the check phase on non-detail `graph`. `validate`,
`report` and `impact` keep 2N because the digest contract requires a fresh read of every member after the index pass.
`report --baseline` keeps 3N only under the target projection share; 4N is a residual.

### 4.4 The removed resource-exhaustion class

On the base, `load_workspace` can raise an exception outside its three caught families, such as `MemoryError` from
retaining one parsed model per member; the exception escapes the route. After the change those allocations do not
occur on the index routes, so a shape that crashed on the base may complete. `parse_manifest_source` converts
`RecursionError` to `ManifestLoadError`, so a deeply nested manifest is still caught and is not an example of this
class. Byte identity is scoped to runs that complete on the base and do not exhaust resources. The check phase still
parses one member at a time, so the per-manifest parse transient is not removed and is not claimed as removed.

## 5. Memory statement

The structural statement is per route, not per process and not a bound. The remaining terms are:

1. The document: the retained `Workspace` model, capped by `MAX_WORKSPACE_BYTES`.
2. The resolved members: one `LoadedMember` per declaration, holding a `Member` reference and two `Path` objects.
3. The index: O(objects), one entry per object plus the per-member fields of section 3.1. It is unbounded here. On the
   heavy shape it is small because the object count is small; on the object-dense shape it is the residual of section
   2.
4. One parse transient up to `MAX_FILE_BYTES` (50 MiB), about 820 MiB arithmetic at the cap from the delivered 37 MiB,
   600,000-result probe. The transient is one model plus its source bytes, released after each yield.
5. The graph: O(objects plus edges), built from the index.
6. The findings: per member, from the check phase, including the failure-path findings.
7. The states: one `ClaimState` per evidence record and per workspace claim.
8. The check reports: one `run_checks` report per readable member, retained in `checks["reports"]`.
9. The output: the emitted JSON or text bytes and the serializer's transient copies.
10. The detail dump list: `graph --detail` keeps one full object dump per node, residual.
11. The baseline projections: `report --baseline` retains one full object projection per target member when the target
    projection shares the index parse; the baseline projection is one member at a time.
12. The patch id sets: `_author` retains one id set and one duplicate set per member inside `apply_patch`, and no model
    after each iteration.

The claim is per route and measured. `graph --detail` and the object-dense regime are residuals. Nothing in this
document bounds these terms, and no sentence extends the four-family 300 MiB or 2.5x claim in
`docs/scale-measurement.md` to these routes.

## 6. Tests

Add `tests/test_full_set_decomposition.py`, default-suite and not scale-marked, with additive rows only. A second
opt-in scale module carries the near-cap and 1,000-member arms. No delivered assertion is changed or weakened.

- Differential rows per admitted route against `c699c12` on Linux, Windows and macOS at the same absolute fixture path.
  Each side is a subprocess of its own tree's CLI. The comparison is raw stdout, raw stderr, exit code, the ordered
  I/O trace and tree hashes. The trace is a child-side record of `(function, absolute path)` in call order for
  `read_member_manifest`, `parse_manifest_source` and `load_manifest`. Where the trace contract is unchanged
  (`validate`, `report`, `impact`, and `report --baseline` under the share) the traces are compared as equal data;
  where the change is intended (`graph` N versus 2N, `_author` order) the head trace is asserted against the declared
  shape and the base trace is asserted against today's shape. Each child records `runevidence.__file__`, and the test
  asserts the head resolves under the head `src` and the base under the base `src`, so a `PYTHONPATH` miss cannot
  compare a tree against itself. The base is pinned by a new test-only variable, `RUNEVIDENCE_DIFF_BASE_FULL_SET`, set
  to `c699c1277def97aa15eba313b0901631b5f376f8`; the implementation PR adds its own CI fetch and worktree step with
  the same no-fallback HEAD assertion as the delivered db-load step. The fixture tree is hashed before and after each
  run and must be unchanged.
- A completeness test that pins every field of section 3.1 against the model on a fixture with all object kinds, the
  presence checks, `evidence.claim`, the `None` versus empty readable flag, the label fallback (a run with no name
  keeps `None`; an evidence label is its id), the relationship enum identity, the preserved `result.artifact_id` and
  `artifact.run_id` `None` values, the first-wins `objects` order and the duplicate set.
- The retention pin in the shape of the delivered row-route module: at every index parse entry, zero earlier `Manifest`
  referents are live; at every check parse entry, zero earlier index-build models are live; a positive
  `load_workspace` control on the same fixture shows a live referent at the second parse; a negative control retains
  every parsed model in one list and the fixed-N `tracemalloc` band rejects it; every index-build referent is dead
  after the route returns. The pin runs with `gc.disable()` and never calls `gc.collect()`.
- A digest-mismatch fixture that changes one manifest between the index pass and the check pass, through a child-side
  test hook that is inert unless the test variable is set. Base and head run the hook at the equivalent seam. The row
  asserts the delivered finding text, the `member_check_failed` code, the per-route exits (1 for `validate` and
  `report`, 0 for `graph` and `impact`), and unchanged stdout for the no-finding `graph` case.
- A failed/duplicate fixture: one member whose manifest parses invalid, one member with duplicate ids, and one readable
  member with empty collections. The row asserts byte identity, the `load_error` text, the report exit, the graph
  ambiguity and the state skip.
- A rich-object fixture at small N with many objects and little metadata, and a near-cap fixture with one member
  manifest near the 50 MiB protected read cap. The rich-object row asserts output identity and records the index size
  relation; the near-cap row is opt-in and record-only. No memory threshold is asserted on either.
- A one-member control and an empty-document control. The one-member workspace exercises the smallest non-empty member
  map. The empty-document control is the zero-byte `rungraph.json` refusal, because `Workspace._counts`
  (`workspace.py:246-265`) refuses an empty member list; it asserts the delivered `workspace document is not valid
  JSON` refusal, exit 2 and unchanged output.

## 7. Measurement

Three fresh-child runs per route per revision, base `c699c12` and head, in one session on the same host, filesystem
and absolute fixture path. Each child performs one route operation, sends stdout to a sink, resets `VmHWM` through
`/proc/self/clear_refs`, reads the post-reset baseline, records the absolute peak, delta, wall time, exit code, output
bytes, counters and trace. Reset proof is a gap within the delivered 512 KiB tolerance; a failed reset fails the row.
Fixtures: heavy, heavy-padded, rich-object, near-cap and small failed/duplicate, plus the one-member and
empty-document controls. Heavy at 250 and 1,000 members; heavy-padded at the same counts and the same 59,000 bytes.

The same-route control band is the delivered one: the heavy median delta must be at most the heavy-padded median delta
plus the larger of the heavy-padded three-run spread and 8 MiB, or at most 2.0 times the heavy-padded median. Heavy
against heavy-padded is the discriminator for retained metadata, because both sides have the same object counts and
the same manifest bytes. The one-member and empty controls are absolute sanity checks, not the band. Rich-object and
near-cap are record-only guards: no claim is made on either, and a rich-object result that shows the index duplicating
the graph withdraws the route's admission rather than narrowing the claim.

Admission is per route. A route is admitted only when byte parity holds and its heavy median meets the band. A route
that fails either test keeps `load_workspace` and is a residual; no route inherits a claim by analogy, by parity
alone, or from another route's measurement. All three runs are recorded; the median is the middle run, and no probe or
one-run is promoted to a bound.

The stop rule:

- If the graph, findings, states, check reports or the parse transient dominate the phase split, the route keeps
  `load_workspace` and is a residual.
- If the index duplicates the graph, or a field-to-consumer test fails, fall back to per-route projections, the earlier
  direction B, rather than widening the index.
- If bytes, order or exit differ on a route that completes on the base, keep `load_workspace` on that route.

## 8. Queued residuals

Each item needs its own design and its own gate. None is part of this unit and none may be folded into its
implementation.

- `graph --detail`, which dumps every field of every object including metadata, and its dump list and emitted-string
  terms.
- The object-dense regime, where the index is O(objects) and the metadata saving is small.
- The full-set output-bound terms: report text and JSON emission, the baseline projections and the detail dump list.
- Rows B to E from the earlier residual set, with their provenance still unresolved.
- The pre-cap document parse: the whole document is read before the 16 MiB check.
- Any per-manifest byte cap or refusal before parse, which is new public behavior.
- The write-side asymmetry at `save_workspace`, `canonical_document` and `apply_patch`, where a writer can produce a
  document the loader later refuses.
- The discover coverage gaps recorded in the delivered discover work.
- The matrix cell term, where cells are groups times distinct metric names.
- The `runs --metadata` emitter, with its alias and emitter term.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| An index field slips or a consumer reads a field not in the index | The field table is exhaustive for the shipped consumers, the completeness test pins every field against the model, and an AST pin forbids `item.manifest` in the four indexed route bodies |
| Object, evidence or relationship order drifts | The index keeps source order per kind and first-wins resolution; the differential rows compare raw bytes and the completeness row compares the ordered lists |
| The duplicate set or the relationship enum is lost or stringified | The index stores the enum itself, and the completeness row asserts identity; duplicates are a set with the delivered membership, and the graph row asserts an ambiguous member |
| A present run name of `None` becomes the id | The label rule is `getattr(obj, "name", obj.id)`, the completeness row pins the `None` case, and no route re-derives a label |
| The readable flag is read by truthiness | The only unreadable test is `readable is None`; the completeness row pins an unreadable member against a readable member with empty tuples |
| The baseline snapshot or its read count drifts | The baseline is one streamed pass with the delivered `WorkspaceError` swallow and `model_dump(mode="json")` equality; the target projection share decides 3N versus 4N, and 4N is a residual |
| The object-dense regime is claimed by implication | It is a pre-declared residual and the rich-object arm is record-only; a failing rich-object row withdraws the route |
| Host variance against one-run baselines | Base, control and head run in one session on the same host, filesystem and absolute path, with three fresh children and reset proof |
| Claim overreach | Admission is per route and measured, the residuals are named, every figure is labelled, and no sentence extends the 300 MiB or 2.5x claim |
| A delivered assertion changes | The new modules and rows are additive; if a delivered test must change, implementation stops and reports it before proceeding |

## 10. Acceptance criteria

- One private index and one private phase function per route, all built on `_load_workspace_core`, with no public
  parameter, no second public loader and no new public type.
- No public change: no cap, refusal, refusal text, flag, schema, cache, export, writer, release, authority or public
  API; `load_workspace` and `LoadedWorkspace` unchanged, and the core private.
- Byte identity is defined for raw stdout, stderr, exit, ordering, unchanged input bytes and I/O traces, for rows that
  complete on the base and do not exhaust resources.
- The exact field list of section 3.1 and its pins are implemented: presence, `evidence.claim`, the `None` versus empty
  readable flag, the label fallback, the relationship enum, `None` cross references, object order, duplicate order and
  the two-phase state order.
- Per-route measured admission with the heavy against heavy-padded band; `graph --detail` and the object-dense regime
  are residuals; no route inherits a claim.
- No cap and no extension of the four-family 300 MiB or 2.5x claim; `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`,
  `MAX_WORKSPACE_BYTES`, `MAX_MEMBERS`, `NESTING_BUDGET_MB = 200.0`, `CONSTRUCTION_LIMIT_BYTES = 144_004_437` and
  `MAX_FILE_BYTES` stay verbatim.
- No delivered assertion is changed or weakened, and all new tests are additive.
- The full available-seat design gate closes before implementation starts, on this text and no earlier revision, with
  Opus and DeepSeek and with Sol if the seat is available.
