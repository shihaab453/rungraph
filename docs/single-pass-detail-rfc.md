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
| near-cap `validate`, instrumented | 2,376.355 MiB | measured, instrumented |
| near-cap `graph`, instrumented | child exit 6, `MemoryError` | residual, instrumented OOM record |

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
delivered `_node_detail` scan times grow by about four per doubling: 500 = 0.0040 s, 1,000 = 0.0116 s, 2,000 =
0.0381 s, 4,000 = 0.1480 s, 8,000 = 0.5678 s, 16,000 = 2.2272 s (measured). The fit is 8.7e-9 s per comparison
(arithmetic), so 800,000 results is about 5,568 s, or 92.8 min, for the scan alone per side (arithmetic). The lookup
completes the near-cap route in 30.3 s at 1,482.9 MiB with 507,914,167 output bytes (measured).

The scratch memory arms measured the delivered detail peak at 513.7 MiB at 100 heavy members and 1,280.3 MiB at 250,
and the single-pass prototype at 6.3, 7.0 and 10.7 MiB at 100, 250 and 1,000, and 281.6 MiB at rich 1,000. The rich
10,000 arithmetic is about 2.75 GiB. These are measured or arithmetic, not bounds; section 5 gives the split.

## 3. Mechanism

### 3.1 The call site and the one load

`cmd_graph` (`src/runevidence/rungraph_cli.py:280-297`) currently sends dot and non-detail JSON to `_graph_phases` and
sends detail JSON to `_loaded`, which calls `load_workspace`, `build_graph`, `run_member_checks` and `claim_states`. That
is two reads and two parses per member, and the detail dump is built after every model is live.

The new detail branch is `args.format != "dot" and args.detail`. It calls `_load_workspace_core(Path(args.root))` inside
a narrow `try` for `WorkspaceError`, before any byte is written, and receives `(root, path, document, members)`. The
delivered `_error("graph", "workspace", str(exc))` still prints the error envelope and returns 2 on a document-level
refusal, so the refusal bytes are unchanged. On success the branch calls
`_graph_detail_stream(root, document, members, *, fail_on_unresolved=..., out=None)`, which writes to `sys.stdout` at
call time and returns its exit code.

`_load_workspace_core` leaves every `LoadedMember.manifest` at `None`, as it does today. The detail body never assigns a
model into that map: it keeps the model in a local, builds the compact view, emits the rows, and deletes the model. The
resolved map, the document and the root are the only delivered state the body reads.

### 3.2 One pass, one model, one member at a time

For each `item` in `members.values()`, in declaration order, the private body `_graph_detail_body(root, document,
members, out)` runs:

1. `source, digest = read_member_manifest(root, item)` (one protected read, `workspace.py:286`).
2. `manifest = parse_manifest_source(item.manifest_path, source).manifest` (one parse).
3. `view = _member_index(item, manifest, digest)` (`_workspace_index.py:118`) and `views[member_id] = view`.
4. Delete `source`; the parse transient is now the model.
5. `start = len(graph.nodes)` and `_build_member_block(graph, member_id, view)`.
6. If the member is readable and not ambiguous, `lookup = _first_match_lookup(manifest)`.
7. Emit every node added since `start`, one row at a time, with `_node_detail_from(manifest, document, node, lookup)`.
8. Delete `lookup`, `manifest`, `digest` and `view`.

On `(ManifestLoadError, OSError, ValueError)` the body sets `source = None`, `manifest = None` and
`view = _failed_index(item, str(exc))`, then runs the same block and row emission: the member node only, no object
nodes, no `data`. The swallow tuple is the delivered one (`workspace.py:478`).

After the loop the body calls `_build_claim_block(graph, document, views)`, emits the claim-pass nodes, then
`_provenance_conflicts(graph)` and `graph.cycles = _cycles(graph)`, exactly as `_build_graph_core` does at
`workspace_graph.py:191-192`. The claim pass reads the retained views, `document.claims` and
`document.relationships`, never a model.

`_build_member_block` is the first half of `_build_graph_core` (`workspace_graph.py:121-177`) extracted without a
behavior change, and `_build_claim_block` is the claim and relationship block (`:178-190`). `_build_graph_core`
becomes the two calls plus `_provenance_conflicts` and `_cycles`; `build_graph` and the check/state/report cores keep
their signatures and bodies. There is one graph body, not a copied one.

The node slice is safe: every key added by a member or claim block is new, because node ids carry the member or claim
prefix, a duplicate member adds no object nodes, and `_resolve_local` inserts a given unresolved key once. Growth of
`len(graph.nodes)` therefore equals the rows emitted, and no row is overwritten. The body iterates the new keys
lazily, one row dict and one row string at a time, never a per-member row list.

### 3.3 The first-match lookup

`_node_detail` (`workspace_consumers.py:18-38`) does `next((value for value in entries if value.id == node.local), None)`
for every run, artifact, result and evidence node. One member with n results is O(n^2) in that scan, which is the
near-cap time blocker.

The body of `_node_detail` is extracted into `_node_detail_from(manifest, document, node, lookup=None)`. The delivered
`_node_detail` keeps its signature, resolves the `LoadedMember` and passes `item.manifest`, so `graph_data` and every
delivered call site are unchanged. The claim branch keeps the delivered document `next` scan; the document is capped
at 16 MiB and that scan is not the measured blocker. The project branch is unchanged.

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
literals. Empty `context`, `cycles` and `unresolved` arrays are `[]`, not an indented empty block, and the trailing
newline is exactly one.

### 3.5 The seam list and the emission/graph overlap

The detail route fires four seam stages, in order:

1. `core`: after `_load_workspace_core` returns, before any byte.
2. `before_emit`: at the first `sys.stdout.write`, the envelope head.
3. `graph`: after `_graph_detail_body` returns the graph, having emitted every member and claim row.
4. `after_emit`: after `main` returns, following the tail arrays and the `exit_code`.

No `stream`, `check`, `state` or `projection` stage fires: the route never calls `_index_members`,
`_run_member_checks_core`, `_claim_states_core` or `_report_data_core`. The overlap is stated, not hidden:
`before_emit` precedes `graph` because the envelope head is written before the member loop, and the member rows are
written inside the graph pass, so the `graph` term includes the rows and the graph while `after_emit` is the tail
arrays and the flush.

The delivered pin at `tests/test_scale_memory.py:1553-1555` is `core, graph, check, state, before_emit, after_emit`.
It becomes these four stages. The pin is a description of the route's I/O, not an admission test.

### 3.6 What does not change

`_load_workspace_core`, `load_workspace`, `LoadedWorkspace`, `graph_data`, `_node_detail`, `build_graph`,
`_build_graph_core`, `claim_states` and `run_member_checks` keep their signatures and fields. The new functions are
private and unexported. There is no public parameter, second public loader, new public type, flag, schema, cache,
export, writer, release or authority change. Dot and non-detail JSON stay on `_graph_phases`, and `--detail` with
`--format dot` still ignores the detail flag.

## 4. Behavior

### 4.1 Byte identity and the near-cap cell

Byte identity means raw stdout including the trailing newline, raw stderr, exit, node and edge order, the envelope key
order and the first-read snapshot, at the same absolute fixture path. The detail route writes no files, so the tree
hash is unchanged on both sides.

The nine differential cells of section 2 pass on all of those fields. The near-cap cell is different: the base does not
close inside the 60 s deadline and writes zero bytes, while the head with the lookup completes in 30.3 s with
507,914,167 bytes. The near-cap cell is therefore a completion row plus the 16,000-result three-way identity row, not
a base differential. The base near-cap deadline is recorded, not skipped, and the deadline is not raised.

### 4.2 Reads, parses and the trace prefix

On the 6-member `_basic(6)` cell the head does 6 reads, 6 parses and 1 document read; the delivered base does 12 reads,
12 parses and 1 document read. The head trace is 13 ordered entries (the document read plus one read/parse pair per
member) and equals `base_trace[:13]`; the base trace is 25 entries. The second base pass is the check pass, whose
findings `graph_data` never reads.

This moves two pins. The read and parse pin at `tests/test_full_set_decomposition.py:824-841` changes from 12 and 12 to
6 and 6, and the trace form changes from exact to prefix. The digest-cell trace at `:1157-1201` moves the
`graph-detail` row into the prefix branch, with 6 head reads against 12 base reads. Both are tightenings of the route
description, not weaker parity assertions: the bytes are still compared exactly, and the I/O pin now states one pass
instead of two.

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
document, stderr gets the traceback, the process exits 1, and no error envelope is appended. The load is the only step
inside the `WorkspaceError` try, so a document-level refusal still returns the delivered error envelope and exit 2
before any byte; every later unhandled failure propagates. A silent partial document is not the contract.

The injected failure on the third member produced 2,177 bytes of partial stdout on the head (the envelope head plus
two member blocks, no closing `]` or `}`, invalid JSON), exit 1, a traceback on stderr and no error envelope. The base
produced 0 bytes and exit 1, because it builds the whole dump before printing.

The alternatives are rejected: buffering all output defeats the memory change, appending an error envelope after a
partial array is not recoverable JSON without a sentinel, and pre-scanning every member doubles the reads the change
removes.

Broken pipe on heavy 100 into `head -c 4096` kills both sides by SIGPIPE, exit 141, with 4,096 bytes captured, empty
stderr and no error envelope. `main` keeps SIGPIPE at `SIG_DFL` and its `BrokenPipeError` handler
(`rungraph_cli.py:1040-1049`); the emitter installs no handler and catches nothing.

### 4.6 The pins and documents that move

The feature PR moves these, all disclosed here:

- `tests/test_full_set_decomposition.py:824-841`: the detail row goes from `head_reads=12`, `head_parses=12`,
  `trace="exact"` to `head_reads=6`, `head_parses=6`, `trace="prefix"`.
- `tests/test_full_set_decomposition.py:1157-1201`: the `graph-detail` digest row moves into the prefix branch and
  asserts 6 head reads against 12 base reads.
- `tests/test_scale_memory.py:1553-1555`: the `graph-detail` seam list becomes `core, before_emit, graph, after_emit`,
  and the scale apparatus wraps `_graph_detail_body` as the `graph` stage and marks `before_emit` at the first
  `sys.stdout.write`.
- The AST reader set: `PINNED_FUNCTIONS` adds `_graph_detail_body`, and `ALLOWED_READERS` and
  `ALLOWED_MANIFEST_ATTRIBUTE` add it by name. The existing `_streamed_indexes`, `_run_member_checks_core` and
  `_model_views` entries stay.
- The public sentences that say the detail route keeps the check phase or the delivered `_loaded` path:
  `docs/full-set-decomposition-rfc.md` 4.2, 4.3 and 12.4, and `docs/scale-measurement.md` V8. The feature PR replaces
  them with the single-pass, one-read, no-check wording. This RFC does not edit them; it lists them so the feature PR
  cannot leave them stale.

## 5. Memory statement

1. One model plus its parse transient: the live `Manifest` for the current member, the source bytes and the parse
   working set, up to `MAX_FILE_BYTES` (50 MiB) and the near-cap 802.8 MiB parse peak.
2. The retained compact views: one `_MemberIndex` per member, O(objects) scalars and tuples, plus one `Member` and one
   `Path` per member.
3. The graph: O(nodes plus edges), retained to the end of the route for the claim pass and the tail arrays.
4. The per-member dump and string: one row dict, one row string, the first-match lookup and the text-layer write
   buffer, all one member's worth.

The measured split (MiB, VmHWM delta, fresh child, one run each):

| Cell | core | one model | views | views + graph | plain graph | single-pass detail |
| --- | --- | --- | --- | --- | --- | --- |
| heavy 100 | 0.4 | 3.1 | 3.8 | 3.8 | 3.9 | 6.3 |
| heavy 250 | 0.7 | 3.4 | 3.8 | 3.8 | 4.4 | 7.0 |
| heavy 1,000 | 2.8 | 4.7 | 6.0 | 6.0 | 14.8 | 10.7 |
| rich 1,000 | 2.8 | 2.9 | 78.1 | 281.2 | 1,219.7 | 281.6 |
| near-cap | 0.1 | 802.8 | 856.2 | 915.0 | 915.1 | 1,482.9 |

The delivered four-term split at the same method was 140.5 MiB model set, 142.4 checks and states, 278.3 dump list and
513.7 dump plus string at heavy 100, and 349.1, 352.1, 694.8 and 1,280.3 at heavy 250. Those are measured, and the
prototype removes the co-binding model set and dump list.

The plain non-detail graph is the floor, but it is not a strict lower bound: at heavy 1,000 the streaming route is
10.7 MiB against the plain graph's 14.8 MiB, because the non-detail route keeps its node list and output string. Rich
1,000 is graph-bound: views plus graph is 281.2 MiB and the detail term is about 0.3 MiB, so the route is 281.6 MiB.
The graph term is 203.1 MiB for 242,000 nodes and 581,000 edges (measured, derived from the two arms).

Derived rows, never bounds: rich 10,000 is 2,420,000 nodes and 5,810,000 edges, about 0.76 GiB views plus 1.98 GiB
graph, so about 2.75 GiB plus about 1.68 GB streamed output (arithmetic, not run, cannot-run). Heavy 10,000 is 40,000
nodes and 40,000 edges, about 20 MiB graph (arithmetic), with the 3.62 GB output as the binding term. Near-cap is one
46,312,099-byte manifest with an 802.8 MiB parse peak; with the lookup the route is 1,482.9 MiB, 30.3 s and
507,914,167 bytes (measured), and without the lookup it does not finish (section 2).

There is no bound. The detail term is one member. The object-dense 10,000 shape, the near-cap memory shape and the
delivered scan (if the lookup is not adopted) stay residuals; no cap or refusal is introduced, and no sentence extends
the four-family claim.

## 6. Tests

The feature PR adds additive rows and moves only the pins named in section 4.6. No delivered assertion is deleted
without a replacement.

- A differential against `b0d5101` on the nine cells at the same absolute fixture path, comparing raw stdout including
  the trailing newline, raw stderr, exit, node and edge order and the envelope. Each side is a subprocess of its own
  tree. The base SHA is pinned in the row setup, and a missing or mismatched base fails the row.
- The near-cap completion row with the lookup, plus the 16,000-result three-way identity row (base, scan, lookup) on
  raw bytes. The base near-cap deadline is recorded, not skipped.
- The replacement first-read mutated-cell row of section 4.4, and the delivered digest cell kept as the now-inert row.
- The read, parse and trace pins: 6 and 6 against 12 and 12, the 13-entry prefix against the 25-entry base trace, and
  the digest-cell prefix. The seam pin is the four stages; the AST reader set is kept and extended by name.
- A mid-stream failure row that injects an unhandled failure on the third member and asserts the partial stdout
  boundary, exit 1, the stderr traceback and the absence of an error envelope; the document-level refusal row still
  asserts the delivered error envelope and exit 2 before any byte.
- A broken-pipe row on heavy 100 into a 4,096-byte reader: both sides SIGPIPE, exit 141, 4,096 bytes captured, empty
  stderr, no error envelope.
- A detail JSON row with `--fail-on-unresolved` that asserts exit 1 and `exit_code` last, plus envelope completeness
  rows with empty `context`, `cycles` and `unresolved` arrays.
- The memory rows of section 5 as record-only rows: the four terms, the plain floor, the rich 1,000 graph-bound row
  and the 10,000 arithmetic rows. They assert no peak.

The default module stays inside the existing test budget; the scale rows are opt-in, a child that hits its deadline is
a failed row, never a skip, and no timeout is raised.

## 7. Measurement

The feature PR records three fresh-child runs per side per cell that completes, in one session on the same host,
filesystem and absolute fixture path. Each child runs one route, sends stdout to a sink, resets `VmHWM` through
`/proc/self/clear_refs`, and records the absolute peak, delta, wall time, exit, output bytes, read and parse counts,
document reads and seam marks. The median is the middle run and the spread is recorded; a failed reset fails the row.

The series covers the nine differential cells and the shapes where both sides complete: heavy 100 and 250,
heavy-padded 100, rich 3, claims-rich and small failed/duplicate. Heavy 1,000 is head-only: the base plain detail is a
cannot-run row, about 5.1 GiB linear against 4.6 GiB of headroom, so it may hit the real 2.5 GiB limit; the row records
why, and the head row is 10.7 MiB. Rich 1,000 is head-only too, and a base child over the limit is recorded as
cannot-run, never skipped.

The near-cap lookup row is recorded with its 30.3 s, 1,482.9 MiB and 507,914,167 bytes; the base near-cap deadline is
recorded as a row, not skipped. The 10,000 heavy and rich rows are attempted and recorded as out-of-memory or
cannot-run with the exit, signal and fixture if they fail: heavy 10,000 is 3.62 GB of output with about 20 MiB of graph
(arithmetic), and rich 10,000 is about 2.75 GiB of graph and views plus about 1.68 GB of output (arithmetic). The
object-dense residual is the rich 10,000 row and the near-cap scan if the lookup is not adopted. No shape is skipped,
no timeout is raised, and no row asserts a bound.

## 8. Queued residuals

Each item needs its own design and gate; none is in this unit or may be folded into its implementation.

- The object-dense 10,000 shape, where the graph and views dominate and the route is about 2.75 GiB (arithmetic).
- The near-cap shape with the delivered `_node_detail` scan, if the lookup is not adopted; the scan alone is about
  92.8 min per side at 800,000 results (arithmetic).
- The matrix cell term.
- The `runs --metadata` alias-plus-emitter term.
- The pre-cap document parse.
- The per-manifest byte cap or refusal before parse, which would be new public behavior.
- The write-side asymmetry at `save_workspace`, `canonical_document` and `apply_patch`.
- Rows B to E from the earlier residual set.
- The discover coverage gaps recorded in the delivered discover work.

## 9. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Node or edge order drifts | The extracted blocks are the delivered bodies; the body emits only new keys in insertion order; the differential compares node and edge order, and the ordering rows pin the duplicate, unreadable, unresolved and claim positions |
| The lookup changes first-match semantics | One `setdefault` map per kind, built once from the live model; the proof in section 3.3 and the 16,000-result three-way byte row |
| The model is retained past its member | The body deletes the model, source, digest and lookup before the next read; the retained state is the graph, the compact views, the document and the resolved map; the AST pin forbids a model in the views |
| The encoder drifts from `json.dumps` | The rules table, the empty-array rule, the trailing newline, and raw byte comparison on every cell; the text layer preserves encoding and newline translation |
| An error envelope appears after partial bytes | The load is the only step in the `WorkspaceError` try; the emitter never calls `_error`; the mid-stream row asserts no error envelope and pins the exact partial boundary |
| The seam move is read as an admission | The four stages describe I/O only; no row asserts a peak; the residuals are named |
| The 10,000 graph or views are read as bounded | The arithmetic rows are labelled residual; no bound is claimed and no cap is added |
| The pin moves are read as weakening | The 12-to-6 and exact-to-prefix moves are tightenings; no delivered assertion is deleted without a replacement |
| A second loader or public parameter appears | `_load_workspace_core` and `load_workspace` are unchanged, the new names are private and unexported, and the public-surface test keeps its assertions |

## 10. Acceptance criteria

- Byte identity on the nine differential cells for raw stdout including the trailing newline, raw stderr, exit, node
  and edge order, the envelope and the first-read snapshot.
- The near-cap completion row with the lookup and the 16,000-result three-way identity; the base near-cap deadline
  recorded, not skipped.
- The 12-to-6 read and parse pin, the exact-to-prefix trace, the digest-cell prefix and the four-stage seam list all in
  the same change, with the AST reader set kept or extended by name.
- The replacement first-read mutated-cell row, and the delivered mutated cell kept as the inert row.
- The mid-stream failure contract (partial stdout, exit 1, traceback, no error envelope) and the broken-pipe parity
  (SIGPIPE, exit 141, empty stderr).
- The four-term memory statement with the measured 100, 250 and 1,000 rows, the rich 1,000 281.6 MiB graph-bound row,
  the 10,000 arithmetic rows and the near-cap 1,482.9 MiB row, all labelled and none a bound.
- No cap, no refusal, no public behavior, API, schema, cache, export, writer, flag, release or authority change; no
  delivered assertion weakened; no sentence extends the four-family 300 MiB or 2.5x claim.
- The available-seat design gate (Opus and DeepSeek, Sol if available) closes on this text before implementation. A
  panel without Sol still counts. No code before that gate closes.

The P7 hold stays verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation remain NO-GO
pending a separately reviewed design and independent adjudication." `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`,
`MAX_WORKSPACE_BYTES` (16 MiB), `MAX_FILE_BYTES` (50 MiB), `MAX_MEMBERS` (10,000), both refusal texts and exit 2 stay
unchanged.
