# RunGraph workspaces

RunEvidence verifies one experiment manifest. A **workspace** composes several manifests into
one project-level view: `rungraph.json` at a folder root names the members and can carry
cross-member claims and relationships. Everything stays offline and file-based.

It never rewrites a member manifest. The workspace document itself is authored through
`rungraph patch`, `rungraph member`, `rungraph claim` and `rungraph relationship`.

## Quick start

```bash
# 1. See which manifests a folder contains, without writing anything.
rungraph discover path/to/project

# 2. Write a workspace document from that discovery.
rungraph init path/to/project --id study --name "Study"

# 3. Validate every member and the workspace layer.
rungraph validate path/to/project

# 4. Ask project-level questions.
rungraph report path/to/project
rungraph runs path/to/project
rungraph graph path/to/project
rungraph impact path/to/project --from artifact:prov-experiments-a#test-data
rungraph compare path/to/project --metric accuracy
rungraph matrix path/to/project
rungraph leaderboard path/to/project --metric accuracy --direction max
rungraph stats path/to/project
```

`discover` exits `2` when it finds no manifests, a duplicate or nested member, an unreadable
manifest, hits the 10,000-manifest, 10,000-folder or depth-64 cap, or refuses a payload at
either discover budget. The nesting budget is 200 MiB of predicted output, refused with
`nested manifest output exceeds the discovery budget`; the construction budget is 137.33 MiB
of retained path index, refused with `discovery path index exceeds the construction budget`.
A refusal keeps the complete member list and every earlier error, adds or substitutes only
the fixed text, and exits `2`. `--check` keeps its precedence: a member check error exits `1`
even when discovery refused, and without one a refusal exits `2`. `init` refuses an empty
discovery and writes nothing. It validates the ID and name, builds the document, validates the
model, and checks the canonical UTF-8 document against the
16 MiB write cap before the workspace lock, the dry-run return, the backup or any write. A size
refusal reuses the loader text `workspace document is larger than 16777216 bytes`, reports
command `init` with `error.code: "workspace"` and exits `2`. The check is before `BUSY`. When
discovery succeeds and the existing document is loadable, `init` without `--force` reports
`exists` before size; an existing over-cap document fails in discovery first.
`init --dry-run` refuses the same way instead of printing a success plan. The check applies to a
document that the canonical serializer and encoder can handle. On `init` such a failure is any
string in the document that is not valid UTF-8, such as a discovered path, a declared manifest
filename (including one preserved under `--force`), the workspace name passed with `--name`, or the
default workspace directory basename; each becomes a surrogate and makes the encode raise.
`init --dry-run` then keeps its delivered success plan and exit `0` instead of refusing under the
default stdout encoding, while a real `init` raises that `UnicodeEncodeError` after the lock and,
with `--force`, the `.bak` copy, a separate residual outside the size cap. Printing the plan is
delivered output behavior: if the plan itself carries that surrogate and stdout is strict UTF-8,
printing it can fail with the delivered output-layer error and exit `1` even though the size check
passed, not as a size-cap refusal, and the cap unit adds no new error, text, code or exit for that
output failure. `init` builds a fresh document from discovery and does
not carry over workspace metadata, so the serializer depth case is an authoring and `patch`
failure, not an `init` one; the Authoring section states it. A real write at or below the cap
holds the workspace lock, writes one canonical document through an atomic replace, and only then
reports success. An over-cap authoring write is refused before the replace, so these five routes
cannot publish a document the next loader refuses.
A successful `--force` copy is kept if the subsequent write fails; a `copy2` failure can leave a
partial `.bak` and is delivered behavior outside this change. An over-cap size refusal is not a
write failure: it happens before the backup name is chosen, so it keeps the previous document and
every existing backup, creates no new `.bak` or `.bak.N`, and leaves no staging file; on a new
path it creates no `rungraph.json`.
`init --force` ignores discovery errors, including either budget refusal, and writes when members
exist. An existing over-cap document blocks `discover`, plain `init` and `init --force`: discovery
runs first and tries to load the existing workspace document, the over-cap document returns no
members, and `init --force` exits `2` with `discovery: no manifests found`, leaving the document
intact and creating no backup. Without `--force`, that same over-cap document returns command
`init`, `error.code: "discovery"`, the loader text
`workspace document is larger than 16777216 bytes`, and exit `2`; it does not report `exists` and
does not reach the write-side check. The recovery is manual: move the over-cap document out of the
workspace root (for example rename it to `rungraph.json.bad`), run `init` from the smaller
discovery, then restore claims, relationships, and any custom id or name by hand from the moved
document. The authoring commands cannot load it, and `validate`, `graph` and `report` cannot load
it either.
`compare` takes an optional `--run MEMBER#RUN` to restrict the metric rows to one run, and
`leaderboard --top N` limits the ranking (default 10).

`discover` and `init` derive each member ID from the member path and print it. A member at
`experiments/a` becomes `prov-experiments-a`, so the `impact` example above uses that
generated ID. The hand-written `exp-a` spellings in the document example below show the
shape; rename a generated member with `rungraph member rename` if a shorter ID is wanted.

## The document

```json
{
  "format": "rungraph-workspace",
  "version": "0.1",
  "id": "study",
  "name": "Study",
  "members": [
    {"id": "exp-a", "path": "experiments/a"}
  ],
  "claims": [
    {
      "id": "a-beats-b",
      "claim": "Method A beats B on the shared split.",
      "supports": [{"member": "exp-a", "id": "acc-a"}],
      "contradicts": [{"member": "exp-b", "id": "acc-b"}]
    }
  ],
  "relationships": []
}
```

- `members` is required and non-empty. Member IDs are stable and unique; paths are relative
  and may not escape the root. A member path whose folder or any parent is a symbolic link is
  refused, as is a folder that resolves outside the workspace. Two members resolving to the
  same manifest (including hardlinks) and nested members are refused.
- A member's optional `manifest` filename is the authority for loading, checking, graphing,
  comparing and reporting that member. The default is `runevidence.json`; a declared
  `custom.json` is used everywhere instead of falling back to the default, and `init --force`
  preserves the declaration.
- Member manifests are read through the protected descriptor walk, so a folder or parent
  swapped for an outside link after the containment check cannot be read. The exact bytes
  parsed for the graph become the member's snapshot: verification re-reads through the same
  walk and fails if the digest changed, so checks can never pass against a replacement
  manifest while the graph still describes the original.
- A claim cites member results/evidence, another workspace claim (`{"claim": "id"}`), or
  context objects (artifact/run/project). Only result/evidence/claim citations count as
  support.
- Relationship IDs are unique; the type set is the manifest relationship set. Claims are the
  only claim-citation mechanism.
- Unknown fields, duplicate JSON keys and non-finite numbers are refused.

## Claim states

A claim is classified from its recorded structure and the member checks:

| Label | Meaning |
| --- | --- |
| `supported` | cited evidence resolves and no error touches it |
| `at-risk` | cited evidence or its dependency closure has an error, or a reference is unresolved |
| `contradiction-recorded` | a `contradicts` target is recorded (not a truth judgement) |
| `unresolved` | a cited member, local ID or claim does not resolve |
| `uncited` | no result/evidence/claim support target |

A member whose manifest cannot be re-read, changed since it loaded, or checked is an error,
never a silent pass: its findings include the load failure (or `member-check-failed`) and every
claim that depends on that member is `at-risk` — its own evidence claims and any workspace claim
that cites its results, artifacts or runs. `validate` and `report` then exit `1`, and no member
or workspace claim can remain `supported`.

A claim can carry several labels. `supported` never appears with `at-risk` or `unresolved`;
`contradiction-recorded` may accompany `supported`. A member claim keeps its delivered
semantics: artifact and run targets are valid support, and a broken contradiction target does
not make it `at-risk`.

"Supported" is an evidence state, not scientific truth. Recorded conditions, artifact
integrity and claim support remain distinct guarantees.

## Graph and identity

A node ID is `kind:member#local` (`result:exp-a#acc`), `member:<id>`, or
`claim:<workspace>#<claim-id>`. `impact --from` accepts these forms, and the `member#local`
shorthand when it resolves unambiguously.

The graph includes inline manifest edges, member-declared relationships, member evidence
citations, workspace relationships and workspace claim citations. Artifact/run/project claim
citations are context, not traversed edges. Unresolved references are named, not dropped;
cycles are reported per strongly connected component with a bounded example list.

## Report, impact and comparison

- `report` prints current evidence per member (path, error/warning counts, up to ten finding
  messages with severity, code and subject), every claim's states with its owner and claim
  text, and the claims affected by each error-level finding. `--markdown` emits the same
  report as a shareable Markdown document. `--directory-artifacts` opts into
  directory checks and is stated in the header when absent; `--strict` makes warnings fail.
- `db-export` writes a derived SQLite cache of the workspace, members, claims, claim references
  and relationships to `--output`; `--json` prints a summary. It creates a new path. It refuses
  an output that resolves to the workspace document or to any loaded member manifest, an output
  whose final component is a symbolic link, an output that is an authority document or cannot be
  ruled out as one, an output that is not a regular file, and an output that cannot be read. An
  existing target is opened and may be read and parsed before the generic `already exists`
  refusal, so `--force` replaces only a readable, non-authority regular file. JSON remains the
  authority; the cache is never read for validation.
- `db-check` compares a workspace SQLite cache with the current document and exits `1` on
  drift; `--db` names the cache and `--json` prints the comparison. A missing cache is an error
  envelope with exit `2`. `db-import` rebuilds a validated `rungraph.json` from a cache to
  `--output`; `--force` permits replacing an existing file only when it is the document the
  cache was exported from and the rebuilt document is content-equal to it, otherwise the import
  refuses and writes nothing. A replaced output is kept as a new `.bak` generation verified
  equal to the replaced bytes, and `--json` prints a summary. JSON remains the authority.
- `runs` lists every recorded run across members with its params, recorded conditions, start
  time and per-run artifact/result counts. Adapter metadata is opt-in with `--metadata`;
  `--summaries` adds whitelisted MLflow/Sacred/W&B fields without raw metadata;
  `--member` restricts the inventory. It reads the loaded manifest snapshot and no artifact.
- `impact` returns the claims whose dependency closure contains the requested node.
- `compare` prints recorded values for one metric; `matrix` lays members against metrics;
  `leaderboard` ranks finite numeric values with ties sharing a rank; `stats` summarizes each
  metric. Rows are identified by `(member, run, result ID)`, so duplicate result names are
  distinct rows and an ambiguous matrix cell is counted, never averaged.
- `--latest` applies the delivered adapter name convention: for each member, run and base
  name, it keeps the highest `<name> @ <step>` value (ties at that step stay visible as an
  ambiguous matrix cell). It turns `loss @ 10` and `loss @ 20` into one `loss` column/row, so
  runs of different lengths can be compared. Without `--latest` names match exactly.
- `stats` reports, per metric, the row count, finite numeric count, missing and non-numeric
  counts, ambiguous `(member, run)` pairs with more than one recorded value, and min, max,
  mean, median and population standard deviation over the numeric rows. Distribution fields
  are null when a metric has no numeric value. `--metric` restricts it to one name, and
  `--latest` applies the same highest-step rule as compare/matrix/leaderboard.
  Every recorded finite value is converted to an exact `Fraction` (floats are taken at
  their exact binary value); mean, median and population variance are computed exactly, and
  the standard deviation uses an 80-digit `Decimal` square root so tiny variances do not
  underflow, with a final float conversion that clamps a value within half an ulp above the
  largest finite float. Finite inputs at the float limits therefore do not overflow or lose
  small differences; every emitted number is strict JSON (never `Infinity` or `NaN`). The
  final float is computed from the exact variance; the Decimal intermediate is not claimed
  to be correctly rounded in every adversarial near-tie case.
- `compare` reports each row pair's recorded-condition status (`comparable`,
  `not-comparable` or `unavailable`) through the experimental comparability surface.
  `leaderboard` shows `conditions: available`, meaning only that the route can carry a
  recorded-condition verdict; it does not mean the runs have populated conditions, and
  `matrix` has no conditions field. Use `compare` or `comparability` for the pair-level
  answer. No ranking implies a fair comparison or scientific validity. Pairwise comparison is
  bounded at 50 rows per metric.

## JSON and exit codes

`discover`, `init`, `validate`, `report`, `runs` and `db-export` print text by default and accept `--json`
for a `rungraph-<command>` envelope with `version: "0.1"` and `exit_code`. `compare`, `matrix`,
`leaderboard` and `stats` always emit JSON; `--json` is accepted for symmetry, not required.
`compare`, `matrix`, `leaderboard` and `stats` also accept `--text` for a compact human-readable table; without it they emit JSON. `graph` selects JSON or DOT with `--format` and adds recorded run/artifact/result/evidence/claim data to JSON nodes with `--detail`; `impact` always emits JSON. Errors use
`{"format": "rungraph-error", "command": ...}`.

| Command | 0 | 1 | 2 |
| --- | --- | --- | --- |
| `discover` | listed | `--check` found errors | empty, duplicate/nested, limits, unreadable; `nested manifest output exceeds the discovery budget`; `discovery path index exceeds the construction budget` |
| `init` | written or dry-run | unhandled exception (exit 1, no envelope), for example an encoding failure | refusal, including either discover budget, empty discovery, over-cap document; write failure, including a staging permission error, reported as `init`/`workspace` |
| `validate` | no errors | evidence errors or strict warnings | workspace/member load, usage |
| `graph` | built | `--fail-on-unresolved` and unresolved | load/usage |
| `report` | no errors | evidence errors or strict warnings | workspace/member load, usage |
| `runs` | listed | — | unknown member, workspace load |
| `impact` | object resolves | — | object/workspace load failure |
| `compare`/`matrix`/`leaderboard`/`stats` | rendered | — | load/usage |
| `patch`/`member`/`claim`/`relationship` | written or dry-run | unhandled exception (exit 1, no envelope), for example a serialization or encoding failure, or a staging permission failure | refusal, stale SHA, unreadable file, over-cap document |

The size refusal is exit `2` with a `rungraph-error` envelope. An uncaught canonical encoding
failure exits `1` with a traceback and no envelope for `init`: any string in the document that is
not valid UTF-8, such as a discovered member path, a declared manifest filename (including one
preserved under `--force`), the `--name` value, or the default directory basename, becomes a
surrogate and raises `UnicodeEncodeError` on the encode. The authoring commands can also fail to
serialize a
value: a `ValueError` or `RecursionError` from
`model_dump(mode="json")` for a value nested beyond the serializer's depth, for example a
`set-workspace` metadata value nested 300 arrays deep, exits `1` with a traceback and no
envelope. `init` builds its document from discovery and carries no workspace metadata, so that
serialization case does not reach it. That serialization or encoding failure is the delivered
residual, not the size cap. `init` catches a staging `OSError`, so a staging permission failure is
reported as `init`/`workspace` and exits `2`. The authoring commands catch only `WorkspaceError`,
so under the same permissions a staging `PermissionError` stays uncaught and exits `1` with a
traceback and no envelope.

## Authoring

The stale precedence in this section is delivered by
[`docs/pre-cap-read-rfc.md`](pre-cap-read-rfc.md): an in-cap stale document keeps the stale text,
and a document over the cap at either patch read is refused with the size text at that read.

```bash
rungraph member add path/to/project --id exp-c --path experiments/c \
  [--manifest name.json] [--role ROLE] \
  --expected-sha256 "$(sha256sum path/to/project/rungraph.json | cut -d" " -f1)"
rungraph member move path/to/project --id exp-c --path experiments/c2
rungraph member rename path/to/project --id exp-c --new-id exp-d
rungraph claim add path/to/project --file claim.json --expected-sha256 ...
rungraph patch path/to/project --file patch.json --expected-sha256 ...
```

Every authoring command requires `--expected-sha256` once the document exists (the flag wins
over the patch file's field), takes a cooperative POSIX folder lock, validates all references
before writing, and stages/fsyncs/replaces the document atomically. A refusal writes nothing.
`--dry-run` prints the plan and writes nothing. The write-side cap also refuses the
dry-run plan when the result would exceed the 16 MiB write cap: the command name is reported with
`error.code: "refused"` and exit `2`, with no success envelope and no `Would apply` line. A model
whose canonical serialization or encoding already fails keeps its delivered dry-run output and
exit: a lone surrogate in metadata makes the encode raise, and a `set-workspace` metadata value
nested 300 arrays deep makes `model_dump(mode="json")` raise `ValueError: Maximum serialization
depth exceeded`. The delivered `--dry-run` exits `0` with its success plan for that value, and the
check catches the serialization failure and keeps that delivered plan and exit. The real
write raises the error as a traceback with no envelope and exit `1`, a separate residual outside
the size cap. The non-dry path keeps the under-lock stale check ahead of the save for an in-cap
document, so a stale caller still gets `stale workspace document; retry`.

> An in-cap stale document keeps `stale workspace document; retry`. A document over the cap at
> either patch read (the initial read or the under-lock read) is refused with `workspace document
> is larger than 16777216 bytes`, refused, exit 2, at that read and before the stale check, even
> when the patch would shrink the result below the cap. The dry-run size arm stays after
> `_validate_refs`.

`member rename` updates every qualified reference in the same transaction;
`set-workspace` is available only through `patch`.

## Baseline

`rungraph report path/to/project --baseline prior-copy/` compares each member's recorded
assertions with a prior copy of the workspace root. The projection covers every manifest
schema, reports added/removed/changed objects by `(kind, id)`, and reports added, removed,
re-pathed and re-keyed members plus workspace claim/relationship changes. It is a recorded
assertion diff, not a claim that files on disk changed. The text report prints the active
directory-check policy and the baseline diff; `--json` carries the same data in
`check_policy` and `baseline`.

## Limits and non-goals

The bounded load read in this section is delivered by
[`docs/pre-cap-read-rfc.md`](pre-cap-read-rfc.md): the loader reads at most 16,777,217 bytes
through the one seam and refuses an over-cap document at that read.

No manifest schema, locator or reader change; no network, server, database or GUI; no
manifest rewrite. The workspace document is limited to 16 MiB, 16,777,216 bytes, inclusive, so
the cap exactly passes. It is a byte length, not the in-memory model, and a model-valid document
can exceed it. On load the cap is the raw `rungraph.json` file byte length. The loader reads at
most 16,777,217 bytes through one bounded read, and the cap check runs at the end of that read,
before the document is decoded, so any file over the cap is refused whatever its JSON form
(delivered by: [`docs/pre-cap-read-rfc.md`](pre-cap-read-rfc.md)). On write the cap
is the canonical UTF-8 encoding byte length, which is the bytes the atomic replace would publish.
There is no silent trim, truncation or member drop. The write-side cap adds a write
refusal before any staging file, replacement or backup, with the loader
text `workspace document is larger than 16777216 bytes`; `init` reports command `init` with
`error.code: "workspace"`, the four other authoring commands report their name with
`error.code: "refused"`, and both exit `2` (design:
[`docs/write-side-cap-rfc.md`](write-side-cap-rfc.md)). An over-cap authoring write is
refused before the replace, so the five authoring routes cannot publish a document the next loader
refuses. The 10,000 members, 10,000
claims and 10,000 relationships limits are unchanged. Workspace claim states are evaluated with
an explicit stack, so a valid 10,000-claim chain does not hit Python's recursion limit. Recursive
file scans, including workspace discovery and the MLflow file-store walk, are bounded at depth
64, 10,000 folders and 1,000,000 files; exceeding a cap refuses the scan instead of returning a
partial list.

`discover` adds two budgets on top of the scan caps:

| Budget | Value | Refusal (exit `2`) |
| --- | --- | --- |
| Nesting output budget | 200 MiB predicted peak | `nested manifest output exceeds the discovery budget` |
| Construction budget | 137.33 MiB retained path index | `discovery path index exceeds the construction budget` |

The nesting budget applies only to a tree with at least one nested pair. A tree with no nested
pair is not refused by it and keeps the delivered output. The construction budget checks each
path-index write before it is retained, so it can refuse a tree with no nested pair whose
resolved path index is huge, and the retained path index never exceeds the cap. A nesting refusal
replaces the whole nested block with the fixed text; a construction refusal stops before the
count and adds the fixed text. Both keep the complete member list and every earlier error and
exit `2`. The 200 MiB claim covers a refused tree only when its post-refusal predicted payload
is at or below 200 MiB, so a refusal does not remove retained member or earlier-error payload
that is already above the cap.

`discover` reads each declared member manifest once, in its own folder scan, and does not retain
the per-member model that the full load builds. The five row routes stream their initial member
load (see the paragraph below). `validate`, `report` without `--baseline`, `impact` and `graph`
without `--detail` build one compact per-member index during a single streamed member pass and
read the graph, check, report and state views from it instead of retaining every parsed
manifest; `graph --format dot` ignores `--detail`, so dot uses the indexed path either way.
`_author` drops the first parsed-model set and keeps an id index of the patched members, with
its document and digest checks ahead of the single member pass. `report --baseline` remains on
the full-model path as a declared residual. `graph --detail --format json` runs on the
single-pass route (design: [`docs/single-pass-detail-rfc.md`](single-pass-detail-rfc.md)): one
read per member through the protected read, the member's graph block and detail rows built from
that same parsed model, node rows emitted incrementally, and no check pass. The output,
ordering, errors, exit codes and JSON are unchanged. If a non-write unhandled failure occurs after
the first byte, stdout keeps the partial document, stderr gets the traceback, the process exits `1`,
and no error envelope is appended. If stdout itself fails (a write or flush `OSError`), the partial
prefix stays, the traceback is printed, the interpreter exits nonzero (observed `120` on CPython
3.12), and no error envelope is appended; exit `1` is not promised for a failed stdout. No memory
bound is claimed.

`compare`, `matrix`, `runs`, `stats` and `leaderboard` read, parse and release one member
manifest at a time instead of retaining the full manifest set, so the initial member load is
streamed. `stats`, `leaderboard` and `compare` carry measured reduction rows as three-run medians
on one Linux host, not bounds; plain `runs`, `matrix` and both `runs --metadata` emitters are
unclaimed and record-only. The output, ordering, errors, exit codes and JSON are unchanged, and
no memory bound is claimed.

`db-check` and `db-export` read the workspace document and resolve member paths, but they do not
read member manifests. The cache bytes, the `db-check` payload, stdout, stderr and exit codes are
unchanged. No memory bound is claimed.

`db-import` is a separate writer outside these five routes. Its new-destination path encodes with
`canonical_document` and stages the payload without a document-size check, so it publishes the
payload. On the existing-destination path the cache hash is verified before the destination size
check: a cache that does not match the destination returns
`db-import: cache does not match the destination.` even when the destination is over cap. Only
after the hash matches does an over-cap existing destination return the generic
`db-import: destination is not a valid workspace document.` The inner
`workspace document is too large` check is caught and re-raised with `from None`, so it is not
the delivered text. It is outside the write-side cap unit under the P7 hold and needs its own
gate, so no universal no-writer guarantee is claimed. The five authoring routes above carry the
write refusal.
