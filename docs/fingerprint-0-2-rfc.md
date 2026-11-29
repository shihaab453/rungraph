# Recorded fingerprint v2 for schema 0.2: design RFC

Status: draft for review, not admitted. Format: `recorded-manifest-v2`, algorithm `sha256`,
scope schema 0.2 only. Base: `acc58df`; `recorded-manifest-v1` remains the schema 0.1 format,
byte for byte unchanged.

## 0. Decision summary

1. Add `recorded-manifest-v2`, selected only when `schema_version` is exactly `"0.2"`. 0.1 stays
   on v1 byte for byte; 0.3 to 0.11 keep the delivered refusal and text.
2. Project the v1 fields plus `Run.conditions`, `Artifact.dataset_id` and `Result.metric_definition`,
   with presence tags for every 0.2 slot whose absence differs from a value or null: the six
   `RunConditions` members, the `conditions` parent, `dataset_id`, `metric_definition`, and the
   protocol and metric members; required nested IDs encode as `("present", tag(str))`.
3. Do not hash `schema_version` or add a manifest row. Add literal field tables and fail-closed
   guards over stored state and declared presence: `model_construct` can store a value outside
   `model_fields_set`, omit a required member, or leave a name declared with no value after
   `del obj.field`, so the projection reads checked presence with `stored.get`, never `getattr`.
4. Keep v1 canonicalization and add three rules: string-only mapping keys (so `{"1": "a"}` is
   admitted and only the non-string spelling is refused), depth 64, and no U+D800-U+DFFF code point.
5. Bound work in one streaming traversal: 25,000 objects, 50,000 relationships, 2,000,000 visits,
   1,000,000 tagged tuples, 1 MiB per string, 256 MiB of canonical bytes and depth 64, charged in
   one order (depth, visit, tuple, byte) as each node is visited and its fragments written, with
   keys charged at enumeration and duplicates before dedup; bytes only for emitted fragments and
   unique rows.
6. Refuse duplicate IDs with a text naming only the `id` field and the refused record's kind. Route
   `fingerprint`, `fingerprint-compare`, `--expect` and `--explain` by schema string, keep mixed
   0.1/0.2 comparison refused, and keep `changed == (not matched)` (`src/runevidence/cli.py:869-870`).
7. With no additive tolerance, a later field on a shared model stops 0.2 fingerprinting and needs a
   v3 format.

## 1. Problem and scope

`runevidence fingerprint` hashes the loaded representation under schema 0.1 only: the guard is
`manifest.schema_version != "0.1"` (`src/runevidence/run_fingerprint.py:140-141`), so valid 0.2
manifests cannot be fingerprinted. Schema 0.2 adds three top-level record fields:

| Record | Field | Model anchor | Schema anchor |
| --- | --- | --- | --- |
| `Run` | `conditions` | `src/runevidence/models.py:645` | `schema/runevidence-0.2.schema.json:498-500` |
| `Artifact` | `dataset_id` | `src/runevidence/models.py:694-701` | `schema/runevidence-0.2.schema.json:121-127` |
| `Result` | `metric_definition` | `src/runevidence/models.py:1504` | `schema/runevidence-0.2.schema.json:434-444` |

`Project`, `EvidenceReference` and `Relationship` are unchanged. Scope is 0.2 only: a 0.2 manifest
cannot carry a structured result value (`Result.value` is `Scalar`, `src/runevidence/models.py:129`,
`:1491`) or a structured locator (the 0.2 branch rejects `JsonlLocator`, `models.py:2478-2482`);
string locators stay legal and hash as strings, and the caps are an inferred policy envelope.

## 2. Admission decision and stability contract

`recorded-manifest-v2` is a public, stable semantic format for schema 0.2 only, not a replacement
for v1 and not a multi-version format.

- The v2 tables, presence encoding, canonicalization, texts and caps freeze at merge; a change needs
  `recorded-manifest-v3`, and a cap raise may use an amendment if every admitted input keeps its digest.
- v2 accepts the 0.2 surface with no additive tolerance, refusing a future field even at its default, since presence can be semantic.
- The caps are an admission envelope, not a parsing bound: `load_manifest` reads the whole file
  (`src/runevidence/manifest.py:373-403`) unbounded, so above a cap a manifest is still valid for
  `validate` and exits 2 under `fingerprint` v2.

## 3. Format selection and compatibility

Selection uses exact string equality, never numeric parsing: `"0.1"` uses `recorded-manifest-v1`
byte for byte, `"0.2"` uses `recorded-manifest-v2`, and `"0.3"` to `"0.11"` exit 2. The CLI sends
`"0.1"` and `"0.3"` to `"0.11"` to the delivered v1 guard, so its 0.3+ text is v1's; the v2
non-0.2 text is reachable only from a direct API call.

The direct v2 entry admits the root in this fixed order, before every other check:

1. the root declared-state guard for kind `manifest` over the frozen seven-name table, including
   `schema_version` declared in `model_fields_set` and stored in `__dict__` (§6);
2. read the stored `schema_version`;
3. exact-string compare against `"0.2"`; anything else, a non-string included, gets the non-0.2 text.

Guard first is required: a 0.2 call whose `schema_version` was deleted keeps the name in
`model_fields_set` and loses the stored value, so reading it first raises `AttributeError` instead
of a refusal.

The root model check is the one exception to §6's `type(value) is Expected` rule: 0.4 to 0.11 load
as `Manifest04` to `Manifest11` (`src/runevidence/models.py:2485-2531`,
`src/runevidence/manifest.py:324-347`), subclasses with the same seven field names that must reach
the non-0.2 text, so the root admits `isinstance(value, Manifest)` and a non-`Manifest` root gets
the non-model manifest text; a subclass that adds, removes or renames a field still fails the
guard's field-set rules.

The 0.3+ text is exactly `fingerprint v1 only accepts manifest schema 0.1; explicit version
decision required` (`src/runevidence/run_fingerprint.py:141`). The 0.3 refusal is asserted without
the text at `tests/test_schema_0_3.py:271-279`; the text byte-identically for 0.4 and 0.5
(`tests/test_cli_manifest_0_4_routes.py:132-137`, `tests/test_cli_manifest_0_5_routes.py:137-142`)
and byte-identically at `tests/test_migrate_0_5.py:643-648`, unchanged for later schemas.

`fingerprint-compare` fingerprints each operand under its own dispatch before comparing formats
(`src/runevidence/cli.py:838-855`), so unsupported comes before mixed: any pair holding one 0.3+
operand exits 2 with the 0.3+ text, and `fingerprint algorithms or semantic formats differ` is
reachable only when both operands fingerprint, that is 0.1 against 0.2. `--expect` stays a 64-hex
comparison (`cli.py:772-781`), so a pin from the other format is a mismatch (exit 1), and
`migrate --to 0.2` rewrites only `schema_version` (`src/runevidence/migrate.py:509-516`), so the
assertions hold while the format changes and an earlier pin must be re-taken; there is no `--to 0.1`
target, since `TARGET_VERSIONS` starts at 0.2 (`migrate.py:54-65`, `cli.py:2670`).

## 4. v1 and v2 field matrix (`src/runevidence/run_fingerprint.py:27-37`)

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
(`src/runevidence/run_fingerprint.py:187-197`) is presentation only and never enters the payload.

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

Required nested IDs are presence-wrapped: `("present", ("str", value))`, never `("str", value)`.
Protocol `version` and metric `higher_is_better`, `averaging` and `version` use `("absent",)` and
`("present", tag(...))`, and explicit null is invalid for all four; an explicit-null `protocol_id`
has no null spelling and gets the missing-required text, so the explicit-null protocol text covers
`version` only. Null rules are facts: four condition members are nullable
(`src/runevidence/models.py:606-611`), selectors and `Artifact.dataset_id` reject null (`:618-624`,
`:713-716`), and `Result.metric_definition` accepts null with presence
(`tests/test_manifest_0_2.py:345-350`).

Presence survives validation: Pydantic records supplied keys in `model_fields_set` (the 0.2 dump
helpers read it at `src/runevidence/models.py:230-246`), omitted and empty `conditions` differ at
`tests/test_manifest_0_2.py:227-232`, and a nonempty object is present at `:240-262`. Projection
never calls `getattr` with a default and never indexes `stored` blindly: a required field is read
only after §6 rule 8 proves it is stored, and an optional field is read with `stored.get(name)`.
Absent means the name is in neither `model_fields_set` nor `__dict__`; a name in the presence set
but not stored is refused by rule 7, so `del r.params` cannot raise `KeyError`.

`conditions: {}` is present but empty: absent and empty both fall back per dimension, but the empty
parent is a recorded shape and a real change (`docs/comparability-schema-0.2.md:58-64`, `:261-264`),
so v2 distinguishes them. Absent v1 optional values such as `Run.name` tag `("null",)`.

## 6. Stored-state and presence guards

Every model reached by the projection has a literal field table and a guard. Tables are code
literals, never derived from `model_fields`, and a record's expected model is matched with
`type(value) is Expected`, not `isinstance`: any other value gets that kind's non-model text. The
root is the documented exception (§3): any `Manifest` instance is admitted so the 0.4-0.11
subclasses reach the non-0.2 text, and its guard runs before `schema_version` is read.

Rule order makes those texts reachable: a non-`BaseModel` value gets the non-model text before any
rule, every `BaseModel` goes through rules 1-13, and the exact-type rule follows rules 1-6, so a
subclass with computed or extra fields gets the computed or extra text.

For one model, let `T` be its frozen table, `stored = obj.__dict__` and
`declared = obj.model_fields_set`. The guard refuses, in order:

1. non-empty `model_computed_fields`;
2. non-empty `__pydantic_extra__`;
3. a `stored` key outside `model_fields` (undeclared field, e.g. a `model_copy` update);
4. a `declared` member outside `model_fields` (a `model_construct(_fields_set=...)` presence set);
5. a frozen field missing from `model_fields` (removed field);
6. a `model_fields` key outside `T` (new declared field, at default or not);
7. a `declared` member with no `stored` value, in the root and every guarded model: `del obj.field`
   keeps the name in `model_fields_set` and removes the value, so `getattr` would raise
   `AttributeError`; a deleted required field, `schema_version` included, gets this text;
8. a required field of `T` missing from `stored` (the `model_construct` hole), the missing-required
   text;
9. a `stored` field absent from `declared` whose value is not the declared default, compared
   type-aware as `type(value) is type(default) and value == default`, so `0`, `0.0` and `False`
   never stand in; a required field has no default, so storing one outside `declared` refuses;
10. a value that is `None` while in `declared` for a slot that forbids explicit null (§5 texts);
11. a `conditions`, `evaluation_protocol` or `metric_definition` value that is neither `None` nor
    the exact expected model (its kind's non-model text);
12. a top-level `id` that is not a `str` (the id text), a required nested `protocol_id` or
    `definition_id` that is not (the missing-required text, explicit null included), or a
    relationship `source`, `target` or non-null `note` of the wrong type (its field text);
13. a `rel.type` that does not satisfy `type(rel.type) is RelationshipType`; a plain string, `None`
    or a subclass gets the unknown-type text even when it spells a known name.

The table rule is stricter than v1, which ignores a new declared field at its default
(`src/runevidence/run_fingerprint.py:100-109`): v2 refuses it, since a default may carry presence.

| `<kind>` | Model | Frozen fields |
| --- | --- | --- |
| `manifest` | `Manifest` (root; `isinstance`, §3) | `schema_version`, `project`, `runs`, `artifacts`, `results`, `evidence`, `relationships` |
| `run_conditions` | `RunConditions` | the six fields in §4 |
| `evaluation_protocol` | `EvaluationProtocol` | `protocol_id`, `version` |
| `metric_definition` | `MetricDefinition` | `definition_id`, `higher_is_better`, `averaging`, `version` |
| top-level kinds | `Project`, `Run`, `Artifact`, `Result`, `EvidenceReference`, `Relationship` | their §4 tables |

A non-model record gets its kind's non-model text, a forbidden null the slot's text, and a missing
required nested ID the missing-required text. The admitted relationship types are exactly
`produced_by`, `input_to`, `result_of`, `reported_in`, `derived_from`, `supports` and `contradicts`
(`src/runevidence/models.py:2189-2196`, `src/runevidence/run_fingerprint.py:38-40`), so a new enum
member needs v3. Scalar grammar and container shapes stay with the loader: a `model_construct` list
under `environment` (declared `dict[str, Any]`) is hashed as a list, not refused, which stays
injective because the tag records the actual type.

## 7. Canonicalization

v2 uses its own tagger, a frozen copy of the v1 value rules
(`src/runevidence/run_fingerprint.py:42-65`), never the v1 function itself: mappings as
`("dict", tuple(sorted((key, tag(value)))))`, lists and tuples as `("list", tuple(tag(item)))`,
`None` as `("null",)`, `bool` before `int`, `int` as `("int", value)`, finite floats as
`("float", repr(value))`, NaN and infinities as `"NaN"`, `"Infinity"` and `"-Infinity"`, dates and
datetimes as `("date", value.isoformat())`, strings as `("str", value)`, with `repr` preserving
`-0.0` and the shortest round-trip spelling. Equal list and tuple items share a digest by design; a
set, bytes or other container is an unsupported value.

First, every mapping key must satisfy `type(key) is str`, refused with the fixed key text. v1
coerces with `str(key)` (`src/runevidence/run_fingerprint.py:45`), so `{1: "a"}` tags exactly like
`{"1": "a"}` and a type name is echoed. v2 refuses `{1: "a"}` and admits `{"1": "a"}` as an ordinary
string-keyed mapping, so the coerced duplicate no longer exists; JSON objects produce string keys,
and the guard covers mutation and `model_copy`. Keys are inspected and sorted on entry, before any
value is tagged (§8).

Second, depth is enforced inside the §8 traversal, never in a pre-pass: an iterative walk with an
explicit stack of frames carrying container depth, where a scalar is depth 0, a top-level container
depth 1, each nested container adds 1, and record and presence wrappers do not count. A container
entered at depth 65 refuses the depth text. A shared DAG is walked per occurrence, so cycles and
wide DAGs are bounded by the §8 counters, not by path count; depth 64 is an inference from the v1
tagger, which succeeds at 64 and hits `RecursionError` at 500 under the default recursion limit.

Third, refuse anywhere in the projected tree, mapping keys, record IDs and relationship fields
included, any string containing a code point in U+D800-U+DFFF, with `fingerprint v2 refuses strings
containing Unicode surrogate code points`. `json.dumps(ensure_ascii=True)` writes U+1F600 as the two
escapes `\ud83d\ude00`, and a Python string holding those two code points is a different value with
identical bytes, so two distinct tagged values would share a digest. Refusing every surrogate makes
the escape map one-to-one: U+1F600 writes one escape pair and a literal backslash becomes `\\`.
Unpaired `\uD800`-style escapes survive `json.loads` (`src/runevidence/manifest.py:413-414`), and
programmatic construction can inject either spelling. No NFC/NFD folding: U+00E9 and U+0065 U+0301
stay distinct, because v2 identifies stored code points, and folding would create the same class of
deliberate collision.

Canonical bytes are the ASCII encoding of `json.dumps(payload, ensure_ascii=True, allow_nan=False,
separators=(",", ":"), sort_keys=True)`, where `payload` is exactly `{"semantic_format":
"recorded-manifest-v2", "objects": objects, "relationships": relationships}`. Objects are
`(id, kind, frozen_record)` sorted by `id`; relationships are unique `(type, source, target, note)`
rows, `type` as the member's `rel.type.value`, sorted by `(type, source, target, note is not None,
note or "")` (`src/runevidence/run_fingerprint.py:121-129`): duplicate rows collapse and `None` and
`""` notes stay distinct. Evidence occurrences are read and charged visits, then `supports` and
`contradicts` entries are type-checked, sorted and deduplicated before tagging
(`src/runevidence/run_fingerprint.py:115-117`); only the deduplicated values are tagged and emitted.

`schema_version` is not in the payload; a future multi-schema v2 must revisit this. For a 0.2-only
format, relabelling cannot collide: 0.3 to 0.11 changes the validation path and fails or is refused;
0.1 with a 0.2 field present fails the 0.1 guard at `models.py:2240-2249`; and a 0.2 manifest with
no 0.2 fields relabelled to 0.1 hashes under v1, a different `semantic_format`.

## 8. Caps and enforcement point

Caps are an admission envelope checked inside the one traversal: they bound cardinality, depth,
per-string bytes, the encoded total and the work those imply, not parsing; v1 stays uncapped and
keeps its `RecursionError` mapping to `cannot canonically fingerprint this recorded manifest`
(`src/runevidence/run_fingerprint.py:161-162`).

| Cap | Value | Bounds |
| --- | --- | --- |
| Objects | 25,000 | indexed records: project plus runs, artifacts, results and evidence, one per unique ID |
| Relationships | 50,000 | unique typed rows after note-preserving dedup |
| Projection visits | 2,000,000 | occurrences charged as they occur: record, field and container nodes, every mapping key at enumeration, every pre-dedup evidence entry, and every pre-dedup relationship row and field |
| Tagged values | 1,000,000 | tuple instances, charged as each tuple is emitted, including one per object row |
| String bytes | 1,048,576 | UTF-8 bytes of one admitted string, including IDs, mapping keys and relationship fields; an independent gate, never part of the canonical total |
| Canonical bytes | 268,435,456 | `Σ(len(fragment))` plus one separator byte per emitted row, charged only for emitted fragments and emitted unique rows |
| Depth | 64 | raw field value container levels, excluding record and presence wrappers |

Admission runs in this order:

1. Index records in the fixed order `project`, `run`, `artifact`, `result`, `evidence`. The §6
   guard runs first and proves every stored field the read touches, then the stored `id` is read
   and admitted: count, check duplicates and index. Nothing is keyed before admission, so a missing
   `id` gets the missing-required or declared-without-stored text, a non-string `id` the id text,
   a 500 MB `id` the string-byte text, and the 25,001st record or a duplicate refuses.
2. Sort the indexed records by ID and run the streaming traversal below once, row by row: each
   row's fragments are written and charged as its nodes are visited, and the first limit reached
   in walk order decides the text.
3. Guard each parsed relationship row and type-admit it before dedup, sorting or encoding:
   `type` a known enum member, `source` and `target` `str`, `note` `str` or `None`, else the field
   text: a stringified source would collide with its string spelling under `sort_keys`, and a falsy
   non-string note aliases `""` in `note or ""`. Unique rows key on the typed
   `(type, source, target, note)` tuple, never JSON text; each occurrence charges five visits (row
   and four fields) before dedup and no bytes, and unique rows emit and charge fragments plus one
   separator. Rows are plain JSON arrays, so no tagged values.

### The one streaming traversal

One iterative depth-first walk both tags and emits: no second pass, no encoding of a completed row
after tagging it, no `iterencode` of an already-built tagged row. For each entered node the checks
run in exactly this order:

1. depth: a container whose level exceeds 64 refuses the depth text;
2. pre-counter: a mapping's key checks, a string's surrogate scan and the 1 MiB gate;
3. visit: one visit for the node, refused above 2,000,000;
4. tuple: the node's tuple emitted and counted, refused above 1,000,000;
5. byte: the node's fragments charged, refused above 268,435,456.

The order is total: node by node in visit order, and within a node depth, then visit, then tuple,
then byte, so every limit is met in exactly one order. Pre-counter refusals come first: the §6
record guard and the mapping key type rule run before that record's or mapping's counters move, so
a map mixing a non-string key with a huge string key gets the key text, not the byte text.

A mapping enumerates its keys as it reads them, before any value is entered: each key is
type-checked and charged one visit, then the keys are sorted and values are entered in sorted key
order. A key is charged once, not again at emission; its bytes are charged when its entry fragment
is written. Enumeration alone decides maps wider than the visit cap: a 10,000,000 or 3,000,000-key
map refuses with the visit text at the 2,000,001st key, before any tuple exists. Below that width
the emitted order applies: a scalar entry costs three visits (key, field pair, value), so 500,000
entries cost about 1,500,000 visits and the tuple cap fires at the 500,001st entry.

The byte charge is per emitted fragment in visit order, and the walk never continues past a
counter to look for a deeper branch, so a deep branch behind more than two million shallow nodes
gets the visit text, never the depth text. Traversal order is the emitted order (record fields by
name, mapping entries by sorted key, sequences by index, relationship fields in row order), depth
is the frame depth of the explicit stack, and a shared DAG is walked per occurrence.

Key sorting, evidence set-and-sort and the object and relationship sorts are `O(n log n)` over
data already loaded, never exponential, and each runs before the first byte or tuple charge for
the entries it orders. Evidence entries are charged a visit as they are read, a non-string entry
gets the evidence text before the set, and dedup follows those checks; the visit cap is therefore
the governing bound for duplicate-heavy input, so dedup can never get past a cap.

**Tagged-value unit.** Every tuple in the record tree counts: each record's outer `("dict", ...)`,
its inner sorted tuple, every field pair, presence tuple, nested record, mapping, sequence and
scalar tag, and each object row's 3-tuple. Counts are frozen literals derived from §7; the rich run
decomposes as 40: 8 wrapper and pairs, 7 v1 values, 1 conditions wrapper, 24 conditions
(2 wrapper, 6 pairs, 16 tags).

Minimum frozen counts (object row tuples excluded, though each row's 3-tuple counts toward the cap):
project 14; run without conditions 16; run with empty conditions 30; run with a protocol present
37; artifact without `dataset_id` 25, with it 26; result without `metric_definition` 19, with a
metric present 30; evidence 17; empty `RunConditions` 14; `EvaluationProtocol` with only
`protocol_id` 7; `MetricDefinition` with only `definition_id` 11; the rich run above counts 40.
The largest minimum total at 24,999 records is 624,989, under 1,000,000.

**Canonical byte account.** There is one byte basis and one charge point: `C = Σ(len(fragment))`
over every fragment the walk writes, plus one separator byte per emitted row charged when that row
closes, the last included; the payload wrapper and its punctuation are excluded. `C` equals the
`json.dumps(payload, ...)` byte count of the objects and relationships, so string bytes are counted
once inside their fragment: no separate string-byte total exists, the 1 MiB gate never adds to `C`,
and a pre-dedup occurrence or duplicate note never adds to `C`.

The emitter knows a fragment's encoded length before writing it, so a fragment that would take the
running total past 268,435,456 is refused with the byte text without being written: `C` at exactly
268,435,456 is admitted and 268,435,457 refuses. Fragments already written may be retained, so
retained output is bounded by the cap, not by the largest fragment. Two fixed outcomes:

- 43 string values of 1,048,576 NUL code points in `params`, under keys that sort before a depth-65
  value, each encode to 6,291,456 bytes of `\u0000` escapes. 42 charge 264,241,152 and the 43rd is
  refused with the byte text before it is written, so the late depth-65 value is never entered;
  with the depth-65 value under a key that sorts first, the depth text fires before any is written.
- 45 identical relationship rows with a 1 MiB NUL note charge 45 x 5 = 225 visits before dedup;
  dedup leaves one row, whose fragments charge about 6.3 MB, so the manifest is admitted on bytes.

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
| Non-model record or root | `fingerprint v2 cannot encode a non-model <kind> value` |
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
| Non-string evidence entry | `fingerprint v2 requires string evidence entries` |
| Non-string relationship endpoint | `fingerprint v2 requires string relationship source and target fields` |
| Non-string relationship note | `fingerprint v2 requires a string or null relationship note` |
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
run/artifact collision names `artifact`. Because the root guard runs before the version read (§3),
a deleted `schema_version` gets the declared-without-stored text, a root built without it the
missing-required text, and a non-`Manifest` root the non-model manifest text, never `AttributeError`
or `KeyError`; `del r.params` is absent and `del r.name` gets rule 7's text. v1's text
(`src/runevidence/run_fingerprint.py:149-151`) includes `{obj.id!r}` and stays unchanged, as does
v1 explain (`src/runevidence/run_fingerprint_explain.py:29-30`); v2 explain shares the v2 text.

## 10. CLI, explain parity and verification plan

- `fingerprint`: dispatch by `schema_version`; v1 output is byte-identical, and v2 prints
  `recorded-manifest-v2` with a note naming schema 0.2, the three added fields, unhashed
  `schema_version` and no additive tolerance, omitting v1's "future fields at their defaults are
  ignored" sentence, with the v1 disclaimers (`src/runevidence/run_fingerprint.py:187-197`).
- `fingerprint-compare`: both 0.2 operands use v2, both 0.1 use v1, and mixed formats keep
  `src/runevidence/cli.py:849-855` after per-operand dispatch at `src/runevidence/cli.py:838-847`.
  The v1 parity text stays byte-identical; v2 uses `fingerprint v2 equality and its structural
  explanation disagree`, and its note names `recorded-manifest-v2`.
- `--expect` keeps its 64-hex comparison and takes the manifest's format. Its help text
  (`src/runevidence/cli.py:4211`) and the `cmd_fingerprint` docstring (`:769`) name v1 and must
  stop; the runtime mismatch text (`src/runevidence/cli.py:810`) never names v1 and is unchanged.
  `--explain` dispatches by schema, keeping v1 rows, redaction order and text, and v2 row shape,
  field names and messages.
- Help at `src/runevidence/cli.py:4208-4220` and `README.md:411-412` must say 0.1 uses v1, 0.2
  uses v2, and `fingerprint-compare` requires the same format, and the "legacy path rejects 0.2"
  sentence at `docs/comparability-schema-0.2.md:214-215` becomes the v2 scope; older RFCs stay
  historical.

`explain_manifest_difference(before, after)` is the only v2 entry: both 0.1 manifests use the v1
function and text unchanged, both 0.2 use v2, a mixed pair raises `fingerprint explanation requires
the same semantic format for both manifests`, and either 0.3+ raises `fingerprint explanation only
accepts manifest schemas 0.1 and 0.2; explicit version decision required`. The delivered
`explain_fingerprint_difference` keeps its v1 guard text, so a direct 0.2 call still refuses, and
`format_fingerprint_explanation` gains an optional `semantic_format` keyword that leaves the v1
shape and bytes unchanged and names v2 only in the empty-result sentence. The direct v2 explain API
reuses the guarded, capped projection, so it refuses wherever v2 fingerprint does.

v2 explain compares the same records and relationship rows as v2 fingerprint: a conditions presence
change is one modified run row with `changed_fields: ["conditions"]`, `dataset_id` one artifact row,
`metric_definition` one result row, and no nested path or manifest row. Parity follows: `matched` is
`hmac.compare_digest(...)` (`src/runevidence/cli.py:856`) and `changed` is
`bool(object_changes or relationship_changes)` (`:869`); the command refuses when `changed == matched`
(`:870`), so a successful run satisfies `changed == (not matched)`, with `matched=True` and
`changed=False` for an identity pair. That is an inference from the construction, not a proof
against SHA-256 collisions; a guard or cap hit exits 2 first.

| Area | Vectors and assertions |
| --- | --- |
| v1 stability and dispatch | Goldens at `tests/test_cli_fingerprint_golden.py:74-105` and fail-closed tests at `tests/test_cli_fingerprint_v1_fail_closed.py:64-123` stay green; 0.1 uses v1, 0.2 uses v2, 0.3 to 0.11 keep the exact text; mixed 0.1/0.2 compare exits 2; a 0.1/0.3 pair gives the 0.3+ text, not the format-differ text |
| v2 goldens and presence | Hand-fixed literals for project-only, rich 0.2, conditions absent, conditions empty, each condition null, metric absent, metric null, dataset absent, dataset present, protocol-only and metric-only records; the §8 rich run counts 40; every absent, empty and explicit-null state has a distinct digest; literals are in the test, never computed at test time |
| Guards and duplicates | `model_construct` probes for `Run`, `RunConditions`, `EvaluationProtocol` and `MetricDefinition`: a non-None stored value omitted from `_fields_set`, presence outside the model, missing required `protocol_id`/`definition_id`, explicit-null stored state, and `del obj.field` leaving declared presence for `source_revision` and for `run.conditions`, each with the declared-without-stored text and no `AttributeError`; `del r.params` is absent, `del r.name` and `del obj.schema_version` get the declared-without-stored text, a `Run.model_construct()` with no `schema_version` the missing-required text, and a non-`Manifest` root the non-model manifest text, none raising `AttributeError` or `KeyError`; a stored `0` against a `False` default; `Artifact.dataset_id` explicit null; `Result.metric_definition` holding a non-model value; `Project`, `EvidenceReference`, `Relationship` and the root each guard their own table; `{1: "a"}` gets the key text while `{"1": "a"}` is admitted and digests; a set value and a scalar id each get their value-free text; `Run.model_construct()` with no id, a non-string id and a 2 MiB id index nothing; computed, extra, undeclared, new, non-model, plain-string and subclassed relationship-type values, plus non-string relationship source, target and note; refusals contain no canary; one duplicate case per multi-record kind (run, artifact, result, evidence) and one cross-kind case, with no project duplicate case |
| Depth, traversal and caps | V-CHAIN: a 3,000-level value refuses `fingerprint v2 exceeds maximum value nesting depth 64` at level 65; V-ORDER-BYTES: 43 x 1 MiB NUL `params` values under keys sorting before a depth-65 value refuse `fingerprint v2 refuses canonical payloads larger than 268435456 bytes` as the 43rd is written, and the depth-65 value is never entered; V-ORDER-DEPTH: with the depth-65 value under a key sorting first, the depth text wins before any of the 43 is written; V-MAP10M: a 10,000,000-key mapping refuses `fingerprint v2 refuses more than 2000000 projection visits` at the 2,000,001st key during enumeration, before any value or tuple (within the visit budget, 500,000 entries cost about 1,500,000 visits and the tuple text fires at the 500,001st); V-WIDE3M: a 3,000,000-key mapping whose keys sort before the 65-deep chain's key refuses the same visit text during enumeration, so the chain is never entered and no depth text appears; V-DUP45: 45 identical relationship rows with a 1 MiB NUL note are admitted, charge 225 visits and about 6.3 MB, not 45 x 6.3 MB; V-DUP2M: a `supports` list holding 5,000,000 duplicates refuses `fingerprint v2 refuses more than 2000000 projection visits` during its pre-dedup scan, not the tagged-value text; V-DAG60: a depth-60 fan-out-2 DAG with 2^60 root-to-leaf paths stops at the tagged-value text within 1,000,001 occurrences and never enumerates paths; cycles likewise bounded; depth 64 admitted; 1 MiB admitted, 1 MiB + 1 refused; 25,000/25,001 objects, 50,000/50,001 relationships, 2,000,000/2,000,001 visits, 1,000,000/1,000,001 tuples; `C` at exactly 268,435,456 admitted and 268,435,457 refused; a 5M duplicate relationship rows case hits the visit text; no hash or JSON dump after refusal; v1 uncapped |
| Explain parity and privacy | Randomized 0.2 pairs satisfy `changed == (not matched)`, including the identity pair (`matched=True`, `changed=False`); mixed and 0.3+ direct explain calls use the fixed texts; conditions presence change reports `conditions`; note redaction is unchanged (`src/runevidence/run_fingerprint_explain.py:96-122`) |

Golden digests are literals in the test file, derived twice from §5 and §7. Only
`tests/test_cli_fingerprint_v1_stability.py:124-128` asserts a 0.2 refusal; it becomes a v2
assertion plus a 0.3+ assertion, and the 0.3, 0.4 and 0.5 pins stay valid. The help change
replaces `CLI_HASH` with the new LF/CRLF pair (`tests/test_experimental_cli_parser_contract.py:230-235`)
and moves the retired pair into the 40-route help-text snapshot set, `HISTORICAL_40_ROUTE_CLI_HASH`
(`:267-270`, union and assertion `:290-297`); `ROUTES` stays 40 (`:240-248`).

## 11. Non-goals and future decisions

- No 0.3 to 0.11 locator or structured coverage, and no multi-schema v2: a future format must
  revisit `schema_version`; configurable caps and optional additive fields stay future work.
- No pre-parse byte cap, no parsing-memory claim and no promise that a legal-but-large manifest is
  fingerprinted; above the caps it exits 2, and no artifact, directory, CSV, JSONL or TensorBoard file is read.
- No change to v1 tables, tagging, caps, note or refusal texts, no change to `validate`, `inspect`,
  `schema`, `init`, `migrate`, `conditions`, `rehash` or `add`, and no new schema file: v2 is a
  projection format covering shape and presence, not re-validation.
