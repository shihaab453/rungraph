# Report `--baseline` streamed baseline (design RFC): one live model set

Status: design proposal, documentation only. Nothing in `src` or `tests` is implemented by this
document. It is written against `main` at `d87e06262356f262a8ddc514796110decbfcd144`
(`d87e062`), and it changes no source, test, schema, cache, export, flag, writer, release or
authority. The public anchors in section 9 are amended by the same docs-first PR; the feature PR
follows from the merged docs commit. This RFC specifies the design and the feature PR implements
it. The design is fixed and no decision is open. No number below is a bound, and no figure extends
the 300 MiB or 2.5x claim in `docs/scale-measurement.md`.

## 0. Changes in this version

Revision 1. It states the fixed design in one text: the streamed baseline, the target kept on
`_loaded`, the in-place `baseline_diff` rewrite, the 2N + N_b counters, the match-based projection
formula, the failure order and whole-object equality, the 1,000-member completion record, the
admission residual, the documentation anchors and the tests and probes. It fixes the section 9
wording so the workspace guide, the scale page and this RFC cannot drift from the design. No
mechanism, cap, text, error code, exit, envelope, timeout or budget changes after this text.

## 1. Problem and scope

The delivered `report --baseline` holds the target model set and the baseline model set at the
same time. `cmd_report` loads the target through `_loaded` (`rungraph_cli.py:432-437`), then
`baseline_diff` (`workspace_consumers.py:701-778`) calls `load_workspace(baseline_root)` and
retains every parsed baseline `Manifest` while it builds the comparison. The two sets are live
together at the peak, so the route costs about two model sets.

| Quantity | 250 heavy members | 1,000 heavy members |
| --- | ---: | ---: |
| Delivered `report --baseline` delta | 702.92 MiB | cannot complete |
| Delivered absolute peak | 738.82 MiB | 2,430.33 MiB at the `MemoryError` |
| One-set indexed `report` delta | 4.72 MiB | 10.73 MiB |
| One-set indexed `report` absolute | 40.66 MiB | 46.76 MiB |
| Target set, full-model load probe | 349.20 MiB | 1,391.80 MiB |
| Baseline phase | 250 reads and parses | median 720 read attempts and 719 parse attempts |
| Outcome | completes | `MemoryError`, wrapper records `exit_code: 6` and exits 0, pinned CLI exit unconfirmed, no stdout |

The 1,000 one-set cells are three-run medians on two shapes: heavy is 10.73 MiB delta and
46.76 MiB absolute, and heavy-padded is 9.59 and 45.56. The 250 heavy-padded reference is
2.72 MiB delta and 38.76 MiB absolute.

At 250 heavy members the two sets explain about 99.4 percent of the 702.92 MiB delta; graph,
findings, states and transient projections add about 4.5 MiB at the peak. The saving is one set,
not two: removing the baseline set leaves about 353.72 MiB at 250, not the 4.72 MiB of the
one-set indexed route.

At 1,000 heavy members the target phase finishes 2,000 reads and 2,000 parses, and the baseline
phase stops at a median 720 read attempts and 719 parse attempts. The child raises `MemoryError` at a 2,394.38
MiB delta and 2,430.33 MiB absolute, under the 2,441.4 MiB ceiling, with no stdout. The
measurement wrapper records `exit_code: 6` when it catches `MemoryError`, and the wrapper process
exits 0; the pinned CLI process exit itself is unconfirmed. The directional two-set figure is
2 x 1,391.80 = 2,783.60 MiB, about 342.2 MiB above the ceiling. It is a linear extension, not a
completed delivered run.

In scope is one private function. `baseline_diff` is rewritten in place so one baseline member is
read, parsed, projected and compared at a time. The target stays on `_loaded`, and `report_data`
(`workspace_consumers.py:338`) keeps its signature and key order. Out of scope is the shared
index parse: the compact `_MemberView` and `_MemberIndex` records cannot supply full
`Manifest` objects, and whole-object equality needs `_projection`, which dumps every object with
`model_dump(mode="json")`.

No public behavior changes on any row that completes on the base. Bytes, member order, exit
codes, refusal texts and envelopes are the delivered ones. Byte identity is asserted for every
row that completes on the base. The 1,000 completion is a new behavior on a shape where the base
cannot complete, and it is recorded as a behavior change, not an admission.

## 2. The direction

Direction A: stream the baseline only. The target keeps the delivered `_loaded` result, and the
baseline document is loaded once and then consumed one member at a time. The shared index parse
stays a residual.

The target cannot stream because `baseline_diff` reads `item.manifest` from the target set for
the `current` projection. An index view carries compact per-member fields, not a full `Manifest`,
so an indexed target would give an empty `current` and every object would read as removed. The
target set is therefore the route floor, and this unit does not try to lower it.

`baseline_diff` is rewritten in place. No second body, no `_baseline_diff_streamed`, no new
public function, dataclass or module export is added. The delivered signature
`baseline_diff(loaded, baseline_root)` and the returned dictionary are unchanged.

The shared index parse remains a residual for three reasons. Retaining one full projection per
member would cost about 1.29 GiB at 1,000 members by the full-set RFC 3.6 arithmetic and cannot
pass the heavy-against-heavy-padded band. Re-reading and re-parsing the target to build
projections a third time would make the target 3N reads and break 2N + N_b. Synthesizing the
projection from the compact view would lose metadata and whole-object equality. None of the three
is folded into this unit.

## 3. The mechanism

1. Keep the target `_loaded` result. Its `LoadedWorkspace.members` dict holds the target
   `LoadedMember.manifest` objects that `_projection` needs. Do not stream or release the target.
2. After the target phase, load the baseline document through `_load_workspace_core`
   (`workspace.py:474`) under the delivered existence guard and `WorkspaceError` swallow:

   ```python
   base_root = baseline_root
   base_doc, base_members = None, {}
   if (baseline_root / WORKSPACE_FILENAME).exists():
       try:
           base_root, _, base_doc, base_members = _load_workspace_core(baseline_root)
       except WorkspaceError:
           base_doc, base_members = None, {}
   ```

   The initialization keeps `base_root`, `base_doc` and `base_members` bound when the baseline
   document is absent or the core raises `WorkspaceError`, so that row reports every target as
   `added` instead of raising `UnboundLocalError`.
   The core reads the baseline document once and applies the cap, decode, validate and resolve,
   which is the second document read. Look up `_load_workspace_core` at call time from
   `.workspace` and do not bind it at module top. The scale harness wraps that module attribute,
   and the `report-baseline` stage list at `tests/test_scale_memory.py:1558` depends on the
   call-time lookup.
3. Build the match plan in target order before any baseline member read, with the delivered
   id-then-path rule: for each target `member_id` and `item`, the baseline member is
   `base_by_id.get(member_id) or base_by_path.get(item.member.path)`. Record the matched baseline
   id per target and the inverse `targets_for_base[baseline_id]` list of target ids in target
   order. An unmatched target is an `added` row and is never projected.
4. Iterate the `base_members` mapping in declaration order through
   `_streamed_manifests` (`workspace_consumers.py:460`), the delivered per-member seam. It calls
   the protected `read_member_manifest` (`workspace.py:286`) and the delivered
   `parse_manifest_source`, and catches `(ManifestLoadError, OSError, ValueError)`. Do not copy the
   read, cap or parse body into `baseline_diff`. Track the parsed baseline ids as the stream
   yields them.
5. For each yielded baseline member, process every target id in
   `targets_for_base.get(base_item.member.id, ())`. Compute `status` with the delivered rule:
   `unchanged`, `re-keyed` when the baseline id differs, and `re-pathed` when the path differs.
   Take `current = _projection(item.manifest)` when the target manifest exists, take the baseline
   projection for this match, and compare the full JSON-mode values by `(kind, id)`. Store the
   small diff row under the target id.
6. A matched baseline member that never yields is `baseline-missing`. After the stream, for each
   such id and its target ids, project the target when it has a manifest and store the
   `baseline-missing` row. This keeps 499 projections on the 250 baseline-missing cell.
7. Emit `members` by iterating `loaded.members` in target order and pulling each buffered row.
   Then compute `removed_members`, the claims changes and the relationships changes exactly as
   delivered, and return the same dictionary in the same key order. Formatters and `report_data`
   do not change.
8. Release the baseline manifest explicitly at the end of every iteration with
   `del base_manifest, base_item`. `_streamed_manifests` deletes its own `manifest` when the next
   item is requested, but that alone does not drop the consumer's binding; the loop variable still
   holds the yielded manifest through the next request. Drop the projections and comparison maps
   in the same way with explicit dels, so the target projection and the baseline projection and
   the two `_by_key` maps do not survive the match. With the dels the retention pin sees 0 live
   baseline referents at each parse entry and at most 1 after a parse. The natural loop without
   the manifest del measures `[0, 1, 1, 1]` at parse entries and `[1, 2, 2, 2]` after parses.
9. Rewrite `baseline_diff` in place. Add no second body and no new public surface.

## 4. Counters and projections

The projection formula is `Proj = |matched targets with a manifest| + |matched baseline manifests
that parsed|`. The baseline term is per matched pair, not per baseline member. An added target
contributes 0. A matched target with no manifest contributes 0 to the target term, but the pair
still takes the baseline projection when the baseline parsed.

The pinned delivered cases are:

| Case | Target projections | Baseline projections | Total |
| --- | ---: | ---: | ---: |
| added target | 0 | 0 | 0 |
| invalid target | 0 | 1 | 1 |
| removed baseline member | 0 | 0 | 0 |
| two targets to one baseline | 2 | 2 | 4 |
| identical, 250 members | 250 | 250 | 500 |
| baseline-missing, 250 members | 250 | 249 | 499 |
| identical, 1,000 members | 1,000 | 1,000 | 2,000 |

The target-invalid row keeps `status = unchanged`, `schema_changed = true`, and the row's full
removed list of three keys: `[["project", "p"], ["result", "loss-2"], ["run", "r0"]]`. The
two-to-one row has the id-matched target as `re-pathed` and the path-matched target as
`re-keyed`, and the baseline manifest is projected per match. The removed row has four removed
member ids and no projection, because baseline-only members are never projected.

The counter pin is exact on the counter fixtures: identical, changed, re-keyed, re-pathed and
baseline-missing, at a size N where both documents are present and every member is read. There
are 2 document reads, 2N target reads and parses, N_b baseline reads and parses, 2N + N_b member
reads and parses in total, and projections per the formula. N and N_b need not be equal. Two
fixtures sit outside that scope. An absent baseline document takes the existence guard, so the
route records 1 document read, 2 target reads and parses, 0 baseline reads and parses, and every
target is `added`. A four-member fixture with one invalid target exits 1 with 7 target reads and
parses against the 8 that 2N implies, and 4 baseline reads and parses. The counters are attempts,
not completions: each increments before the corresponding operation, so an operation that raises
still counts. The parse wrapper resolves and classifies the path before its counter increments, so
a classification `MemoryError` can produce a gap as well as a read that fails first. The 1,000
baseline cells record a median 720 baseline read attempts and 719 baseline parse attempts; the
720th read had no corresponding parse increment, and the recorded runs do not establish whether
the read or the classification failed.

| Counter | Formula | 250 | 1,000 |
| --- | ---: | ---: | ---: |
| Document reads | 2 | 2 | 2 |
| Target member reads and parses | 2N | 500 | 2,000 |
| Baseline member reads and parses | N_b | 250 | 1,000 |
| Total member reads and parses | 2N + N_b | 750 | 3,000 |
| Projections, identical cell | formula | 500 | 2,000 |
| Projections, baseline-missing cell | formula | 499 | not run |

The 3N and 4N figures are object-row counts, not call counts. `_projection` emits one row per
object in `(kind, id)` order. The canonical heavy manifest has 3 objects (project, run and
result), so N projections emit 3N rows; a fourth object, for example one `evidence` record, emits
4N rows. The measured control took 2 projections and 8 rows on the four-object fixture, against 6
rows on the three-object fixture by 3N arithmetic. Both routes must match on both fixtures. The
same symbols also appear as counter sums, and they are distinct. At equal size, with N_b = N,
2N + N_b is 3N. The 4N read shorthand is the index parse plus a manifest reparse on top of the
2N target load and check pass, so 2N + N + N = 4N at equal size. This route adds neither the
index parse nor the reparse, so its member reads are 2N + N_b, which is 3N only when N_b = N.
The shorthand is not a general route formula: with one target and three baseline members the
delivered route records five reads under 2N + N_b, not the 4 that 4N = 4 would give.

## 5. Failure order and equality

The projection stays outside the per-member read and parse catch. Only a `ManifestLoadError`,
`OSError` or `ValueError` from the read or parse becomes `baseline-missing`. A serialization
`ValueError` from `_projection` propagates, exactly as delivered.

The aligned deep-metadata fixture pins parity. It has two members, with the deep target declared
first in target order and its baseline counterpart declared first in baseline order. The
delivered route attempts one projection, the target, and raises
`ValueError: Maximum serialization depth exceeded`, with 0 stdout bytes and no envelope. The
streamed route must match with one projection event, the same exception, 0 stdout bytes and no
envelope. This is the hard failure-order row.

The reversed fixture records a projection-attempt-order limitation, not an output change. There
the delivered route attempts one projection before the serialization `ValueError`, while the
streamed route attempts three, because baseline declaration order reaches the good pair first:
target second, baseline second, then target first raises. Both routes fail before the first output
byte with the same exception, no envelope and the same nonzero outcome. The aligned fixture is
the pinned 1-versus-1 parity row; the reversed fixture is recorded in this section.

The read prefix differs and is recorded, not asserted. The delivered route parses every baseline
member before the failing projection, while the streamed route stops at the failing member. The
pinned property is the projection attempt count, which is what the failure-order rows compare.
Universal projection-attempt parity is not required. If it were, a target projection pre-pass
would double the target projection term to 2N and break both pinned totals. The identical cell
would rise from 500 to 3N, 750 at 250 members. The baseline-missing cell would rise from 499 to
3N - 1, 749 at 250 members. The stop rule of section 11 would then apply, and the route would stay
a residual with the measured record.

Equality is Python `==` over `model_dump(mode="json")` values, not manifest bytes. `_projection`
(`workspace_consumers.py:685`) returns `{"kind", "id", "data"}` rows sorted by `(kind, id)`, and
`_by_key` (`:697`) maps `(kind, id)` to `data`. The target snapshot supplies the target
projection for one match, and the baseline projection is taken per match. Both are released after
the comparison and before the next member.

Format-only behavior is preserved. Target metadata `{"b": 1, "a": true}` and baseline
`{"a": 1, "b": 1.0}` encode differently but compare equal in Python (`true == 1`, `1 == 1.0`), so
the route reports `unchanged` with no added, removed or changed keys. Metadata-only behavior is
also preserved: changing a metadata value changes the project object's `data`, so the row lists
the changed `("project", "p")` key and no other key changes.

Output is compared as raw bytes for `--json`, text, `--markdown` and `--json --strict`, plus each
sha256. Rows are buffered and emitted in target order, so the interleave is not an output field
and cannot change the bytes.

## 6. The 1,000 completion

The streamed prototype completes at 1,000 heavy members: 3,000 member reads and parses (2,000
target and 1,000 baseline), 2 document reads, 2,000 projections, 644,424 output bytes, a 1,401.38
MiB delta and 120.3 s. It is under the 2,441.4 MiB ceiling and the 300 s operation deadline.

Those figures are one prototype run, not a median and not a bound. A separate prototype run
recorded 1,401.83 MiB delta. On the delivered 1,000 row the measurement wrapper records
`exit_code: 6` when it catches `MemoryError`, and the wrapper process exits 0; the pinned CLI
process exit itself is unconfirmed. The row must record seconds, exit, peak and output bytes, and
it must fail if the deadline is exceeded.

The completion is a behavior change, not an admission. The shape that raised `MemoryError` on the
base now returns the delivered envelope, and the route still holds the target set.

## 7. Admission and residual

At 250 the streamed route keeps the target set at 349.20 MiB against a 31.68 MiB band, about 11x
the band. The band is the full-set RFC 7.2 formula, `max(P_head + max(spread, 8), 2 * P_head)`.
`P_head` is proxied by the 15.84 MiB heavy-padded full-model load probe, not measured on a
streamed heavy-padded route row, and 31.68 MiB is derived as `2 * 15.84`, not measured.

The non-admission conclusion is robust either way. The one-set heavy-padded 2.72 MiB route row
would give `max(2.72 + 8, 2 * 2.72) = 10.72` MiB, and 349.20 MiB is still about 33x that band.

At 1,000 the target set is 1,391.80 MiB against the 300 MiB `PEAK_BUDGET_MB`, about 4.6x the
budget. No 300 MiB or 2.5x claim extends to this route at either point. The route remains a
measured residual, and the unit removes the `MemoryError` without claiming the route is inside the
band.

## 8. Tests and probes

The tests are additive and no delivered assertion is weakened. They run in the default suite
where they are not scale-marked, and the 1,000 completion row is opt-in under the existing scale
guard.

- Flip `test_report_baseline_keeps_its_models` (`tests/test_full_set_decomposition.py:1644`) to
  assert zero live baseline manifests. `baseline_alive` entries from `baseline_start` onward are
  0 at each baseline parse entry, and `refs_alive_after` is 0. Rename it to
  `test_report_baseline_releases_each_baseline_manifest` or correct the docstring.
- Add the retention pin: at most one baseline `Manifest` live. Record live baseline referents at
  every parse entry and after each parse, assert 0 at each entry and at most 1 after a parse, and
  exclude the target set with `baseline_start`. The pin depends on the loop's
  `del base_manifest, base_item` from section 3; without it the entries read `[0, 1, 1, 1]` and the
  after-parse values `[1, 2, 2, 2]`, and the test fails.
- Add rows for an added target, a removed baseline member, a target-invalid member, two targets to
  one baseline, format-only metadata, a metadata change, a malformed baseline document, an absent
  baseline document and a baseline-missing member. Assert status, added and removed keys,
  `schema_changed`, exit, the section 4 projection counts and full raw bytes against the delivered
  route.
- The five existing `report-baseline` Scenario rows keep `trace="exact"`
  (`tests/test_full_set_decomposition.py:842-864`, asserted at `:1084`) with 12 reads, 12 parses
  and 2 document reads against the pinned base. The trace is the ordered event stream over four
  harness kinds: `_read_document` for the document read, `read_member_manifest` for the member
  read, `parse_manifest_source` for the member parse, and `load_manifest`. `_read_document` is the
  sole document event. The trace stays exact because streaming the baseline does not change that
  order. Buffering preserves the output row order, not the trace. Per-kind projection-event counts
  apply only to the new projection checks, never to the delivered trace.
- Pin the counters: 2 documents, 2N target reads and parses, N_b baseline reads and parses,
  2N + N_b total, and projections per the formula. Pin a small N row for those totals, the 250
  identical cell for 500 projections and the 250 baseline-missing cell for 499 projections.
- Add output parity rows for `--json`, text, `--markdown` and `--json --strict`, with raw byte
  equality and one sha256 per cell. The 250 cells are 161,424 bytes on identical, 161,502 on
  changed, 165,178 on re-keyed, 161,424 on re-pathed and 161,331 on baseline-missing. The 1,000
  cell is the new completion row at 644,424 bytes, because on the delivered route the
  measurement wrapper records `exit_code: 6` there when it catches `MemoryError` and the wrapper
  process exits 0, with the pinned CLI process exit unconfirmed, and has no delivered parity row.
- The 1,000 completion row records 3,000 reads and parses, 2 document reads, 2,000 projections,
  644,424 bytes, exit 0, peak and seconds, and fails if the 300 s deadline is exceeded.

## 9. Public docs changes

This RFC and the amendments below land in one docs-first PR. No other section of the amended
documents changes.

| Document | Range | Change |
| --- | --- | --- |
| `docs/full-set-decomposition-rfc.md` | 3.6 at `:235-258` | Rewrite the delivered tense in the opening paragraph and the seam sentence. The section says the baseline side is specified to stream by this RFC, `baseline_diff` loads the baseline document through `_load_workspace_core`, reads and parses one member at a time and projects and compares it, the target set stays live, the read count is 2N + N_b, the delivered route still calls `load_workspace` until the feature lands, and the shared index parse remains the residual. |
| `docs/full-set-decomposition-rfc.md` | 12.4 at `:593-600` | Rewrite the delivered tense at `:595-598`. The record says the baseline side is specified to stream while the target stays on the delivered `_loaded` path, so the route keeps the target set and remains a residual, and the delivered route still calls `load_workspace` until that feature merges. |
| `docs/rungraph-workspace.md` | `:364-365` | Keep as written. The route still builds and retains the full target model set, so the full-model residual statement stays accurate. |
| `docs/scale-measurement.md` | `:470-473` | Add the clause that the baseline side is specified to stream while the target stays full-model, so the route keeps the target set and remains a residual, with the delivered route still calling `load_workspace` until that feature merges. |
| `docs/report-baseline-rfc.md` | this document | Cross-reference the full-set RFC 3.6 and 12.4 and the scale page, without restating unrelated routes. |

The full-suite counts in `docs/qualification.md` are refreshed after the feature PR merges,
because the new rows change them.

## 10. Verification and delivery order

The order is fixed.

1. This docs-first PR lands the RFC and the three amendments. It changes no source, test, schema,
   cache, export, flag, writer, release or authority.
2. The docs PR is green on the six required CI jobs: Ubuntu and Windows on Python 3.10 and 3.14
   with the newest dependencies, plus Ubuntu and Windows on Python 3.10 with the minimum pinned
   dependencies. The macOS Python 3.12 job runs in the same matrix. The docs PR also runs
   `tests/test_docs_contract.py`, and every relative link in the amended pages resolves.
3. The documentation is confirmed on this text.
4. The docs PR merges, then the feature PR starts from the merged docs commit. No code lands
   before the docs merge.
5. The feature PR carries the rewritten `baseline_diff`, the tests and probes of section 8, the
   counter pins and the 1,000 completion row.
6. The full default suite runs on the feature PR, and the qualification counts are refreshed after
   it merges.

## 11. Decisions

None under the stop rule. The design is fixed: stream the baseline only, keep the target on
`_loaded`, rewrite `baseline_diff` in place, preserve 2N + N_b and the match-based projection
formula, keep the projection outside the per-member catch, compare full JSON-mode values by
`(kind, id)`, and keep the route a measured residual. One variant is not taken. Universal
projection-attempt parity would need a target projection pre-pass, which doubles the target
projection term to 2N and breaks both pinned totals: the identical cell rises from 500 to 3N, 750
at 250 members, and the baseline-missing cell rises from 499 to 3N - 1, 749 at 250 members. The
stop rule then applies: the route stays a residual with the measured record rather than forcing
the pre-pass.

## 12. Non-goals

- No new cap, refusal, refusal text, error code, exit, envelope, timeout or budget.
- No shared index parse for the baseline equality, and no third target read. The shared index
  parse stays a residual recorded in the full-set RFC 3.6 and in section 2 of this document.
- No 300 MiB or 2.5x claim extension to this route at 250 or 1,000, and no admission.
- No target streaming, no second public loader, no new public dataclass, enum or module export,
  and no public parameter or signature change.
- No change to the delivered report bytes, order, exits, texts or envelopes on rows that complete
  on the base.
- No memory bound at another N, host, Python, filesystem or memory cap.
- No change to the delivered `discover`, `db-check`, `db-export` or row-route behavior.
- `PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`, `MAX_WORKSPACE_BYTES`, `MAX_MEMBERS`,
  `NESTING_BUDGET_MB = 200.0`, `CONSTRUCTION_LIMIT_BYTES = 144_004_437` and `MAX_FILE_BYTES` stay
  verbatim.
- The P7 hold stays verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public
  activation remain NO-GO pending a separately reviewed design and independent adjudication."
