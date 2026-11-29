# Recorded fingerprint v2 for schema 0.2: design RFC

Status: draft for review, not admitted. Format: `recorded-manifest-v2`, algorithm `sha256`,
scope schema 0.2 only. Base: `acc58df`; `recorded-manifest-v1` remains the schema 0.1 format,
byte for byte unchanged.

## 0. Decision summary

1. Add `recorded-manifest-v2`, selected only when `schema_version` is exactly `"0.2"`. Schema
   0.1 stays on v1 byte for byte; schemas 0.3 to 0.11 keep the delivered refusal and text.
2. Project the v1 fields plus `Run.conditions`, `Artifact.dataset_id` and
   `Result.metric_definition`, with presence tags for every 0.2 slot whose absence differs from
   a value or null: the six `RunConditions` members, the `conditions` parent, `dataset_id`,
   `metric_definition`, and the protocol and metric members. Required nested IDs encode as
   `("present", tag(str))`, never as bare tags.
3. Do not hash `schema_version` or add a manifest row. Add literal field tables and fail-closed
   guards that check stored state and declared presence together: `model_construct` can store a
   value outside `model_fields_set`, omit a required member, or leave a name declared with no
   stored value after `del obj.field`, so every declared name must have one and the projection
   reads checked presence, never `getattr` with a default.
4. Keep v1 canonicalization and add three v2 rules: exact-string mapping keys, a 64-level value
   depth, and no code point in U+D800-U+DFFF, because `ensure_ascii=True` makes surrogate
   spellings collide with astral characters.
5. Bound work in one deterministic traversal: 25,000 objects, 50,000 relationships, 2,000,000
   visits, 1,000,000 tagged tuples, 1 MiB of UTF-8 per string, 256 MiB of canonical bytes and
   depth 64, each charged inside that single tagging walk, so the first limit reached in
   encounter order supplies the text. Raw parsing stays unbounded and v1 stays uncapped.
6. Refuse duplicate IDs with a text naming only the `id` field and the refused record's kind.
   Route `fingerprint`, `fingerprint-compare`, `--expect` and `--explain` by schema string, keep
   mixed 0.1/0.2 comparison refused, and keep `changed == (not matched)`
   (`src/runevidence/cli.py:869-870`).
7. Because v2 has no additive tolerance, a later field on a shared model (`Project`, `Run`,
   `Artifact`, `Result`, `EvidenceReference`, `Relationship`) stops 0.2 fingerprinting and needs
   a v3 format.

## 1. Problem and scope

`runevidence fingerprint` hashes the loaded representation under schema 0.1 only: the guard is
`manifest.schema_version != "0.1"` (`src/runevidence/run_fingerprint.py:140-141`), so valid 0.2
manifests cannot be fingerprinted. Schema 0.2 adds three top-level record fields:

| Record | Field | Model anchor | Schema anchor |
| --- | --- | --- | --- |
| `Run` | `conditions` | `src/runevidence/models.py:645` | `schema/runevidence-0.2.schema.json:498-500` |
| `Artifact` | `dataset_id` | `src/runevidence/models.py:694-701` | `schema/runevidence-0.2.schema.json:121-127` |
| `Result` | `metric_definition` | `src/runevidence/models.py:1504` | `schema/runevidence-0.2.schema.json:434-444` |

`Project`, `EvidenceReference` and `Relationship` are unchanged. Scope is 0.2 only: a 0.2
manifest cannot carry a structured result value (`Result.value` is `Scalar`,
`src/runevidence/models.py:129`, `:1491`) or a structured locator (the 0.2 branch rejects
`JsonlLocator`, `src/runevidence/models.py:2478-2482`). String locators stay legal and hash as
strings; the caps below are an inferred policy envelope.

## 2. Admission decision and stability contract

`recorded-manifest-v2` is a public, stable semantic format for schema 0.2 only, not a
replacement for v1 and not a multi-version format.

- The v2 tables, presence encoding, canonicalization, texts and caps are frozen at merge; a
  change needs `recorded-manifest-v3` and a new admission decision, and a cap raise may use an
  amendment if every admitted input keeps its digest.
- v2 accepts exactly the 0.2 surface with no additive tolerance: a future model field is refused
  even at its default, because presence can be semantic, and a later field on a shared model
  breaks 0.2 fingerprinting until v3 admits it.
- The caps are an admission envelope, not a parsing bound: `load_manifest` reads the whole file
  (`src/runevidence/manifest.py:373-403`) unbounded, so above a cap a manifest is still valid for
  `validate` and exits 2 under `fingerprint` v2.

## 3. Format selection and compatibility

Selection uses exact string equality, never numeric parsing: `"0.1"` uses `recorded-manifest-v1`
byte for byte, `"0.2"` uses `recorded-manifest-v2`, and `"0.3"` to `"0.11"` exit 2. The direct
v2 entry checks `schema_version` before the root-model and guard checks, so a 0.3 manifest gets
the non-0.2 text, never a guard text.

The 0.3+ text is exactly `fingerprint v1 only accepts manifest schema 0.1; explicit version
decision required` (`src/runevidence/run_fingerprint.py:141`); it is asserted for 0.3 at
`tests/test_schema_0_3.py:271-278` and byte-identically for 0.4 and 0.5
(`tests/test_cli_manifest_0_4_routes.py:123-137`, `tests/test_cli_manifest_0_5_routes.py:128-142`,
`tests/test_migrate_0_5.py:634-648`), and stays unchanged even for later schemas.

`fingerprint-compare` fingerprints each operand under its own dispatch before comparing formats
(`src/runevidence/cli.py:838-855`), so a 0.1 against 0.3+ pair exits 2 with the 0.3+ text and
`fingerprint algorithms or semantic formats differ` is reachable only when both operands
fingerprint, that is 0.1 against 0.2; a direct v2 call with 0.1 gets the non-0.2 text. `--expect`
stays a 64-hex comparison (`src/runevidence/cli.py:772-781`), so a pin from the other format is a
mismatch (exit 1). `migrate --to 0.2` rewrites only `schema_version`
(`src/runevidence/migrate.py:8`, `src/runevidence/migrate.py:190-192`), so the recorded
assertions do not change, but the format changes from v1 to v2, so a pin taken before migration
must be re-taken after it. There is no `--to 0.1` target: `TARGET_VERSIONS` starts at 0.2
(`src/runevidence/migrate.py:54-64`, `src/runevidence/cli.py:2670`).

## 4. v1 and v2 field matrix

v2 keeps every v1 field (`src/runevidence/run_fingerprint.py:27-37`):

| Kind | v1 fields | v2 delta |
| --- | --- | --- |
| `project` | `id`, `name`, `description`, `tags`, `metadata` | none |
| `run` | `id`, `name`, `started_at`, `params`, `metadata` | `conditions` |
| `artifact` | `id`, `path`, `artifact_type`, `digest_format`, `sha256`, `size_bytes`, `volatile`, `kind`, `run_id`, `metadata` | `dataset_id` |
| `result` | `id`, `run_id`, `name`, `value`, `artifact_id`, `locator`, `metadata` | `metric_definition` |
| `evidence` | `id`, `claim`, `supports`, `contradicts`, `source`, `metadata` | none |
| `relationship` | `source`, `target`, `type`, `note` | none |

The manifest table keeps `schema_version` for guards (`src/runevidence/run_fingerprint.py:35`),
but the payload contains only `semantic_format`, `objects` and `relationships`
(`src/runevidence/run_fingerprint.py:152-158`), so explain parity needs no manifest row. A
relationship `note` is hashed data; the note footer printed by `format_fingerprint`
(`src/runevidence/run_fingerprint.py:172-182`) is presentation only and never enters the payload.

Nested models: `RunConditions` (six members; `src/runevidence/models.py:585-624`),
`EvaluationProtocol` (`protocol_id`, `version`; `:535-556`) and `MetricDefinition` (four
members; `:559-582`). `environment` is free-form `dict[str, Any]` (`:611`); the 16 KiB, depth 8
and 1024-character bounds in `docs/comparability-schema-0.2.md:71-74` are comparison-time, not
loader bounds, and v2 projects the whole value under §7.

## 5. v2 projection and presence encoding

Projection is one pass: values are tagged with the §7 v2 tagger
(`src/runevidence/run_fingerprint.py:42-65` is the frozen value rules), and a record is built as
`("dict", tuple(sorted(fields.items())))`, where `fields` maps each frozen field to its tagged
value or presence tag, and presence tags are never re-tagged.

| Slot | Absent | Explicit null | Present |
| --- | --- | --- | --- |
| `Run.conditions` | `("absent",)` | invalid | `("present", conditions_record)` |
| `conditions.evaluation_split` | `("absent",)` | `("null",)` | `("present", tag(str))` |
| `conditions.evaluation_protocol` | `("absent",)` | `("null",)` | `("present", protocol_record)` |
| `conditions.evaluation_dataset_artifact_id` | `("absent",)` | invalid | `("present", tag(str))` |
| `conditions.model_checkpoint_artifact_id` | `("absent",)` | invalid | `("present", tag(str))` |
| `conditions.source_revision` | `("absent",)` | `("null",)` | `("present", tag(str))` |
| `conditions.environment` | `("absent",)` | `("null",)` | `("present", tag(dict))` |
| `Artifact.dataset_id` | `("absent",)` | invalid | `("present", tag(str))` |
| `Result.metric_definition` | `("absent",)` | `("null",)` | `("present", metric_record)` |
| `EvaluationProtocol.protocol_id` | missing-required | missing-required | `("present", tag(str))` |
| `MetricDefinition.definition_id` | missing-required | missing-required | `("present", tag(str))` |

Required nested IDs are presence-wrapped, never bare: their encoded form is
`("present", ("str", value))`, not `("str", value)`. Protocol `version` and metric
`higher_is_better`, `averaging` and `version` use `("absent",)` and `("present", tag(...))`;
explicit null is invalid for all four. An explicit-null `protocol_id` has no null spelling and
gets the missing-required text, so the explicit-null protocol text covers `version` only.

Null rules are facts: four condition members are nullable (`src/runevidence/models.py:606-611`),
selectors and `Artifact.dataset_id` reject null (`:618-624`, `:713-716`), and
`Result.metric_definition` accepts null with presence (`tests/test_manifest_0_2.py:345-350`).

Presence survives validation: Pydantic records supplied keys in `model_fields_set` (the 0.2 dump
helpers read it at `src/runevidence/models.py:230-246`), omitted and empty `conditions` differ at
`tests/test_manifest_0_2.py:227-232`, and a nonempty object is present at `:240-262`. v2 reads
`name in declared` and `stored[name]`, never `getattr(obj, name, default)`; §6 proves it exists.

`conditions: {}` is present but empty: absent and empty both fall back per dimension, but the
empty parent is a recorded shape and a real change (`docs/comparability-schema-0.2.md:58-64`,
`docs/comparability-schema-0.2.md:261-264`), so v2 distinguishes them. For v1 fields, absent
optional values such as `Run.name` tag as `("null",)` and are not presence-sensitive.

## 6. Stored-state and presence guards

Every model reached by the projection has a literal field table and a guard. Tables are code
literals, never derived from `model_fields`, and the expected model is matched with
`type(value) is Expected`, not `isinstance`: a subclass, a dict or any other value is refused with
that kind's non-model text. The 0.2 root is the base `Manifest` (`src/runevidence/manifest.py:330-347`).

For one model, let `T` be its frozen table, `stored = obj.__dict__` and
`declared = obj.model_fields_set`. The guard refuses, in order:

1. non-empty `model_computed_fields`;
2. non-empty `__pydantic_extra__`;
3. a `stored` key outside `model_fields` (undeclared field, e.g. a `model_copy` update);
4. a `declared` member outside `model_fields` (a presence set built by
   `model_construct(_fields_set=...)`);
5. a frozen field missing from `model_fields` (removed field);
6. a `model_fields` key outside `T` (new declared field, at default or not);
7. a `declared` member with no `stored` value, in any guarded model including `Run.conditions`:
   `del obj.field` leaves the name in `model_fields_set` while removing the value, so `getattr`
   would raise `AttributeError`; it precedes rule 8, so a deleted required field gets this text;
8. a required field of `T` missing from `stored` (the `model_construct` hole), refused with the
   missing-required text;
9. a `stored` field absent from `declared` whose value is not the declared default, compared
   type-aware as `type(value) is type(default) and value == default`, so `0`, `0.0` and `False`
   never stand in; a required field has no default, so storing one outside `declared` refuses
   with the stored-state text;
10. a value that is `None` while in `declared` for a slot that forbids explicit null (§5 texts);
11. a `conditions`, `evaluation_protocol` or `metric_definition` value that is neither `None`
    nor the exact expected model (its kind's non-model text);
12. a top-level `id` that is not a `str` (the id text), or a required nested `protocol_id` or
    `definition_id` that is not (the missing-required text, which also covers explicit null);
13. a `rel.type` that does not satisfy `type(rel.type) is RelationshipType`; a plain string,
    `None` or a subclass gets the unknown-type text even when it spells a known name.

The table rule is stricter than v1, which ignores a new declared field at its default
(`src/runevidence/run_fingerprint.py:100-109`): v2 refuses it because an explicit default may
carry presence meaning.

| `<kind>` | Model | Frozen fields |
| --- | --- | --- |
| `manifest` | `Manifest` | `schema_version`, `project`, `runs`, `artifacts`, `results`, `evidence`, `relationships` |
| `run_conditions` | `RunConditions` | the six fields in §4 |
| `evaluation_protocol` | `EvaluationProtocol` | `protocol_id`, `version` |
| `metric_definition` | `MetricDefinition` | `definition_id`, `higher_is_better`, `averaging`, `version` |
| top-level kinds | `Project`, `Run`, `Artifact`, `Result`, `EvidenceReference`, `Relationship` | their §4 tables |

A top-level record that is not the exact model gets its kind's non-model text, a forbidden null
gets the slot's text, and a missing required nested ID gets the missing-required text. The
admitted relationship type values are exactly `produced_by`, `input_to`, `result_of`,
`reported_in`, `derived_from`, `supports` and `contradicts` (`src/runevidence/models.py:2189-2196`,
`src/runevidence/run_fingerprint.py:38-40`), so a new enum member needs v3. Scalar grammar and
container shapes stay with the loader: a `model_construct` list under `environment` (declared
`dict[str, Any]`) is hashed as a list, not refused, which stays injective because the tag records
the actual type.

## 7. Canonicalization

v2 uses its own tagger, a frozen copy of the v1 value rules
(`src/runevidence/run_fingerprint.py:42-65`), never the v1 function itself: mappings tag as
`("dict", tuple(sorted((key, tag(value)))))`, lists and tuples alike as `("list", tuple(tag(item)))`,
`None` as `("null",)`, `bool` before `int`, `int` as `("int", value)`, finite floats as
`("float", repr(value))`, NaN and infinities as `"NaN"`, `"Infinity"` and `"-Infinity"`, dates
and datetimes as `("date", value.isoformat())`, and strings as `("str", value)`, with `repr`
preserving `-0.0` and shortest round-trip spelling. Equal list and tuple items share a digest by
design; a set, bytes or other container is an unsupported value.

First, every mapping key must satisfy `type(key) is str`, refused with the fixed key text. v1's
tagger coerces with `str(key)` (`src/runevidence/run_fingerprint.py:45`) and raises
`unsupported recorded fingerprint v1 value type: <type>`, so `{1: "a"}` and `{"1": "a"}` would
share a digest and a type name would be echoed; v2 refuses both with value-free texts, and JSON
objects produce string keys, so the guard covers mutation and `model_copy`.

Second, depth is enforced inside the §8 traversal, never in a pre-pass: an iterative depth-first
walk with an explicit stack of frames, each carrying its container depth, where a scalar is
depth 0, a top-level container is depth 1, each nested container adds 1, and record and presence
wrappers do not count. A container entered at depth 65 refuses the depth text. A shared DAG is
walked per occurrence, so cycles and wide DAGs are bounded by the §8 counters, not by path
count; depth 64 is an inference from the v1 tagger, which succeeds at 64 and hits
`RecursionError` at 500 under the default recursion limit of 1000.

Third, refuse, anywhere in the projected tree, any string containing a code point in
U+D800-U+DFFF, including mapping keys, record IDs and relationship fields, with `fingerprint v2
refuses strings containing Unicode surrogate code points`. `json.dumps(ensure_ascii=True)` writes
U+1F600 as the two escapes `\ud83d\ude00`; a Python string holding those two code points
separately is a different value with identical bytes, so two distinct tagged values would share
a digest. Refusing every surrogate makes the escape map one-to-one on the admitted domain:
U+1F600 writes one escape pair, and a literal backslash is escaped as `\\`. Unpaired
`\uD800`-style escapes survive `json.loads` (`src/runevidence/manifest.py:413-414`), and
programmatic construction can inject either spelling. v2 applies no NFC/NFD folding: U+00E9 and
U+0065 U+0301 stay distinct with different digests, because v2 identifies stored code points,
and folding would create the same class of deliberate collision.

Canonical bytes are the ASCII encoding of `json.dumps(payload, ensure_ascii=True,
allow_nan=False, separators=(",", ":"), sort_keys=True)`, where `payload` is exactly
`{"semantic_format": "recorded-manifest-v2", "objects": objects, "relationships": relationships}`.
Objects are `(id, kind, frozen_record)` sorted by `id`; relationships are unique
`(type, source, target, note)` rows, with `type` as the member's `rel.type.value`, sorted by
`(type, source, target, note is not None, note or "")`, matching
`src/runevidence/run_fingerprint.py:121-129`: duplicate rows collapse and `None` and `""` notes
stay distinct. Evidence `supports` and `contradicts` are sorted and deduplicated before tagging
(`src/runevidence/run_fingerprint.py:115-117`).

`schema_version` is not in the payload; a future multi-schema v2 must revisit this. For a
0.2-only format, relabelling cannot collide: 0.3 to 0.11 changes the validation path and fails
or is refused; 0.1 with a 0.2 field present fails the 0.1 guard at
`src/runevidence/models.py:2240-2249`; and a 0.2 manifest with no 0.2 fields relabelled to 0.1
hashes under v1, a different `semantic_format`.

## 8. Caps and enforcement point

Caps are an admission envelope checked inside the one traversal: they bound cardinality, depth,
per-string bytes, the encoded total and the work those imply, not parsing or work already done
where a counter trips; v1 stays uncapped and keeps its `RecursionError` mapping to `cannot
canonically fingerprint this recorded manifest` (`src/runevidence/run_fingerprint.py:161-162`).

| Cap | Value | Bounds |
| --- | --- | --- |
| Objects | 25,000 | indexed records: project plus runs, artifacts, results and evidence, one per unique ID |
| Relationships | 50,000 | unique typed rows after note-preserving dedup |
| Projection visits | 2,000,000 | occurrences entered by the §8 traversal, including mapping keys, record wrappers and relationship rows before deduplication |
| Tagged values | 1,000,000 | tuple instances, counted as each tuple is emitted |
| String bytes | 1,048,576 | UTF-8 bytes of one admitted string, including IDs, mapping keys and relationship fields; an independent gate, never part of the canonical total |
| Canonical bytes | 268,435,456 | `Σ(len(row) + 1)` over every emitted object and relationship row; string bytes are already inside `len(row)` |
| Depth | 64 | raw field value container levels, excluding record and presence wrappers |

Admission runs in this order:

1. Index records in the fixed order `project`, `run`, `artifact`, `result`, `evidence`: exact-model
   check, §6 guard and ID string admission first, then read the stored `id`, count, check
   duplicates and index. Nothing is keyed before admission: a missing `id` gets the
   missing-required or declared-without-stored text, a non-string `id` the id text, a 500 MB `id`
   the string-byte text, and the 25,001st record or a duplicate refuses before projection.
2. Project records in sorted ID order with the traversal below, and the first limit reached
   decides the text.
3. Guard each relationship, admit `type`, `source`, `target` and `note` through the same string
   gate, charge them to the same visit and byte counters, and count each row per occurrence
   before deduplication: rows are plain JSON arrays, so they contribute visits, bytes and string
   checks but no tagged values. Then encode unique rows and concatenate only after every row
   passes.

### The one traversal

A single iterative depth-first walk visits every occurrence, not every unique object: each
occurrence of a mapping, sequence, string, scalar, presence wrapper, record wrapper, mapping key
and field pair is entered exactly once, with no memoization by identity and no second pass, so a
shared node costs one visit per occurrence. At every entered node the checks run in exactly this
order:

1. depth: if the node is a container whose level exceeds 64, refuse the depth text;
2. visit: increment the single visit counter and refuse the visit text above 2,000,000;
3. tuples: emit the node's tuple(s), add to the tuple counter, and refuse the tuple text above
   1,000,000;
4. bytes: charge the node's encoded bytes, and a completed row's separator byte, to the single
   byte counter, and refuse the byte text above 268,435,456.

The first limit reached in that order decides the text, and the walk stops there. A string node
also passes the §7 surrogate scan and the 1 MiB gate between steps 2 and 3; that gate is
independent and adds nothing to the byte counter. The walk never continues past a counter to
look for a deeper branch, so a deep branch behind more than two million shallow nodes gets the
visit or tuple text, whichever that encounter reached first, never the depth text. Traversal
order is the emitted order (record fields by name, mapping entries by key, sequences by index,
relationship fields in row order), and depth is the frame depth carried by the explicit stack.

The tagged-value unit is literal: every tuple in the record tree, including each record's outer
`("dict", ...)` and inner sorted tuple, every field pair, every presence tuple and every nested
record, mapping, sequence and scalar tag. The empty tuple is itself a tuple, so `count(()) = 1`;
a container tag therefore costs 2 plus its entries, a mapping with `n` entries costs
`2 + Σ(1 + count(value_i))` (one pair and one value tag per field), and an absent 0.2 slot costs
2 (its pair plus the `("absent",)` tag). Formally `count(tuple) = 1 + Σcount(item)` and
`count(non-tuple) = 0`.

Minimum frozen counts (object and relationship row tuples excluded): project 14; run without
conditions 16; run with empty conditions 30; run with a protocol present 37; artifact without
`dataset_id` 25, with it 26; result without `metric_definition` 19, with a metric present 30;
evidence 17; empty `RunConditions` 14; `EvaluationProtocol` with only `protocol_id` 7;
`MetricDefinition` with only `definition_id` 11; the rich run (split `"test"`, protocol
`{protocol_id: "p", version: 1}`, null `source_revision`, empty `environment`) counts 41. The
largest minimum totals at 24,999 records plus the project are 624,989 artifacts, 399,998 runs,
474,995 results and 424,997 evidence, all below 1,000,000.

### Canonical byte account

There is one account and one charge point: `C = Σ(len(row_i) + 1)` over every emitted object row
and unique relationship row, the wrapper and its punctuation excluded; the `+1` is that row's
separator, charged for the last row too, so `C` exceeds the joined row bytes by exactly one.
String bytes are counted once, inside `len(row)`: no separate string-byte total exists, and the
1 MiB per-string gate never adds to `C`.

Enforcement charges `C` through a chunked encoder with the §7 options
(`json.JSONEncoder(...).iterencode`), refusing the moment the running total would pass
268,435,456, so no over-cap row is materialized: `C` at exactly 268,435,456 is admitted and
268,435,457 refuses with the byte text before concatenation. A run whose `params` holds 43
string values of 1,048,576 NUL code points passes the per-string gate at exactly 1 MiB, but each
encodes to 6,291,456 bytes of `\u0000` escapes: 42 charge 264,241,152, the 43rd takes the account
to about 270,532,608, and the refusal happens while that row is emitted, not after 258 MiB is
materialized.

## 9. Refusals and duplicate IDs

All v2 refusals raise `FingerprintError` with one fixed text from this table; no ID, path, note,
value or type name is interpolated, and `<kind>` comes from the fixed guard set. Fingerprint and
compare errors exit 2 (`src/runevidence/checks/__init__.py:46-48`, `src/runevidence/cli.py:787-792`);
mismatch exits 1 (`src/runevidence/cli.py:794-804`).

| Case | Fixed text |
| --- | --- |
| Non-0.2 direct call | `fingerprint v2 only accepts manifest schema 0.2; explicit version decision required` |
| Computed field | `fingerprint v2 cannot encode computed <kind> fields; version bump required` |
| Extra field | `fingerprint v2 cannot encode extra <kind> fields; version bump required` |
| Undeclared stored field | `fingerprint v2 cannot encode undeclared <kind> fields; version bump required` |
| Presence outside declared schema | `fingerprint v2 refuses presence outside the <kind> schema` |
| Removed field | `fingerprint v2 <kind> schema removed fields; version bump required` |
| New field | `fingerprint v2 cannot encode new <kind> fields; version bump required` |
| Non-model record | `fingerprint v2 cannot encode a non-model <kind> value` |
| Explicit-null conditions parent | `fingerprint v2 cannot encode an explicit-null run conditions object` |
| Explicit-null dataset ID | `fingerprint v2 cannot encode an explicit-null artifact dataset_id` |
| Explicit-null selector | `fingerprint v2 cannot encode an explicit-null condition selector` |
| Explicit-null protocol `version` | `fingerprint v2 cannot encode an explicit-null evaluation protocol member` |
| Explicit-null metric member | `fingerprint v2 cannot encode an explicit-null metric definition member` |
| Missing required member | `fingerprint v2 refuses a missing required <kind> member` |
| Declared presence without a stored value | `fingerprint v2 refuses <kind> declared presence without a stored value` |
| Non-string id field | `fingerprint v2 requires a string id field` |
| Stored state outside presence set | `fingerprint v2 refuses stored <kind> state outside its presence set` |
| Non-string mapping key | `fingerprint v2 requires string mapping keys` |
| Unicode surrogate | `fingerprint v2 refuses strings containing Unicode surrogate code points` |
| Depth exceeded | `fingerprint v2 exceeds maximum value nesting depth 64` |
| Unsupported value type | `fingerprint v2 cannot encode a value of this type` |
| Unknown relationship type | `fingerprint v2 does not know this relationship type; version bump required` |
| Object cap | `fingerprint v2 refuses more than 25000 objects` |
| Relationship cap | `fingerprint v2 refuses more than 50000 typed relationships` |
| Projection visit cap | `fingerprint v2 refuses more than 2000000 projection visits` |
| Tagged-value cap | `fingerprint v2 refuses more than 1000000 tagged values` |
| String byte cap | `fingerprint v2 refuses string values longer than 1048576 utf-8 bytes` |
| Canonical byte cap | `fingerprint v2 refuses canonical payloads larger than 268435456 bytes` |
| Duplicate ID | `duplicate <kind> id field; refusing ambiguous v2` |
| Final canonicalization failure | `cannot canonically fingerprint this recorded manifest` |

The duplicate text names the `id` field and the later record's kind in fixed index order; a
run/artifact collision names `artifact`. v1's text
(`src/runevidence/run_fingerprint.py:149-151`) includes `{obj.id!r}` and stays unchanged, as does
v1 explain (`src/runevidence/run_fingerprint_explain.py:29-30`); v2 explain shares the v2 text.

## 10. CLI, explain parity and verification plan

### CLI

- `fingerprint`: dispatch by `schema_version`; v1 output is byte-identical, and v2 prints
  `recorded-manifest-v2` with a note naming schema 0.2, the three added fields, unhashed
  `schema_version`, no additive tolerance and the v1 disclaimers
  (`src/runevidence/run_fingerprint.py:172-182`).
- `fingerprint-compare`: both 0.2 operands use v2, both 0.1 use v1, and mixed formats keep
  `src/runevidence/cli.py:849-855` after per-operand dispatch at `src/runevidence/cli.py:838-847`.
  The v1 parity text stays byte-identical; v2 uses `fingerprint v2 equality and its structural
  explanation disagree`, and its note names `recorded-manifest-v2`.
- `--expect` keeps its 64-hex comparison and takes the manifest's format, so its help and
  mismatch text must stop naming v1 (`src/runevidence/cli.py:4211`); `--explain` dispatches by
  schema, keeping v1 rows, redaction order and text, and v2 row shape, top-level field names and
  v2 messages.
- Help at `src/runevidence/cli.py:4208-4220` and `README.md:411-412` must say 0.1 uses v1, 0.2
  uses v2, and `fingerprint-compare` requires the same format, and the "legacy path rejects 0.2"
  sentence at `docs/comparability-schema-0.2.md:214-215` becomes the v2 scope; older RFCs stay
  historical.

### Explain parity

v2 explain compares the same records and relationship rows as v2 fingerprint: a conditions
presence change is one modified run row with `changed_fields: ["conditions"]`, `dataset_id` one
artifact row, `metric_definition` one result row, and no nested path or manifest row.

A new `explain_manifest_difference(before, after)` dispatcher is the only v2 entry: both 0.1
manifests use the delivered v1 function and text unchanged, both 0.2 use v2, a mixed pair raises
`fingerprint explanation requires the same semantic format for both manifests`, and either 0.3+
raises `fingerprint explanation only accepts manifest schemas 0.1 and 0.2; explicit version
decision required`. The delivered `explain_fingerprint_difference` keeps its v1 guard text, so a
direct 0.2 call still refuses. `format_fingerprint_explanation` gains an optional
`semantic_format` keyword: the v1 report shape and bytes are unchanged, and only the empty-result
sentence names v2.

Parity follows structurally: the digest hashes exactly the object tags and relationship rows
that explain compares. `matched` is `hmac.compare_digest(...)` (`src/runevidence/cli.py:856`)
and `changed` is `bool(object_changes or relationship_changes)` (`:869`); the command refuses
when `changed == matched` (`:870`), so a successful run satisfies `changed == (not matched)`,
with `matched=True` and `changed=False` for an identity pair. That is an inference from the
construction, not a proof against SHA-256 collisions; a guard or cap hit exits 2 first.

### Verification plan

| Area | Vectors and assertions |
| --- | --- |
| v1 stability and dispatch | Goldens at `tests/test_cli_fingerprint_golden.py:74-105` and fail-closed tests at `tests/test_cli_fingerprint_v1_fail_closed.py:64-123` stay green; 0.1 uses v1, 0.2 uses v2, 0.3 to 0.11 keep the exact text; mixed 0.1/0.2 compare exits 2; a 0.1/0.3 pair gives the 0.3+ text, not the format-differ text |
| v2 goldens and presence | Hand-fixed literals for project-only, rich 0.2, conditions absent, conditions empty, each condition null, metric absent, metric null, dataset absent, dataset present, protocol-only and metric-only records; the §8 rich run counts 41; every absent, empty and explicit-null state has a distinct digest; literals are in the test, never computed at test time |
| Guards and duplicates | `model_construct` probes for `Run`, `RunConditions`, `EvaluationProtocol` and `MetricDefinition`: a non-None stored value omitted from `_fields_set`, presence outside the model, missing required `protocol_id`/`definition_id`, explicit-null stored state, and `del obj.field` leaving declared presence for `source_revision` and for `run.conditions`, each with the declared-without-stored text and no `AttributeError`; a stored `0` against a `False` default; `Artifact.dataset_id` explicit null; `Result.metric_definition` holding a non-model value; `Project`, `EvidenceReference`, `Relationship` and the root `Manifest` each guard their own table; `{1: "a"}` versus `{"1": "a"}`, a set value and a scalar id each get their value-free text; `Run.model_construct()` with no id, a non-string id and a 2 MiB id index nothing; computed, extra, undeclared, new, non-model, plain-string and subclassed relationship-type values; refusals contain no canary; one duplicate case per multi-record kind (run, artifact, result, evidence) and one cross-kind case, with no project duplicate case |
| Depth, traversal and caps | V-CHAIN: a 3,000-level value refuses the depth text at level 65; V-MAP10M: a 10,000,000-entry mapping refuses the tagged-value text at the 1,000,001st tuple (about 500,000 entries and about 1,000,000 visits, both below their caps) during tagging; V-WIDE3M: a 3,000,000-entry mapping whose keys sort before the 65-deep chain's key refuses the tagged-value text inside the map, so the chain is never entered and no depth text appears; V-DAG60: a depth-60 fan-out-2 DAG with 2^60 root-to-leaf paths stops at the first counted cap, the tagged-value text within 1,000,001 occurrences, because every occurrence emits a tag, and never enumerates paths; cycles likewise bounded; depth 64 admitted; 1 MiB string admitted, 1 MiB + 1 byte refused; 25,000/25,001 objects, 50,000/50,001 relationships, 2,000,000/2,000,001 visits, 1,000,000/1,000,001 tuples; `C` at exactly 268,435,456 admitted and 268,435,457 refused; the 43 x 1 MiB NUL `params` run refuses with the byte text during row emission; a 5M duplicate relationship rows case hits the visit text; no hash or JSON dump after refusal; v1 uncapped |
| Explain parity and privacy | Randomized 0.2 pairs satisfy `changed == (not matched)`, including the identity pair (`matched=True`, `changed=False`); mixed and 0.3+ direct explain calls use the fixed texts; conditions presence change reports `conditions`; note redaction is unchanged (`src/runevidence/run_fingerprint_explain.py:96-122`) |

Golden digests are literals in the test file, derived twice from §5 and §7. Only
`tests/test_cli_fingerprint_v1_stability.py:124-128` asserts a 0.2 refusal; it becomes a v2
assertion plus a 0.3+ assertion, and the 0.3, 0.4 and 0.5 pins stay valid. The help change
replaces `CLI_HASH` with the new LF/CRLF pair and adds `HISTORICAL_41_ROUTE_CLI_HASH` beside
`HISTORICAL_40_ROUTE_CLI_HASH` (`tests/test_experimental_cli_parser_contract.py:267-274`, union
at `:290-295`); `ROUTES` is unchanged.

## 11. Non-goals and future decisions

- No 0.3 to 0.11 locator or structured coverage, and no multi-schema v2: a future format must
  revisit `schema_version`; configurable caps and optional additive fields stay future work.
- No pre-parse byte cap, no parsing-memory claim and no promise that a legal-but-large manifest
  is fingerprinted; above the caps it exits 2, and no artifact, directory, CSV, JSONL or
  TensorBoard file is read, since v2 hashes the loaded representation only.
- No change to v1 tables, tagging, caps, note or refusal texts, no change to `validate`,
  `inspect`, `schema`, `init`, `migrate`, `conditions`, `rehash` or `add`, and no new schema
  file: v2 is a projection format and covers shape and presence, not re-validation.
