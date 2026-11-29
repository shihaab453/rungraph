# TensorBoard 0.6+ locator byte refresh, RFC v3.1

Status: design draft for admission. Nothing here is authorized. The wider schema range and the added locator kinds are a request; until that admission is recorded, `plan_refresh` keeps its 0.5 gate and the delivered command is unchanged. No schema change, no new value kind, no new reader.

## 0. Changes in this version

v3 is the correction pass on v2. It states phase 1's scanner selection by manifest schema and the exact cost of that choice, adds the recorded-type gate that makes the outcome table reachable, defines the non-scalar and unhandled-result sentences and lists the three tests that move, records the tensor and TF2 histogram occurrence exception, replaces the blanket line-count claim with a labelled class table that names every stream and count, and makes the archived CLI pin name follow the route count at implementation time. Section 7.5 lists every delivered sentence this design changes, so no sentence is claimed as delivered when it is not.

v3.1 is a correction pass on v3. It narrows the strict losing-tensor case to 0.9 and later, because 0.5 through 0.8 keep the 0.5 parser's lazy handling of a tensor that does not win its oneof; it makes the wrong-type TF2 histogram vector a recorded scalar, since a bucket list is not a loadable value; it gives the schema-gate test a 0.4 manifest whose results 0.4 admits; and it fixes the counting-family list, the tensor counter's `k >= 1` condition, the occurrence-cap citation, the tally line's two variants, class (e)'s place in the fixed-line guarantee, the lines printed before a stale-save refusal and the route-count naming.

Scope, value matrix and phases are unchanged from v2. This version supersedes the schema-0.5 scalar scope of `docs/tensorboard-refresh-rfc.md` v0.6 for manifests at 0.6 and above, and keeps the delivered 0.5 behavior.

The design is one command and one flag, relaxed in two implementation phases. Phase 1 extends the schema gate to 0.6 through 0.11 and refreshes scalar `tensorboard` locators on 0.5 through 0.11. Phase 2 adds the eight remaining TensorBoard locator kinds. Both phases share one schema gate, one preflight shape, one snapshot rule, one outcome model and one all-or-nothing write.

## 1. Problem and scope

`rehash --refresh-locators` re-reads recorded TensorBoard scalar locators from the current event bytes, requires every recorded value to match, and rewrites only the artifact `sha256` and `size_bytes` (`src/runevidence/edit.py:454-599`). It is the escape hatch when a training log grows or is rebuilt and the user does not want to rebuild the manifest by hand.

The command is gated on schema 0.5 at `src/runevidence/edit.py:462-463`, before it inspects targets or results. That gate is now too narrow. A 0.6 manifest may legally carry scalar and string locators, 0.7 adds histograms, 0.8 images and audio, 0.9 numeric tensors, 0.10 TF2 image and audio elements, and 0.11 TF2 `[k,3]` histograms (`src/runevidence/models.py:2302-2477`). A manifest at 0.11 may mix all nine kinds on one event artifact. Today such a manifest is refused as a whole even when the selected artifact is all scalars.

This RFC keeps the same bounded command shape:

```text
runevidence rehash PATH ARTIFACT --refresh-locators [--dry-run]
```

Scope:

- Schemas 0.5 through 0.11 only. 0.4 and below keep a refusal, with the range named in the sentence.
- Explicit exact artifact IDs only. No `--all`, no selectors, no directory or volatile refresh, as delivered.
- Values are verified, never written. An intentional change is recorded with `result edit` first.
- Only artifact `sha256` and `size_bytes` may change, from one protected snapshot per artifact, after every selected value matches.
- Phase 1 handles `tensorboard` only, and selects the schema's scanner even though it supplies no non-scalar requests. Phase 2 handles `tensorboard`, `tensorboard-string`, `tensorboard-histogram`, `tensorboard-image`, `tensorboard-audio`, `tensorboard-tensor`, `tensorboard-tf2-image`, `tensorboard-tf2-audio` and `tensorboard-tf2-histogram`.

The whole-manifest kind mix is irrelevant. Only the result set on a selected artifact decides whether that artifact is refreshable. A non-scalar result on another artifact does not block a scalar refresh, and this is the practical change from the 0.5-only gate.

## 2. Value and kind matrix

The model allow-lists are cumulative, so a schema admits every kind listed at or below its row. A 0.6 manifest cannot carry a histogram locator, and a 0.10 manifest cannot carry a TF2 histogram locator, even though phase 2 handles all nine kinds.

| Schema | Locator kind added | Recorded value | Phase |
| --- | --- | --- | --- |
| 0.5 | `tensorboard` | number (`int` or `float`, not `bool`) | 1 |
| 0.6 | `tensorboard-string` | `str` | 2 |
| 0.7 | `tensorboard-histogram` | `HistogramValue` object | 2 |
| 0.8 | `tensorboard-image`, `tensorboard-audio` | `ImageValue`, `AudioValue` | 2 |
| 0.9 | `tensorboard-tensor` | `TensorValue` | 2 |
| 0.10 | `tensorboard-tf2-image`, `tensorboard-tf2-audio` | `ImageValue`, `AudioValue` per element | 2 |
| 0.11 | `tensorboard-tf2-histogram` | `Tf2HistogramValue` | 2 |

The schema admits `bool`, string and null recorded scalars, and refresh never accepts them: `compare_tensorboard` returns `None` for all three (`src/runevidence/locator_profiles.py:361-362`), which the delivered command already reports as a wrong recorded type. That is a documented limit of scalar refresh, not a new refusal.

Locator shapes are fixed by `src/runevidence/models.py`: scalar at 819, string at 878, histogram at 1121, image at 1163, audio at 1205, tensor at 1247, TF2 histogram at 1289, shared TF2 media at 1331, TF2 image at 1377 and TF2 audio at 1385. Every locator has a required `tag`, signed 64-bit `step` and zero-based `occurrence`; TF2 media additionally requires `element` in `0..63` (`models.py:1355-1361`). The tag is exact, at most 4,096 code points and 4,096 UTF-8 bytes, and a lone surrogate is rejected at load. Occurrence is at most `2**31 - 1` (`models.py:74`).

Phase 1's handled set is one class. Phase 2's handled set is nine classes. The schema versions do not need a second per-version handled set: the manifest model already refuses a locator kind its declared schema does not admit.

## 3. Reader profile per kind

No new reader is added. Phase 2 reuses the delivered scanners in `src/runevidence/tensorboard_events.py`, selected by manifest schema exactly as the validator selects them at `src/runevidence/checks/results.py:1151-1226`.

| Locator | Record and scanner | Compared fields | Identity and position | Caps | Checker |
| --- | --- | --- | --- | --- | --- |
| `tensorboard` | `ScalarRecord` (166), `scan_scalars` (867) | `compare_tensorboard`, float32 `1e-6`, float64 `1e-9`, `abs_tol 1e-12`, NaN equals NaN | `(tag, step, occurrence)`; occurrence among supported scalars | 128 MiB file, 16 MiB summary region, 4,096-byte tag | `_check_one_tensorboard` (525) |
| `tensorboard-string` | `StringRecord` (946), `scan_tensorboard_06` (1032) and later | exact decoded UTF-8 text | `(tag, step, occurrence)`; occurrence among conforming strings | 64 KiB per value (`MAX_STRING_VALUE_BYTES`, 938) | `_check_one_tensorboard_string` (579) |
| `tensorboard-histogram` | `HistogramRecord` (1405), `scan_tensorboard_07` (1458) and later | exact eight-key dict: `kind`, `min`, `max`, `num`, `sum`, `sum_squares`, `bucket_limit`, `bucket` | `(tag, step, occurrence)`; occurrence among conforming histograms | 1,024 buckets (`MAX_HISTOGRAM_BUCKETS`, 1145); 16 MiB merged summary | `_check_one_tensorboard_histogram` (644) |
| `tensorboard-image` | `ImageRecord` (2029), `scan_tensorboard_08` (2102) and later | exact dict: `kind`, `media_type`, `sha256`, `size_bytes`, `width`, `height` | `(tag, step, occurrence)`; occurrence among conforming images | encoded payload 1..16 MiB (`MAX_MEDIA_VALUE_BYTES`, 1588); IHDR 1..65,535 | `_check_one_tensorboard_media` (377) |
| `tensorboard-audio` | `AudioRecord` (2036), `scan_tensorboard_08` (2102) and later | exact dict: `kind`, `media_type`, `sha256`, `size_bytes` | `(tag, step, occurrence)`; occurrence among conforming audio entries | encoded payload 1..16 MiB | `_check_one_tensorboard_media` (377) |
| `tensorboard-tensor` | `TensorRecord` (2704), `scan_tensorboard_09` (2747) and later | exact dict: `kind`, `dtype`, `shape`, `element_count`, `sha256` | `(tag, step, occurrence)`; occurrence among conforming tensors | at most 1,000,000 elements, rank 1..8 (`2209-2210`) | `_check_one_tensorboard_media` (377) |
| `tensorboard-tf2-image` | `Tf2MediaRecord` (2907), `scan_tensorboard_10` (3411) | exact `ImageValue` dict for the selected element | `(tag, step, occurrence, element)`; occurrence among conforming entries, element `0..63` | 64 elements per entry (`2884`); 16 MiB per payload | `_check_one_tensorboard_media` (377), `label="tf2 image"` |
| `tensorboard-tf2-audio` | `Tf2MediaRecord` (2907), `scan_tensorboard_10` (3411) | exact `AudioValue` dict for the selected element | `(tag, step, occurrence, element)`; occurrence plus element `0..63` | 64 elements per entry; 16 MiB per payload | `_check_one_tensorboard_media` (377), `label="tf2 audio"` |
| `tensorboard-tf2-histogram` | `Tf2HistogramRecord` (3589), `scan_tf2_histograms` (3673) | exact `kind` plus bucket list `{left, right, count}` | `(tag, step, occurrence)`; occurrence among recorded conforming histograms | 1,024 buckets (`3585`) | `_check_one_tf2_histogram` (696) |

The scalar comparator is unchanged (`src/runevidence/locator_profiles.py:343-383`). The eight non-scalar kinds use whole-object equality, not a field-by-field tolerance:

- string: the reader validates UTF-8 and bounds, so `recorded == selection.value.decode("utf-8")` is exact.
- histogram: the reader rejects non-finite numbers, negative counts, unequal array lengths and non-increasing limits, and normalizes signed zero (`tensorboard_events.py:1167-1192`). The recorded `HistogramValue` forbids extra keys and normalizes signed zero too (`models.py:925-977`), so exact dict equality is total and matches `checks/results.py:684-694`.
- image, audio, tensor and TF2 media: the recorded value is a digest reference, so exact dict equality covers digest, size, media type, width, height, shape and element count in one comparison. Extra keys are impossible because the value models set `extra="forbid"`.
- TF2 histogram: compare the recorded `Tf2HistogramValue.model_dump(mode="json")` with `{"kind": "tf2-histogram", "buckets": list(selection.value)}`, as `checks/results.py:730-737` does. Signed zero compares equal under Python numeric equality, the same as the checker.

All non-scalar comparisons are the ones the validator already applies through those helpers in `src/runevidence/checks/results.py`. The implementation calls them rather than restating the rules, so `validate` and refresh cannot drift. The table's code column in section 7.2 makes that parity an assertion, and refresh never prints a finding message or a finding code.

### 3.1 Scanner selection

Selection is by manifest schema, on the validator's ladder: 0.5 `scan_scalars`, 0.6 `scan_tensorboard_06`, 0.7 `scan_tensorboard_07`, 0.8 `scan_tensorboard_08`, 0.9 `scan_tensorboard_09`, 0.10 and 0.11 `scan_tensorboard_10`, and only for 0.11 a second call to `scan_tf2_histograms`. A refresh supplies requests for the phase's handled kinds and an empty list for every kind it does not refresh. The `or text_requests` arm of the validator ladder (`checks/results.py:1213-1219`) is reused as written; it is inert for refresh because the manifest model refuses a locator kind its declared schema does not admit.

Phase 1 must use the schema's scanner even though it only refreshes scalars. `scan_scalars` runs the 0.5 parser (`_iter_winning_values`, 732) and never inspects the tensors it does not select, so a malformed losing tensor passes silently. The 0.9 and later parsers merge every tensor for its digest while parsing the value (`_merge_tensor_v09`, 2335, called for every tensor at 2591 and 3192), so the same bytes refuse there. A 0.9 target refreshed through `scan_scalars` would accept new bytes that `validate` rejects on the same artifact as `locator_unreadable` under the strict profile, so the command would write a manifest that the validator immediately fails. 0.6 through 0.8 keep the 0.5 parser's lazy handling: their scanners scan a tensor region only when the tensor wins its oneof, so a scalar-only request set at 0.6-0.8 accepts exactly the bytes `scan_scalars` accepts. Dispatching on schema keeps reader strictness equal to the validator's at every version; the divergence is load-bearing from 0.9, not from 0.6.

The cost is one file read, one digest, one size and one parser generation. A 0.5 through 0.10 refresh makes one pass. A 0.11 phase 2 refresh makes two passes over the same immutable bytes, first the 0.10 scanner and then the TF2 histogram scanner: two traversals of one parser generation, not one parse. Every scanner returns before iterating when its request set is empty (`scan_scalars:883-884`, `scan_tensorboard_10:3432-3445`, `scan_tf2_histograms:3683-3684`), so phase 1 on 0.11 still makes one real pass and the second call costs a dictionary build. Each scanner keeps O(1) state per requested key and retains only the requested values, so refresh adds no unbounded buffer. A combined 0.11 scanner is a possible future cleanup, not part of this design.

## 4. Identity and ordering

The snapshot digest and size are the new artifact identity. Nothing else about the artifact changes. The only possible manifest edits are `artifacts[*].sha256` and `artifacts[*].size_bytes`, staged after every selected artifact and every value passes, then validated with `validate_manifest(raw)` (`edit.py:577-598`).

Ordering rules:

- Artifacts are preflighted in target argument order; the first failing artifact refuses. Results on an artifact are checked in manifest order; the first failing result refuses.
- Occurrence is per artifact, per counting family, per exact `(tag, step)`, in wire order. The nine families are scalar, string, histogram, image, audio, tensor, TF2 image, TF2 audio and TF2 histogram. Counting happens only inside the scanners; the `iter_supported_*` helpers yield every record and do not count occurrences.
- TF2 media adds `element`, a zero-based index inside the conforming entry. A missing element returns `mismatch` (`tensorboard_events.py:3379-3409`), so it refuses like a missing occurrence.
- A duplicate insertion or deletion can retarget a recorded position. The command does not renumber locators and does not guess a new position.

### 4.1 Worked occurrence shift

A file contains two scalar records with the same tag and step:

```text
record 1: tag=loss step=1 value=0.50   -> occurrence 0
record 2: tag=loss step=1 value=0.50   -> occurrence 1
```

The manifest records `r0` at occurrence 0 and `r1` at occurrence 1, both with value `0.50`. The user rewrites the file with a third identical record in front:

```text
record 1: tag=loss step=1 value=0.50   (new duplicate)  -> occurrence 0
record 2: tag=loss step=1 value=0.50   (old record 1)   -> occurrence 1
record 3: tag=loss step=1 value=0.50   (old record 2)   -> occurrence 2
```

Both requests still resolve and both values still match, so refresh succeeds. `r0` now names a different physical record and `r1` names the record `r0` used to name. The digest changes, so the positional note warns about exactly this retarget. If the inserted record were `0.60`, `r0` would select a different number, the comparison would fail, and the command would exit 2 with no write; the user must run `result edit` first.

Counting families isolate unrelated kinds: inserting a string record at `loss` step 1 does not move scalar occurrence numbering, and inserting a plain tensor does not move TF2 histogram numbering. The tensor family is the one exception, and it is delivered behavior: `scan_tensorboard_10` counts every non-scalar numeric tensor it can finalize, including a conforming TF2 `[k,3]` `DT_DOUBLE` histogram with `k >= 1`, so that histogram takes the next `tensorboard-tensor` occurrence at the same `(tag, step)`. A scalar-shaped `[1]` tensor finalizes but is classified as a scalar and does not increment the tensor counter. The `k >= 1` condition follows from the tensor counter needing a nonempty element count: a `[0,3]` histogram is still a conforming TF2 histogram and takes a TF2 histogram occurrence, but it finalizes no tensor and therefore consumes no `tensorboard-tensor` occurrence. `tests/test_cli_tf2_histograms.py:150-171` pins the shared counting: with the histogram first, the TF2 histogram locator records occurrence 0 and the plain tensor locator records occurrence 1. The dependency is one-directional, because `scan_tf2_histograms` counts conforming histograms only, so a plain tensor never moves a TF2 histogram occurrence. Refresh inherits both directions: a tensor locator can refuse after a histogram is inserted ahead of it, and it must be renumbered with `result edit`, never guessed.

### 4.2 Worked TF2 element shift

A TF2 image entry holds elements `0` and `1`; the manifest records element `0`. If the writer prepends a different image element, recorded element `0` now names the new payload. Its digest and size differ, so the comparison refuses. If the prepended payload is byte-identical, the value matches, refresh accepts the new bytes, and the note warns that element positions are positional. A missing element at index `0` is `mismatch` and refuses.

## 5. Checker and consumers

The validator already verifies all nine kinds on 0.5 through 0.11. Relevant consumers and their obligations:

- `src/runevidence/checks/results.py:1039-1226` collects the nine TensorBoard locator kinds, builds 3-tuple requests for the seven element-less kinds (scalar, string, histogram, image, audio, tensor and TF2 histogram), builds 4-tuple requests for the two TF2 media kinds (TF2 image and TF2 audio), and selects the scanner by schema. Refresh follows the same shape.
- `src/runevidence/checks/__init__.py:126-201` already classifies schemas 0.5-0.11 and all nine locator kinds for the manifest-wide cap. Thresholds are 10,000 eligible results, 16 MiB of tag bytes and 16 MiB of selected histogram JSON (`checks/__init__.py:60-61`). Refresh calls it unchanged and refuses the whole edit when capped, before any event-file read. The cap is manifest-wide, so a large non-scalar population elsewhere can still cap a scalar refresh; that is the delivered cap rule, not a per-target refusal.
- `src/runevidence/locator_profiles.py:386-482` already renders every locator kind through `display_locator`, and deliberately omits the tag. The refresh refusal text can use it for every kind without leaking a value or a tag.
- `src/runevidence/checks/files.py:1799-1807` computes which artifacts get the "refresh the bytes" hint, for schema 0.5 and an all-`TensorboardLocator` artifact. Phase 1 widens the schema test to 0.5-0.11 and keeps the all-scalar test. Phase 2 widens the locator test to the nine handled kinds and changes the hint text at `checks/files.py:1315-1317` from "scalar locator" to "TensorBoard locator". No test pins that sentence today: `tests/test_refresh_locators.py:317-321` asserts only that validate output contains `--refresh-locators`, and `tests/test_files.py:79` pins the hash-mismatch message. Phase 1 adds exact pins for the hint text and for the gate at `:1799-1807`; section 8 lists both.
- The hint gate tests schema and locator class only; it does not test the `.tfevents` basename. A 0.5 manifest whose scalar-locator artifact path lacks that basename therefore already receives a hint pointing at a command that then refuses with `the path is not a TensorBoard event file`. This design inherits that false hint instead of tightening the gate, because tightening it would change delivered `validate` output for existing 0.5 manifests. The refresh refusal is the correct answer at that point, and section 9 item 12 pins it.
- `src/runevidence/checks/files.py:1273` already raises the snapshot cap to 128 MiB for TensorBoard targets. No change.

The manifest-wide 16 MiB text budget is an authoring budget, not a verification cap: `MAX_TEXT_BYTES` lives in the adapter (`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:128`) and `_tensorboard_cap` does not sum string values. Refresh does not re-enforce an authoring budget on an existing manifest. It does enforce the delivered per-value 64 KiB string cap through the reader.

## 6. Adapter and CLI

No adapter change. The TensorBoard adapter already authors 0.5-0.11 manifests with these locators and values. No schema, route, migration or writer change.

The command, flag, selector grammar, lock, dry-run behavior, exit codes and no-backup rule stay as delivered:

- `src/runevidence/cli.py:2543-2575` keeps the four usage messages and five print sites unchanged.
- `src/runevidence/cli.py:2563-2636` keeps the lock acquisition, the output order and the summary shapes.
- `src/runevidence/cli.py:3408-3415` is the flag help. It changes in both phases because "schema-0.5 ... scalar" becomes false in phase 1.
- A real refresh takes the existing writer lock around the plan and the save, with the stale-byte check inside `save_raw` (`src/runevidence/manifest.py:544-568`). A dry run takes no lock. Neither creates a backup, exactly as ordinary rehash.
- Exit `0` for a verified no-op or a digest/size update; exit `2` for every refusal. The stale-manifest check remains inside `save_raw`, so only a real write can detect it.

Help text by phase:

- Phase 1: "verify recorded schema-0.5 to 0.11 TensorBoard scalar locators and re-record only artifact bytes; explicit exact IDs; values must already match"
- Phase 2: "verify recorded schema-0.5 to 0.11 TensorBoard locators and re-record only artifact bytes; explicit exact IDs; values must already match"

Any `cli.py` edit rotates the current pin, and the help line at `cli.py:3408-3415` changes in both phases. Name the archived set for the route count of the CLI bytes it holds at implementation time (39 before the rescan route, 40 after): `HISTORICAL_39_ROUTE_CLI_HASH` or `HISTORICAL_40_ROUTE_CLI_HASH`. The chosen name and the `len(ROUTES)` assertion state the same number and are updated in the same commit, so a set can never be archived under one count while the assertion checks another. Naming the set for the phase instead would let a refresh rotation and a rescan rotation claim the same constant, which is how two designs collide. The superseded LF/CRLF pair is archived in that set following the file's convention: `HISTORICAL_38_ROUTE_CLI_HASH` (`:175-179`) is the previous pair, and `HISTORICAL_26_ROUTE_CLI_HASH` (`:59-171`) accumulates several dated pairs in one set. A second rotation appends its pair to the same set with a dated comment rather than inventing a second name. Each archived set must also join the disjointness union at `:251-255` and the matching assertion inside the constant test at `:298-304`, or a superseded pair could be offered as current. The grammar tuple and the route count are otherwise unchanged by this design.

Output stays one stdout text document. No JSON mode and no second report. The delivered artifact lines, notes, claims and summaries are unchanged, with exactly one added tally line, printed after the notes and claims and before the summary. The one line has two variants, one per run mode:

```text
  Checked 4 results: 3 tensorboard, 1 tensorboard-string
  Would check 4 results: 3 tensorboard, 1 tensorboard-string
```

A real run prints only the `Checked ...` form; a dry run prints only the `Would check ...` form. The phase 1 shape has the single token `tensorboard`, for example `  Checked 4 results: 4 tensorboard`. Phase 2 prints every nonzero kind present, in the fixed order `tensorboard`, `tensorboard-string`, `tensorboard-histogram`, `tensorboard-image`, `tensorboard-audio`, `tensorboard-tensor`, `tensorboard-tf2-image`, `tensorboard-tf2-audio` and `tensorboard-tf2-histogram`, using the printed locator-kind token for each. The line prints for a no-op too, after notes and claims. This is the required per-kind count; it does not replace the file counts in the summary.

## 7. Migration, refusals and fixed texts

No migration is needed. A 0.5-0.11 manifest is used as is. There is no downgrade, no rewrite of results, tags, steps, occurrences, elements or IDs. Schema 0.4 and below are refused before target lookup.

Every refusal exits 2. The stream and the line count differ by class, so the contract is per class. The fixed-line, code-free guarantee covers classes (b), (c), (d) and (e) only.

| Class | Stream | Lines | Exact form |
| --- | --- | --- | --- |
| (a) grammar failure | stderr | not fixed | argparse usage block, then `runevidence: error: <message>` |
| (a) usage failure | stdout | 1 | `ERROR: <message>`, from the four messages and five print sites at `cli.py:2551-2575` |
| (b) post-load preflight refusal | stdout | 2 | `ERROR: <message>`, then `Nothing was written.` |
| (c) result refusal (section 7.2) | stdout | 2 | `ERROR: Cannot refresh result 'R': <phrase>`, then `Nothing was written.` |
| (d) cap refusal | stdout | 2 | `ERROR: <0.11 cap sentence>`, then `Nothing was written.` |
| (e) read refusal | stdout | 2 | `ERROR: Cannot refresh event bytes for 'ID': <state or profile sentence>`, then `Nothing was written.` |
| (f) load failure | stdout | 2 per finding with a hint, 1 without, plus 1 | `ERROR <code>: <message>`, an optional `      hint: <hint>`, then `INVALID: manifest could not be checked (exit 2)` |
| (g) lock refusal | stdout | 1 | `ERROR (BUSY): ...` or `ERROR (LOCK_UNAVAILABLE): ...`, each ending `Nothing was written.` |
| (h) stale save | stdout | 2, after the plan lines | `ERROR: Manifest changed since it was loaded. Review the current manifest and retry.`, then `Nothing was written.` |

Classes (b), (c), (d) and (e) all go through `_edit_error` (`src/runevidence/cli.py:1957-1963`), which appends `\nNothing was written.` inside the same `print` call unless the message already ends with the exact capital form. Each is therefore two lines and one write, and none is one line. `tests/test_edit.py:1092-1100` pins that two-line form byte for byte; `tests/test_refresh_locators.py:98` pins that the sentence appears once. Class (a) grammar failures are argparse's own text on stderr, terminated as exit 2 by `_main` (`cli.py:3622-3625`); its usage block wraps to the terminal width, so no fixed count applies. Class (f) is `_load_or_report` (`cli.py:118-149`), which prints one `ERROR <code>: <message>` line per finding and one `      hint: <hint>` line only when the finding carries a hint, so its count follows the finding list rather than a constant. Class (g) is a single `print` of a constant that already contains the sentence (`cli.py:154-165`, `:269-278`). Class (h) is `save_raw`'s stale check (`manifest.py:566-567`) reported through `_finish_edit` (`cli.py:1966-1977`); the artifact, verified, note, claim and tally lines have already printed, so these two lines come last, with no summary line and no `Wrote` line after them. `tests/test_manifest_save_raw_cleanup.py:75` and `tests/test_directory_writer_races.py:144` pin the message, not this command's two-line form.

No refusal contains a recorded value, an event value or a tag. Classes (b) and (e) name the artifact by ID only; class (c) is the only one that also carries the artifact path and the tag-free `display_locator` form.

### 7.1 Preflight, first failure wins

| Condition | Message |
| --- | --- |
| schema outside 0.5-0.11 | `rehash cannot refresh: the manifest schema is not 0.5 through 0.11` |
| unknown exact ID | `--refresh-locators accepts only exact artifact IDs; no artifact has ID <V!r>` |
| volatile target | `rehash cannot refresh 'ID': it is volatile` |
| directory target | `rehash cannot refresh 'ID': it is a directory artifact` |
| null digest | `rehash cannot refresh 'ID': it has no recorded digest` |
| bad event path | `rehash cannot refresh 'ID': the path is not a TensorBoard event file` |
| unhandled result on the artifact | `rehash cannot refresh 'ID': the artifact reads a <label> result, which this command does not refresh` |
| no results on the artifact | `rehash cannot refresh 'ID': the artifact has no TensorBoard scalar locators` in phase 1, `... no TensorBoard locator results` in phase 2 |
| manifest over cap | `the selected TensorBoard summaries exceed the 10,000-result, 16 MiB tag or 16 MiB histogram-JSON limit; nothing was written` |

`<label>` is `_locator_kind`'s kind string for an object locator (`checks/results.py:743-765`), which returns `jsonl`, `csv-cell` or the locator kind, plus two refresh-side names: `JSON-pointer` for a string locator, where that function returns `string`, and `locator-less` for a null locator. The first unhandled result in manifest order names the label. Phase 1 treats the eight non-scalar TensorBoard kinds as unhandled; phase 2 treats only `jsonl`, `csv-cell`, `JSON-pointer` and `locator-less` as unhandled. Every row in this table is a class (b) refusal: it prints on two stdout lines, and the table gives the first line only.

The preflight order is schema, ID resolution in target order, per-artifact shape in target order, cap, then reads. The cap runs after the per-artifact shape and before any event-file read: the manifest was already read and parsed to reach this point, and `_tensorboard_cap` counts recorded locators without opening an artifact. A selected null-digest target is refused before the cap and is never counted, because the cap counts only non-volatile, non-directory artifacts with a recorded digest and a `.tfevents` basename (`checks/__init__.py:145-152`).

### 7.2 Result outcomes

Three fixed sentences carry every class (c) refusal. The value mismatch keeps the delivered scalar sentence verbatim for every kind:

```text
Cannot refresh result 'R': recorded value does not match the current locator. Record the intended value with 'runevidence result edit' first.
```

It carries no locator display and no path; the delivered sentence has neither, and this design does not add them. The wrong recorded type keeps the delivered shape and generalizes the kind:

```text
Cannot refresh result 'R': the recorded value is not a TensorBoard <kind>. Fix it with 'runevidence result edit' first.
```

Selection failures keep the delivered shape:

```text
Cannot refresh result 'R': locator <display> <phrase> in <path>.
```

`<kind>` is one of `scalar`, `string`, `histogram`, `image`, `audio`, `tensor`, `tf2 image`, `tf2 audio`, `tf2 histogram`.

Order per result is fixed and preserves delivered precedence. The selection is fetched first. When it is not `value`, the selection row applies and the helper supplies its code, and the recorded value is never examined, so a missing selection still refuses as `was not found` even when the recorded value is also the wrong class. When the selection is `value`, the recorded-type gate runs before the helper's comparison: the recorded value must be the kind's value class, `int` or `float` and not `bool` for `scalar`, `str` for `tensorboard-string`, `HistogramValue`, `ImageValue`, `AudioValue`, `TensorValue` or `Tf2HistogramValue` otherwise. A gate failure prints the type sentence, asks for `result edit`, and the helper is not called. A gate pass calls the helper for the comparison verdict and its code.

The gate is needed because the helpers cannot produce the table on their own: each helper's own type branch reports `selects an unsupported value` for scalars, strings, histograms, media and tensors, and `_check_one_tf2_histogram` reports `result_value_mismatch` for a wrong class, so a reused helper would print the mismatch sentence for a TF2 histogram whose recorded value is a scalar, such as the string `wrong` or a number. A bucket list is not a loadable `Result11` value, so it cannot be the wrong-class vector.

| Stage | Condition | Code in validate | Refresh phrase |
| --- | --- | --- | --- |
| helper | selection is `mismatch` (or `missing` for TF2 histogram) | `locator_mismatch` | `was not found` |
| helper | selection is `unsupported_scalar` (or `unsupported_encoding`) | `locator_unsupported_value` | `selects an unsupported <kind> encoding` |
| helper | selection is any other non-`value` | `locator_unsupported_value` | `selects an unsupported value` |
| gate | selection is `value` and the recorded value is not the kind's class | `locator_unsupported_value`, or `result_value_mismatch` for TF2 histogram (item 16) | `the recorded value is not a TensorBoard <kind>` |
| helper | selection is `value`, the gate passes, the comparison passes | none | accepted, no text |
| helper | selection is `value`, the gate passes, the comparison fails | `result_value_mismatch` | `recorded value does not match the current locator` |

Every row is reachable. The gate row fires on a wrong class for all nine kinds, including the TF2 histogram case above. `locator_unsupported_value` is produced by three different rows, so the phrase, not the code, distinguishes them: the gate says the recorded value is wrong, the encoding row says the selected entry fails that kind's encoding ladder, and the third row says the key holds only another kind or an unfinalizable record. The helpers' internal type branches become unreachable behind the gate, and so does their defensive `selection.value is None` guard, which no delivered scanner produces; both stay unchanged and refresh relies on the gate, not on them. For strings, the encoding row reads `string encoding`, where the validator says `scalar encoding` (`checks/results.py:596-605`); the validator text is not edited. The encoding phrases are `scalar`, `string`, `histogram`, `image`, `audio`, `tensor`, `tf2 image`, `tf2 audio` and `tf2 histogram` plus ` encoding`.

TF2 histogram selection uses string outcomes: `missing` maps to `was not found`, `unsupported_encoding` maps to `selects an unsupported tf2 histogram encoding`, and every other non-`value` maps to `selects an unsupported value` (`tensorboard_events.py:3673-3742`).

### 7.3 Positional note

Phase 1 keeps the delivered note verbatim for every digest change:

```text
<id>: accepted new event bytes; recorded scalar locators are positional, so a duplicate insertion or deletion can retarget an occurrence even when its value is unchanged
```

Phase 2 replaces it with exactly this line:

```text
<id>: accepted new event bytes; recorded TensorBoard locators are positional within their counting family, so a duplicate insertion or deletion can retarget an occurrence or a TF2 media element even when its value is unchanged
```

This is a deliberate output text change on the success path; tests that pin the old sentence update with the phase.

### 7.4 Write discipline

- Read each selected artifact once through `_read_snapshot_parts` with `cap=TENSORBOARD_MAX_FILE_BYTES` and `tensorboard_raised=True` (`edit.py:510-515`), and release the snapshot before the next artifact.
- Build requests from the locator: tag UTF-8 bytes, step, occurrence, and element only for TF2 media.
- Require every request to resolve to `value`; require every comparison to pass; then stage `sha256` and `size_bytes`.
- Refuse the whole edit on the first failure. Nothing is written and no partial file change remains, including when an earlier artifact succeeded in memory and a later one fails.
- A retarget that still resolves to an equal value is accepted with the positional note. A shift that no longer resolves, or resolves to a different value, refuses.
- The 128 MiB reader sizes from the open descriptor, hashes the whole file to EOF and keeps no snapshot above the cap (`checks/files.py:1518-1577`), so an oversized artifact still costs a full read and hash before the over-cap refusal.

### 7.5 Delivered texts this design changes

| Text | Where | Change | Phase |
| --- | --- | --- | --- |
| `rehash cannot refresh: the manifest is not schema 0.5` | `edit.py:463` | becomes `... the manifest schema is not 0.5 through 0.11` | 1 |
| `the artifact mixes locator styles` | `edit.py:495` | becomes the per-result unhandled sentence with its `<label>` | 1 |
| `the artifact has no TensorBoard scalar locators` | `edit.py:497` | unchanged in phase 1; `no TensorBoard locator results` in phase 2 | 2 |
| `TENSORBOARD_CAP_MESSAGE` | `edit.py:501` | becomes `TENSORBOARD_CAP_MESSAGE_11` | 1 |
| flag help `verify recorded schema-0.5 TensorBoard scalar locators ...` | `cli.py:3411-3414` | becomes the phase's help line | 1 and 2 |
| `recorded scalar locators are positional ...` | `edit.py:570-574` | becomes the counting-family note | 2 |
| hint `If every recorded scalar locator still matches ...` | `checks/files.py:1315-1317` | becomes `TensorBoard locator` | 2 |

The value mismatch sentence, the type sentence's scalar form, the selection sentence, all eight snapshot state sentences, `TENSORBOARD_PROFILE_HINT`, the four usage messages and their five print sites, the BUSY and LOCK lines, the stale-save sentence, the artifact and summary lines, and the phase 1 positional note are carried unchanged.

## 8. Per-module admission checklist

- `src/runevidence/edit.py`: widen the schema gate to 0.5-0.11; replace the all-`TensorboardLocator` test with the phase's handled set plus the unhandled-result label and the phase's empty-result text; add the schema-keyed scanner dispatch from section 3.1 and the recorded-type gate from section 7.2; keep the delivered scalar comparison and the mismatch sentence; add kind counts to `RehashPlan`; stage only digest and size.
- `src/runevidence/cli.py`: change the flag help, keep the usage preflight, print the per-kind tally line, keep exit codes. No route change.
- `src/runevidence/checks/files.py`: widen `refreshable_ids` to 0.5-0.11 and to the phase's handled kinds; update the hint wording in phase 2; leave the basename gap from section 5 as is.
- `src/runevidence/tensorboard_events.py`: no change. Reuse `scan_scalars`, `scan_tensorboard_06` through `scan_tensorboard_10`, and `scan_tf2_histograms`.
- `src/runevidence/checks/results.py`: no change. Reuse the delivered per-kind check helpers and codes; the type gate lives in `edit.py`.
- `src/runevidence/checks/__init__.py`: no change. `_tensorboard_cap` already covers 0.5-0.11 and all nine kinds.
- `src/runevidence/locator_profiles.py`: no change. `display_locator` already renders every kind and omits the tag.
- `src/runevidence/models.py`: no change. No schema, locator or value model is added.
- `tests/test_refresh_locators.py`: add the vectors in section 9; keep the scalar mismatch pin at `:97`; change `:133` from `mixes locator styles` to the `reads a JSON-pointer result` sentence; change `:136-139` from a 0.6 manifest to a 0.4 manifest asserting `is not 0.5 through 0.11`. `make_root` always writes a `tensorboard` result, which a 0.4 manifest rejects at load, so give `make_root` a `results` parameter that replaces the default scalar list while leaving the artifact and `e.tfevents` as they are, and call the test as `make_root(tmp_path, schema="0.4", results=[])`; `validate_manifest` then accepts the document, and a 0.4-valid `jsonl`, `csv-cell` or JSON-pointer string result is the alternative. The empty list is never inspected: the schema gate (`edit.py:462-463`) runs before target lookup and before the per-artifact no-results check, so the same `is not 0.5 through 0.11` refusal is what the test sees. Change the cap assertion at `:205` in the test at `:184-206` to the 0.11 sentence with two printed lines; add exact pins for the validate refresh hint and for the `refreshable` gate.
- `tests/test_experimental_cli_parser_contract.py`: rotate `CLI_HASH` once per shipping phase, archive each superseded pair in the `HISTORICAL_<N>_ROUTE_CLI_HASH` set for the count it holds, register that set in both disjointness checks, keep the grammar tuple.
- `README.md`: update the refresh and structured-locator paragraphs (268-280) and the command table row (359).
- `docs/schema-0.5-tensorboard.md:313`, `docs/tensorboard-guide.md:138`, `docs/authoring-files.md:143`: state the 0.5-0.11 scope and the phase's kinds. `docs/schema-0.6-tensorboard-strings.md:63-64` and `docs/schema-0.7-tensorboard-histograms.md:49` currently say rehash keeps the object-locator rule; revise them. Add a refresh paragraph to the 0.8, 0.9, 0.10 and 0.11 pages. Keep `docs/tensorboard-refresh-rfc.md` frozen with one dated status note pointing here.
- `docs/qualification.md:48-51`: split the single refresh bullet into a phase 1 bullet naming the 0.5-0.11 scalar scope and the schema-keyed scanner, and a phase 2 bullet naming the nine kinds.
- `packages/runevidence-tensorboard`: no change.

## 9. Verification plan

1. Phase 1: a 0.6 manifest with a scalar target and a string result on another artifact refreshes, updates only digest and size, preserves values, and passes `validate --strict`.
2. Phase 1: a 0.6 target that also has a string result refuses with the `tensorboard-string` label, two stdout lines, and a byte-identical manifest.
3. Phase 1 scanner parity: a 0.9 file whose losing tensor has a shape dim whose size is encoded as a length-delimited field instead of a varint refuses on two stdout lines with `TENSORBOARD_PROFILE_HINT`, while the same bytes through `scan_scalars` are accepted. The 0.9 parser decodes the losing tensor for its digest, so it refuses; the 0.5 parser never scans a tensor that does not win its oneof. The same bytes at 0.6-0.8 are accepted too, because those scanners keep the 0.5 parser's lazy handling and a scalar-only request set accepts exactly what `scan_scalars` accepts there. Spy the scanner call and assert the schema's scanner ran, with one read.
4. Phase 2: one success vector per kind, each with an appended record on the same artifact, asserting only digest and size change and an exact per-kind tally line.
5. Phase 2: one value-change vector per kind. Each exits 2, writes nothing, prints the mismatch sentence with no path and no locator display, and succeeds after `result edit`.
6. Phase 2: one wrong-class vector per kind, asserting the type sentence and the `result edit` guidance: a bool scalar, a string recorded for a histogram locator, and a string or number scalar recorded for a `tensorboard-tf2-histogram` locator. A 0.11 result with a scalar value and a TF2 histogram locator loads, because the value-to-locator check runs only for object values; a bare bucket list does not. One precedence vector: a wrong-class value whose selection is missing still refuses as `was not found`, as delivered.
7. Mixed styles: `jsonl`, `csv-cell`, `JSON-pointer` and locator-less results on the target refuse in both phases with their label; the same results on an unrelated artifact do not block.
8. Occurrence shift with equal values succeeds and prints the phase's exact positional note. Occurrence past the end refuses as `was not found`.
9. TF2 element: a missing element refuses; a prepended identical element succeeds with the note; a prepended different element refuses.
10. Counting families: a string inserted at the same `(tag, step)` does not move scalar numbering, and a plain tensor does not move TF2 histogram numbering. The tensor exception is pinned: a conforming TF2 histogram inserted before a tensor moves that tensor's occurrence, and the stale locator refuses unless renumbered.
11. Cap: 10,001 eligible results, one byte over 16 MiB of tag bytes, and one byte over 16 MiB of histogram JSON each refuse before an event-file read with the exact unified cap text on two stdout lines. A selected null-digest target is refused first.
12. Snapshot states: `missing`, `unreadable`, `changed`, `symlinked-parent`, `refused-path`, `refused-alias`, `escapes-root`, `over-cap` and a malformed `EventFileError` refuse on the class (e) two-line form. `TENSORBOARD_PROFILE_HINT` is reused verbatim, and the inherited false hint for a non-event path is asserted as it stands.
13. Read spy: one `_read_snapshot_parts` call per artifact, no `sha256_file` and no second file read. For 0.11 phase 2, spy both scanner calls and assert they received the same snapshot bytes and that the second ran once; for 0.11 phase 1, assert the TF2 histogram scanner was called with an empty request list and made no pass.
14. Two selected artifacts, the second fails: the manifest is byte-identical, no temp file remains, and the first artifact is not written.
15. Dry run: same reads, same plan and tally, no lock, no write. A no-op prints the delivered verified summary and the tally.
16. Validate parity, scoped: for each kind, one mutation that validate reports as `result-value-mismatch` and one as `locator-mismatch`; refresh maps each to the same refusal class and to its own fixed sentence, `recorded value does not match the current locator` for the value row and `was not found` for the locator row, never validate's finding message, and asserts the helper code matches section 7.2. The type gate is refresh-only, and the test records the one divergence: validate reports `locator_unsupported_value` for a wrong class on every kind except TF2 histogram, where `_check_one_tf2_histogram` (696-740) reports `result_value_mismatch`. Validate output is asserted unchanged, and refresh never prints a finding code.
17. 0.5 regression: the delivered success, mismatch, volatile, directory, null-digest, selector, cap, snapshot and note vectors still pass, with only the new tally line and the section 7.5 texts updated. The pinned positions are fixed: `tests/test_refresh_locators.py:97` (scalar mismatch) stays, `:133` asserts the `reads a JSON-pointer result` sentence instead of `mixes locator styles`, `:136-139` becomes a 0.4 manifest built with `make_root(..., schema="0.4", results=[])` asserting `is not 0.5 through 0.11`, and `:205` inside the test at `:184-206` asserts the 0.11 cap sentence on two lines. `:297-300` stays, because the bool scalar type sentence is unchanged.
18. Docs contract, LF/CRLF pin rotation, full suites on 3.12 and 3.10 with pydantic 2.6, and the installed-wheel smoke.

## 10. Decisions

1. **Same flag, admission requested.** The design asks for two relaxations on the existing `--refresh-locators` flag: the accepted schema range widens from 0.5 to 0.5-0.11, and the handled kinds widen from the one scalar class to the delivery phase's set. The delivered gate at `src/runevidence/edit.py:462-463` refuses these inputs today, so no existing success changes meaning once the relaxation is admitted. A new flag such as `--refresh-tensorboard` is not needed: it would duplicate the command shape, the lock, the snapshot and the all-or-nothing write, split the documentation, and add no safety, because the safety properties are value verification and a fixed handled set, not the flag name.
2. **One gate, two phases.** The schema gate accepts 0.5-0.11 once. Phase 1 ships scalar-only; phase 2 adds the remaining eight kinds. Each phase is independently shippable and keeps its help, docs and tests consistent.
3. **One handled set, version-independent.** Phase 2's handled set is the nine TensorBoard locator classes for every schema. The manifest model's per-version allow-list remains the authority on what can appear.
4. **Per-artifact all-or-nothing.** A selected artifact is refreshable only when every result that names it is handled by the phase. A jsonl, csv-cell, pointer or locator-less result on the target blocks the artifact, because accepting the bytes would leave that value unverified. Results on other artifacts do not block.
5. **Exact non-scalar comparison.** Scalars keep the delivered tolerance comparator. Strings, histograms, media, tensors and TF2 histograms use exact whole-object equality, matching `validate`. No tolerance is added to a digest, bucket count or string.
6. **Positions are never renumbered.** A retarget with an equal value is accepted with the positional note, as delivered. A resolution failure or a changed value refuses. TF2 elements follow the same rule with the element coordinate, and the tensor family's shared counting with TF2 histograms is documented rather than changed.
7. **Reuse, with an explicit type gate.** Phase 2 calls the delivered scanners, and calls the delivered per-kind check helpers for selection and comparison verdicts and their codes. The recorded-type gate runs on a resolved selection, before the helper's comparison, so the type row exists at all; the helpers' own type branches are then unreachable and stay unedited.
8. **Scanner selection is the validator's.** Refresh dispatches on manifest schema, not on the request set, including in phase 1 where only scalars are refreshed. The 0.5 parser is loose about the tensors it does not select, and using it for a 0.9 or later manifest would let refresh write bytes that `validate` refuses, because those parsers decode every tensor for its digest. 0.6 through 0.8 share the 0.5 parser's lazy handling, so a scalar-only request set accepts the same bytes there; dispatch still follows the validator's ladder at every version, and the strictness difference becomes load-bearing at 0.9. The cost is one read, one parser generation and, for 0.11 phase 2, two passes over the same bytes.
9. **One cap text, from phase 1.** The delivered refusal text is `TENSORBOARD_CAP_MESSAGE` (`src/runevidence/checks/results.py:94-97`), "the manifest exceeds the tensorboard verification limit (10,000 entries or 16 MiB of tag metadata); no TensorBoard scalar was read", raised at `src/runevidence/edit.py:501`. Phase 1 replaces it with `TENSORBOARD_CAP_MESSAGE_11` (`results.py:86-89`) because phase 1 already accepts manifests whose cap counts histogram JSON, so the scalar-only wording is false. Phase 1 changes the text; phase 2 does not change it again. The test that must change is `test_cap_is_checked_before_reads` (`tests/test_refresh_locators.py:184-206`), which asserts the substring `tensorboard verification limit` at `:205` and must assert the 0.11 sentence and two printed lines. Validate keeps its per-schema texts (`results.py:871-887`) and their pins (`tests/test_locator_tensorboard.py:67`, `:552`, `:569`, `:618`, `:650`, `:667`) unchanged, because the shared constants are not edited. The printed form stays two lines: the 0.11 clause ends with lowercase "nothing was written" and no period, so the delivered suffix test does not recognize it and appends its own line. The design accepts that redundancy rather than editing validate's message.
10. **No migration, no backup, no new writer.** The manifest rewrite is the existing validated `save_raw` path with no backup, exactly as delivered.

## 11. Non-goals

- No schema change, new locator kind, new value kind or migration.
- No automatic result-value rewrite. `result edit` remains the only way to record an intended change.
- No `jsonl`, `csv-cell`, JSON-pointer, locator-less, directory or volatile refresh.
- No `--all`, selector expansion or implicit target discovery.
- No occurrence or element renumbering, no inferred new locator, and no change to the tensor family's shared counting.
- No new reader, no second file read, no new parser generation, no new adapter.
- No backup, journal or rollback beyond the delivered atomic manifest save.
- No SQLite, authority or package changes.
