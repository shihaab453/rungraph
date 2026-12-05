# Full-set decomposition (design RFC): direction A, shared cores and per-route phases

Status: design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at
`c699c1277def97aa15eba313b0901631b5f376f8` (`c699c12`). It changes no source, test, schema, cache, export, flag,
writer, release or authority. No number below is a bound. Every figure carries its label where it appears, and section
2 labels each figure by source. This revision folds the design-gate findings on the `c85e1b6` text: shared cores
instead of copied bodies, the `report --baseline` residual on its delivered path with its 2N + N_b read count, private
names, the graph-skip premise and its pin, the phase-split apparatus with its record-only stage marks, the field,
fixture and control pins, and a decidable stop rule. Section 10 records the constraints. The full design gate closes
before any implementation starts.

## 1. Summary and scope

This is one RFC for direction A with the amended fold: one private compact per-member index, built during one streamed
member pass, plus one shared private core per delivered function. Each core reads a per-member view. The delivered
public functions become thin adapters that build a model-backed view; the indexed routes pass an index-backed view to
the same cores.

The index serves `validate`, `report` without `--baseline`, `impact`, and `graph` except `graph --detail --format
json`. `_author` drops its first member set and keeps an id-indexed patch set. `report --baseline` and `graph --detail
--format json` are pre-declared residuals and keep the delivered path. `graph --format dot` ignores `--detail`, so dot
is indexed with or without the flag, and the object-dense regime is a pre-declared residual shape, not a route.

The change is a private seam and a call-site change. `load_workspace` (`src/runevidence/workspace.py:464`) and
`LoadedWorkspace` (`:278-283`) keep their signature, return type and shape, and `_load_workspace_core` (`:441`) stays
private and unexported. No public parameter, second public loader or new public type is added, the index type is
module-private, and there is no cap, refusal, refusal text, exit-code change, flag, schema, cache, export, writer,
release, authority or public API change. Every admitted route must pass correctness parity and the single admission
band of section 7; a failed route keeps `load_workspace` and is a residual, and no route inherits another route's
admission.

## 2. Evidence

The canonical heavy fixture is 1,000 declared members at depth 1, paths `member-%05d`, 59,000-byte dense schema 0.3
manifests, a 38,087-byte document and `P = 0`: each manifest holds `results[0].metadata.rows` with 7,200 `{"i": 0}`
dicts plus padding, and the fixture is legal on every cap and exits 0. The heavy-padded control has the same bytes and
object counts with little retained metadata (section 7).

| Quantity | Value | Label |
| --- | --- | --- |
| `validate` delta at 1,000 members | 1,400.35 MiB | Indicative, one run (`docs/db-check-export-load-rfc.md:53`) |
| `_author` path delta at 1,000 members | 2,779.99 MiB | Indicative, one run, direction record |
| `report --baseline` | about 2.8 GiB | Directional, two live sets from `workspace_consumers.py:519`, not measured |
| One heavy manifest, retained and peak during parse | 1.571 MiB retained; 2.483 MiB peak | Probe, same apparatus |
| Share of the retained model in `metadata.rows` | about 84 percent | Probe, same apparatus |
| One heavy member, target projection; at 1,000 members | 1.321 MiB; about 1.29 GiB | Probe, one member; arithmetic |
| `graph --detail --format json`, per member and at 1,000 | 1.319 MiB per member; about 2.6 GiB | Probe per member plus arithmetic |

The probe says 84 percent of the retained model is `metadata.rows`, which the graph and state cores never read. That is
an inference from one shape and one probe, not a route measurement, and section 7 must confirm it. The `graph --detail
--format json` line is output bound: the route dumps every field of every object, including metadata, for every node
(`workspace_consumers.py:17-37,50-53`), so it keeps the full model and one dump per object.

The object-dense gap is why the regime is a residual shape. With many objects per member and little metadata the index
is O(objects) while the metadata saving is small, so the index approaches the model it replaces; section 7 records the
rich-object arm with its withdrawal rule.

## 3. Mechanism

### 3.1 The private module and the view protocol

Add one module-private module, `src/runevidence/_workspace_index.py`, with a leading underscore on every helper. It is
not re-exported from `runevidence/__init__.py` and not documented on a public page. It holds the `_MemberView`
protocol, the frozen `_MemberIndex`, the builder `_member_index`, the streamed generator `_streamed_indexes`, the
collector `_index_members` and the model adapter `_model_views`. The cores read only these attributes:

| Attribute | Exact content |
| --- | --- |
| `member`, `manifest_path` | the document `Member` and resolved `Path`; the read helper reads `id`, `path`, `manifest` and `manifest_path` |
| `readable`, `error` | `None` and the caught text when the read or parse failed; `True` and `None` when a model was parsed |
| `schema_version`, `digest` | the parsed `manifest.schema_version`, else `None`; the protected read digest, set only on success |
| `project` | `(project.id, getattr(project, "name", project.id))` on the success arm, `None` on the failure arm |
| `runs` | source-order `(run.id, getattr(run, "name", run.id))`, a present `None` kept as `None` |
| `artifacts` | source-order `(artifact.id, artifact.run_id, getattr(artifact, "name", artifact.id))` |
| `results` | source-order `(result.id, result.run_id, result.artifact_id, result.name)` |
| `evidence` | source-order `(evidence.id, evidence.claim, tuple(evidence.supports), tuple(evidence.contradicts))` |
| `relationships` | source-order `(source, target, type)` with the `RelationshipType` enum, not its string |
| `objects` | `(id, kind)` in source order project, runs, artifacts, results, evidence, first occurrence wins |
| `duplicates` | `frozenset` of ids seen more than once across those five lists |

`_model_views` derives exactly these attributes from the retained `LoadedMember` and its `Manifest`, using the same
`_objects_and_duplicates` helper as `_member_index`, so the model view and the index view cannot drift. The failure arm
is exact and pinned, not inferred. `readable is None` means no model, so `project` is `None` rather than a tuple,
`runs`, `artifacts`, `results`, `evidence`, `relationships` and `objects` are empty tuples, `duplicates` is an empty
`frozenset`, `schema_version` and `digest` are `None`, and `error` is the caught text. No core reads `project` on that
arm because every core skips a member whose `readable` is `None`, but the table is exact and the completeness row
asserts `project is None`. `readable is True` with empty tuples is a readable member with no objects, and truthiness is
never used. A digest exists exactly when `readable is True`, matching `LoadedMember.manifest_digest`
(`workspace.py:274,472`); the error text matches `LoadedMember.error` (`:275,474`).

`objects` is the first-occurrence source-order map used for label lookup: it resolves an id to its kind, never to a
label, and the label always comes from the per-kind tuple of the first occurrence. `project`, `run` and
`artifact` carry `getattr(obj, "name", obj.id)`; a `result` carries `result.name`, the same value because `Result.name`
is required; `evidence` carries `evidence.id`, which is `getattr(evidence, "name", evidence.id)` because evidence has
no `name`. A present `Run.name` of `None` stays `None`. A duplicate id keeps the first kind and label and adds its id
to `duplicates`.

### 3.2 The streamed index builder

One private generator mirrors the delivered `_streamed_manifests` (`workspace_consumers.py:268-282`), with the same
two imports:

```
def _streamed_indexes(root, members):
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

The swallow tuple is exactly `(ManifestLoadError, OSError, ValueError)`, the same as `load_workspace`
(`workspace.py:473`); `source` is `None` again on the except path, so no source bytes cross the skip. The failure arm
yields the delivered `item.error` state, and the success arm deletes the model, source and digest after the yield, so
the model dies before the next read. `_index_members` stores `indexes[item.member.id]` and deletes `item` and `index`
each iteration, so it retains indexes, never models. The generator makes one read and one parse per resolved member in
declaration order, and the resolved `LoadedMember` objects keep `manifest`, `manifest_digest` and `error` at `None`.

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
the core, so `build_graph(loaded)` is `_build_graph_core(loaded.document, _model_views(loaded))`.

`claim_states` and `run_member_checks` mirror that adapter; the latter passes `root` and the view map, and calls
`read_member_manifest(root, view)` because the view carries the same `member` and `manifest_path` attributes that
helper reads. `_report_data_core` receives `document`, the view map and the already-computed baseline value.
`report_data` computes the baseline itself, above the core, so no index view can reach `baseline_diff` (section 3.6).
The 28 delivered call sites in `tests/` keep calling the public functions, so they exercise the cores through the model
adapter, and no delivered assertion changes.

The cores preserve the delivered order. `_build_graph_core` emits the member node, then project, runs, artifacts,
results and evidence nodes in source order with `contains` edges, then result, artifact, relationship and evidence
edges, then workspace claims, claim references and relationships, then provenance conflicts and cycles; a duplicate
member keeps its node, is marked ambiguous and adds no object nodes. `_claim_states_core` emits member evidence states
in member and evidence order, then workspace claims in document order. `_run_member_checks_core` emits findings per
member in declaration order, with the failure path (`ManifestLoadError` findings or one `member_check_failed`, then one
`claim_at_risk` per evidence id) in manifest order, and adds a member with `readable is None` to `failed` with no
report and no findings entry, the delivered `workspace_graph.py:604-608` path, so its row carries `load_error`, zero
counts and no findings. `_report_data_core` emits member, claim and impact rows in the delivered order.

`_claim_ref_target` and `_member_state` are private helpers that change with the core and cannot be reused unchanged.
`_claim_ref_target` re-derives `_index` from `loaded.members[ref.member].manifest` (`:216`), and `_member_state` reads
`evidence.id`, `evidence.claim`, `evidence.supports` and `evidence.contradicts` on the model (`:526-560`). The cores
pass a `local_kinds` mapping built from `view.objects` and the evidence tuples from `view.evidence`, so neither helper
touches a `Manifest` or a `LoadedWorkspace`. The unresolved rule is preserved exactly: a claim ref whose claim id is
absent, a ref to a member absent from the view map, a ref to a member with `readable is None` and a ref to a member in
`graph.ambiguous_members` each produce the delivered `claim:` or `unresolved:<member>#<id>` node with status
`unresolved` and one appended entry in `graph.unresolved`. The ambiguous rule is preserved because `view.duplicates`
populates `graph.ambiguous_members` exactly as `_index`'s duplicate set does. `_member_state` keeps every label rule
verbatim: `failed` adds `at-risk`; `dangling_reference` adds `unresolved`; `claim_at_risk` adds `at-risk`;
`unsupported_claim` adds `uncited` or `at-risk` by severity; `conflicting_evidence` adds `contradiction-recorded`; a
non-empty `contradicts` tuple adds `contradiction-recorded`; a support id absent from `local_kinds` adds `at-risk`; and
the closure scan, the `unresolved` and `at-risk` additions, the `supported` discard, `uncited` for empty supports and
`supported` for an empty label set all stay. `ClaimState` keeps `(id, member, claim, sorted(labels))`.

### 3.4 Route phases

Add `_indexed_loaded` plus `_validate_phases`, `_report_phases`, `_impact_phases` and `_graph_phases` in
`src/runevidence/rungraph_cli.py`. `_indexed_loaded` calls `_load_workspace_core`, `_index_members`, and assembles the
delivered `LoadedWorkspace` from the core four-tuple with the resolved map unchanged. Each phase calls the cores with
the index view:

- `validate` and `report` without `--baseline`: core, index, `_build_graph_core`, `_run_member_checks_core`,
  `_claim_states_core` and `_report_data_core`. Read and parse count is N for the index plus N for the check re-read,
  which is today's 2N.
- `impact`: core, index, graph core, check core, state core, then the unchanged `impact_data`. Impact reads no model
  after the index, and its states still come from the check findings.
- `graph` except detail JSON, including dot with or without `--detail`: core, index, `_build_graph_core` only, and
  the check and state phases are not run because dot ignores the flag.
- `graph --detail --format json`: the delivered `_loaded` path, because it needs the full model for the dump.

The graph-skip premise is that `claim_states` writes into the graph only by repeating `_build_graph_core`'s own calls
on the same references, so the writes are idempotent; section 6 pins that in process.

### 3.5 The `_author` change

`_author` (`rungraph_cli.py:694-723`) replaces `load_workspace` at `:696` with `_load_workspace_core` and constructs
the delivered `LoadedWorkspace` from the four-tuple. The first member set is never read by `apply_patch`, so it is
dropped. `apply_patch` (`workspace.py:1459`) still re-resolves the patched document at `:1493` and still reads and
parses every member once in the loop at `:1496-1501`, because an unreadable member must still refuse with the
delivered `member <id>: <exc>` patch error.

The loop changes from storing `item.manifest` to extracting ids. `_manifest_index` (`:1403-1416`) is called per
member, the model is released at the end of the iteration, and two id-indexed maps are retained: `ids[member_id]` and
`duplicates[member_id]`, both sets of ids. `_validate_refs` (`:1419-1456`) takes those two maps instead of the member
map with retained models. Its checks, order and texts are unchanged: unknown claim, unknown member, duplicate ids and
unresolved id, for claims first and relationships second, in document order. The patch id sets are the only
member-derived state that survives the loop.

The I/O order changes. Today the first set reads every member, then `apply_patch` reads the document at `:1471`, checks
the digest at `:1477`, validates and resolves, then reads every member again. After the change `apply_patch` reads the
document and checks the digest before the single member loop, so the stale-document refusal moves ahead of every
member read; stdout, stderr and exit do not change, and the in-cap stale check under the lock at `:1505` stays. The
current code line numbers have moved since this RFC's declared `c699c12` base, and
`docs/pre-cap-read-rfc.md` carries the current anchors. The early refusals therefore drop the first-set reads:

| Path | Today | After |
| --- | --- | --- |
| Bad patch format | refused by `cmd_patch` at `rungraph_cli.py:743-744` before `_author`, 0 member reads | unchanged, 0 member reads |
| Empty operations or stale document | `load_workspace` reads N members, then `apply_patch` refuses at `:1469-1470` or `:1477-1478`, N reads | 0 member reads |
| Success | 2N | N |

The `apply_patch` bad-format check (`:1466-1467`) is not reachable from `_author`, which builds a well-formed envelope
itself, so the observable refusal is the `cmd_patch` one on both sides: a control, not a head-only reduction.

The document read is not in the delivered trace, which wraps `read_member_manifest`, `parse_manifest_source` and
`load_manifest` only. Add one private module-level seam, `_read_document(path)`, which is a bounded read that refuses
an oversize document with the delivered `WorkspaceError`. The bounded read is delivered by
`docs/pre-cap-read-rfc.md` in the pre-cap read feature.
`_load_workspace_core` calls it inside the existing `try` at
`workspace.py:446-449`, so the `cannot read <path>` text and its `OSError` handling are unchanged, and `apply_patch`
calls it at `:1471` and `:1505` in place of its delivered document read, so the in-cap stale check under the lock is
unchanged. The seam is private and returns bytes: it propagates `OSError` from open and read unchanged, and raises the
delivered size error only when the bytes exceed the cap, so a missing path still raises `FileNotFoundError`. The test
bootstrap wraps it in both trees and records the document read, so the stale row asserts the order: head is document,
document, refusal, with zero `read_member_manifest`; base is document, N member reads, document, refusal.

### 3.6 The `report --baseline` residual

`report --baseline` streams its baseline side as specified by `docs/report-baseline-rfc.md`, and remains a
residual because the target set stays live. `cmd_report` keeps the delivered `_loaded` call plus
`report_data(loaded, ..., baseline_root=)`, not the index. `baseline_diff` loads the baseline document through
`_load_workspace_core` under the delivered existence guard and `WorkspaceError` swallow, then reads and parses one
baseline member at a time through `_streamed_manifests`, and projects and compares it as it arrives, so the second
model set is never live. The target set stays live because whole-object equality reads `item.manifest` from it. No
indexed baseline-diff variant and no second baseline-diff body are added.

Three reasons make it a residual. First, whole-object equality compares `_projection` dumps on both sides, so sharing
the index parse would retain one full projection per member, 1.321 MiB each, about 1.29 GiB at 1,000 members
(arithmetic), and the route cannot pass the heavy-against-heavy-padded band. Second, `baseline_diff` is called inside
`report_data` and reads `item.manifest` from the target set, so indexed members would give a silently empty `current`
projection and every object would read as removed. Third, the read count is 2N + N_b, the target load and check pass
plus the baseline load, not 3N, because the baseline count need not equal the target count.

The shared core interface keeps the key order without a post-hoc assignment. `_report_data_core` takes a `baseline`
keyword value and places it inline in the envelope literal at the delivered position, between `check_policy` and
`members`; the value is computed before the core is called. `report_data` keeps its public signature and computes
`baseline_diff(loaded, baseline_root)` above the call, so the envelope and key order are the delivered ones. The core
never sees a baseline root, so an index view cannot reach it silently. Section 6 pins five baseline fixtures on
this streamed route.

### 3.7 Forbidden shapes

- A copied read, cap, parse, resolve or index body inside a route, or a second graph, state, check or report body next
  to the core, including `_build_graph_indexed`, `_claim_states_indexed`, `_run_member_checks_indexed`,
  `_report_data_indexed` or an indexed baseline diff.
- A public `manifests=False`, `index_only` or `projections` parameter on `load_workspace`, a second public loader, or a
  new public dataclass, enum or module export, or making `_load_workspace_core`, `_MemberView`, `_MemberIndex`,
  `_streamed_indexes` or `_index_members` public or re-exporting any of them.
- Retaining a parsed `Manifest`, a stub, a sentinel or a lazy proxy in a `LoadedMember`, or re-parsing a member per
  graph node; the index holds scalars, tuples and the relationship enum only.
- Deriving a label, duplicate set or relationship type from a different rule than section 3.1.

## 4. Behavior

### 4.1 Byte-identical definition

For every route and flag combination that completes on `c699c12` and does not exhaust resources, the head must be
byte-identical in raw stdout, raw stderr, exit code and ordering at the same absolute fixture path; "raw" means bytes,
so encoding and newline translation are exercised. The fixture tree is hashed before and after each child, and these
routes write no files except `_author`.

`_author` is the one writing route, and the non-dry-run rows compare the written document. Each side runs on its own
byte-identical copy of the fixture at the same absolute path, the command is run without `--dry-run`, and the
resulting `rungraph.json` bytes are compared between base and head. The tree hash may change in that file only: every
other path must hash to its before value, and the new document bytes must be identical on both sides, so a path, key
or ordering difference fails the row. The dry-run rows keep the unchanged-tree assertion.

The comparison preserves:

- the core-first refusal order (document read, `MAX_WORKSPACE_BYTES` check, JSON decode and hooks, validation,
  `_resolve_members`, then member reads) and the presence checks: `readable is None` skips object nodes in the graph,
  skips the member in claim states, yields `schema_version=None` and the error text in the report, and yields
  `baseline-missing` for a baseline member that did not load;
- the evidence claim text from `evidence.claim`, the label fallback, the readable `None` versus empty distinction, the
  `RelationshipType` enum, object order, duplicate order, the two-phase state order and the graph node and edge order;
- `graph.context` in claim declaration order, supports then contradicts, reference order, appended only when the
  target resolves to an artifact, run or project; `graph.unresolved` in first-append order; `graph.cycles` and
  `graph.invalid_edges` in their delivered order;
- the failure-path findings and the report, claim and impact row order of section 3.3, plus the resolved map including
  ids, `member`, `folder` and `manifest_path` in declaration order, and JSON key order through `_print_json`.

### 4.2 The digest mismatch

A manifest that changes between the index pass and the check pass produces the delivered `member <id> manifest changed
after the workspace loaded; re-run` text as a check finding, not a refusal. `validate` and `report` then exit 1,
`impact` exits 0 when the source node resolves, and non-detail `graph` and dot emit no finding because they do not run
the check phase. `graph --detail --format json` keeps the check phase on the delivered `_loaded` path and exits 0. No
new refusal text or exit code is introduced; the code is `member_check_failed`, and the `claim_at_risk` findings are
unchanged.

### 4.3 I/O changes

| Route | Today at N members | After |
| --- | --- | --- |
| `validate` | load N plus checks N, 2N reads and 2N parses | index N plus checks N, 2N reads and 2N parses |
| `report` without `--baseline`, `impact` | 2N | 2N |
| `graph`, JSON no detail, or dot with or without `--detail` | load N plus checks N, 2N | index N, 1N reads and 1N parses |
| `graph --detail --format json` | 2N plus the dump pass | unchanged, residual |
| `report --baseline` | 2N plus the baseline load, 2N + N_b | unchanged, residual, 2N + N_b |
| `_author` | load N plus patch N, 2N | patch N, 1N, stale check ahead of every member read |
| `_author`, empty operations or stale document | N | 0 |

The reduced I/O class is the `_author` first set and the check phase on non-detail graph and dot; `validate`, `report`
and `impact` keep 2N because the digest contract requires a fresh read, and `report --baseline` keeps 2N + N_b.

### 4.4 The removed resource-exhaustion class

On the base, `load_workspace` can raise outside its three caught families, such as `MemoryError` from retaining one
parsed model per member, and the exception escapes the route; those allocations do not occur on the index routes, so a
shape that crashed on the base may complete. `parse_manifest_source` converts `RecursionError`, so a deeply nested
manifest is still caught. Byte identity is scoped to base runs that complete without exhaustion, section 7 records an
out-of-memory child, and the check phase still parses one member at a time, so the parse transient is not removed.

## 5. Memory statement

The statement is per route, not per process and not a bound. The terms are:

1. The document and resolved members: the retained `Workspace` capped by `MAX_WORKSPACE_BYTES`, plus one `LoadedMember`
   per declaration with a `Member` reference and two `Path` objects.
2. The index: O(objects), one entry per object plus the per-member fields of section 3.1; small on the heavy shape and
   the residual of section 2 on the object-dense shape.
3. One parse transient up to `MAX_FILE_BYTES` (50 MiB), about 820 MiB arithmetic at the cap from the delivered 37 MiB
   600,000-result probe, released after each yield.
4. The graph, findings, states and check reports: O(objects plus edges) from the index, the per-member findings, one
   `ClaimState` per evidence record and per workspace claim, and one `run_checks` report per readable member.
5. The output, residuals and patch id sets: the emitted bytes and serializer copies; the detail dump and the baseline
   projections, about 1.29 GiB; and the `_author` id and duplicate sets, with no model after each iteration.

`graph --detail --format json`, `report --baseline` and the object-dense regime are residuals, and no sentence extends
the four-family 300 MiB or 2.5x claim in `docs/scale-measurement.md`.

## 6. Tests

Add `tests/test_full_set_decomposition.py`, default-suite and not scale-marked, with additive rows only. A second
opt-in scale module carries the near-cap and 1,000-member arms. No delivered assertion is changed or weakened.

- Differential rows per admitted route against `c699c12` on Linux, Windows and macOS at the same absolute fixture
  path. Each side is a subprocess of its own tree's CLI, compared on raw stdout, raw stderr, exit code, the ordered I/O
  trace and tree hashes. The base variable `RUNEVIDENCE_DIFF_BASE_FULL_SET` holds the absolute worktree path only; the
  base SHA `c699c1277def97aa15eba313b0901631b5f376f8` is pinned in the CI step that fetches and creates that worktree,
  which also asserts the worktree `HEAD` equals the SHA before any child runs. There is no fallback, so a missing path
  or a mismatched `HEAD` fails the row.
- A test-side child bootstrap, `tests/full_set_child_bootstrap.py`, owns the digest-mismatch hook and the I/O trace.
  It installs one wrapper on `runevidence.workspace.read_member_manifest` before the CLI is imported, then rebinds
  every import-time binding of that name: `runevidence.workspace`, `runevidence.workspace_graph`,
  `runevidence._workspace_index`, and any other `from .workspace import read_member_manifest` site. It also wraps the
  private `_read_document` seam of section 3.5, so the document read is in the trace, and an AST assertion compares
  the rebound set to the AST-found import sites, so a new site fails instead of escaping. No hook ships in `src`, since
  a manifest-mutating hook there would be a writer, and the bootstrap mutates a fixture only on the mismatch arm.
- A digest-mismatch row that changes one manifest between the index pass and the check pass, on base and head at the
  equivalent seam. It asserts the delivered text, the `member_check_failed` code, the exits (1 for `validate` and
  `report`, 0 for `graph` and `impact`), unaffected dot output and unchanged no-finding graph stdout.
- A claims-rich fixture with workspace claims and relationships citing readable, failed, ambiguous and absent
  members, plus claim chains, cycles and context citations. This is where `readable is None` replaces the delivered
  `manifest is None`, so the row asserts identical graph nodes, edges, ambiguity, states, labels, `graph.context` and
  `graph.unresolved` against the base, including the ambiguous-member and failed-member skips.
- An in-process graph-skip pin on a fixture with unresolved, unknown-member, unknown-claim, duplicate-member,
  failed-member and claim-cycle references. It compares `graph_data` after `_build_graph_core` alone with `graph_data`
  after the check and state cores on the same document and views, so the repeated graph writes are shown idempotent
  rather than assumed.
- The flag matrix: `validate` and `report` in text, `--json`, `--markdown` where the route has it, `--strict` and
  `--directory-artifacts`; `graph` in JSON and dot with and without `--fail-on-unresolved`; `impact` on one resolving
  node (exit 0) and one unresolved node (exit 2); `_author` on all four commands with and without `--dry-run`. Every
  row compares bytes and tree hashes, and the impact digest row asserts the at-risk labels, not the finding text.
- `graph --detail --format json` is an unchanged control: it runs the delivered `_loaded` path on both sides, asserts
  byte identity and records its peak for the record only, so it admits or withdraws nothing.
- A completeness test that pins every field of section 3.1 against the model on a fixture with all object kinds: the
  presence checks, `evidence.claim`, the `None` versus empty readable flag, the label fallback (a run with no name
  keeps `None`; an evidence label is its id), the relationship enum identity, the preserved `result.artifact_id` and
  `artifact.run_id` `None` values, the first-wins `objects` order, that each `(id, kind)` resolves its label from its
  first-occurrence per-kind tuple, the duplicate set, the failure arm (`project is None`, empty tuples, no digest) and
  the ordered `graph.context` and `graph.unresolved` lists.
- The retention pin in the shape of the delivered row-route module: at every index parse entry, zero earlier
  `Manifest` referents are live; at every check parse entry, zero earlier index-build models are live; a positive
  `load_workspace` control shows a live referent at the second parse; a negative control that retains every parsed model
  is rejected by the fixed-N `tracemalloc` band; every index-build referent is dead after the route returns. The pin
  runs with `gc.disable()` and never calls `gc.collect()`.
- A failed/duplicate fixture (one invalid manifest, one member with duplicate ids, one readable member with empty
  collections) asserts byte identity, the `load_error` text, the report exit, the graph ambiguity, the state skip and
  that `run_member_checks` places the unreadable member in `failed` with no findings entry.
- A rich-object fixture at small N, and a near-cap fixture with one member near the 50 MiB protected read cap. The
  rich-object row asserts output identity and records the index size relation under the section 7 withdrawal rule; the
  near-cap row is opt-in and record-only.
- A one-member control and two empty-document rows. The one-member control is the smallest non-empty member map: one
  member, one read and one parse per index phase, and the same node, state, finding and row sets as the base. The
  `members: []` case reaches `Workspace._counts` (`workspace.py:246-265`) and refuses with the delivered `invalid
  workspace document: ... a workspace needs at least one member` text and exit 2; the zero-byte file fails earlier,
  at the JSON read, with `workspace document is not valid JSON` and exit 2. Both compare bytes with the base.
- Five `report --baseline` rows on the streamed baseline path: an identical baseline (all `unchanged`, empty lists),
  one changed member, a re-keyed baseline (same path, different id), a re-pathed baseline (same id, different path) and
  a baseline-missing member (the baseline member exists but its manifest did not load). Each row compares bytes with
  the base, asserts the status word and asserts `removed_members`.
- The `_author` non-dry-run rows compare the written `rungraph.json` bytes per side at the same absolute path, and
  assert that no other path in the tree changed. The early-refusal rows assert the read counts of section 3.5: 0 for a
  bad patch format, 0 for empty operations and 0 for a stale document, and the stale row asserts that both document
  reads precede any member read.
- Two AST pins. The first forbids the indexed phases and the shared graph, state and report cores from reaching any
  manifest-reading helper: `read_member_manifest`, `parse_manifest_source`, `load_manifest` or `load_workspace`, and
  from holding a `.manifest` attribute. The allowed readers are `_streamed_indexes`, `_run_member_checks_core` and
  the `_model_views` adapter, and the pin asserts that set exactly. The second forbids the same functions from
  constructing or annotating a `Manifest`.
- The 1,000-member differential, the 250 and 1,000 heavy and heavy-padded arms, the rich-object and near-cap arms are
  opt-in under one test-only `RUNEVIDENCE_SCALE_FULL_SET=1` guard and are record-only. Each child runs under the
  delivered harness with a 900 s prepare budget and a 300 s operation deadline for the 1,000-member routes, and 120 s
  for the small, rich-object and near-cap arms; a child that hits its deadline is a failed row, never a skip. The
  default module stays inside the existing 15-minute test job, and no job, timeout or scale deadline moves.

## 7. Measurement and the stop rule

Three fresh-child runs per route per revision, base `c699c12` and head, in one session on the same host, filesystem
and absolute fixture path. Each child performs one route operation, sends stdout to a sink, resets `VmHWM` through
`/proc/self/clear_refs`, and records the absolute peak, delta, wall time, exit code, output bytes, counters and trace;
reset proof is a gap within the delivered 512 KiB tolerance, and a failed reset fails the row.

### 7.1 The phase split apparatus

The whole-run peak alone cannot decide the stop rule, so the measurement also records per-stage high-water marks at
eight seams: after `_load_workspace_core` returns, after the member stream (`_streamed_indexes` and `_index_members`),
after `_build_graph_core`, after `_run_member_checks_core`, after `_claim_states_core`, after the `_report_data_core`
projection, and before and after emission. Each seam records the traced peak since the previous seam plus the process
`VmHWM`, so a stage mark is that stage's marginal term; the apparatus is test-side only, with no seam, flag or variable
in `src`.

The marginal arms disable one phase at a time in that never-shipped wrapper: core only, core plus stream, core plus
graph, core plus check, core plus state, core plus projection, and the full route, each in its own fresh child, so
adjacent-arm differences attribute a term to one phase.

The split is record-only: diagnosis, not an admission test, so it can neither admit nor withdraw a route. The band of
section 7.2, with its head-below-base heavy check, is the only admission test. That makes the stop rule decidable: if
the graph, findings, states, check reports or projection dominate and no route can pass the band, the route keeps
`load_workspace` and is a residual, and the split explains why without becoming evidence for a claim.

The route-by-fixture matrix is fixed before the first run:

| Fixture | Routes | Members | Role |
| --- | --- | --- | --- |
| heavy | `validate`, `report`, `impact`, `graph`, `_author` | 250, 1,000 | canonical 59,000-byte, 7,200-dict manifests |
| heavy-padded | the same | 250, 1,000 | same bytes and objects, one pad string, no 7,200 dicts; discriminator |
| rich-object, near-cap | the same | 20; 1 | many objects, little metadata; one read near the 50 MiB cap |
| small failed/duplicate | the same | 5 | invalid, duplicate and empty member |
| controls | all | 0, 1 | `members: []`, zero-byte and one-member rows |
| baseline set | `report --baseline` | 5 | identical, changed, re-keyed, re-pathed, baseline-missing |

Heavy against heavy-padded is the discriminator: both sides have the same object counts and manifest bytes, and the
padded side is the exact 59,000-byte manifest with `metadata.pad` and no `rows` list, so a delta that tracks it
attributes the term to per-object overhead rather than retained metadata.

### 7.2 The band

Byte parity is the correctness gate and cannot admit a route by itself. The band, with the explicit head-below-base
heavy check, is the only admission test: for route R, with `H_head` the head heavy median delta, `P_head` the head
heavy-padded median delta and `H_base` the base heavy median delta:

- the band passes when `H_head <= P_head + max(spread(P_head), 8 MiB)` or `H_head <= 2.0 * P_head`;
- the head-below-base check passes when `H_head < H_base`.

A route is measured only when byte parity holds, and admitted only when the band and the head-below-base heavy check
pass; a failure keeps `load_workspace` and is a residual, and no route inherits a claim by analogy, by parity alone or
from another route. All three runs are recorded, the median is the middle run, and no probe is a bound.

The rich-object arm has one withdrawal rule: if the head median exceeds the base median plus the larger of the base
three-run spread and 8 MiB, the route's admission is withdrawn. The near-cap arm is record-only, and the one-member and
empty controls are absolute sanity checks, not the band.

If a base child at 1,000 members runs out of memory on this host, by a nonzero exit, a kill or a missing peak, the row
fails and is recorded with its exit, signal and fixture; it never skips, and the same applies to a head child. A route
with no valid base comparator is not admitted.

If bytes, order or exit differ on a route that completes on the base, the route keeps `load_workspace`; if the
completeness or field-to-consumer rows fail, implementation stops and the affected route keeps `load_workspace`, and
per-route projections are a separate design, not an in-unit fallback.

## 8. Queued residuals

Each item needs its own design and gate; none is in this unit or may be folded into its implementation.

- `report --baseline`, with its target projections, its 2N + N_b read count and its whole-object equality.
- `graph --detail --format json`, which dumps every field of every object including metadata, plus the report-text,
  JSON-emission and detail-dump output-bound terms.
- The object-dense regime, where the index is O(objects) and the metadata saving is small.
- Rows B to E from the earlier residual set, with their provenance still unresolved.
- The pre-cap document read is delivered by `docs/pre-cap-read-rfc.md` in the pre-cap read
  feature. Any per-manifest byte cap or refusal before parse remains, and it is new public
  behavior. The post-merge confirmation of this full-set residual is the remaining check.
- The write-side asymmetry at `save_workspace`, `canonical_document` and `apply_patch`, where a writer can produce a
  document the loader later refuses.
- The discover coverage gaps recorded in the delivered discover work.
- The matrix cell term and the `runs --metadata` alias-plus-emitter term.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A core drifts or an index field slips | One shared core per function with adapters that only build the view; the view table is exhaustive, the completeness row pins every field, and the AST pin forbids every core and phase from reaching a manifest reader |
| Order drifts or a present run name of `None` becomes the id | Source order per kind and first-wins resolution; bytes and ordered lists are compared, including `graph.context` and `graph.unresolved`, and the label rule is `getattr(obj, "name", obj.id)` |
| The readable flag is read by truthiness | The only unreadable test is `readable is None`; the claims-rich row pins an unreadable member against a readable member with empty tuples, and pins its `project is None` value |
| The non-detail graph skip hides a state write | The in-process pin compares `graph_data` after the graph alone with `graph_data` after checks plus states on unresolved, unknown-member, unknown-claim, duplicate, failed and cycle references |
| The baseline route silently becomes an index route | It is a pre-declared residual on the delivered `_loaded` and `report_data(..., baseline_root=)` path; the core takes a computed value and no indexed route passes a baseline root |
| The document-read seam changes an error | It is a bounded read that raises the delivered size error; the existing `try` and the under-lock compare for an in-cap document are unchanged, and the row asserts the delivered texts |
| The phase split or the rich-object arm is read as an admission | The split is record-only, the band is the only admission test, and rich-object has one explicit withdrawal rule |
| A base child is out of memory | The row fails and is recorded with exit, signal and fixture; it never skips |
| Claim overreach | Admission is per route and measured, the residuals are named, every figure is labelled, and no sentence extends the 300 MiB or 2.5x claim |

## 10. Constraints

- The P7 hold, verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation remain NO-GO pending a separately reviewed design and independent adjudication."
- No cap, refusal, refusal text, exit-code change, flag, schema, cache format, export format, writer, release or
  authority change. The change is private and the public signatures are unchanged.
- `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`, `MAX_WORKSPACE_BYTES`, `MAX_MEMBERS`,
  `NESTING_BUDGET_MB = 200.0`, `CONSTRUCTION_LIMIT_BYTES = 144_004_437` and `MAX_FILE_BYTES` stay verbatim, and no
  sentence here extends the four-family 300 MiB or 2.5x claim.
- Delivered `discover`, `db-check`, `db-export` and row-route behavior does not change.

## 11. Acceptance criteria

- One private index, one private view protocol and one shared private core per delivered function, all on
  `_load_workspace_core`, with public adapters and no public parameter or new public type.
- No public change: no cap, refusal, refusal text, flag, schema, cache, export, writer, release, authority or API;
  `load_workspace` and `LoadedWorkspace` unchanged, and the core and index private.
- Byte identity for raw stdout, stderr, exit, ordering, unchanged input bytes, the written `_author` document and I/O
  traces, for rows that complete on the base and do not exhaust resources.
- The exact view of section 3.1 and its pins, including the failure-arm `project is None`, the label fallback and the
  ordered `graph.context` and `graph.unresolved` lists; `_claim_ref_target` and `_member_state` are view-based and
  preserve the unresolved and ambiguous rules and the state labels.
- `_author` drops the first set, moves the stale check ahead of every member read, takes the empty-operations and stale
  paths to 0 member reads and leaves the bad-format control unchanged; `report --baseline` and `graph --detail
  --format json` stay delivered.
- The phase split is record-only at the eight seams and the band is the only admission test; the named residuals stay
  residuals; no cap, no claim extension, no delivered assertion weakened, and the full available-seat design gate
  closes on this text before implementation.

## 12. Implementation notes (as built)

This section records what shipped. It adds no new design and turns no figure above into a bound.

### 12.1 The private index and the shared cores

The private module is `src/runevidence/_workspace_index.py`, unexported and unimported by the public CLI sources. It
holds `_MemberView`, the frozen `_MemberIndex`, `_member_index`, `_failed_index`, `_objects_and_duplicates`,
`_streamed_indexes`, `_index_members`, `_model_views` and the `_locate` lookup. `_index_members` performs the one
streamed read and parse pass and keeps the compact per-member records, never a parsed model.

The four shared cores shipped as designed: `_build_graph_core`, `_claim_states_core` and
`_run_member_checks_core` in `workspace_graph.py`, and `_report_data_core` in `workspace_consumers.py`. The public
`build_graph`, `claim_states`, `run_member_checks` and `report_data` keep their exact signatures and build the
model-backed view with `_model_views(loaded)`, so the delivered call sites exercise the same cores through the
adapter. No public parameter, loader, type or export was added.

### 12.2 The per-route phases as built

The design's per-route phases shipped as built:

- `cmd_validate`, `cmd_report` without `--baseline` and `cmd_impact` call `_validate_phases`, `_report_phases` and
  `_impact_phases`. All three delegate to one shared `_index_phases`, which runs the core, the index, the graph, the
  check and the state phases.
- `cmd_graph` calls `_graph_phases` for dot and for non-detail JSON, so the check and state phases do not run; dot
  ignores `--detail` and takes the same path. `--detail --format json` keeps the delivered `_loaded` path.
- `cmd_report` keeps `_loaded` and `report_data(..., baseline_root=)` whenever `--baseline` is set.

Two placement details differ from section 3.4. `_indexed_loaded`, with the section 3.5 `_read_document` seam, lives in
`workspace.py` next to `_load_workspace_core`; the delivered public-surface boundary test forbids the public CLI
sources from importing a private module. The three route-phase helpers share `_index_phases` instead of repeating the
same five calls. Both are private, and the route behavior, output and read counts are the ones in section 4.3.

### 12.3 The `_author` change

`_author` now calls `_load_workspace_core` and builds its `LoadedWorkspace` from the four-tuple, so the first
parsed-model set is never read. `apply_patch` reads the document and checks its digest before the single member loop,
extracts the id and duplicate sets with `_manifest_index`, releases each model at the end of its iteration and passes
the two sets to `_validate_refs`. A bad patch format still refuses before `_author`; empty operations and a stale
document now read zero members; a successful patch reads one set, not two. The refusal texts, stdout, stderr and exit
codes are unchanged, and the second stale check under the lock stays.

### 12.4 Residuals

`report --baseline` streams its baseline side as specified by `docs/report-baseline-rfc.md`, and the target stays
on the delivered `_loaded` path, so the route keeps its whole-object projection equality and its 2N + N_b read count.
The target set stays live, so the route remains a residual.
`graph --detail --format json` remains on the delivered `_loaded` path
because it dumps every field of every object. The object-dense regime remains a residual shape. No indexed variant of
either path was added.

### 12.5 Counts and the phase split

<!-- counts:historical:begin -->
The full suite on Python 3.12 with all three differential bases active recorded 7,730 passed, 167 skipped, 124
deselected and 7 subtests. The Python 3.10 run in this section, with pydantic 2.6.4, recorded
7,727 passed, 170 skipped and 124 deselected. The 124 scale nodes are 23 earlier scale, 10
discover preflight, 18 declared-load, 6 declared-db, 19 row-route and 48 full-set.
<!-- counts:historical:end -->

<!-- counts:full-set:begin -->
The full-set family has 54 nodes and 53 rows behind the guard. Generated by
`python scripts/refresh_counts.py`; do not edit this block by hand.
<!-- counts:full-set:end -->

The full-set nodes are scale-marked; among them are the streamed report --baseline rows added
after this section's measurement. The rows behind the guard are opt-in under
`RUNEVIDENCE_SCALE_FULL_SET=1`; the measurement rows among them are record-only for memory, and the
remaining node asserts the section 7.2 band formula and measures nothing. No full-set row asserts the
300 MiB peak budget or a ratio bound; the 1,000-member completion's one peak-shaped assertion is an
address-space ceiling equal to the child's `RLIMIT_AS`, not the budget.

The single-run `validate` phase split at 1,000 heavy members recorded 6.67 MiB for the core-only arm, 13.98 MiB with
the stream, 13.88 MiB with the graph, 20.08 MiB with the check, 19.82 MiB with the state, 19.90 MiB with the
projection and 29.22 MiB for the full route, with 901,203 output bytes. That is one run's diagnosis, not a bound, and
it sits against the old 1,400.35 MiB `validate` indicative baseline, which was also one run.

### 12.6 Scale fixtures and the recorded residuals

The full-set heavy builder keeps the exact 59,000-byte manifest and the 38,087-byte 1,000-member document but uses
unique run and result ids (`run-0` and `result-0`), so every member's object graph is built instead of being skipped
as ambiguous; the delivered `build_declared_heavy` used by the earlier units is unchanged. The heavy-padded builder
keeps the same bytes and object counts with one pad string. The rich-object arm is 3 members, because the 20-member
shape exceeded the 120 s operation budget; each member keeps 40 runs, 40 artifacts, 120 results, 40 evidence records
and 20 relationships. The near-cap arm has one about 44.2 MiB member with 800,000 results plus a minimal peer, and the
small failed/duplicate arm has 5 members: invalid, duplicate-id, empty and two readable.

Two residual rows were recorded rather than skipped or deleted. `graph --detail --format json` at the delivered 250
heavy members overflows the 2.5 GiB child address space and does not fit the 120 s row budget, so the control runs at
100 members and records 1,081.664 MiB and 16.7 s. Near-cap `graph` records child exit 6 and `MemoryError` under the
same ceiling; near-cap `validate` measures 2,376.211 MiB. The rich-object rows run in about 36 s each.

Correction, 2026-12-02. The `graph --detail` row and the near-cap `graph` row above describe runs taken with
`tracemalloc` active in the scale child under the 2.5 GiB address-space limit, so they are instrumented, not product
measurements; the tracer inflated memory about 2.1x and time about 6.5x. A plain fresh-child re-measurement of the
delivered fixture records
511.9 to 537.5 MiB VmHWM delta and 2.36 to 2.58 s at 100 heavy members with 36,166,576 output bytes, and 1,279.4 to
1,304.0 MiB and 7.0 to 8.1 s at 250 heavy members with 90,416,176 output bytes, exit 0 and no out-of-memory. Near-cap
plain `graph` completes at 915.1 MiB in 8.2 s. The 250-member plain row still exceeds the 300 MiB budget by about 4x,
so the route remains output-bound and no bound is claimed. The 1,000-member plain row is not measured: about 5 GiB
linear against 4.6 GiB host headroom, so it may hit the real 2.5 GiB limit and the row must record why it cannot run.
The other full-set rows also carry the tracer, so their peaks are overstated; that errs on the safe side and no
delivered unit is reopened.

Forward note, 2026-12-02. The full-set base comparator arm ran at `c699c12` through the `21c4688` harness. The five
250-member cells (`validate`, `report`, `impact`, `graph` and `_author`) are admitted as measured instrumented
three-run reductions on 2026-12-02, per route and member count. The 1,000-member cells, the near-cap rows, the
rich-object rows and the plain tracer-off arm remain residuals or record-only, and no bound is claimed. This note
records the outcome and does not rewrite the design above.

### 12.7 Head-only scope and the post-merge series

The full-set scale rows are head-only: no base child runs in `tests/test_scale_memory.py`, and the head-below-base
formula is exercised on synthetic inputs. The section 2 base figures, 1,400.35 MiB for `validate` and 2,779.99 MiB
for `_author`, are the memo's indicative one-run numbers, not a 1,000-member base differential. Byte identity against
`c699c12` is the default module's differential, not a scale row.

The three-run band series and every per-route admission decision are post-merge work. No figure in this section
extends the four-family 300 MiB or 2.5x claim in `docs/scale-measurement.md`.

## Forward note, 2026-12-02

Sections 1, 3.4, 4.2, 4.3, 5, 6, 12.2 and 12.6 describe the detail path before single-pass
`graph --detail --format json`: the delivered `_loaded` route, two reads and two parses per
member, the full model retained for the dump pass, and the detail residual on that path. Those
sections are superseded for this route by
[`docs/single-pass-detail-rfc.md`](single-pass-detail-rfc.md), which designs one protected read
per member, the graph block and detail rows from the same parsed model, incremental emission,
no check pass and the partial-output failure contract. The historical design above is left in
place and is not rewritten; this note changes no statement about the indexed routes, the
`report --baseline` residual or the budgets.
