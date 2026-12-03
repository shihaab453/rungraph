# Single-pass `graph --detail` (design RFC): direction A, one read per member

Status: design proposal, documentation only. Nothing is implemented by this document. It is written against `main` at
`b0d5101`. It changes no source, test, schema, cache, export, flag, writer, release or authority. No number below is a
bound. Every figure carries its label where it appears: measured, probe, arithmetic or residual. The available-seat
design gate closes before any implementation starts.

## 1. Summary and scope

This RFC designs the single-pass streaming variant of `rungraph graph <root> --detail --format json`, direction A from
the direction phase. The route reads each member once through the delivered protected read, parses it once, builds that
member's graph block and its detail rows from the same parsed model, emits the member's node rows to `sys.stdout`,
releases the model, and keeps the graph plus one compact per-member view for the workspace claim refs. A first-match
lookup replaces the per-node `_node_detail` scan, and the route emits the envelope and the tail arrays incrementally.

The scope is narrow. Only the detail JSON branch changes. `graph --format dot` with or without `--detail`, and
`graph --format json` without `--detail`, stay on the delivered `_graph_phases` path. There is no public behavior, API,
schema, cache, export, writer, flag, release or authority change, no cap, no refusal text and no exit-code change.
`load_workspace` (`src/runevidence/workspace.py:469`) and `_load_workspace_core` (`:446`) keep their signatures, return
shape and behavior, and no public parameter, second loader or new public type is added.

The detail route also drops `run_member_checks` and its result-locator artifact reads. `_loaded`
(`rungraph_cli.py:214-219`) runs the check pass and `claim_states`, but `graph_data` never reads `checks` or `states`,
so the second pass changes no output byte. The streamed route does not re-read a manifest for the digest comparison or
perform the check pass's directory-artifact reads; that is the second half of the 12-to-6 read and parse move, and the
findings, exit code, JSON and `--fail-on-unresolved` are unchanged.

The object-dense 10,000 shape and the near-cap scan are handled without a cap: the lookup removes the time blocker,
and section 5 keeps the memory shape outside the claim. No sentence here extends the four-family 300 MiB or 2.5x
claim, and no figure is a bound.

## 2. Evidence

| Row | Value | Label |
| --- | --- | --- |
| plain `graph --detail`, 100 heavy | 511.9 to 537.5 MiB, 2.36 to 2.58 s, 36,166,576 B | measured |
| plain `graph --detail`, 250 heavy | 1,279.4 to 1,304.0 MiB, 7.0 to 8.1 s, 90,416,176 B | measured |
| plain near-cap `graph`, non-detail | 915.1 MiB, 8.2 s | measured |
| detail at 100, instrumented | 1,081.664 MiB, 16.7 s | measured, instrumented; tracer about 2.1x memory, 6.5x time |
| near-cap `validate`, instrumented | 2,376.355 MiB | measured, instrumented; band-series record |
| near-cap `graph`, instrumented | child exit 6, `MemoryError` | residual, instrumented OOM record |

The near-cap `validate` figure has two sources: 2,376.355 MiB is the band-series record and 2,376.211 MiB is the
public V8 row in `docs/scale-measurement.md`. Both are instrumented; the difference is run-to-run, not shape.

The scratch prototype closed byte identity on 9 of the 10 cells it ran. The nine differential cells below all
matched raw stdout including the trailing newline, raw stderr and the return code; the `_basic(6)` fixture covers both
the `graph-json-detail` and `digest-graph-detail` rows.

| Cell | Output bytes | Result | Label |
| --- | --- | --- | --- |
| `_basic(6)`, plain and digest detail | 9,842 | pass | measured |
| `tests/test_rungraph_cli.py:357` fixture | 5,984 | pass | measured |
| heavy 1 | 361,840 | pass | measured |
| heavy 5 | 1,808,496 | pass | measured |
| heavy 100 | 36,166,576 | pass | measured |
| heavy-padded 100 | 6,045,676 | pass | measured |
| rich-object 3 | 502,601 | pass | measured |
| claims-rich | 8,091 | pass | measured |
| small failed/duplicate | 4,250 | pass | measured |
| near-cap, delivered scan | base 0 B, prototype 21,240,796 B partial after 60 s | fail, deadline | measured |

The near-cap failure is a deadline, not an out-of-memory and not the emitter: at 16,000 results the delivered scan, the
prototype scan and the first-match lookup all emitted the same 10,159,953 bytes, at 2.992 s, 2.729 s and 0.670 s. The
delivered scan grows by about four per doubling: 500 = 0.0040 s, 1,000 = 0.0116 s, 2,000 = 0.0381 s, 4,000 = 0.1480 s,
8,000 = 0.5678 s, 16,000 = 2.2272 s (measured). The fit is 8.7e-9 s per comparison, so 800,000 results is about
5,568 s, or 92.8 min, for the scan alone per side (arithmetic). The lookup completes near-cap in 30.3 s at 1,482.9 MiB
with 507,914,167 bytes (measured).

The scratch arms measured delivered detail at 513.7 MiB at 100 heavy and 1,280.3 MiB at 250, and the prototype at 6.3,
7.0 and 10.7 MiB at 100, 250 and 1,000, and 281.6 MiB at rich 1,000; rich 10,000 is about 2.75 GiB (arithmetic). These
are measured or arithmetic, not bounds; section 5 gives the split.

## 3. Mechanism

### 3.1 The call site and the one load

`cmd_graph` (`src/runevidence/rungraph_cli.py:280-297`) sends dot and non-detail JSON to `_graph_phases` and detail JSON
to `_loaded`, which calls `load_workspace`, `build_graph`, `run_member_checks` and `claim_states`: two reads and two
parses per member, with the detail dump built after every model is live.

The new detail branch is `args.format != "dot" and args.detail`. It calls `_load_workspace_core(Path(args.root))` inside
a narrow `try` for `WorkspaceError`, before any byte, and receives `(root, path, document, members)`. That `try` covers
only the core load; the delivered `_error("graph", "workspace", str(exc))` still prints the envelope and returns 2 on a
document refusal, so the refusal bytes are unchanged. The branch then calls
`_graph_detail_stream(root, document, members, *, fail_on_unresolved=..., out=None)` outside the `try`; it lives in
`workspace_consumers.py` and writes to `sys.stdout` at call time.

`_load_workspace_core` leaves every `LoadedMember.manifest` at `None`. The detail body never assigns a model into that
map: it keeps the model local, builds the compact view, emits the rows and deletes the model. The resolved map, the
document and the root are the only delivered state it reads.

### 3.2 One pass, one model, one member at a time

For each `item` in `members.values()`, in declaration order, the private body `_graph_detail_body(root, document,
members, out)` runs:

1. `source, digest = read_member_manifest(root, item)` (one protected read, `workspace.py:286`).
2. `manifest = parse_manifest_source(item.manifest_path, source).manifest` (one parse).

Only steps 1 and 2 sit in the per-member `try`, exactly as `load_workspace` (`workspace.py:469-479`) and
`_streamed_indexes` (`_workspace_index.py:194-207`) scope theirs. On `(ManifestLoadError, OSError, ValueError)` the
except sets `source = None`, sets `digest = None`, sets `manifest = None`, sets `lookup = None` and builds
`view = _failed_index(item, str(exc))`, then leaves the `try`. Setting `digest` is required, not cosmetic: a read
failure after a good member leaves `digest` unbound, and step 8's `del digest` would raise `UnboundLocalError` and
turn a per-member failure into a route failure. Setting `lookup` is required for the same reason, so step 7 never
references an unbound name. The member block and the emission never run inside the `except`. The rest of the member
runs outside the `try`:

3. `view = _member_index(item, manifest, digest)` for a loaded member (`_workspace_index.py:118`), or the failed view
   from the except, and `views[member_id] = view`.
4. Delete `source` for a loaded member; the parse transient is now the model.
5. `node_keys = _build_member_block(graph, member_id, view)`, the only keys the block inserted, in insertion order.
6. If the member is readable and not ambiguous, `lookup = _first_match_lookup(manifest)`; otherwise `lookup = None`
   (a failed member already set it in the `except`), so step 7 never references an unbound name.
7. Emit exactly `node_keys`, one row at a time, with `_node_detail_from(manifest, document, node, lookup)`.
8. Delete `lookup`, `manifest`, `digest`, `view` and `node_keys`.

The body runs no check pass. It never calls `_run_member_checks_core`, so the result-locator artifact reads and the
manifest digest comparison that pass performs are absent, and no check finding is produced. `graph_data` ignores
`checks` and `states`, so the bytes, exit code and `--fail-on-unresolved` are unchanged; this is a disclosed I/O
reduction, not new behavior.

The emitter introduces no `_write_key` helper. Every write is a direct `sys.stdout.write` on the resolved sink, so there
is no first-parameter binding to get wrong; the prototype's `_write_key` shape, where the stream or key could sit in the
wrong position, is deliberately not carried into the design.

The `try` scope is a contract. If it covered step 5 or step 7, `BrokenPipeError`, `EIO` (both `OSError`) or a
`PydanticSerializationError` (a `ValueError`) would become a silent failed member instead of a route failure. A failed
member runs steps 5 to 8 on its failed view, member node only, and the swallow tuple is the delivered one (`:478`).

After the loop the body calls `node_keys = _build_claim_block(graph, document, views)`, emits those claim-pass nodes,
then `_provenance_conflicts(graph)` and `graph.cycles = _cycles(graph)`, exactly as `_build_graph_core` does at
`workspace_graph.py:191-192`. The claim pass reads the retained views, `document.claims` and
`document.relationships`, never a model.

`_build_member_block` is the first half of `_build_graph_core` (`workspace_graph.py:121-177`) extracted without a
behavior change, and `_build_claim_block` is the claim and relationship block (`:178-190`). Each returns the keys it
inserted, in insertion order. `_build_graph_core` becomes the two calls plus `_provenance_conflicts` and `_cycles`;
`build_graph` and the check/state/report cores keep their signatures and bodies. There is one graph body, not a copied
one.

The returned keys are taken from the tail of `graph.nodes` and cost O(k) in the member's k inserted keys, never O(total
nodes). A block captures `start = len(graph.nodes)` and returns
`list(islice(reversed(graph.nodes), len(graph.nodes) - start))[::-1]`; reversed dict iteration is supported on the
project's Python 3.10 floor and the final slice restores insertion order. The earlier full-map walk is quadratic in
member count: at 242 nodes per member it took 0.32, 1.20 and 4.62 s at 1,000, 2,000 and 4,000 members, against 0.06,
0.13 and 0.37 s (measured).

The key list is safe: every key added by a member or claim block is new, because node ids carry the member or claim
prefix, a duplicate member adds no object nodes, and `_resolve_local` inserts a given unresolved key once. The block
returns those keys in insertion order, and the body emits one row dict and two row strings at a time: the
`json.dumps(row, indent=2, sort_keys=False)` string and the four-space-shifted `.replace("\n", "\n    ")` copy.

### 3.3 The first-match lookup

`_node_detail` (`workspace_consumers.py:18-38`) does `next((value for value in entries if value.id == node.local), None)`
for every run, artifact, result and evidence node. One member with n results is O(n^2) in that scan, which is the
near-cap time blocker.

The body of `_node_detail` is extracted into `_node_detail_from(manifest, document, node, lookup=None)`. The delivered
`_node_detail` keeps its signature, resolves the `LoadedMember` and passes `item.manifest`, so `graph_data` and every
delivered call site are unchanged. The claim branch must stay before the `manifest is None` check: claim-pass nodes are
emitted after the member loop, when the current model is gone, so the body calls
`_node_detail_from(None, document, node, None)` for them, and only that order keeps `document.claims` working when
`manifest` is `None`. The claim branch keeps the delivered document `next` scan, which is capped at 16 MiB and is not
the measured blocker; the project branch is unchanged.

A `lookup=None` call is also the test-only scan arm. It exercises the delivered `next` body from the head code without a
second implementation, so the 16,000-result row compares the base scan, the head `lookup=None` scan and the head lookup.
The route always passes the map; `lookup=None` is not a public parameter and is never reached by the CLI.

`_first_match_lookup(manifest)` builds `{"run": ..., "artifact": ..., "result": ..., "evidence": ...}`, each a
`dict[str, object]` populated with `setdefault(value.id, value)` in source order. The first occurrence wins, exactly
what `next` returns.

The byte-identity proof is direct. For a fixed kind K, `_node_detail` returns the `model_dump(mode="json")` of the
first element of `manifest.K` whose id equals `node.local`, or `None` if there is no match. The lookup's entry for
`node.local` is the first element inserted for that id in source order, or absent, so it is the same object; the claim
and project branches are untouched. The output is therefore identical for every node. Empirically, the 16,000-result
row emitted the same 10,159,953 bytes from the delivered scan, the prototype scan and the lookup.

The lookup is built once per member from the live model, holds references rather than copies, and is released with
the model. It removes the time blocker; it does not bound the object-dense memory shape.

### 3.4 The envelope and the encoder

The delivered `graph_data` (`workspace_consumers.py:41-73`) returns the keys in order: `format`, `version`, `detail`,
`nodes`, `edges`, `context`, `cycles`, `unresolved`. `cmd_graph` appends `exit_code` last, and `_print_json`
(`rungraph_cli.py:76-77`) is `print(json.dumps(data, indent=2, sort_keys=False))`.

The streamed emitter writes the same bytes to `sys.stdout`, looked up at call time, through the text layer, never
`sys.stdout.buffer` or `os.write`; encoding and newline translation, including Windows text-mode translation, are the
ones `print` uses.

| Rule | Exact form |
| --- | --- |
| envelope head | `{`, then `  "format": "rungraph-graph",`, `  "version": "0.1",`, `  "detail": true,`, `  "nodes": [` |
| node rows | `\n    ` plus `json.dumps(row, indent=2, sort_keys=False)` with every inner newline shifted by four spaces |
| row key order | `id`, `kind`, `member`, `status`, `label`, then `data` only when `data is not None` |
| separators | `,` between rows, then `\n    `; `\n  ]` after the last non-empty row; `[]` when the array is empty |
| claim rows | after every member row, from the claim pass over the retained views and the document |
| tail arrays | `edges`, `context`, `cycles`, `unresolved`, each with the same empty-array rule |
| exit code | `exit_code` last, `1` only when `--fail-on-unresolved` and `graph.unresolved` is non-empty, else `0` |
| terminator | one `\n` after the closing `}` |
| dumps defaults | `ensure_ascii=True`, `sort_keys=False`, indent separators, no override and no `default=` hook |

The `data` value is `model_dump(mode="json")`, the same call `_node_detail` makes; the other values are unchanged
literals. Empty `context`, `cycles` and `unresolved` are `[]`, and the trailing newline is exactly one.

### 3.5 The seam list and the emission/graph overlap

The detail route fires four seam stages in order: `core` after `_load_workspace_core` returns, before any byte;
`before_emit` at the first `sys.stdout.write`, the envelope head; `graph` after `_graph_detail_body` returns the graph,
having emitted every member and claim row; and `after_emit` after `main` returns, following the tail arrays and
`exit_code`. No `stream`, `check`, `state` or `projection` stage fires: the route never calls `_index_members`,
`_run_member_checks_core`, `_claim_states_core` or `_report_data_core`. The overlap is stated, not hidden:
`before_emit` precedes `graph` because the envelope head is written before the member loop, and the rows are written
inside the graph pass, so the `graph` term includes the rows and the graph while `after_emit` is the tail and flush.

The delivered pin at `tests/test_scale_memory.py:1553-1555` is `core, graph, check, state, before_emit, after_emit`; it
becomes these four stages. The pin describes the route's I/O and admits nothing.

### 3.6 What does not change

`_load_workspace_core`, `load_workspace`, `LoadedWorkspace`, `graph_data`, `_node_detail`, `build_graph`,
`_build_graph_core`, `claim_states` and `run_member_checks` keep their signatures and fields. The new functions are
private and unexported; there is no public parameter, loader, type, flag, schema, cache, export, writer, release or
authority change. Dot and non-detail JSON stay on `_graph_phases`, and `--detail` with `--format dot` still ignores it.

## 4. Behavior

### 4.1 Byte identity and the near-cap cell

Byte identity means raw stdout including the trailing newline, raw stderr, exit, node and edge order, the envelope key
order and the first-read snapshot, at the same absolute fixture path. The route writes no files, so the tree hash holds.

The nine existing differential cells of section 2 and the near-cap row are unchanged; one read-failure differential
cell is added, making ten differential cells plus the near-cap row. The read-failure fixture has a readable first member
and a second whose manifest is over `MAX_FILE_BYTES` (50 MiB), so `read_member_manifest` raises `ManifestLoadError`
after the first member is emitted. Both sides emit the first member's rows, then `member:m00001` with no `data` block,
and exit 0, with raw stdout, stderr and return code equal. This exercises the `digest = None` binding of section 3.2;
the parse-only failed/duplicate cell does not, because its invalid member fails in `parse_manifest_source` and its
duplicate member parses successfully, so neither leaves `digest` unbound after a good read.

The near-cap cell is different: the base does not close inside the 60 s deadline and writes zero bytes, while the head
with the lookup completes in 30.3 s with 507,914,167 bytes. It is a completion row plus the 16,000-result three-way
identity row, not a base differential. The base deadline is recorded, not skipped and not raised; its expected outcome
is exactly 0 bytes and the 60 s deadline, with no route exit code because the harness reaps the child: the delivered
harness records the `operation-deadline` payload with child exit 6, or a launch `ScaleFailure` when the parent timeout
fires first, never a generic failure.

### 4.2 Reads, parses and the trace prefix

On `_basic(6)` the head does 6 reads, 6 parses and 1 document read; the base does 12, 12 and 1. The head trace is 13
ordered entries (document read plus one read/parse pair per member) and equals `base_trace[:13]`; the base trace is 25.
The second base pass is the check pass, whose findings `graph_data` never reads.

This moves two pins. The pin at `tests/test_full_set_decomposition.py:824-841` changes from 12 and 12 to 6 and 6, and the
trace from exact to prefix. The digest-cell trace at `:1157-1201` moves the `graph-detail` row into the prefix branch,
with 6 head reads against 12 base reads. Both are tightenings, not weaker parity: bytes are still compared exactly, and
the I/O pin now states one pass instead of two.

### 4.3 Ordering

All 11 prototype ordering checks pass, on both sides and on the same node id order:

| Rule | Evidence |
| --- | --- |
| duplicate member skip | no object node for `m00002`; only `member:m00002` plus the claim-ref unresolved node |
| unreadable member skip | no object node for `m00001`; only `member:m00001` plus the claim-ref unresolved node |
| `_resolve_local` insert position | `ghost-a`=5, `ghost-b`=6, `ghost-c`=7; last own object 3; next member 8 |
| claim pass after the member loop | first claim node index 8; last member object index 7 |
| claim node order | `c1`, `c2`, `c3`, `c4`, then the missing-claim node `claim:study#nope` |
| resolved members | `member:m00000` to `member:m00003`, declaration order |
| claim-ref unresolved | emitted after every member block |

### 4.4 The mutated cell and its replacement

The delivered digest/mutated cell installs its hook on the second read of `member-00002`. On the head that read never
happens, so the mutation is inert: head reads 1 and the file hash is unchanged; base reads 2 and the mutation fires.
Both still return 0 with empty stderr and emit the same 9,842 bytes, including the pre-mutation `loss-2` value 2.0; the
cell still passes but no longer tests a second read against a first.

The replacement row mutates after the first read returns. The head reads 1 and the mutation fires after that read; the
base reads 2 and its second read sees the mutated bytes. Both sides still emit the pre-mutation snapshot, 9,842
identical bytes, return code 0 and empty stderr. The head's first digest and the sha256 of the bytes handed to the
parser are both `6a231998dad2fcd4a6881af8ef2f76a49b6daf41b15227a7446cc753cce5b356`, equal to the file hash before the
run. The row now proves one observation, one snapshot, no re-read and no dropped `data` block.

### 4.5 Mid-stream failure and broken pipe

The chosen contract is the prototype's: if an unhandled failure occurs after the first byte, stdout keeps the partial
document, stderr gets the traceback, the process exits 1, and no error envelope is appended. `cmd_graph`
(`rungraph_cli.py:280-297`) keeps only the core load inside its `WorkspaceError` try, so a document-level refusal still
returns the delivered error envelope and exit 2 before any byte. `_main` (`rungraph_cli.py:1052-1058`) still wraps
`args.func` in `except WorkspaceError`, which is the hazard: an unguarded `WorkspaceError` from the detail body would be
caught there and `_error` would append an envelope after partial bytes.

The design closes that hazard in two layers. First, `_graph_detail_body` raises no `WorkspaceError` after the first
byte: `WorkspaceError` is a `ValueError` (`workspace.py:57`), the member read/parse try catches `ValueError`, and the
graph block, lookup and emitter raise none; an AST pin asserts the body neither names nor raises `WorkspaceError`.
Second, `cmd_graph` wraps the detail call in `try: ... except WorkspaceError as exc: raise
RuntimeError("detail stream failed after output began") from exc`, so an injected or future `WorkspaceError` becomes a
non-`WorkspaceError` and `_main`'s clause cannot match it. The clause still serves every other route and the pre-byte
refusal.

The mid-stream row injects an exception outside the member tuple and outside `WorkspaceError`, so neither except catches
it and the traceback path runs. A second row injects a `WorkspaceError` from the first row emitter after the first byte
and asserts the same partial stdout, exit 1, a stderr traceback and no envelope, pinning the re-raise. A silent partial
document is not the contract.

The injected failure on the third member produced 2,177 bytes of partial stdout on the head (the envelope head plus
two member blocks, no closing `]` or `}`, invalid JSON), exit 1, a traceback on stderr and no error envelope. The base
produced 0 bytes and exit 1, because it builds the whole dump before printing.

The alternatives are rejected: buffering defeats the memory change, an error envelope after a partial array is not
recoverable JSON without a sentinel, and pre-scanning every member doubles the reads the change removes.

Broken pipe on heavy 100 into `head -c 4096` kills both sides by SIGPIPE, exit 141, with 4,096 bytes captured, empty
stderr and no error envelope. `main` keeps SIGPIPE at `SIG_DFL` and its `BrokenPipeError` handler
(`rungraph_cli.py:1040-1049`); the emitter installs no handler and catches nothing.

**Erratum, 2026-12-02.** The exit `1` above is scoped to a non-write unhandled failure after the
first byte: for that failure, stdout keeps the partial document, stderr gets the traceback, the
process exits `1`, and no error envelope is appended. A failed stdout is different. If a write or
flush raises `OSError` (for example under a capped stdout), the partial prefix stays, the traceback
is printed, the interpreter exits nonzero, and no error envelope is appended. The observed code is
`120` on CPython 3.12, not `1`: CPython retries the failed flush during shutdown, and the
interpreter's final exit status reflects that retry. Exit `1` is therefore not promised for a failed
stdout, and the mid-stream rows above must not assert it for that case. A capped-stdout row pins the
write-failure case: it caps stdout so a row write raises `OSError` and asserts the partial prefix,
the stderr traceback, no error envelope, and the observed nonzero exit `120` rather than `1`. The
design is unchanged; this erratum is the record.

### 4.6 The pins and documents that move

The feature PR moves these, all disclosed here:

- One differential base, `c699c12` (`c699c1277def97aa15eba313b0901631b5f376f8`), for every differential, mutated,
  failure and near-cap row. It is the SHA pinned at `tests/test_full_set_decomposition.py:62` and materialized by CI for
  `RUNEVIDENCE_DIFF_BASE_FULL_SET`; the detail branch is `_loaded` at both `c699c12` and `b0d5101`, so no second base.
- `tests/test_full_set_decomposition.py:824-841`: the detail row goes from `head_reads=12`, `head_parses=12`,
  `trace="exact"` to `head_reads=6`, `head_parses=6`, `trace="prefix"`.
- `tests/test_full_set_decomposition.py:1157-1201`: the `graph-detail` digest row moves into the prefix branch and
  asserts 6 head reads against 12 base reads.
- `tests/test_scale_memory.py:1553-1555`: the `graph-detail` seam list becomes `core, before_emit, graph, after_emit`.
  The apparatus wraps must move with it, at `tests/scale_vectors.py:2322-2352`: the `graph` wrap set holds only
  `_build_graph_core` and `build_graph` and gains `_graph_detail_body`, and the `before_emit` note currently fires in
  the `_print_json` and `print` wrappers. The head detail route calls none of those four, so `before_emit` moves to the
  first write of the route's sink; changing only the seam list would record neither stage.
- The AST pins: `PINNED_FUNCTIONS["workspace_graph"]` adds `_build_member_block` and `_build_claim_block`, so the
  extracted graph body stays under both negative checks. `_graph_detail_body` lives in
  `src/runevidence/workspace_consumers.py`, joins `PINNED_FUNCTIONS["workspace_consumers"]`, and is added by name to
  both `ALLOWED_READERS` and `ALLOWED_MANIFEST_ATTRIBUTE`, because it calls `read_member_manifest` and
  `parse_manifest_source(...).manifest`. The union at `tests/test_full_set_decomposition.py:1792-1796` becomes the
  four-name union with `_graph_detail_body`; the three existing entries stay, the comment above
  `ALLOWED_MANIFEST_ATTRIBUTE` names the detail body, and the docstring becomes "Only the stream, the check core, the
  adapter and the detail body may touch the model." Two negative pins join: no `WorkspaceError` name or raise inside
  `_graph_detail_body`, and the claim branch of `_node_detail_from` ahead of the `manifest is None` check.
- `tests/test_scale_memory.py:1424-1429` carries a stale control comment that says the 250-member control overflows the
  2.5 GiB child ceiling, and `tests/test_scale_memory.py:1724` calls detail JSON an "unchanged control". Both move: the
  comment describes the streamed route and the plain control's role, and the docstring names the change under test.
- A docs-only PR lands first: it changes `docs/rungraph-workspace.md:270-271`, which still says `graph --detail
  --format json` loads the full member set, and adds a dated 2026-12-02 forward note to
  `docs/full-set-decomposition-rfc.md` naming sections 1, 3.4, 4.2, 4.3, 5, 6, 12.2 and 12.6, which make the same
  `_loaded` claim. The note points at this design and leaves the historical text in place. The same PR updates the
  `docs/scale-measurement.md` V8 sentence; the feature PR moves the pins above.

## 5. Memory statement

1. One model plus its parse transient: the live `Manifest` for the current member, the source bytes and the parse
   working set, up to `MAX_FILE_BYTES` (50 MiB) and the near-cap 802.8 MiB parse peak. At near-cap that one model is the
   whole workspace and coexists with the views and the graph.
2. The retained compact views: one `_MemberIndex` per member, O(objects) scalars and tuples, plus one `Member` and one
   `Path` per member.
3. The graph: O(nodes plus edges), retained to the end of the route for the claim pass and the tail arrays.
4. The per-member dump and string: one row dict, two row strings (the `json.dumps` string and the four-space `.replace`
   copy), the first-match lookup and the text-layer write buffer, all one member's worth.
5. The retained document and resolved map: the parsed `Workspace` document, capped at 16 MiB, and the
   `dict[str, LoadedMember]` with one `Member` and one `Path` per member. They are fixed and present in every arm.

The five terms are not additive. Each table column is an independent arm peak, not a sum of the columns to its left;
`VmHWM` is monotonic, so a higher arm includes the lower arm's live state, and the parse transient is shared. Read the
table as peaks at increasing retained sets, never as a memory budget.

The measured split (MiB, plain `VmHWM` delta, fresh child, one run each, `tracemalloc` off):

| Cell | core | one model | views | views + graph | plain graph | single-pass detail |
| --- | --- | --- | --- | --- | --- | --- |
| heavy 100 | 0.4 | 3.1 | 3.8 | 3.8 | 3.9 | 6.3 |
| heavy 250 | 0.7 | 3.4 | 3.8 | 3.8 | 4.4 | 7.0 |
| heavy 1,000 | 2.8 | 4.7 | 6.0 | 6.0 | 14.8 | 10.7 |
| rich 1,000 | 2.8 | 2.9 | 78.1 | 281.2 | 1,219.7 | 281.6 |
| near-cap | 0.1 | 802.8 | 856.2 | 915.0 | 915.1 | 1,482.9 |

Every cell here is a plain `VmHWM` delta with `tracemalloc` off. The section 2 instrumented rows, the 1,081.664 MiB and
16.7 s row, the 2,376.355 MiB band-series and 2,376.211 MiB public V8 rows, and the exit 6 child, run with
`tracemalloc` under the 2.5 GiB limit; they are not table rows and are not comparable without the about 2.1x factor.

The near-cap detail row is 1,482.9 MiB, 567.9 MiB above the 915.0 MiB views-plus-graph row. The 567.9 MiB is the live
co-resident near-cap model, the one member's parsed `Manifest`, plus the 800,000-entry first-match lookup map built at
step 6, not the parse transient, which step 4 releases, and not the per-member dump and string. The dump/string term is
still one row. No run separates the model from the lookup map, so the difference stays a measured co-resident residual,
not a charge to term 4.

The delivered split at the same method was 140.5 MiB model set, 142.4 checks and states, 278.3 dump list and 513.7 dump
plus string at heavy 100, and 349.1, 352.1, 694.8 and 1,280.3 at heavy 250; the prototype removes the co-binding set.

Views plus graph is the detail floor: every run retains both, and rich 1,000 is graph-bound, with 281.2 MiB of the
281.6 MiB route. The plain non-detail graph is a reference anchor only, not a floor or lower bound: it keeps its node
list and output string and no detail views, so at heavy 1,000 the streaming route is 10.7 MiB against its 14.8 MiB. The
rich 1,000 detail term is 0.4 MiB; the graph term is 203.1 MiB for 242,000 nodes and 581,000 edges (measured, derived).

Derived rows, never bounds: rich 10,000 is 2,420,000 nodes and 5,810,000 edges, about 0.76 GiB views plus 1.98 GiB
graph, so about 2.75 GiB plus about 1.68 GB output (arithmetic, not run, cannot-run). Heavy 10,000 is 40,000 nodes and
40,000 edges, about 20 MiB graph (arithmetic), with the 3.62 GB output binding. Near-cap is one 46,312,099-byte manifest
with an 802.8 MiB parse peak; with the lookup it is 1,482.9 MiB, 30.3 s and 507,914,167 bytes, and without it does not
finish (section 2).

There is no bound. The per-member term is one member. The object-dense 10,000 shape, the near-cap memory shape and the
delivered scan (if the lookup is not adopted) stay residuals; no cap or refusal is introduced.

## 6. Tests

The feature PR adds additive rows and moves only the pins named in section 4.6; no delivered assertion is deleted
without a replacement.

- A differential against the single base `c699c12` (`c699c1277def97aa15eba313b0901631b5f376f8`) at the same absolute
  fixture path, comparing raw stdout including the trailing newline, raw stderr, exit, node and edge order and the
  envelope. Each side is its own subprocess. The cells are the nine existing differential cells plus the new
  read-failure cell of section 4.1, and every differential, mutated, failure and near-cap row uses this one base. An
  unset variable skips locally; a set but invalid path or a HEAD other than `c699c12` fails.
- The near-cap row declares its base outcome: exactly 0 bytes and the 60 s deadline record, with no route exit code
  because the harness reaps the child, never a generic failed row and never a skip. The delivered harness records the
  `operation-deadline` payload with child exit 6, or a launch `ScaleFailure` when the parent timeout fires first. The
  head row with the lookup asserts completion in 30.3 s with 507,914,167 bytes. The
  16,000-result row uses the test-only `lookup=None` arm of `_node_detail_from` (section 3.3) and compares the base CLI
  scan, the head `lookup=None` scan and the head route lookup on raw bytes; the shipped comparison is base-scan against
  head-lookup, and the middle arm is the in-process control.
- The read-failure cell: a readable first member, then a member over `MAX_FILE_BYTES`, asserting the delivered base
  bytes, the failed member node with no `data`, exit 0, and raw equality of stdout and stderr. This proves the
  `digest = None` binding; the parse-only failed/duplicate cell does not reach it.
- The replacement first-read mutated-cell row of section 4.4, and the delivered digest cell kept as the now-inert row.
- The child bootstrap at `tests/full_set_child_bootstrap.py` gains a mutate-after-first-read arm and two trace fields.
  The new arm writes the mutant after the first read returns, so the head's single read and the base's second read
  differ; the trace gains `first_digest` and the sha256 of the bytes handed to `parse_manifest_source`.
- The read, parse and trace pins: 6 and 6 against 12 and 12, the 13-entry prefix against the 25-entry base trace, and
  the digest-cell prefix. The seam pin is the four stages; the AST pins are kept and extended by name.
- A mid-stream failure row that injects an unhandled failure on the third member and asserts the partial stdout
  boundary, exit 1, the stderr traceback and no error envelope. A second row injects a `WorkspaceError` from the first
  row emitter after the first byte and asserts the same boundary, proving the `cmd_graph` re-raise keeps `_main`'s
  `except WorkspaceError` from appending an envelope. The refusal row still asserts the delivered envelope and exit 2.
- A broken-pipe row on heavy 100 into a 4,096-byte reader: both sides SIGPIPE, exit 141, 4,096 bytes captured, empty
  stderr, no error envelope.
- A detail JSON row with `--fail-on-unresolved` that asserts exit 1 and `exit_code` last, plus envelope completeness
  rows with empty `context`, `cycles` and `unresolved` arrays.
- The memory rows of section 5 as record-only rows: the five terms, the detail floor, the plain-graph reference anchor,
  the rich 1,000 graph-bound row, the near-cap co-resident difference and the 10,000 arithmetic rows. They assert no
  peak.

The default module stays inside the existing test budget; the scale rows are opt-in, and no timeout is raised. A child
that hits its deadline is a failed row except the pre-declared base near-cap row, whose expected outcome is the 0 B
deadline recorded in sections 4.1 and 7; that row asserts the outcome and is never a skip.

## 7. Measurement

The feature PR records three fresh-child runs per side per cell that completes, in one session on the same host,
filesystem and absolute fixture path. Each child runs one route, sends stdout to a sink, resets `VmHWM` through
`/proc/self/clear_refs`, and records peak, delta, wall time, exit, output bytes, read and parse counts, document reads
and seam marks. The median is the middle run; a failed reset fails the row.

These figures use `tracemalloc` off. The delivered scale apparatus always starts `tracemalloc` inside the 2.5 GiB
address-space limit, so every peak it records is instrumented. At the 2.1x factor, near-cap 1,482.9 MiB becomes about
3,114 MiB, above the ceiling, so the instrumented row would reproduce the exit 6 rather than complete.

The series covers the nine differential cells and the shapes where both sides complete: heavy 100 and 250,
heavy-padded 100, rich 3, claims-rich and small failed/duplicate. Heavy 1,000 is head-only: the base plain detail is a
cannot-run row, about 5.0 GiB linear against 4.6 GiB of headroom, so it may hit the real 2.5 GiB limit; the row records
why, and the head row is 10.7 MiB. Rich 1,000 is head-only too, and a base child over the limit is recorded as
cannot-run, never skipped.

The near-cap lookup row records 30.3 s, 1,482.9 MiB and 507,914,167 bytes with `tracemalloc` off. The base near-cap
deadline is an explicit row with exactly 0 bytes and the 60 s outcome, with no route exit code because the harness
reaps the child, not skipped and not a generic failure.
Heavy 10,000 is an attempted record-only row: 3.62 GB output with about 20 MiB graph (arithmetic), recording exit,
signal and fixture on failure. Rich 10,000 is declared cannot-run and is not attempted: the fixture build alone exceeds
the 300 s session build budget, so the expected node is `SessionBuildDeadline`, and a completed build would still
exceed the 2.38 GiB child ceiling with its 2.75 GiB arithmetic and record cannot-run before the route. That reconciles
section 5's "not run, cannot-run" with this section: the row is declared, not attempted, and no "attempted" claim is
made. The object-dense residual is the declared rich 10,000 row and the near-cap scan if the lookup is not adopted. No
shape is silently skipped: a shape that cannot run is declared cannot-run with its reason, and the near-cap base is a
declared deadline row. No timeout is raised and no row asserts a bound.

The section 5 table is plain `VmHWM`; the section 2 instrumented rows use `tracemalloc` under the 2.5 GiB limit and are
recorded separately. No table cell mixes the two methods.

## 8. Queued residuals

Each item needs its own design and gate; none is in this unit or may be folded into its implementation.

- The object-dense 10,000 shape, where the graph and views dominate and the route is about 2.75 GiB (arithmetic).
- The near-cap shape with the delivered `_node_detail` scan, if the lookup is not adopted; the scan alone is about
  92.8 min per side at 800,000 results (arithmetic).
- The matrix cell term and the `runs --metadata` alias-plus-emitter term.
- The pre-cap document read, specified by `docs/pre-cap-read-rfc.md` with the implementation landing in the pre-cap read feature, and the per-manifest byte cap or refusal before parse, which would be new public behavior.
- The write-side asymmetry at `save_workspace`, `canonical_document` and `apply_patch`, and rows B to E.
- The discover coverage gaps recorded in the delivered discover work.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Node or edge order drifts | The extracted blocks are the delivered bodies; the body emits only the keys each block returned, in insertion order; the differential compares node and edge order, and the ordering rows pin the duplicate, unreadable, unresolved and claim positions |
| The emitted key slice is quadratic in member count | Each block returns only its inserted keys from the tail of `graph.nodes`; the timing row records the 0.32, 1.20 and 4.62 s walk against 0.06, 0.13 and 0.37 s |
| The lookup changes first-match semantics | One `setdefault` map per kind, built once from the live model; the proof in section 3.3 and the 16,000-result three-way byte row |
| The model is retained past its member | The body deletes the model, source, digest and lookup before the next read; the retained state is the graph, the compact views, the document and the resolved map; the AST pin forbids a model in the views |
| A read failure leaves `digest` unbound | The except sets `source`, `digest` and `manifest` to `None` before leaving; the read-failure differential cell puts an over-cap manifest after a good member and asserts the failed member node with no data and exit 0 |
| The encoder drifts from `json.dumps` | The rules table, the empty-array rule, the trailing newline, and raw byte comparison on every cell; the text layer preserves encoding and newline translation; term 4 counts the dumps string and the replace copy separately |
| An error envelope appears after partial bytes | Only the core load is in `cmd_graph`'s `WorkspaceError` try; the detail body is AST-pinned to raise no `WorkspaceError`, and `cmd_graph` re-raises any `WorkspaceError` from it as a `RuntimeError`; the mid-stream row injects a non-`WorkspaceError` and a second row injects a `WorkspaceError`, both asserting no envelope |
| Dropping `run_member_checks` changes output | `graph_data` never reads `checks` or `states`; the bytes, exit and `--fail-on-unresolved` come from the graph; the differential and refusal rows still compare raw stdout and stderr |
| The seam move is read as an admission | The four stages describe I/O only; no row asserts a peak; the residuals are named |
| The 10,000 graph or views are read as bounded | The arithmetic rows are labelled residual; no bound is claimed and no cap is added |
| The pin moves are read as weakening | The 12-to-6 and exact-to-prefix moves are tightenings; no delivered assertion is deleted without a replacement |
| A second loader or public parameter appears | `_load_workspace_core` and `load_workspace` are unchanged, the new names are private and unexported, and the public-surface test keeps its assertions |

## 10. Acceptance criteria

- Byte identity on the nine existing differential cells plus the read-failure cell, for raw stdout including the
  trailing newline, raw stderr, exit, node and edge order, the envelope and the first-read snapshot; the read-failure
  row asserts the failed member node with no data and exit 0 after a good member.
- The near-cap completion row with the lookup and the 16,000-result row through the test-only `lookup=None` arm; the
  base near-cap deadline is an explicit 0-byte, 60 s deadline record with no route exit code, not skipped.
- The 12-to-6 pin, the exact-to-prefix trace, the digest-cell prefix, the four-stage seam list, the apparatus wraps and
  the four-name AST union at `tests/test_full_set_decomposition.py:1792-1796` in the same change, with
  `_build_member_block` and `_build_claim_block` pinned, `_graph_detail_body` in
  `PINNED_FUNCTIONS["workspace_consumers"]` and both allowed sets, the update comment and docstring, and no reader
  escaping by name.
- The O(k) inserted-key return for the member and claim blocks, with the measured 0.32, 1.20 and 4.62 s walk against
  0.06, 0.13 and 0.37 s.
- The replacement first-read mutated-cell row, with the `first_digest` and parser-source sha256 fields, and the
  delivered mutated cell kept as the inert row.
- The mid-stream contract (partial stdout, exit 1, traceback, no envelope), the `WorkspaceError` injection row proving
  the re-raise, and the broken-pipe parity (SIGPIPE, exit 141, empty stderr). Erratum, 2026-12-02: the exit `1`
  covers a non-write unhandled failure only; the capped-stdout row caps stdout so a row write raises `OSError` and
  asserts the partial prefix, the stderr traceback, no error envelope, and the observed nonzero exit `120` on CPython
  3.12 (CPython retries the failed flush during shutdown), not exit `1`.
- The five-term memory statement with the plain `VmHWM` table separated from the `tracemalloc` rows, the detail floor,
  the plain-graph reference anchor, the rich 1,000 281.6 MiB graph-bound row with its 0.4 MiB detail term, the
  co-resident 567.9 MiB near-cap difference, the declared cannot-run rich 10,000 row, the heavy 10,000 arithmetic row
  and the near-cap 1,482.9 MiB row, all labelled and none a bound.
- The docs-only PR merged before the feature PR: `docs/rungraph-workspace.md:270-271`, the dated 2026-12-02 forward
  note over `docs/full-set-decomposition-rfc.md` sections 1, 3.4, 5, 6, 12.2 and 12.6, and the
  `docs/scale-measurement.md` V8 sentence; the stale control comment and docstring at
  `tests/test_scale_memory.py:1424-1429,1724` move in the feature PR.
- No cap, no refusal, no public behavior, API, schema, cache, export, writer, flag, release or authority change; no
  delivered assertion weakened; no sentence extends the four-family 300 MiB or 2.5x claim.
- The available-seat design gate (Opus and DeepSeek, Sol if available) closes on this text before implementation; a
  panel without Sol still counts, and no code runs before that gate closes.

The P7 hold stays verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation remain NO-GO
pending a separately reviewed design and independent adjudication." `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`,
`MAX_WORKSPACE_BYTES` (16 MiB), `MAX_FILE_BYTES` (50 MiB), `MAX_MEMBERS` (10,000), both refusal texts and exit 2 stay
unchanged.

## Delivery note, 2026-12-02

The design above is implemented and merged by PR #161, at `main` `88de5a4` from final head `f26fc32`.
The change is nine files and delivers the one-read stream: each member is read once through the
protected read, the graph block and detail rows come from that same parsed model, the node rows are
emitted incrementally, and the route runs no check pass. It extracts `_build_member_block` and
`_build_claim_block`, adds the first-match lookup, and keeps the four-stage seam (`core`,
`before_emit`, `graph`, `after_emit`). It adds the explicit route flush after the closing brace and
the two capped-stdout rows, the raw `TextIOWrapper` 16,000-result comparison, the base injection
delivery counter, and the Windows literal normalization. The pytest job timeout moves to 25 minutes
as a CI capacity guard. There is no public output, ordering, error or exit change on Linux, and no
memory bound is claimed.
