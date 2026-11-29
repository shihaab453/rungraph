# Fingerprint v2: a second frozen recorded-manifest format

Status: draft v0.1, based on `main` at `f78ed5a`.

This document adds a second semantic format to `runevidence fingerprint` and `runevidence fingerprint-compare`. It changes no schema
version, manifest field, locator kind, writer or consumer identity. The public addition is one algorithm identifier,
`recorded-manifest-v2`, selected automatically for schemas 0.2 through 0.11.

## 0. Changes in this version

- v0.1: initial design. Adds `recorded-manifest-v2`, a frozen projection for 0.2-0.11, a closed locator and value shape table, v1's
  canonicalization unchanged, four caps, a v2 explanation mode, and the docs and pin changes that follow.
- Includes the structured result values that 0.7-0.11 record. They are values of the already-projected `result.value` field, so v2 cannot
  cover 0.7-0.11 without them (section 2.4).
- Selection is by `schema_version` string, not by class: `validate_manifest` returns the base `Manifest` for 0.2 and 0.3
  (`src/runevidence/manifest.py:321-347`).
- The delivered refusal for every on-disk 0.2+ manifest is the schema guard at `src/runevidence/run_fingerprint.py:139-141`, not the
  value-type error. That error is the ABI backstop for programmatic values, such as a `RunConditions` object injected into a manifest still
  labelled 0.1 (`run_fingerprint.py:42-65`, `112-118`).

## 1. Problem and scope

`manifest_fingerprint` fingerprints the loaded representation of a manifest under one frozen projection, and accepts exactly schema 0.1
(`run_fingerprint.py:23`, `139-141`). The guard is deliberate: without it, a 0.2 manifest carrying only 0.1 fields would keep the 0.1
digest, and a reader could mistake a richer later record for an earlier one. The text is `fingerprint v1 only accepts manifest schema 0.1;
explicit version decision required`.

The cost is that the route is unusable for most manifests the project now writes. `init` with TensorBoard include flags selects 0.5
through 0.11 (`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:205-219`), and `migrate` produces 0.2 and later.
Those manifests load through the one dispatcher and are refused only by the fingerprint guard
(`tests/test_cli_manifest_0_5_routes.py:128-142`, `tests/test_cli_locator_0_3.py:299`). The versioning and field questions:

- **A new semantic format, not a schema.** `semantic_format` is an algorithm identifier in the envelope (`run_fingerprint.py:155-171`), not
  a schema version. No `schema_version` value is added, removed or changed; no model, JSON Schema, migration target or writer changes. v1
  keeps `recorded-manifest-v1` and its exact bytes for 0.1.
- **v1's field tuples plus the recorded 0.2-0.11 additions**, listed exhaustively in section 2 and frozen in code. Anything unlisted stays
  out, and a non-default value of an unlisted field stays a refusal.

In scope: the fingerprint module, its explanation module, the two CLI routes, their tests, their documentation, and the parser pin the
help-text change moves. Out of scope: schemas, models, readers, checkers, adapters, migration, SQLite, workspaces and every other
consumer, for the reasons in section 5.

## 2. Schema, value model and field matrix

### 2.1 Format selection

| Declared `schema_version` | Format | Behaviour |
| --- | --- | --- |
| absent or `"0.1"` | `recorded-manifest-v1` | Byte-identical to the delivered output. |
| `"0.2"` through `"0.11"` | `recorded-manifest-v2` | New. |
| anything else | `recorded-manifest-v2` | v2's guard refuses it (section 7). |

Selection reads `manifest.schema_version`, never `isinstance`, and returns v1 for exactly `"0.1"` and v2 otherwise, so an unknown or
future version fails closed at one place instead of borrowing a nearby format. v1's own guard stays unchanged as a defensive invariant,
because v1 is only ever entered with 0.1. Neither route gains a flag.

### 2.2 v1 to v2 field matrix

"v1" is `run_fingerprint.py:27-37`. v2 keeps every name in place and appends the additions. Tuple order is fixed in code but not
observable, because the projection is sorted into a tagged dict (`run_fingerprint.py:44-46`).

| Record | v1 and v2 fields | Added by v2 |
| --- | --- | --- |
| `project` | `id`, `name`, `description`, `tags`, `metadata` | none |
| `run` | `id`, `name`, `started_at`, `params`, `metadata`, `conditions` | `conditions` |
| `artifact` | `id`, `path`, `artifact_type`, `digest_format`, `sha256`, `size_bytes`, `volatile`, `kind`, `run_id`, `metadata`, `dataset_id` | `dataset_id` |
| `result` | `id`, `run_id`, `name`, `value`, `artifact_id`, `locator`, `metadata`, `metric_definition` | `metric_definition` |
| `evidence` | `id`, `claim`, `supports`, `contradicts`, `source`, `metadata` | none |
| `relationship` | `source`, `target`, `type`, `note` | none |
| `manifest` | `schema_version`, `project`, `runs`, `artifacts`, `results`, `evidence`, `relationships` | none |

The three additions expand to frozen nested members, because a free-form container would let a nested change pass as equality.
`conditions` is `{evaluation_split, evaluation_protocol{protocol_id, version}, evaluation_dataset_artifact_id,
model_checkpoint_artifact_id, source_revision, environment}` (`models.py:585-624`); `metric_definition` is
`{definition_id, higher_is_better, averaging, version}` (`models.py:559-582`); `dataset_id` is a string (`models.py:694-701`).

`conditions.environment` is `Optional[dict[str, Any]]` (`models.py:611`) and enters as a recursive free-form tagged value: it is recorded
data, not computed state, and a change anywhere inside it changes the digest. `artifact.sha256` and `size_bytes` were already in v1 and
stay in, so a changed recorded digest is visible; no file is opened (section 4.2).

### 2.3 Locator shapes 0.3-0.11

v1 cannot encode any object locator: `_frozen_v1` raises on a model instance (`run_fingerprint.py:61-65`), and the 0.1 and 0.2 models
reject object locators outright (`models.py:2480-2483`). v2 freezes each admitted shape by class, so a future locator class cannot slip in.

| Locator | Schema | Frozen members | Result value |
| --- | --- | --- | --- |
| string JSON Pointer (not an object) | 0.1, 0.2 | the string itself | scalar |
| `jsonl` | 0.3 | `kind`, `line`, `pointer` | scalar |
| `csv-cell` | 0.4 | `kind`, `row`, `column`, `header` | scalar |
| `tensorboard` | 0.5 | `kind`, `tag`, `step`, `occurrence` | scalar |
| `tensorboard-string` | 0.6 | `kind`, `tag`, `step`, `occurrence` | string |
| `tensorboard-histogram` | 0.7 | `kind`, `tag`, `step`, `occurrence` | histogram object |
| `tensorboard-image` | 0.8 | `kind`, `tag`, `step`, `occurrence` | image object |
| `tensorboard-audio` | 0.8 | `kind`, `tag`, `step`, `occurrence` | audio object |
| `tensorboard-tensor` | 0.9 | `kind`, `tag`, `step`, `occurrence` | tensor object |
| `tensorboard-tf2-image` | 0.10 | `kind`, `tag`, `step`, `occurrence`, `element` | image object |
| `tensorboard-tf2-audio` | 0.10 | `kind`, `tag`, `step`, `occurrence`, `element` | audio object |
| `tensorboard-tf2-histogram` | 0.11 | `kind`, `tag`, `step`, `occurrence` | tf2-histogram object |

The members are the whole model in every case; no locator carries a free-form member. Classes and anchors:
`models.py:729-757`, `759-816`, `819-877`, `878-924`, `1121-1161`, `1163-1203`, `1205-1245`, `1247-1287`, `1289-1329`, `1331-1391`.

### 2.4 Structured result values 0.7-0.11

`result.value` is a scalar on 0.1-0.6 and widens on 0.7-0.11 (`models.py:1485-1517`). v2 freezes the five object shapes:

| Value | Schema | Frozen members |
| --- | --- | --- |
| `histogram` | 0.7 | `kind`, `min`, `max`, `num`, `sum`, `sum_squares`, `bucket_limit`, `bucket` |
| `image` | 0.8 | `kind`, `media_type`, `sha256`, `size_bytes`, `width`, `height` |
| `audio` | 0.8 | `kind`, `media_type`, `sha256`, `size_bytes` |
| `tensor` | 0.9 | `kind`, `dtype`, `shape`, `element_count`, `sha256` |
| `tf2-histogram` | 0.11 | `kind`, `buckets`, each `{left, right, count}` |

The classes are `HistogramValue` (`models.py:925-974`), `ImageValue` (`1023-1043`), `AudioValue` (`1045-1059`), `TensorValue`
(`1061-1119`), `Tf2HistogramValue` (`1004-1020`) and `Tf2HistogramBucket` (`981-1002`). These digests and sizes are recorded assertions
already in the manifest; v2 does not read the payload, decode the media or open the event file.

### 2.5 Value to locator legality

Legality does not change and remains the reader's job, one way only: an object value is legal only with its own locator kind or with
`null`, and scalars remain legal on every locator kind. The per-schema allowed class tuples are at `models.py:2251-2479`, ending at the
0.11 tuple at `2465-2479`. v2 encodes what the reader admitted and refuses shapes it does not know (section 4.1).

## 3. Canonicalization profile, failure policy and caps

### 3.1 Tagged values, unchanged from v1

v2 reuses v1's typed representation exactly (`run_fingerprint.py:42-65`): a dict becomes `("dict", sorted (key, value) pairs)` with keys
coerced by `str`; a list or tuple becomes `("list", items)` in recorded order; `None` becomes `("null",)`; booleans, integers and strings
become `("bool", v)`, `("int", v)` and `("str", v)`; a float becomes `("float", repr(value))`, except `NaN`, `Infinity` and `-Infinity`,
which become those literal tokens; a `date` or `datetime` becomes `("date", value.isoformat())`, preserving the recorded clock and offset
instead of normalizing the instant (`tests/test_cli_fingerprint_golden.py:145-161`).

Tagging keeps `True`, `1` and `1.0` apart, and a string `"1"` apart from an integer (`tests/test_cli_fingerprint_golden.py:121-130`). One
shared function serves both formats, and v1's exported name stays for the explanation module (`run_fingerprint_explain.py:14-16`).

### 3.2 Objects, ordering, evidence and relationships

- Identity is one namespace over `project`, `run`, `artifact`, `result` and `evidence`. A repeated id is refused, not merged
  (`run_fingerprint.py:142-151`).
- Objects sort by id, dict members by key, evidence members by value. Manifest order, JSON member order, duplicate shorthand entries and
  duplicate relationship rows never change the digest.
- Relationships de-duplicate into a set and sort by `(type, source, target, note-is-not-None, note-or-empty)`, so `None` and `""` stay
  distinct (`run_fingerprint.py:121-129`).
- Relationship types are a closed set of seven (`run_fingerprint.py:38-39`, `models.py:2189-2204`); an unknown type is refused.

### 3.3 Canonical bytes and digest

Both formats serialize `{"objects": [...], "relationships": [...], "semantic_format": ...}` with `ensure_ascii=True`, `allow_nan=False`,
`separators=(",", ":")` and `sort_keys=True`, encoded as ASCII, then SHA-256 as lowercase hex (`run_fingerprint.py:155-158`, `168`). v2
differs only in the format string and the projection. Because that string is inside the hashed bytes, one identical projection under two
formats still yields two digests.

No Unicode normalization is applied at any level: a composed and a decomposed spelling of the same text are different recorded strings. No
key is case-folded, trimmed or re-escaped. Duplicate JSON object keys are refused earlier, by the loader's `object_pairs_hook`
(`manifest.py:224-231`, `414-415`).

### 3.4 Failure policy

All or nothing. A manifest produces a complete envelope or one `FingerprintError` and exit 2: no partial digest, no best-effort
projection, no skipped-field list, no digest of the bytes that happened to be readable. The existing catch-all re-raises `cannot
canonically fingerprint this recorded manifest` for `TypeError`, `ValueError`, `OverflowError`, `RecursionError` and `UnicodeError`
(`run_fingerprint.py:159-162`), and v2 uses the same wrapper.

### 3.5 Caps

v1 has none. v2 adds four, because the projection allocates several times the manifest's own size and the routes run in CI on untrusted
files.

| Cap | Value | Enforced on |
| --- | --- | --- |
| manifest bytes | 67,108,864 (64 MiB) | `stat` before load, then `len(loaded.source_bytes)` |
| recorded objects | 100,000 | the id index |
| relationships | 100,000 | rows before de-duplication |
| tagged values | 4,000,000 | a counter threaded through the projection |

The byte check mirrors the delivered rescan cap (`cli.py:1216`, `1709`): `stat` before load, advisory against a concurrent writer, plus
the authoritative `source_bytes` length of the snapshot that was parsed (`manifest.py:205-214`, `406-452`). The projection caps are
unconditional, so a direct API caller is bounded without the byte check. Fixed texts, exit 2:

```text
fingerprint v2 requires a manifest of at most 64 MiB; this manifest is larger
fingerprint v2 supports at most 100,000 recorded objects; this manifest has more
fingerprint v2 supports at most 100,000 recorded relationships; this manifest has more
fingerprint v2 supports at most 4,000,000 tagged values; this manifest has more
```

The numbers are measured. Projecting a 0.2 manifest with 10,000 scalar results through the delivered v1 helpers gives 10,003 objects,
450,188 tagged values and 2,364,299 canonical bytes: about 45 tagged values per object and 5.2 bytes per tagged value. The 4,000,000 cap
is about 8.9 times that scale point and keeps the canonical text near 20 MiB.

A byte cap alone would not bound the work: tagging expands dense data, so a metadata array of small integers costs about ten canonical
bytes and two tagged values per two source bytes, and a 64 MiB file of them projects to tens of millions of tagged values. The counter
refuses before serialization. v1 keeps no cap, because adding one would newly refuse inputs the delivered route accepts.

## 4. Identity, ordering and locator closure

The digest identifies one loaded representation: the recorded assertions in section 2, in one canonical form. It is not a digest of the
manifest file, any artifact file, the artifact set, the workspace, or the truth of any claim (`run_fingerprint.py:172-182`; section 6.4).

### 4.1 Locator and value class closure

v2 recognizes exactly the classes in sections 2.3 and 2.4, by class, and the recorded `kind` must equal the class's literal. An
unrecognized class, or a kind/class mismatch, is refused:

```text
fingerprint v2 does not know locator class 'X'; version bump required
fingerprint v2 does not know result value class 'X'; version bump required
```

This keeps a future 0.12 locator or value kind out of the digest by accident: without it, a new class whose fields happened to be
default-valued would be encoded by `model_dump` and the digest would absorb a shape no reviewed format defined. The same closure
applies to fields: `_guard_future_fields` stays in force for every record kind, so a new required field, or a new optional field
holding a non-default value, is refused rather than omitted (`run_fingerprint.py:68-109`), and computed fields, populated extras
and undeclared `model_copy` attributes remain refusals (`tests/test_cli_fingerprint_v1_fail_closed.py:64-109`).

### 4.2 No path, folder, file or workspace identity

The manifest path is envelope metadata only and never enters the digest (`run_fingerprint.py:163-171`;
`tests/test_cli_fingerprint_golden.py:186-197`). Artifact paths are recorded strings, included as recorded; nothing is resolved, stat'ed,
opened or hashed. A directory artifact contributes its recorded `runevidence-directory-v1` digest and size, not a directory walk
(`tests/test_cli_fingerprint_v1_fail_closed.py:126-159`). Folder names, workspace member ids, workspace paths, file existence and
unrecorded timestamps are absent.

## 5. Consumers

No delivered consumer reads a fingerprint, so v2 becomes an identity for nothing but the fingerprint routes. The derived SQLite cache keys
manifests by the SHA-256 of the raw snapshot (`src/runevidence/db_export.py:49`, `56`, `162`). The workspace derives member identity from
paths (`src/runevidence/workspace.py:545`, `574`, `587-591`). `impact-diff` and `review-diff` compare `model_dump` with typed equality
(`run_impact_diff.py:39-49`), which is why they already accept 0.1-0.11 while v1 refuses them. `claim`, `lineage`, `coverage`, `report`
and `compare` read recorded fields directly. v2 does not replace `impact-diff` or move it onto the fingerprint: `impact-diff` answers which
claims need review, fingerprint answers whether this is the same recorded record. No dedupe, cache key, lock, database row or workspace
reference uses a fingerprint, so no stored digest migrates.

## 6. CLI and explanation

### 6.1 Routes and exit codes

Both routes call the same entry point with the loaded manifest, so both select the format identically and inherit the caps. Exit codes are
unchanged (`cli.py:768-814`, `818-905`): `0` for a produced fingerprint or a matching comparison, `1` for an `--expect` mismatch or a
differing comparison, `2` for invalid input, `FingerprintError`, a cap or a mixed-format comparison. A 0.1 and a 0.2 manifest both exit
`0` after this change; the 0.1 output is byte-identical to today's, and the 0.2 output is the same envelope with `semantic_format` set to
`recorded-manifest-v2`.

### 6.2 `--expect`

The option compares the produced digest with a 64-hex pin using `hmac.compare_digest` (`cli.py:772-781`, `793-804`). Because the digest
already reflects the selected format, a pin is format-specific without a new flag: a v1 pin cannot match a v2 digest short of a SHA-256
collision. The help text loses "recorded v1" and says "recorded fingerprint". The `verification` block, its keys and its note are
unchanged.

### 6.3 `--explain`

`explain_fingerprint_difference` (`run_fingerprint_explain.py:46-92`) gains a format-aware record builder. For v2 it uses the v2
projection and object namespace, and it rejects a pair whose formats differ before building either side. Classification is unchanged:
`added`, `removed`, `retyped`, `modified`, with `changed_fields` naming top-level fields only.

Nested changes stay coarse on purpose. A change inside `conditions`, `metric_definition` or `environment` reports the top-level name and
no sub-field names, so the explanation never grows a second, unreviewed vocabulary of nested paths. A locator or structured value change
reports `locator` or `value`. Parity is enforced per format: after computing equality, the route compares "any structural change" with
"not equal" and refuses on disagreement (`cli.py:868-876`). v1 keeps its delivered sentence; v2 adds the same sentence with `v2`.
Redaction is unchanged and still applies only after parity (`cli.py:877-879`, `run_fingerprint_explain.py:96-122`), including the
post-redaction sort that stops hidden notes from reordering public rows (`run_fingerprint_explain.py:117-121`,
`tests/test_cli_fingerprint_explain_order_privacy.py:46-64`).

### 6.4 Note, help text and envelope

`format_fingerprint` already prints `Recorded semantic format:` from the envelope (`run_fingerprint.py:187-197`), so its shape does not
change. v2 adds its own note:

```text
SHA-256 of normalized recorded manifest assertions only, not a digest of the source JSON
file or any artifact contents. The v2 projection is frozen to the recorded fields of schema
0.2 through 0.11, including run conditions, dataset labels, metric definitions and
structured locators and values; optional future fields at their defaults are ignored and
non-default new fields require a new fingerprint format. Identical fingerprints are not
scientific reproducibility or file-integrity proof. No file besides the manifest was read,
no artifact was opened, and no data was modified. Run 'runevidence validate' separately
before trusting evidence.
```

The v1 note stays byte-identical, including its sentence about the original schema-0.1 projection. The comparison note is selected per
format: v1 keeps its delivered sentence, v2 says the same about `recorded-manifest-v2`, and both keep the "not scientific validation",
"run validate separately" and `--show-notes` sentences (`cli.py:880-886`). The envelope keys do not change: `manifest`, `fingerprint` with
`algorithm` (still `sha256`), `semantic_format`, `digest`, `objects`, `relationships`, and `note`.

## 7. Migration, refusals and fixed texts

### 7.1 Migration consequence

`schema_version` is inside the manifest tuple in both formats (section 2.2), so a relabel is a recorded change in v2. `migrate --to 0.2`
on a 0.1 manifest changes both format and version. `migrate --to 0.3` from 0.2 keeps v2 but changes `schema_version`, so the digest
changes even when no field content changed. This is intended and is why v1's guard existed: excluding `schema_version` would let a
relabel keep a digest, exactly the silence the guard prevents, and would make v2's manifest tuple differ from v1's for no recorded
gain. Operators refresh `--expect` pins after a migration; the mismatch is exit 1, not a silent pass, and a relabel pair is pinned in
section 9.1.

### 7.2 Refusals

| Trigger | Text | Exit |
| --- | --- | --- |
| schema outside 0.2-0.11 (programmatic) | `fingerprint v2 only accepts manifest schema 0.2 through 0.11; explicit version decision required` | 2 |
| duplicate id, fingerprint / explain | `duplicate object ID 'x'; refusing ambiguous fingerprint` / `duplicate object ID 'x'; refusing ambiguous explanation` | 2 |
| unknown relationship type | `fingerprint v2 does not know relationship type 'x'; version bump required` | 2 |
| unknown locator class | `fingerprint v2 does not know locator class 'X'; version bump required` | 2 |
| unknown result value class | `fingerprint v2 does not know result value class 'X'; version bump required` | 2 |
| new required or removed field | `fingerprint v2 cannot encode new required <kind> field 'x'; version bump required` / `fingerprint v2 <kind> schema removed fields: [...]` | 2 |
| computed, extra or undeclared field | `fingerprint v2 cannot encode computed <kind> fields: [...]; version bump required`, with parallel `extra` and `undeclared` texts | 2 |
| new non-default field | `fingerprint v2 cannot encode non-default new <kind> field 'x'; version bump required` | 2 |
| unsupported value type | `unsupported recorded fingerprint v2 value type: X` | 2 |
| any of the four caps | the texts in section 3.5 | 2 |
| mixed formats in `fingerprint-compare` | `fingerprint algorithms or semantic formats differ` | 2 |
| explanation parity | `fingerprint v2 equality and its structural explanation disagree` | 2 |
| `--show-notes` without `--explain` | delivered sentence, unchanged | 2 |
| `--expect` not 64 hex | delivered sentence, unchanged | 2 |
| canonicalization wrapper | `cannot canonically fingerprint this recorded manifest` | 2 |

`<kind>` is one of `manifest`, `project`, `run`, `artifact`, `result`, `evidence`, `relationship`, `locator` or `value`. v1 rows keep
their exact delivered text with the `v1` spelling; only the v2 rows are new. The mixed-format sentence is delivered today and unreachable,
becomes reachable for a 0.1 versus 0.2 comparison, and is kept unchanged.

These must not change: v1's schema guard, field tables, note and digest bytes; the `--expect` shape sentence, the `--show-notes` sentence
and the `verification` note; the v1 comparison note, parity sentence and duplicate-id pair; the envelope key set and text renderer shape.

## 8. Per-module admission checklist

| Surface | Anchor | Change |
| --- | --- | --- |
| `models.py`, `schema/`, `migrate.py` | all | No change: no field, class, literal, schema file, target or pin. |
| `run_fingerprint.py` | `21-39`, `42-129`, `132-184` | Add the v2 format string, v2 field table, locator and value tables, caps and selector. Keep v1 bytes identical. |
| `run_fingerprint_explain.py` | `14-16`, `19-38` | Add the v2 record builder and format argument; keep the v1 explanation identical. |
| `cli.py` | `768-814`, `818-905`, `4208-4220` | Per-format note and parity text, per-format byte check, `--expect` wording, both explanation paths. |
| `tests/test_cli_fingerprint_v2_golden.py`, `..._v2_fail_closed.py`, `..._format_selection.py` | new | Hand-fixed digests and invariance; unknown shape, field, relabel and cap refusals; selection matrix. |
| `tests/test_cli_fingerprint_v1_stability.py` | `124-128` | Move "future version never borrows v1" from 0.2 to an unsupported version, and add the v2 counterpart. |
| `tests/test_cli_manifest_0_5_routes.py`, `tests/test_cli_locator_0_3.py` | `128-142`, `299` | Flip the 0.5 and 0.3 expectations to v2 success, keeping one route-level refusal case. |
| `tests/test_cli_fingerprint_golden.py` | `68-87` | Unchanged constants and unchanged v1 assertions. |
| `tests/test_experimental_cli_parser_contract.py` | `230` | Recompute `CLI_HASH` as an LF/CRLF pair; move the current pair to the historical set. |
| `docs/fingerprint-formats.md` | new | Both algorithms, field tables, caps, stability contract, and a release note stating no version bump or tag. |
| `README.md`, `docs/schema-0.4-csv-cell.md`, `docs/comparability-schema-0.2.md`, `tests/test_docs_contract.py` | `411-412`, `263-264`, `214-215`, `14-30`, `137-154` | State the schema-to-format rule, link the new page, replace the two "v1 rejects 0.2+" sentences, and assert the page is linked. |

No new CLI flag is added, so no README flag row or docs-contract flag assertion changes beyond the route description, and `READER_HASH`
does not move because `tests/test_experimental_staged_reader.py` is untouched.

## 9. Verification plan

### 9.1 Hand-fixed v2 vectors, invariance and sensitivity

Constants are written down independently of the production canonicalizer, as the v1 goldens were
(`tests/test_cli_fingerprint_golden.py:1-6`, `68-87`). The minimum set: 0.2 project only (format selection and the empty projection); 0.2
full conditions with a nested `environment`; 0.2 `dataset_id` plus `metric_definition`; 0.3 `jsonl`; 0.4 `csv-cell`; 0.5 scalar; 0.6
string; 0.7 histogram; 0.8 image and audio; 0.9 tensor; 0.10 TF2 image and audio with an `element`; 0.11 TF2 histogram; a 0.2 versus 0.3
relabel pair (`schema_version` is inside the digest); the typed-number set on 0.2 (bool, int, float, `NaN`, infinities, `-0.0`); and all
twelve delivered v1 constants as 0.1 controls.

Reordering runs, artifacts, results, evidence, relationships, dict members and shorthand members must not change the digest; duplicating a
shorthand member or a relationship row must not change it; changing one recorded value must change it. Timezones stay
representation-preserving, with `Z` and `+00:00` equal and `+01:00` different, as in v1 (`tests/test_cli_fingerprint_golden.py:145-161`).

### 9.2 Fail closed, v1 stability and explanation parity

Each of a computed field, populated extra, undeclared attribute, new required field, new non-default optional field, removed field,
unknown relationship type, unknown locator class, unknown value class, kind/class mismatch, duplicate id and programmatic schema outside
0.2-0.11 exits 2 with the matching text and produces no digest. Each cap accepts its exact value and refuses one unit past it, and never
writes a truncated result.

The twelve v1 goldens, the v1 note, envelope, explanation text and 0.1 refusal paths stay identical; the delivered tests run with their
constants unchanged and no delivered assertion is edited to accommodate v2. For every v2 vector pair, `--explain` reports a change if and
only if the digests differ, summary counts match rows, rows are deterministic, a change inside `conditions` or `environment` reports
`conditions` and no nested name, and redaction, `None` versus `""`, and post-redaction ordering hold. A 0.1 versus 0.2 pair refuses before
either explanation is built.

### 9.3 Route matrix, mutation probes, suites and packaging

Both routes over 0.1, 0.2, 0.3, 0.5, 0.7 and 0.11 manifests: exit 0, correct `semantic_format`, `--json` parses, text stays bounded and
escaped, and no artifact file is opened. A spy on `open`, `Path.read_bytes`, `Path.stat`, `Path.exists`, `urlopen` and `socket.connect`
confirms the no-I/O property for v2, as delivered for v1 (`tests/test_cli_fingerprint_v1_fail_closed.py:126-159`).

Each mutation probe must be killed by a named test: drop `conditions` from the run tuple; drop `environment` contents; drop `dataset_id`;
treat an object locator as null; drop a value's `sha256`; drop `schema_version` from the manifest tuple; encode locators by `model_dump`
instead of the closed table; disable the tagged-value counter; disable the mixed-format check; let the explanation use v1 records for v2;
remove evidence de-duplication; collapse `None` and `""` notes.

Focused tests, then the full suite on 3.12, then the full suite on Python 3.10 with pydantic 2.6. No new dependency: the change uses
`hashlib`, `json`, `math` and `datetime` only. Packaging smoke on a clean clone: build the core wheel, install it in a fresh venv,
fingerprint a 0.1, a 0.2 and a 0.11 manifest, and check exit codes, digests, the absence of any artifact read, and the docs contract.

## 10. Decisions requested

One decision is requested: **admit `recorded-manifest-v2` as a new public fingerprint format.** It adds one `semantic_format` value, one
v2 explanation mode, four caps and their texts, and the docs that describe them. It adds no schema version, field, locator kind, value
kind, CLI route, flag or dependency.

The explicit version decision this queue item required is: **the fingerprint gains a semantic format, not a schema.**
`recorded-manifest-v2` is an algorithm identifier in the envelope. Schemas 0.2-0.11 are unchanged and not versioned by this work; 0.1
keeps `recorded-manifest-v1` byte-identically. Supporting decisions:

1. **Selection by schema string**, because 0.2 and 0.3 load as the base `Manifest`; a class check would misroute them.
2. **`schema_version` stays in the v2 projection**, for v1 parity and so a relabel cannot keep a digest; pins are refreshed after `migrate`.
3. **Structured values 0.7-0.11 are included**, because they are values of an already-included field and v2 would otherwise refuse legal manifests.
4. **Four caps, as in section 3.5**: 64 MiB bytes, 100,000 objects, 100,000 relationships, 4,000,000 tagged values.
5. **No new flag and no v1 cap**: the format follows the manifest, and v1's accepted inputs must not shrink.

## 11. Non-goals

- No new schema version, no 0.12, no field, locator kind, value kind or finding code, and no edit to any frozen schema file or pin.
- No change to v1: not its projection, tags, ordering, note, envelope, goldens, refusals or accepted inputs, including its lack of caps.
- No digest of manifest bytes, artifact bytes, directory contents, file existence, mtimes, on-disk sizes, folder names, workspace paths,
  membership or a workspace digest.
- No reading, decoding, verifying or hashing of any artifact, event file, media payload or tensor; recorded digests are hashed as recorded
  strings only.
- No computed claim state, coverage flag, review verdict, comparability verdict, checker finding, stats summary or report text in the
  projection.
- No comparison across formats, no cross-format equivalence map, no migration of stored digests, and no fingerprint identity for SQLite, the
  workspace, a cache, a lock, dedupe or a claim route.
- No signing, key management, attestation or reproducibility claim: a matching digest means only "the same recorded assertions under the
  same frozen format".
- No normalization of Unicode, paths, numbers beyond `repr`, datetimes beyond `isoformat`, notes beyond de-duplication, or any new CLI
  route, `--format`, config key or exit code.
