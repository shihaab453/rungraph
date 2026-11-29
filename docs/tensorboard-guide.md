# TensorBoard in RunEvidence: the complete surface

This page is the one-stop guide to reading TensorBoard event files with
RunEvidence. It covers every delivered schema from 0.5 to 0.11, the flags that
select them, what is recorded, how verification works, and the limits that are
deliberate.

Schemas are additive: each flag opts into more kinds and selects the highest
schema it needs. Schemas 0.1–0.4 and their behavior are untouched.

## Quick reference

| Flag | Records | Schema | Locator kind | Value |
| --- | --- | --- | --- | --- |
| *(none)* | scalars | 0.5 | `tensorboard` | number |
| `--include-strings` | scalar-shaped `DT_STRING` tensors | 0.6 | `tensorboard-string` | string |
| `--include-histograms` | legacy `HistogramProto` | 0.7 | `tensorboard-histogram` | structured histogram |
| `--include-images` | legacy `Summary.Image` | 0.8 | `tensorboard-image` | digest reference |
| `--include-audio` | legacy `Summary.Audio` | 0.8 | `tensorboard-audio` | digest reference |
| `--include-tensors` | numeric `TensorProto` | 0.9 | `tensorboard-tensor` | digest reference |
| `--include-tf2-media` | TF2 image/audio string tensors | 0.10 | `tensorboard-tf2-image`, `tensorboard-tf2-audio` | digest reference per element |
| `--include-tf2-histograms` | TF2 `[k,3]` histogram tensors | 0.11 | `tensorboard-tf2-histogram` | structured bucket list |

Precedence: TF2 histograms → 0.11, TF2 media → 0.10, tensors → 0.9, media → 0.8, legacy histograms → 0.7,
strings → 0.6, else 0.5. Flags combine; the manifest carries only the kinds actually requested.

```bash
runevidence init logs/ --adapter tensorboard \
  --include-strings --include-histograms \
  --include-images --include-audio --include-tensors --include-tf2-media
runevidence validate logs/
runevidence inspect logs/
runevidence adapter-tags logs/ --adapter tensorboard
runevidence adapter-tags logs/ --adapter tensorboard --json
```

`adapter-tags` is the read-only companion to `init --tags`: it lists the
distinct supported scalar tags in one folder with their entry counts and a
literal pattern for each, so you can choose filters without reading binary
event files. It reads and writes no manifest and produces no schema.

## Identity

One run per directory that directly contains event files, named by the
directory's relative path (or qualified by basename when a `(tag, step)` group
spans files). Each result records a locator with the exact tag, the signed
64-bit step and a zero-based `occurrence`. Occurrences are counted per artifact
per kind, so a scalar never shifts a string, histogram, image, audio or tensor
occurrence.

`init --tags PATTERN` (repeatable) keeps matching tags; an unrepresentable
scalar tag refuses `init` without a filter and is skipped with one, while
non-scalar tags are skipped in both cases.

## What each kind records

- **Scalars (0.5):** rank-0 or rank-1 `[1]` float/double tensors and legacy
  `simple_value`.
- **Strings (0.6):** scalar-shaped `DT_STRING` tensors, up to 64 KiB per value,
  sharing a 16 MiB text budget.
- **Histograms (0.7):** legacy `HistogramProto` with statistics preserved, at
  most 1,024 buckets, exact comparison.
- **Images and audio (0.8):** digest-only references. PNG images carry verified
  IHDR width/height; RIFF/WAVE audio carries the byte length. The bytes stay in
  the event file and `validate` re-hashes them.
- **TF2 media (0.10):** `tf.summary.image`/`audio` string tensors, `[2+k]` images
  with verified width/height and `[k,2]` audio with labels, one digest per element.
- **Tensors (0.9):** float32/float64/int32/int64 arrays as canonical digests
  (dtype, shape, element count, SHA-256). Content and typed writer forms hash
  equally; int32 uses the low 32 bits; NaN payloads and `-0.0` are preserved.

## Verification

`validate` re-reads each event file and compares recorded values exactly. A
profile problem in one entry — unsupported dtype, bad shape, mismatched count or
length, foreign typed lists, an unrepresentable tag — affects only that entry.
Structural problems the reader always refused stay whole-file refusals, so
migrating a manifest to a newer schema never changes an existing check outcome.

Findings use the locator, never the tag:
`tensorboard-image:step=3,occurrence=0`, `tensorboard-tensor:step=1,occurrence=2`,
and so on.

## Caps and budgets

| Limit | Value |
| --- | --- |
| Event file | 128 MiB |
| Selected results per manifest | 10,000 |
| Selected tag bytes | 16 MiB |
| String value | 64 KiB, 16 MiB total |
| Histogram buckets | 1,024 |
| Histogram JSON / media payload | 16 MiB |
| Tensor dimensions / elements | 8 / 1,000,000 |
| TF2 media payloads per entry | 64 |
| TF2 media label | 4,096 bytes (not stored) |
| Tag patterns per command | 256 |
| Matcher cache entries | 65,536 (later pairs may be re-evaluated within the work budget) |

Tensor payloads and media references add no manifest budget of their own; the
shared 10,000-result and tag limits bound them.

If a default scalar scan hits the 10,000-result limit, the refusal includes up
to 20 tags ordered by entry count, with each tag JSON-escaped on its own line.
That is enough to form `--tags` patterns without reading binary event files. It
is a bounded diagnostic, not a complete inventory of every tag or kind.

For a complete inventory of the supported scalar tags in a folder, run
`runevidence adapter-tags logs/ --adapter tensorboard` (add `--json` for one
machine-readable document); it lists every retained scalar tag with its entry
count and a literal `init --tags` pattern.

## Human output

Results render compactly:

```
loss @ 1 = 0.5
config @ 2 (text) = 'lr=3e-4'
weights @ 3 (histogram) = histogram(2 buckets, num=5.0)
samples @ 4 (image) = image(64x64 png, 4321 bytes)
clip @ 5 (audio) = audio(wav, 88244 bytes)
logits @ 6 (tensor) = tensor(float32[2x3], 6 elements)
```

`--json` emits the exact stored value. `compare` adds per-kind flags
(`baseline_image`, `target_tensor`, …); the leaderboard excludes non-numeric
kinds.

## Resumed runs and rescan

TensorBoard starts a new event file whenever a new process opens a writer, and
many setups keep a file per process beside the old ones. A fresh `init` would
replace the manifest and drop everything you authored in it: claims, extra
results, run conditions, relationships. `rescan` is the merge instead:

```bash
runevidence rescan logs/ --adapter tensorboard --dry-run
runevidence rescan logs/ --adapter tensorboard
runevidence validate logs/
```

It appends new event files, new `(tag, step)` observations and the runs that
own them, refreshes the digest of files that grew, and leaves every authored
entry where it was. A resumed run that also accepted one intended value change,
so it passes `--accept-values`, commonly looks like this:

```text
Rescanned /lab/runs with tensorboard (schema 0.5)
  5 added, 4 unchanged, 1 changed, 0 digest conflicts, 0 type conflicts, 1 stale (0 pruned, 0 cited)
  + run tb-run-1dc948642de0e637 (logs-r2)
  + tb-art-8e69dc768ca19754 logs-r2/events.out.tfevents.1
  + tb-res-918acbafa2fd92ca loss @ 3 (logs-r2/events.out.tfevents.1)
  + tb-res-95c32a76d65273f5 val_loss @ 3 (logs-r2/events.out.tfevents.1)
  + tb-res-337a904d77d69d5c val_loss @ 2 (logs/events.out.tfevents.2)
  ! tb-res-8698e53500d9fb2d acc @ 1: recorded 0.5, observed 0.6000000238418579 (accepted)
  ~ tb-res-664389e5d9033b7a loss @ 2: no longer observed
Wrote /lab/runs/runevidence.json
Next: runevidence validate /lab/runs
```

Scalars are float32, so a recorded 0.6 reads back as `0.6000000238418579`;
the comparison is exact.

Pass the same `--include-*` flags you used with `init`: they select both what
is compared and the schema the adapter would write, and that has to equal the
manifest's declared version. A 0.8 manifest therefore rescans with
`--include-images --include-audio`; without one of them the recorded audio
results are `out_of_scope` and stay exactly as they were. The flags are not a
filter you can use to delete kinds.

`--tags` is the narrowing filter. It applies to the comparison only: a result
whose tag no pattern matches is reported `out_of_scope` and kept, and it is
never counted stale. If you used `--tags` at `init`, reuse the same patterns.
A recorded result that falls outside the filter is never compared, so a changed
artifact that still has one is a digest conflict and needs `--accept-digest`
even when every result inside the filter still matches. No filter means every
tag is in scope.

### The positional hazard

An occurrence is a position within one event file for one `(tag, step)` pair,
not a permanent identity. Appending new steps is safe. Rewriting a file and
inserting a duplicate `(tag, step)` earlier in it is not: every later
occurrence at that pair shifts down by one, so the recorded values no longer
sit at the positions they were recorded at.

```text
recorded:  loss @ 1 (occurrence 0) = 1.0,  loss @ 1 #1 (occurrence 1) = 0.9
rewritten: loss @ 1 = 0.5, loss @ 1 = 1.0, loss @ 1 = 0.9
compare:   occurrence 0 recorded 1.0, observed 0.5   (changed)
           occurrence 1 recorded 0.9, observed 1.0   (changed)
           occurrence 2                         (new, would be added)
```

A changed value is a refusal, so that run exits `2` and writes nothing, not even
the new occurrence. `--accept-values` then records what the file now says. If
you did not intend to change a value, treat that refusal as a signal that the
file was rewritten under the same step numbers. Give each process its own
event file, or make sure a restarted run continues at a later step, and the
merge stays purely additive.

A tag that disappears from the folder is not an error: its result is reported
`stale` and kept, and `validate` then reports the missing observation as
`locator-mismatch`. Remove it deliberately with `--prune-stale`, which refuses
while a claim or relationship still cites it, or edit it with `result edit`.
An event file that is deleted entirely is `not_found`, and its results are
`orphaned`; `--prune-stale` does not remove orphaned results.

`--dry-run` prints the same report with `Dry run: nothing was written.` in
place of the write and takes no lock. `--json` prints one
`runevidence-rescan-v1` document with a count and an array for every class, so
a script can check each count against its array length.

## Migration and refusals

`migrate --to 0.11` is a version-only rewrite from 0.1–0.10; 0.1/0.2 run the
locator precheck. Downgrades are refused (`DOWNGRADE_UNSUPPORTED`), condition
comparability covers 0.2–0.11, and `init --force` refuses to regenerate a
declared manifest whose schema it cannot carry over. An event artifact can never
be marked `--volatile`.

For a schema 0.5 through 0.11 manifest, `rehash PATH ID --refresh-locators`
verifies every recorded TensorBoard locator from one protected read, using the
scanner `validate` uses for that schema, and updates only the artifact digest
and size. It handles all nine kinds: scalar, string, histogram, image, audio,
tensor, TF2 image, TF2 audio and TF2 histogram. Each is identified by `(tag,
step, occurrence)`, plus a zero-based `element` in `0..63` for TF2 image and
audio, and occurrence counts per artifact, per counting family and per exact
`(tag, step)` in wire order. Scalars keep the delivered tolerance comparison
(float32 `1e-6`, float64 `1e-9`, `abs_tol 1e-12`, NaN equals NaN); the other
eight are compared exactly as `validate` compares them: decoded string text,
the full recorded object for histograms, media, tensors and TF2 media, and the
`kind` plus bucket list for TF2 histograms. Values must already match; record
an intentional change with `result edit` first. It accepts explicit exact IDs
only and refuses `--all`, volatile and directory targets. A target that also
reads a `jsonl`, `csv-cell`, JSON-pointer or locator-less result is refused
with the fixed sentence `the artifact reads a <kind> result, which this command
does not refresh`; result values on unrelated artifacts do not block. A
position change with an equal value is accepted and prints:

```text
<id>: accepted new event bytes; recorded TensorBoard locators are positional within their counting family, so a duplicate insertion or deletion can retarget an occurrence or a TF2 media element even when its value is unchanged
```

After the per-file lines, any `NOTE` lines and the claims it re-reads, the
command prints one indented per-kind tally of the results it checked, in the
fixed order scalar, string, histogram, image, audio, tensor, TF2 image, TF2
audio and TF2 histogram:

```
  Checked 4 results: 3 tensorboard, 1 tensorboard-string
```

A dry run says `Would check` and changes nothing. Only nonzero kinds appear,
and both the result count and each kind count read singular at one (`Checked 1
result: 1 tensorboard`) and plural above it. The manifest-wide caps (10,000
results, 16 MiB of tag bytes and 16 MiB of histogram JSON) and the per-kind
reader limits are in [Caps and budgets](#caps-and-budgets).

## Deliberate limits

- TF2 `tf.summary.image`/`tf.summary.audio` are read under `--include-tf2-media` (0.10).
  TF2 `[k,3]` histogram tensors are recorded as structured histograms under
  `--include-tf2-histograms` (0.11), or as plain tensors without it when
  `--include-tensors` is on.
- Graph definitions, run metadata and plugin-specific payloads are not results.
- No arrays or media bytes are inlined; nothing is extracted.
- Exact comparison only; there is no tolerance, statistical or distributional
  comparison.

## Per-schema pages

- [Schema 0.5 scalars](schema-0.5-tensorboard.md)
- [Schema 0.6 strings](schema-0.6-tensorboard-strings.md)
- [Schema 0.7 histograms](schema-0.7-tensorboard-histograms.md)
- [Schema 0.8 media](schema-0.8-tensorboard-media.md)
- [Schema 0.9 tensors](schema-0.9-tensorboard-tensors.md)
- [Schema 0.10 TF2 media](schema-0.10-tf2-media.md)
- [Schema 0.11 TF2 histograms](schema-0.11-tf2-histograms.md)
- [Adapter guide](adapters.md)
