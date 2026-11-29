# TensorBoard 0.6+ locator byte refresh, RFC v2

Status: design draft for review. Nothing here is authorized. The wider schema range and the added locator kinds are a request to the review panel; until the panel records that admission, `plan_refresh` keeps its 0.5 gate and the delivered command is unchanged. No schema change, no new value kind, no new reader.

## 0. Changes in this version

v2 is the pre-freeze correction pass. It states decision 1 as a request to the panel rather than an admission, replaces the blanket one-line refusal claim with the exact line count and stream per refusal class, names the delivered cap text and the constant that pins it, names the tests that pin the current refresh hint, and states the CLI pin rotation per phase. Scope, value matrix and phases are unchanged from v1.

The relaxation is requested, not held: the design asks the panel to admit a wider accepted schema range (0.5-0.11) and a wider handled-kind set on the existing flag. No sentence here may be read as an authorization. This version supersedes the schema-0.5 scalar scope of `docs/tensorboard-refresh-rfc.md` v0.6 for manifests at 0.6 and above, and keeps the delivered 0.5 behavior.

The design is one command and one flag, relaxed in two implementation phases. Phase 1 extends the schema gate to 0.6 through 0.11 and refreshes scalar `tensorboard` locators on 0.5 through 0.11. Phase 2 adds the eight remaining TensorBoard locator kinds. Both phases share one schema gate, one preflight shape, one snapshot rule and one all-or-nothing write.

## 1. Problem and scope

`rehash --refresh-locators` re-reads recorded TensorBoard scalar locators from the current event bytes, requires every recorded value to match, and rewrites only the artifact `sha256` and `size_bytes` (`src/runevidence/edit.py:454-599`). It is the escape hatch when a training log grows or is rebuilt and the user does not want to rebuild the manifest by hand.

The command is gated on schema 0.5 at `src/runevidence/edit.py:462-463`, before it inspects targets or results. That gate is now too narrow. A 0.6 manifest may legally carry scalar and string locators, 0.7 adds histograms, 0.8 images and audio, 0.9 numeric tensors, 0.10 TF2 image and audio elements, and 0.11 TF2 `[k,3]` histograms (`src/runevidence/models.py:2302-2477`). A manifest at 0.11 may mix all nine kinds on one event artifact. Today such a manifest is refused as a whole even when the selected artifact is all scalars.

This RFC keeps the same bounded command shape:

```text
runevidence rehash PATH ARTIFACT --refresh-locators [--dry-run]
```

Scope:

- Schemas 0.5 through 0.11 only. 0.4 and below keep the refusal.
- Explicit exact artifact IDs only. No `--all`, no selectors, no directory or volatile refresh, as delivered.
- Values are verified, never written. An intentional change is recorded with `result edit` first.
- Only artifact `sha256` and `size_bytes` may change, from one protected snapshot per artifact, after every selected value matches.
- Phase 1 handles `tensorboard` only. Phase 2 handles `tensorboard`, `tensorboard-string`, `tensorboard-histogram`, `tensorboard-image`, `tensorboard-audio`, `tensorboard-tensor`, `tensorboard-tf2-image`, `tensorboard-tf2-audio` and `tensorboard-tf2-histogram`.

The whole-manifest kind mix is irrelevant. Only the result set on a selected artifact decides whether that artifact is refreshable. A non-scalar result on another artifact does not block a scalar refresh, and this is the practical change from the 0.5-only gate.

## 2. Value and kind matrix

The model allow-lists are cumulative, so a schema admits every kind listed at or below its row. A 0.6 manifest cannot carry a histogram locator, and a 0.10 manifest cannot carry a TF2 histogram locator, even though phase 2 handles all nine kinds.

| Schema | Locator kind added | Recorded value | Phase |
| --- | --- | --- | --- |
| 0.5 | `tensorboard` | scalar (`bool`, number, string or null) | 1 |
| 0.6 | `tensorboard-string` | JSON string | 2 |
| 0.7 | `tensorboard-histogram` | `HistogramValue` object | 2 |
| 0.8 | `tensorboard-image`, `tensorboard-audio` | `ImageValue`, `AudioValue` | 2 |
| 0.9 | `tensorboard-tensor` | `TensorValue` | 2 |
| 0.10 | `tensorboard-tf2-image`, `tensorboard-tf2-audio` | `ImageValue`, `AudioValue` per element | 2 |
| 0.11 | `tensorboard-tf2-histogram` | `Tf2HistogramValue` | 2 |

Locator shapes are fixed by `src/runevidence/models.py`: scalar at 819, string at 878, histogram at 1121, image at 1163, audio at 1205, tensor at 1247, TF2 histogram at 1289, shared TF2 media at 1331, TF2 image at 1377 and TF2 audio at 1385. Every locator has a required `tag`, signed 64-bit `step` and zero-based `occurrence`; TF2 media additionally requires `element` in `0..63` (`src/runevidence/models.py:1355-1366`). The tag is exact, at most 4,096 code points and 4,096 UTF-8 bytes, and a lone surrogate is rejected at load. Occurrence is at most `2**31 - 1` (`models.py:73-74`).

Phase 1's handled set is one class. Phase 2's handled set is nine classes. The schema versions do not need a second per-version handled set: the manifest model already refuses a locator kind its declared schema does not admit.

## 3. Reader profile per kind

No new reader is added. Phase 2 reuses the delivered scanners in `src/runevidence/tensorboard_events.py`, selected by manifest schema exactly as the validator selects them at `src/runevidence/checks/results.py:1151-1226`.

| Locator | Record and scanner | Compared fields | Identity and position | Caps | Outcomes |
| --- | --- | --- | --- | --- | --- |
| `tensorboard` | `ScalarRecord` (166), `scan_scalars` (867) | `compare_tensorboard`, float32 `1e-6`, float64 `1e-9`, `abs_tol 1e-12`, NaN equals NaN | `(tag, step, occurrence)`; occurrence among supported scalars | 128 MiB file, 16 MiB summary region, 4,096-byte tag | `value`, `mismatch`, `unsupported_scalar`, `unsupported_value` |
| `tensorboard-string` | `StringRecord` (946), `scan_tensorboard_06` (1032) and later | exact decoded UTF-8 text | `(tag, step, occurrence)`; occurrence among conforming strings | 64 KiB per value (`MAX_STRING_VALUE_BYTES`, 938) | same four |
| `tensorboard-histogram` | `HistogramRecord` (1405), `scan_tensorboard_07` (1458) and later | exact eight-key dict: `kind`, `min`, `max`, `num`, `sum`, `sum_squares`, `bucket_limit`, `bucket` | `(tag, step, occurrence)`; occurrence among conforming histograms | 1,024 buckets (`MAX_HISTOGRAM_BUCKETS`, 1145); 16 MiB merged summary | same four |
| `tensorboard-image` | `ImageRecord` (2029), `scan_tensorboard_08` (2102) and later | exact dict: `kind`, `media_type`, `sha256`, `size_bytes`, `width`, `height` | `(tag, step, occurrence)`; occurrence among conforming images | encoded payload 1..16 MiB (`MAX_MEDIA_VALUE_BYTES`, 1588); IHDR 1..65,535 | same four |
| `tensorboard-audio` | `AudioRecord` (2036), `scan_tensorboard_08` (2102) and later | exact dict: `kind`, `media_type`, `sha256`, `size_bytes` | `(tag, step, occurrence)`; occurrence among conforming audio entries | encoded payload 1..16 MiB | same four |
| `tensorboard-tensor` | `TensorRecord` (2704), `scan_tensorboard_09` (2747) and later | exact dict: `kind`, `dtype`, `shape`, `element_count`, `sha256` | `(tag, step, occurrence)`; occurrence among conforming tensors | at most 1,000,000 elements, rank 1..8 (`2209-2210`) | same four |
| `tensorboard-tf2-image` | `Tf2MediaRecord` (2907), `scan_tensorboard_10` (3411) | exact `ImageValue` dict for the selected element | `(tag, step, occurrence, element)`; occurrence among conforming entries, element `0..63` | 64 elements per entry (`2884`); 16 MiB per payload | same four |
| `tensorboard-tf2-audio` | `Tf2MediaRecord` (2907), `scan_tensorboard_10` (3411) | exact `AudioValue` dict for the selected element | `(tag, step, occurrence, element)`; occurrence plus element `0..63` | 64 elements per entry; 16 MiB per payload | same four |
| `tensorboard-tf2-histogram` | `Tf2HistogramRecord` (3589), `scan_tf2_histograms` (3673) | exact `kind` plus bucket list `{left, right, count}` | `(tag, step, occurrence)`; occurrence among recorded conforming histograms | 1,024 buckets (`3585`) | `value`, `missing`, `unsupported_encoding`, else unsupported value |

The scalar comparator is unchanged (`src/runevidence/locator_profiles.py:343-383`). The eight non-scalar kinds use whole-object equality, not a field-by-field tolerance:

- string: the reader validates UTF-8 and bounds, so `recorded == selection.value.decode("utf-8")` is exact.
- histogram: the reader rejects non-finite numbers, negative counts, unequal array lengths and non-increasing limits, and normalizes signed zero (`tensorboard_events.py:1168-1190`). The recorded `HistogramValue` forbids extra keys and normalizes signed zero too (`models.py:925-977`), so exact dict equality is total and matches `checks/results.py:684-694`.
- image, audio, tensor and TF2 media: the recorded value is a digest reference, so exact dict equality covers digest, size, media type, width, height, shape and element count in one comparison. Extra keys are impossible because the value models set `extra="forbid"`.
- TF2 histogram: compare the recorded `Tf2HistogramValue.model_dump(mode="json")` with `{"kind": "tf2-histogram", "buckets": list(selection.value)}`, as `checks/results.py:730-737` does. Signed zero compares equal under Python numeric equality, the same as the checker.

All non-scalar comparisons are the ones the validator already applies through `_check_one_tensorboard_string` (579), `_check_one_tensorboard_histogram` (644), `_check_one_tensorboard_media` (377) and `_check_one_tf2_histogram` (696) in `src/runevidence/checks/results.py`. The implementation calls those helpers rather than restating the rules, so `validate` and refresh cannot drift. Refresh maps their finding code to its own fixed text and never prints the finding message verbatim.

### 3.1 Selection passes

Schemas 0.5 through 0.10 use one combined scan: 0.5 `scan_scalars`, 0.6 `scan_tensorboard_06`, 0.7 `scan_tensorboard_07`, 0.8 `scan_tensorboard_08`, 0.9 `scan_tensorboard_09`, 0.10 `scan_tensorboard_10`. Schema 0.11 uses `scan_tensorboard_10` for the first eight kinds and then `scan_tf2_histograms` for the ninth. This is at most two in-memory traversals of the same snapshot (one side returns early when it has no requests), exactly what the validator does at `checks/results.py:1223-1226`. There is still one file read, one digest, one size and one strict-profile parse. No second parser and no second file read are introduced. Each scanner keeps O(1) state per requested key and retains only the requested values, so the refresh adds no unbounded buffer. A combined 0.11 scanner is a possible future cleanup, not part of this design.

## 4. Identity and ordering

The snapshot digest and size are the new artifact identity. Nothing else about the artifact changes. The only possible manifest edits are `artifacts[*].sha256` and `artifacts[*].size_bytes`, staged after every selected artifact and every value passes, then validated with `validate_manifest(raw)` (`edit.py:577-598`).

Ordering rules:

- Artifacts are preflighted in target argument order; the first failing artifact refuses. Results on an artifact are checked in manifest order; the first failing result refuses.
- Occurrence is per artifact, per locator kind, per exact `(tag, step)`, in wire order. Counting happens only inside the scanners; the `iter_supported_*` helpers yield every record and do not count occurrences.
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

Per-kind counting isolates unrelated kinds: inserting a string record at `loss` step 1 does not change scalar occurrence numbering, and inserting a scalar does not change string, histogram or media occurrences. Only a record of the same kind at the same `(tag, step)` moves positions.

### 4.2 Worked TF2 element shift

A TF2 image entry holds elements `0` and `1`; the manifest records element `0`. If the writer prepends a different image element, recorded element `0` now names the new payload. Its digest and size differ, so the comparison refuses. If the prepended payload is byte-identical, the value matches, refresh accepts the new bytes, and the note warns that element positions are positional. A missing element at index `0` is `mismatch` and refuses.

## 5. Checker and consumers

The validator already verifies all nine kinds on 0.5 through 0.11. Relevant consumers and their obligations:

- `src/runevidence/checks/results.py:1039-1226` collects the nine TensorBoard locator kinds, builds 3-tuple requests for the first seven and 4-tuple requests for TF2 media, and selects the scanner by schema. Refresh follows the same shape.
- `src/runevidence/checks/__init__.py:126-201` already classifies schemas 0.5-0.11 and all nine locator kinds for the manifest-wide cap. Thresholds are 10,000 eligible results, 16 MiB of tag bytes and 16 MiB of selected histogram JSON (`checks/__init__.py:60-61`). Refresh calls it unchanged and refuses the whole edit when capped, before any file read. The cap is manifest-wide, so a large non-scalar population elsewhere can still cap a scalar refresh; that is the delivered cap rule, not a per-target refusal.
- `src/runevidence/locator_profiles.py:386-482` already renders every locator kind through `display_locator`, and deliberately omits the tag. The refresh refusal text can use it for every kind without leaking a value or a tag.
- `src/runevidence/checks/files.py:1799-1807` computes which artifacts get the "refresh the bytes" hint, but only for schema 0.5 and only for an all-`TensorboardLocator` artifact. Phase 1 widens the schema test to 0.5-0.11 and keeps the all-scalar test. Phase 2 widens the locator test to the nine handled kinds and changes the hint text at `checks/files.py:1315-1317` from "scalar locator" to "TensorBoard locator". No test pins that sentence today: `tests/test_refresh_locators.py:317` (`test_validate_points_to_refresh_for_a_changed_scalar`) asserts only that the validate output contains `--refresh-locators`, and `tests/test_files.py:79` pins the hash-mismatch message, not the hint. Phase 1 adds an exact pin for the hint text and for the `refreshable` gate at `:1799-1807`; section 8 lists both.
- `src/runevidence/checks/files.py:1273` already raises the snapshot cap to 128 MiB for TensorBoard targets. No change.

The manifest-wide 16 MiB text budget is an authoring budget, not a verification cap: `MAX_TEXT_BYTES` lives in the adapter (`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:128`) and `_tensorboard_cap` does not sum string values. Refresh does not re-enforce an authoring budget on an existing manifest. It does enforce the delivered per-value 64 KiB string cap through the reader.

## 6. Adapter and CLI

No adapter change. The TensorBoard adapter already authors 0.5-0.11 manifests with these locators and values. No schema, route, migration or writer change.

The command, flag, selector grammar, lock, dry-run behavior, exit codes and no-backup rule stay as delivered:

- `src/runevidence/cli.py:2543-2586` keeps the four usage failures unchanged.
- `src/runevidence/cli.py:2588-2642` keeps the output order and summary shapes.
- `src/runevidence/cli.py:3408-3415` is the flag help. It changes in both phases because "schema-0.5 ... scalar" becomes false in phase 1.
- A real refresh takes the existing writer lock around the plan and the save, with the stale-byte check inside `save_raw` (`src/runevidence/manifest.py:544`). A dry run takes no lock. Neither creates a backup, exactly as ordinary rehash.
- Exit `0` for a verified no-op or a digest/size update; exit `2` for every refusal. The stale-manifest check remains inside `save_raw`, so only a real write can detect it.

Help text by phase:

- Phase 1: "verify recorded schema-0.5 to 0.11 TensorBoard scalar locators and re-record only artifact bytes; explicit exact IDs; values must already match"
- Phase 2: "verify recorded schema-0.5 to 0.11 TensorBoard locators and re-record only artifact bytes; explicit exact IDs; values must already match"

Any `cli.py` edit rotates the current pin, and the help line at `cli.py:3408-3415` changes in both phases. Phase 1 rotates `CLI_HASH` at `tests/test_experimental_cli_parser_contract.py:217-221`; phase 2 rotates it again when it changes that help line; if both phases ship in one release the help changes once and only one rotation is visible. The superseded LF/CRLF pair is archived under a new dated `HISTORICAL_*_CLI_HASH` frozenset, following the convention already in that file: `HISTORICAL_38_ROUTE_CLI_HASH` (`:175-179`) is the previous pair, and `HISTORICAL_26_ROUTE_CLI_HASH` (`:59-171`) accumulates several dated pairs in one set. The route count does not change, so the new constant is `HISTORICAL_39_ROUTE_CLI_HASH`; a second rotation appends its pair to the same set with a dated comment rather than inventing a second name. Each archived set must also join the disjointness union at `:251-255` and the constant test at `:299-304`, or a superseded pair could be offered as current. `ROUTES` stays at 39 entries and the grammar tuple is unchanged.

Output stays one stdout text document. No JSON mode and no second report. The delivered artifact lines, notes, claims and summaries are unchanged, with one added tally line before the summary:

```text
  Checked 4 results: 3 tensorboard, 1 tensorboard-string
  Would check 4 results: 3 tensorboard, 1 tensorboard-string
```

Only nonzero kinds appear, in the fixed order scalar, string, histogram, image, audio, tensor, TF2 image, TF2 audio, TF2 histogram. The line prints for a no-op too, after notes and claims. This is the required per-kind count; it does not replace the file counts in the summary.

## 7. Migration, refusals and fixed texts

No migration is needed. A 0.5-0.11 manifest is used as is. There is no downgrade, no rewrite of results, tags, steps, occurrences, elements or IDs. Schema 0.4 and below are refused before target lookup.

Every refusal exits 2 and writes to stdout, never stderr. The line count is not uniform, so the contract is stated per class:

| Refusal class | Lines | Exact form |
| --- | --- | --- |
| usage failure | 1 | `ERROR: <message>`, from the four messages and five `print` sites at `cli.py:2551-2574` |
| post-load preflight refusal | 2 | `ERROR: <message>`, then `Nothing was written.` |
| result refusal (section 7.2) | 2 | `ERROR: Cannot refresh result 'R': <phrase>`, then `Nothing was written.` |
| cap refusal | 2 | `ERROR: <0.11 cap sentence>`, then `Nothing was written.` |

Classes (b), (c) and (d) all go through `_edit_error` (`src/runevidence/cli.py:1957-1963`), which appends `\nNothing was written.` inside the same `print` call unless the message already ends with the exact capital form. Each is therefore two lines and one write, and none is one line. `tests/test_edit.py:1092-1100` pins that two-line form byte for byte; `tests/test_refresh_locators.py:98` pins that the sentence appears once. No refusal contains a recorded value, an event value or a tag. The artifact path and the tag-free `display_locator` form are the only location data.

### 7.1 Preflight, first failure wins

| Condition | Message |
| --- | --- |
| schema outside 0.5-0.11 | `rehash cannot refresh: the manifest schema is not 0.5 through 0.11` |
| unknown exact ID | `--refresh-locators accepts only exact artifact IDs; no artifact has ID <V!r>` |
| volatile target | `rehash cannot refresh 'ID': it is volatile` |
| directory target | `rehash cannot refresh 'ID': it is a directory artifact` |
| null digest | `rehash cannot refresh 'ID': it has no recorded digest` |
| bad event path | `rehash cannot refresh 'ID': the path is not a TensorBoard event file` |
| no results on the artifact | `rehash cannot refresh 'ID': the artifact has no TensorBoard locator results` |
| unhandled result on the artifact | `rehash cannot refresh 'ID': the artifact reads a <label> result, which this command does not refresh` |
| manifest over cap | `the selected TensorBoard summaries exceed the 10,000-result, 16 MiB tag or 16 MiB histogram-JSON limit; nothing was written` |

`<label>` is exactly one of `jsonl`, `csv-cell`, `JSON-pointer`, `locator-less`, or the locator kind string. The first unhandled result in manifest order names the label. Phase 1 treats the eight non-scalar TensorBoard kinds as unhandled; phase 2 treats only `jsonl`, `csv-cell`, `JSON-pointer` and `locator-less` as unhandled. Every row in this table is a class (b) refusal: it prints on two stdout lines, and the table gives the first line only.

The preflight order is schema, ID resolution in target order, per-artifact shape in target order, cap, then reads. The cap is checked after the per-artifact shape and before any read, as delivered. A selected null-digest target is refused before the cap, so it is never counted.

### 7.2 Result outcomes

Result refusals keep the delivered shape:

```text
Cannot refresh result 'R': locator <display> <phrase> in <path>.
```

Outcome mapping, including the delivered codes the validator uses:

| Selection | Code in validate | Phrase |
| --- | --- | --- |
| `mismatch` | `locator_mismatch` | `was not found` |
| `unsupported_scalar` | `locator_unsupported_value` | `selects an unsupported <kind> encoding` |
| `unsupported_value` | `locator_unsupported_value` | `selects an unsupported value` |
| `value`, recorded type wrong | `locator_unsupported_value` | `the recorded value is not a TensorBoard <kind>` |
| `value`, comparison false | `result_value_mismatch` | `does not match the recorded value` |

`<kind>` is `scalar`, `string`, `histogram`, `image`, `audio`, `tensor`, `tf2 image`, `tf2 audio` or `tf2 histogram`. The delivered validator says "scalar encoding" for strings (`checks/results.py:596-605`); refresh uses the kind-specific "string encoding" and does not change the validator text.

A value mismatch gets the delivered guidance on the same line:

```text
Cannot refresh result 'R': locator <display> does not match the recorded value in <path>. Record the intended value with 'runevidence result edit' first.
```

A wrong recorded type gets the delivered guidance on the same line:

```text
Cannot refresh result 'R': the recorded value is not a TensorBoard <kind>. Fix it with 'runevidence result edit' first.
```

TF2 histogram selection uses string outcomes: `missing` maps to `was not found`, `unsupported_encoding` maps to `selects an unsupported tf2 histogram encoding`, and every other non-`value` maps to `selects an unsupported value` (`tensorboard_events.py:3673-3742`).

### 7.3 Positional note

Phase 1 keeps the delivered note verbatim for every digest change:

```text
<id>: accepted new event bytes; recorded scalar locators are positional, so a duplicate insertion or deletion can retarget an occurrence even when its value is unchanged
```

Phase 2 replaces "scalar locators" with "TensorBoard locators are positional within their kind" and adds "or a TF2 media element" so the one sentence is true for every checked kind. This is a deliberate output text change on the success path; tests that pin the old sentence update with the phase.

### 7.4 Write discipline

- Read each selected artifact once through `_read_snapshot_parts` with `cap=TENSORBOARD_MAX_FILE_BYTES` and `tensorboard_raised=True` (`edit.py:510-515`), and release the snapshot before the next artifact.
- Build requests from the locator: tag UTF-8 bytes, step, occurrence, and element only for TF2 media.
- Require every request to resolve to `value`; require every comparison to pass; then stage `sha256` and `size_bytes`.
- Refuse the whole edit on the first failure. Nothing is written and no partial file change remains, including when an earlier artifact succeeded in memory and a later one fails.
- A retarget that still resolves to an equal value is accepted with the positional note. A shift that no longer resolves, or resolves to a different value, refuses.

## 8. Per-module admission checklist

- `src/runevidence/edit.py`: widen the schema gate to 0.5-0.11; replace the all-`TensorboardLocator` test with the phase's handled set; add the per-kind scanner dispatch; keep the delivered scalar comparison and texts; add kind counts to `RehashPlan`; stage only digest and size.
- `src/runevidence/cli.py`: change the flag help, keep the usage preflight, print the per-kind tally line, keep exit codes. No route change.
- `src/runevidence/checks/files.py`: widen `refreshable_ids` to 0.5-0.11 and to the phase's handled kinds; update the hint wording.
- `src/runevidence/tensorboard_events.py`: no change. Reuse `scan_scalars`, `scan_tensorboard_06` through `scan_tensorboard_10`, and `scan_tf2_histograms`.
- `src/runevidence/checks/results.py`: no change. Reuse the delivered per-kind check helpers and codes.
- `src/runevidence/checks/__init__.py`: no change. `_tensorboard_cap` already covers 0.5-0.11 and all nine kinds.
- `src/runevidence/locator_profiles.py`: no change. `display_locator` already renders every kind and omits the tag.
- `src/runevidence/models.py`: no change. No schema, locator or value model is added.
- `tests/test_refresh_locators.py`: add the vectors in section 9; change the cap assertion at `:211` to the 0.11 sentence and assert two printed lines; add an exact pin for the validate refresh hint and for the `refreshable` gate.
- `tests/test_experimental_cli_parser_contract.py`: rotate `CLI_HASH` once per shipping phase, archive each superseded pair in `HISTORICAL_39_ROUTE_CLI_HASH`, register that set in both disjointness checks, keep `ROUTES` and the grammar tuple.
- `README.md`: update the refresh and structured-locator paragraphs (268-280) and the command table row (359).
- `docs/schema-0.5-tensorboard.md:313`, `docs/tensorboard-guide.md:138`, `docs/authoring-files.md:143`: state the 0.5-0.11 scope and the phase's kinds. `docs/schema-0.6-tensorboard-strings.md:63-64` and `docs/schema-0.7-tensorboard-histograms.md:49` currently say rehash keeps the object-locator rule; revise them. Add a refresh paragraph to the 0.8, 0.9, 0.10 and 0.11 pages. Keep `docs/tensorboard-refresh-rfc.md` frozen with one dated status note pointing here. Update `docs/qualification.md:48-51`.
- `packages/runevidence-tensorboard`: no change.

## 9. Verification plan

1. Phase 1: a 0.6 manifest with a scalar target and a string result on another artifact refreshes, updates only digest and size, preserves values, and passes `validate --strict`.
2. Phase 1: a 0.6 target that also has a string result refuses with the `tensorboard-string` label, two stdout lines, and a byte-identical manifest.
3. Phase 2: one success vector per kind, each with an appended record on the same artifact, asserting only digest and size change and an exact per-kind tally line.
4. Phase 2: one value-change vector per kind. Each exits 2, writes nothing, prints the fixed mismatch line, and succeeds after `result edit`.
5. Phase 2: one wrong-recorded-type vector per kind, including a scalar recorded for a string locator and a string recorded for a histogram locator.
6. Mixed styles: `jsonl`, `csv-cell`, `JSON-pointer` and locator-less results on the target refuse in both phases; the same results on an unrelated artifact do not block.
7. Occurrence shift with equal values succeeds and prints the phase's exact positional note. Occurrence past the end refuses as `was not found`.
8. TF2 element: a missing element refuses; a prepended identical element succeeds with the note; a prepended different element refuses.
9. Per-kind isolation: adding a record of another kind at the same `(tag, step)` does not change this kind's occurrence numbering.
10. Cap: 10,001 eligible results, one byte over 16 MiB of tag bytes, and one byte over 16 MiB of histogram JSON each refuse before a read with the exact unified cap text on two stdout lines. A selected null-digest target is refused first.
11. Snapshot states: `missing`, `unreadable`, `changed`, `symlinked-parent`, `refused-path`, `refused-alias`, `escapes-root`, `over-cap` and a malformed `EventFileError` refuse with the delivered texts. `TENSORBOARD_PROFILE_HINT` is reused verbatim.
12. Read spy: one `_read_snapshot_parts` call per artifact, no `sha256_file` and no second file read. For 0.11, assert two selection passes over one snapshot and no second read.
13. Two selected artifacts, the second fails: the manifest is byte-identical, no temp file remains, and the first artifact is not written.
14. Dry run: same reads, same plan and tally, no lock, no write. A no-op prints the delivered verified summary and the tally.
15. Validate parity: for each kind, one mutation that validate reports as `result-value-mismatch` and one as `locator-mismatch`; refresh maps each to the same outcome class and phrase. Assert refresh never prints a finding code.
16. 0.5 regression: the delivered success, mismatch, volatile, directory, null-digest, selector, cap, snapshot and note vectors still pass, with only the new tally line and the unified schema/cap/empty texts updated.
17. Docs contract, LF/CRLF pin rotation, full suites on 3.12 and 3.10 with pydantic 2.6, and the installed-wheel smoke.

## 10. Decisions

1. **Same flag, admission requested.** The design asks the panel to admit two relaxations on the existing `--refresh-locators` flag: the accepted schema range widens from 0.5 to 0.5-0.11, and the handled kinds widen from the one scalar class to the delivery phase's set. This is a request, not a finding: the delivered gate at `src/runevidence/edit.py:462-463` refuses these inputs today, so no existing success changes meaning once the panel admits the change. A new flag such as `--refresh-tensorboard` is not needed: it would duplicate the command shape, the lock, the snapshot and the all-or-nothing write, split the documentation, and add no safety, because the safety properties are value verification and a fixed handled set, not the flag name.
2. **One gate, two phases.** The schema gate accepts 0.5-0.11 once. Phase 1 ships scalar-only; phase 2 adds the remaining eight kinds. Each phase is independently shippable and keeps its help, docs and tests consistent.
3. **One handled set, version-independent.** Phase 2's handled set is the nine TensorBoard locator classes for every schema. The manifest model's per-version allow-list remains the authority on what can appear.
4. **Per-artifact all-or-nothing.** A selected artifact is refreshable only when every result that names it is handled by the phase. A jsonl, csv-cell, pointer or locator-less result on the target blocks the artifact, because accepting the bytes would leave that value unverified. Results on other artifacts do not block.
5. **Exact non-scalar comparison.** Scalars keep the delivered tolerance comparator. Strings, histograms, media, tensors and TF2 histograms use exact whole-object equality, matching `validate`. No tolerance is added to a digest, bucket count or string.
6. **Positions are never renumbered.** A retarget with an equal value is accepted with the positional note, as delivered. A resolution failure or a changed value refuses. TF2 elements follow the same rule with the element coordinate.
7. **Reuse, not restate.** Phase 2 calls the delivered scanners and per-kind check helpers. Schema 0.11 makes at most two selection passes over one snapshot, matching the validator; this design reads "no second parse" as no second file read and no second parser.
8. **One cap text, from phase 1.** The delivered refusal text is `TENSORBOARD_CAP_MESSAGE` (`src/runevidence/checks/results.py:94-97`), "the manifest exceeds the tensorboard verification limit (10,000 entries or 16 MiB of tag metadata); no TensorBoard scalar was read", raised at `src/runevidence/edit.py:501`. Phase 1 replaces it with `TENSORBOARD_CAP_MESSAGE_11` (`results.py:86-89`) because phase 1 already accepts manifests whose cap counts histogram JSON, so the scalar-only wording is false. Phase 1 changes the text; phase 2 does not change it again. The test that must change is `test_cap_is_checked_before_reads` (`tests/test_refresh_locators.py:184-212`), which asserts the substring `tensorboard verification limit` at `:211` and must assert the 0.11 sentence and two printed lines. Validate keeps its per-schema texts (`results.py:871-887`) and their pins (`tests/test_locator_tensorboard.py:67`, `:552`, `:569`, `:618`, `:650`, `:667`) unchanged, because the shared constants are not edited. The printed form stays two lines: the 0.11 clause ends with lowercase "nothing was written" and no period, so the delivered suffix test does not recognize it and appends its own line. The design accepts that redundancy rather than editing validate's message.
9. **No migration, no backup, no new writer.** The manifest rewrite is the existing validated `save_raw` path with no backup, exactly as delivered.

## 11. Non-goals

- No schema change, new locator kind, new value kind or migration.
- No automatic result-value rewrite. `result edit` remains the only way to record an intended change.
- No `jsonl`, `csv-cell`, JSON-pointer, locator-less, directory or volatile refresh.
- No `--all`, selector expansion or implicit target discovery.
- No occurrence or element renumbering, and no inferred new locator.
- No new reader, no second file read, no second parser, no new adapter.
- No backup, journal or rollback beyond the delivered atomic manifest save.
- No SQLite, authority or package changes.
