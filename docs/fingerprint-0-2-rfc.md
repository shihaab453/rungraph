# Recorded fingerprint v2 for schema 0.2: design RFC

Status: draft for review, not admitted. Format: `recorded-manifest-v2`, algorithm `sha256`,
scope schema 0.2 only. Base: `acc58df`. `recorded-manifest-v1` remains the schema 0.1 format,
unchanged.

## 0. Decision summary

1. Add `recorded-manifest-v2`, selected only when `schema_version` is exactly `"0.2"`. Schema
   0.1 stays on v1 byte for byte. Schemas 0.3 to 0.11 keep the delivered refusal and text; no
   locator or structured-value coverage is added.
2. Project the v1 fields plus `Run.conditions`, `Artifact.dataset_id` and
   `Result.metric_definition`, with presence tags for every 0.2 slot whose absence differs from
   a value or null: the six `RunConditions` members, the `conditions` parent, `dataset_id`,
   `metric_definition`, and the required and optional protocol and metric members. Required
   nested IDs encode as `("present", tag(str))`, never as bare tags.
3. Do not hash `schema_version` or add a manifest row. Add literal field tables and fail-closed
   guards that check stored state and declared presence together, because `model_construct` can
   store a value outside `model_fields_set` or omit a required member.
4. Keep v1 canonicalization and add three v2 rules: exact-string mapping keys, a 64-level value
   depth checked iteratively, and no code point in U+D800-U+DFFF, because `ensure_ascii=True`
   makes surrogate spellings collide with astral characters.
5. Bound work incrementally: 25,000 objects, 50,000 relationships, 2,000,000 projection visits,
   1,000,000 tagged tuples, 1 MiB of UTF-8 per string and 256 MiB of canonical bytes. Each
   counter is checked as its work proceeds; the first exceeded cap refuses, raw parsing stays
   unbounded, and v1 stays uncapped.
6. Refuse duplicate IDs with a text naming only the `id` field and the refused record's kind.
   Route `fingerprint`, `fingerprint-compare`, `--expect` and `--explain` by schema string;
   mixed 0.1/0.2 comparison stays refused. Explain keeps `changed == (not matched)` without a
   manifest row: an identity comparison has `matched=True` and `changed=False`
   (`src/runevidence/cli.py:856`, `src/runevidence/cli.py:869-870`).
7. Because v2 has no additive tolerance, a later field on a shared model (`Project`, `Run`,
   `Artifact`, `Result`, `EvidenceReference`, `Relationship`) stops 0.2 fingerprinting at that
   commit and needs a v3 format; publish the presence rules, guards, caps and texts, and record
   the admission decision.

## 1. Problem and scope

`runevidence fingerprint` hashes the loaded representation under schema 0.1 only. The guard is
`manifest.schema_version != "0.1"` at `src/runevidence/run_fingerprint.py:140-141`, so valid 0.2
manifests cannot be fingerprinted. Schema 0.2 adds exactly three top-level record fields:

| Record | Field | Model anchor | Schema anchor |
| --- | --- | --- | --- |
| `Run` | `conditions` | `src/runevidence/models.py:645` | `schema/runevidence-0.2.schema.json:498-500` |
| `Artifact` | `dataset_id` | `src/runevidence/models.py:694-701` | `schema/runevidence-0.2.schema.json:121-127` |
| `Result` | `metric_definition` | `src/runevidence/models.py:1504` | `schema/runevidence-0.2.schema.json:434-444` |

`Project`, `EvidenceReference` and `Relationship` are unchanged. Scope is 0.2 only. A 0.2
manifest cannot carry a structured result value: `Result.value` is `Scalar`, a union of bool,
int, float, string and null (`src/runevidence/models.py:129`, `src/runevidence/models.py:1491`).
It cannot carry a structured locator object: the 0.2 branch rejects `JsonlLocator` with "object
locators require schema_version 0.3" (`src/runevidence/models.py:2478-2482`). String locators
stay legal and hash as strings; the caps below are an inferred policy envelope, not a loader
invariant.

## 2. Admission decision and stability contract

`recorded-manifest-v2` is a public, stable semantic format for schema 0.2 only. It is not a
replacement for v1 and not a multi-version format.

- The v2 field tables, presence encoding, canonicalization, refusal texts and cap values are
  frozen at merge; a change requires `recorded-manifest-v3` and a new admission decision.
  Raising a cap may use an amendment if every admitted input keeps its digest.
- v2 accepts exactly the 0.2 model surface with no additive tolerance: a future model field is
  refused even at its default, because presence can be semantic. A later field on a shared model
  breaks 0.2 fingerprinting until v3 admits it.
- The caps are an admission envelope, not a parsing bound: `load_manifest` reads the whole file
  (`src/runevidence/manifest.py:373-403`) with no explicit limit before decoding. Above a cap,
  manifests stay valid for `validate` and exit 2 under `fingerprint` v2.

## 3. Format selection and compatibility

Selection uses exact string equality, never numeric parsing. `"0.1"` uses `recorded-manifest-v1`
with byte-identical output; `"0.2"` uses `recorded-manifest-v2`; `"0.3"` to `"0.11"` use no
format and exit 2.

The 0.3+ text is exactly `fingerprint v1 only accepts manifest schema 0.1; explicit version
decision required` (`src/runevidence/run_fingerprint.py:141`). Refusal is asserted for 0.3 at
`tests/test_schema_0_3.py:271-278`; the exact text is asserted for 0.4 at
`tests/test_cli_manifest_0_4_routes.py:123-137`, for 0.5 at
`tests/test_cli_manifest_0_5_routes.py:128-142` and again at
`tests/test_migrate_0_5.py:634-648`. It stays byte-identical even though it says "v1" for later
schemas.

`fingerprint-compare` refuses differing algorithms or formats at
`src/runevidence/cli.py:849-855` with `fingerprint algorithms or semantic formats differ`, so a
0.1 and a 0.2 operand exit 2. `--expect` stays a 64-hex comparison
(`src/runevidence/cli.py:772-781`); a pin from the other format is a mismatch (exit 1). `migrate
--to 0.2` changes the recorded shape and therefore the v2 digest, so a pin taken before
migration mismatches and must be re-pinned after it; migrating 0.2 down to 0.1 changes the
format, so that pair is refused.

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
but the canonical payload contains only `semantic_format`, `objects` and `relationships`
(`src/runevidence/run_fingerprint.py:152-158`). v2 does the same, so explain parity needs no
manifest row.

Nested models: `RunConditions` (`evaluation_split`, `evaluation_protocol`,
`evaluation_dataset_artifact_id`, `model_checkpoint_artifact_id`, `source_revision`,
`environment`; `src/runevidence/models.py:585-624`), `EvaluationProtocol` (`protocol_id`,
`version`; `src/runevidence/models.py:535-556`) and `MetricDefinition` (`definition_id`,
`higher_is_better`, `averaging`, `version`; `src/runevidence/models.py:559-582`). `environment`
is a free-form `dict[str, Any]` (`src/runevidence/models.py:611`); the 16 KiB, depth 8 and
1024-character bounds in `docs/comparability-schema-0.2.md:71-74` are comparison-time, not
loader bounds, and v2 projects the whole value under §7.

## 5. v2 projection and presence encoding

Projection is two-phase. Raw values are tagged with the v1 tagger
(`src/runevidence/run_fingerprint.py:42-65`); a record is then built as `("dict",
tuple(sorted(fields.items())))`, where `fields` maps each frozen field to its tagged value or
presence tag. Presence tags are never re-tagged, and independent golden derivations follow one
constructor.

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

Required nested IDs are presence-wrapped, never bare: their encoded form is `("present", ("str",
value))`, not `("str", value)`. Protocol `version` and metric `higher_is_better`, `averaging`
and `version` use `("absent",)` and `("present", tag(...))`; explicit null is invalid for all
four.

Null rules are facts: four condition members are nullable (`src/runevidence/models.py:585-591`),
selectors reject null (`src/runevidence/models.py:618-624`), `Artifact.dataset_id` rejects null
(`src/runevidence/models.py:713-716`), and `Result.metric_definition` accepts null and keeps
presence (`tests/test_manifest_0_2.py:345-350`, `docs/comparability-schema-0.2.md:76-79`).

Presence survives validation: Pydantic records supplied keys in `model_fields_set`; the 0.2 dump
helpers read it at `src/runevidence/models.py:230-246`, the 0.2-only list is at
`src/runevidence/models.py:492-495`, and omitted, empty and explicitly empty `conditions` differ
at `tests/test_manifest_0_2.py:227-232`. A nonempty conditions object is present at
`tests/test_manifest_0_2.py:240-262`. v2 reads stored values and `model_fields_set` together
under the §6 guard, not a filtered `model_dump`.

`conditions: {}` is present but empty. Absent and empty both fall back per dimension, but the
empty parent is a recorded shape and a real change (`docs/comparability-schema-0.2.md:58-64`,
`docs/comparability-schema-0.2.md:261-264`). v2 distinguishes them. For v1 fields, absent
optional values such as `Run.name` tag as `("null",)` and are not presence-sensitive.

## 6. Stored-state and presence guards

Every model reached by the projection has a literal field table and a guard. Tables are code
literals, never derived from `model_fields`. The expected model is matched with `type(value) is
Expected`, not `isinstance`: a subclass, a dict or any other value is refused with that kind's
non-model text. The 0.2 root is the base `Manifest` (`src/runevidence/manifest.py:330-347`).

For one model, let `T` be its frozen table, `stored = obj.__dict__` and `declared =
obj.model_fields_set`. The guard refuses, in order:

1. non-empty `model_computed_fields`;
2. non-empty `__pydantic_extra__`;
3. a `stored` key outside `model_fields` (undeclared field, e.g. a `model_copy` update);
4. a `declared` member outside `model_fields` (a presence set built by
   `model_construct(_fields_set=...)`);
5. a frozen field missing from `model_fields` (removed field);
6. a `model_fields` key outside `T` (new declared field, at default or not);
7. a required field of `T` missing from `stored` (the `model_construct` hole that otherwise
   raises `AttributeError`);
8. a `stored` field whose value is not the declared default but which is absent from `declared`,
   so it would otherwise hash as absent; a required field has no default, so storing one outside
   `declared` is also refused;
9. a value that is `None` while in `declared` for a slot that forbids explicit null, using the
   §5 texts;
10. a `conditions`, `evaluation_protocol` or `metric_definition` value that is neither `None`
    nor the exact expected model (its kind's non-model text);
11. a `rel.type` that is not a `RelationshipType` member (`getattr(rel.type, "value", None)`); a
    plain string or `None` gets the unknown-type text even when it spells a known name.

The table rule is stricter than v1, which ignores a new declared field at its default
(`src/runevidence/run_fingerprint.py:100-109`). v2 refuses every new declared field because an
explicit default may carry presence meaning.

| `<kind>` | Model | Frozen fields |
| --- | --- | --- |
| `manifest` | `Manifest` | `schema_version`, `project`, `runs`, `artifacts`, `results`, `evidence`, `relationships` |
| `run_conditions` | `RunConditions` | the six fields in §4 |
| `evaluation_protocol` | `EvaluationProtocol` | `protocol_id`, `version` |
| `metric_definition` | `MetricDefinition` | `definition_id`, `higher_is_better`, `averaging`, `version` |
| top-level kinds | `Project`, `Run`, `Artifact`, `Result`, `EvidenceReference`, `Relationship` | their §4 tables |

A top-level record that is not the exact model gets its kind's non-model text, a forbidden null
gets the slot's text, and a missing required nested ID gets the missing-required text. Scalar
grammar and field-level container shapes stay with the loader: a `model_construct` list stored
under `environment` (declared `dict[str, Any]`) is hashed as a list, not refused, which stays
injective because the tag records the actual type.

## 7. Canonicalization

v2 uses the v1 value rules (`src/runevidence/run_fingerprint.py:42-65`): mappings tag as
`("dict", tuple(sorted((key, tag(value)))))`, lists and tuples as `("list", tuple(tag(item)))`,
`None` as `("null",)`, `bool` before `int`, `int` as `("int", value)`, finite floats as
`("float", repr(value))`, NaN and infinities as `"NaN"`, `"Infinity"` and `"-Infinity"`, dates
and datetimes as `("date", value.isoformat())` with offsets preserved, and strings as `("str",
value)`. `repr` preserves `-0.0` and shortest round-trip spelling.

First, every mapping key must satisfy `type(key) is str`; a non-string key is refused with the
fixed key text. v1 coerces with `str(key)` (`src/runevidence/run_fingerprint.py:45`), which can
collide `1` with `"1"`. JSON objects always produce string keys; the guard covers programmatic
mutation and `model_copy` injection.

Second, before tagging a raw field value, check container depth with an explicit stack, never
recursion: a scalar has depth 0, a mapping or sequence has depth `1 + max(depth(child))`, an
empty container has depth 1, and record and presence wrappers do not count. Depth is tracked
top-down per path and the walk aborts the first time a node would enter level 65, so a
3,000-level value gets the depth text instead of `RecursionError`; a shared DAG is walked per
path and a cycle necessarily reaches level 65. Depth 64 is an inference: the v1 tagger succeeds
at 64 and hits `RecursionError` at 500 under the default recursion limit of 1000.

Third, refuse, anywhere in the projected tree, any string containing a code point in
U+D800-U+DFFF, including mapping keys, record IDs and relationship fields, with `fingerprint v2
refuses strings containing Unicode surrogate code points`. `json.dumps(ensure_ascii=True)`
writes U+1F600 as the two escapes `\ud83d\ude00`; a Python string holding those two code points
separately is a different value with identical bytes, so two distinct tagged values would share
a digest. Refusing every surrogate makes the escape map one-to-one on the admitted domain:
U+1F600 writes one escape pair, and a literal backslash is escaped as `\\`. Unpaired
`\uD800`-style escapes survive `json.loads` (`src/runevidence/manifest.py:413-414`), and
programmatic construction can inject either spelling. v2 applies no NFC/NFD folding: U+00E9 and
U+0065 U+0301 stay distinct and produce different digests, because v2 identifies stored code
points rather than a normalized rendering, and folding would create the same class of deliberate
collision.

Canonical bytes are `json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",",
":"), sort_keys=True).encode("ascii")`, where `payload` is exactly `{"semantic_format":
"recorded-manifest-v2", "objects": objects, "relationships": relationships}`. Objects are `(id,
kind, frozen_record)` sorted by `id`; relationships are unique `(type, source, target, note)`
rows sorted by `(type, source, target, note is not None, note if note is not None else "")`,
matching `src/runevidence/run_fingerprint.py:121-129`. Duplicate rows collapse; `None` and `""`
notes stay distinct. Evidence `supports` and `contradicts` are sorted and deduplicated before
tagging (`src/runevidence/run_fingerprint.py:115-117`).

`schema_version` is not in the payload; a future multi-schema v2 must revisit this. For a
0.2-only format, relabelling cannot collide: 0.3 to 0.11 changes the validation path and fails
or is refused; 0.1 with a 0.2 field present fails the 0.1 guard at
`src/runevidence/models.py:2240-2249`; and a 0.2 manifest with no 0.2 fields relabelled to 0.1
hashes under v1, a different `semantic_format`.

## 8. Caps and enforcement point

Caps are an admission envelope checked incrementally before concatenation and SHA-256. They
bound structural cardinality, depth, per-string bytes, the encoded total and the
traversal/tagging work those imply; they do not bound parsing or work already done inside the
node where a counter trips, and pre-dedup relationship and evidence occurrences are bounded only
by the visit cap.

| Cap | Value | Bounds |
| --- | --- | --- |
| Objects | 25,000 | indexed records: project plus runs, artifacts, results and evidence, one per unique ID |
| Relationships | 50,000 | unique typed rows after note-preserving dedup |
| Projection visits | 2,000,000 | traversal nodes, including relationship and evidence rows before deduplication |
| Tagged values | 1,000,000 | tuple instances, counted as each tuple is emitted |
| String bytes | 1,048,576 | UTF-8 bytes of one admitted string, including IDs, mapping keys and relationship fields |
| Canonical bytes | 268,435,456 | encoded record and relationship row lengths plus one separator each, excluding the fixed wrapper |
| Depth | 64 | raw field value container levels, excluding record and presence wrappers |

Admission runs in this order and refuses at the first counter that would exceed its cap:

1. Index objects in the order `project`, `run`, `artifact`, `result`, `evidence`; the count
   increments before each record is stored, so the 25,001st record and any duplicate ID refuse
   before projection.
2. Guard each record and nested model (§6) before projecting it.
3. Project records in sorted ID order. The visit counter increments before descending into a
   node, and relationship and evidence rows count per occurrence before deduplication, so
   5,000,000 duplicate rows hit the visit cap. Tagging counts each tuple at emission, before
   children, so a 10,000,000-entry mapping aborts at the 1,000,001st tuple.
4. Admit every string through one function that scans at most 1 MiB plus one code point,
   aborting at the first surrogate or when the UTF-8 total would exceed 1 MiB, so a 500 MB
   string is never fully scanned. The encoded length adds to the canonical-byte account before
   retention.
5. Deduplicate relationship rows, incrementing the unique count per new row, then encode each
   record as `[id, kind, record]` and each relationship row with the §7 options. Add `len(row) +
   1` to the canonical-byte account and refuse on overflow; concatenation waits until every row
   is admitted.

The per-record rule is: a row is not completed or encoded until its strings and tags pass the
per-string, tagged-value and visit checks, and it is not appended until its encoded length fits
the canonical-byte account. An oversized `params`, `metadata` or `environment` therefore refuses
while being tagged; it is never fully tagged, encoded, retained or concatenated. Precedence is
fixed: a value that is both too deep and too wide gets the depth text, because the depth walk
runs before any tuple is emitted; otherwise the first counter or scan check that would exceed
its limit wins.

The tagged-value unit is literal: every tuple in the record tree, including the record's outer
`("dict", ...)` and inner sequence tuple, every field pair, every presence tuple, every nested
record and every mapping, sequence and scalar tag. Relationship rows are plain JSON arrays, not
tagged, so they are excluded. The count is `count(tuple) = 1 + sum(count(item) for each item)`
and `count(non-tuple) = 0`.

Minimum frozen counts (row tuples excluded; `2` for the mapping tag, one pair plus one value tag
per field): project 14; run without conditions 16; run with empty conditions 30; run with a
protocol present 37; artifact without `dataset_id` 25; artifact with `dataset_id` 26; result
without `metric_definition` 19; result with a metric present 30; evidence 17; empty
`RunConditions` 14; `EvaluationProtocol` with only `protocol_id` 7; `MetricDefinition` with only
`definition_id` 11. A run with `{evaluation_split: "test", evaluation_protocol: {protocol_id:
"p", version: 1}, source_revision: null, environment: {}}` counts 41: run wrapper and pairs 8,
five v1 values 7, conditions presence 1, and the conditions record 25.

At 24,999 records plus the project the largest minimum-count totals are 624,989 artifacts,
399,998 runs, 474,995 results and 424,997 evidence, all below 1,000,000; the caps are mutually
consistent at the object boundary, a proof about the envelope, not every loader-legal manifest.

v1 remains uncapped. Adding caps to v1 would change v1 behaviour and is a compatibility
exception this RFC does not make. v1 already maps `RecursionError` to `cannot canonically
fingerprint this recorded manifest` (`src/runevidence/run_fingerprint.py:161-162`).

## 9. Refusals and duplicate IDs

All v2 refusals raise `FingerprintError` with one fixed text from this table; no ID, path, note,
value or type name is interpolated, and `<kind>` comes from the fixed guard set. Fingerprint and
compare errors exit 2 (`src/runevidence/checks/__init__.py:46-48`,
`src/runevidence/cli.py:787-792`, `src/runevidence/cli.py:840-845`); mismatch exits 1
(`src/runevidence/cli.py:794-804`).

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
| Explicit-null protocol member | `fingerprint v2 cannot encode an explicit-null evaluation protocol member` |
| Explicit-null metric member | `fingerprint v2 cannot encode an explicit-null metric definition member` |
| Missing required member | `fingerprint v2 refuses a missing required <kind> member` |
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
| Duplicate ID | `duplicate <kind> id field; refusing ambiguous fingerprint v2` |
| Final canonicalization failure | `cannot canonically fingerprint this recorded manifest` |

The duplicate text names the `id` field and the kind of the record being refused, which is the
later one in the fixed index order; a run/artifact collision names `artifact` whichever ID is
shared. v1's text at `src/runevidence/run_fingerprint.py:149-151` includes `{obj.id!r}` and
stays unchanged, as does v1 explain at `src/runevidence/run_fingerprint_explain.py:29-30`. v2
explain shares the v2 duplicate text, so neither v2 path echoes an ID.

## 10. CLI, explain parity and verification plan

### CLI

- `fingerprint`: dispatch by `schema_version`; v1 output is byte-identical. v2 prints
  `recorded-manifest-v2` and a note naming schema 0.2, the three added fields, unhashed
  `schema_version`, no additive tolerance and the v1 disclaimers
  (`src/runevidence/run_fingerprint.py:172-182`).
- `fingerprint-compare`: both 0.2 operands use v2, both 0.1 use v1, and mixed formats keep
  `src/runevidence/cli.py:849-855`. Per-operand v2 refusals use only §9 texts. The v1 parity
  text stays byte-identical; v2 uses `fingerprint v2 equality and its structural explanation
  disagree`, and its note replaces the v1 format phrase with `recorded-manifest-v2`.
- `--expect` and `--explain`: `--expect` keeps its 64-hex comparison and takes the manifest's
  format. `--explain` dispatches by schema; v1 keeps its rows, redaction order and text, and v2
  keeps the row shape, names top-level fields only, and says v2 in messages.
- CLI help at `src/runevidence/cli.py:4208-4220` and `README.md:411-412` must say 0.1 uses v1,
  0.2 uses v2, and `fingerprint-compare` requires the same format.
- `docs/comparability-schema-0.2.md:214-215` says the legacy fingerprint path rejects 0.2.
  Replace that live sentence with the v2 scope: 0.2 fingerprints under `recorded-manifest-v2`
  with its admission caps, and 0.3+ still refuse. Historical RFCs stay historical.

### Explain parity

v2 explain compares the same records and relationship rows as v2 fingerprint: a conditions
presence change is one modified run row with `changed_fields: ["conditions"]`, `dataset_id` one
artifact row, `metric_definition` one result row, and there is no nested path row or manifest
row.

A new `explain_manifest_difference(before, after)` dispatcher is the only v2 entry. Both 0.1
manifests use the delivered v1 function and text unchanged; both 0.2 use v2; a mixed pair raises
`fingerprint explanation requires the same semantic format for both manifests`; either 0.3+
raises `fingerprint explanation only accepts manifest schemas 0.1 and 0.2; explicit version
decision required`. The delivered `explain_fingerprint_difference` keeps its v1 guard text, so a
direct 0.2 call to it still refuses as today. `format_fingerprint_explanation(report, *,
semantic_format="recorded-manifest-v1")` takes the format as an optional keyword: the v1 report
dict shape and bytes are unchanged, and only the empty-result sentence names v2.

Parity follows structurally: the digest hashes exactly the object tags and relationship rows
that explain compares. `matched` is `hmac.compare_digest(first digest, second digest)`
(`src/runevidence/cli.py:856`) and `changed` is `bool(object_changes or relationship_changes)`
(`src/runevidence/cli.py:869`). The command refuses when `changed == matched`
(`src/runevidence/cli.py:870`), so a successful run satisfies `changed == (not matched)`: an
identity comparison has `matched=True` and `changed=False`, and any recorded difference has
`matched=False` and `changed=True`. That is an inference from the construction, not a proof
against SHA-256 collisions. If either manifest hits a guard or cap, compare exits 2 before
parity.

### Verification plan

| Area | Vectors and assertions |
| --- | --- |
| v1 stability and dispatch | Goldens at `tests/test_cli_fingerprint_golden.py:74-105` and fail-closed tests at `tests/test_cli_fingerprint_v1_fail_closed.py:64-123` stay green; 0.1 uses v1, 0.2 uses v2, 0.3 to 0.11 keep the exact text; mixed 0.1/0.2 compare exits 2 |
| v2 goldens and presence | Hand-fixed literals for project-only, rich 0.2, conditions absent, conditions empty, each condition null, metric absent, metric null, dataset absent, dataset present, protocol-only and metric-only records; the §8 rich run counts 41; every absent, empty and explicit-null state has a distinct digest; literals are in the test, never computed at test time |
| Guards and duplicates | `model_construct` probes for `Run`, `RunConditions`, `EvaluationProtocol` and `MetricDefinition`: a non-None stored value omitted from `_fields_set`, presence outside the model, missing required `protocol_id`/`definition_id`, and explicit-null stored state; computed, extra, undeclared, new, non-model and plain-string relationship-type values; refusals contain no canary; one duplicate case per kind and one cross-kind case |
| Depth, strings and caps | Depth 64 admitted, 65 refused, 3,000 refused with the depth text and no `RecursionError`; a cyclic value and a shared DAG refused or bounded; non-string key refused; U+1F600 admitted and the two-surrogate spelling refused for a value, a key and a relationship note, with a test asserting both spellings share `json.dumps` bytes before the guard; NFC and NFD admitted with distinct digests; 1 MiB string admitted, 1 MiB + 1 byte refused; 25,000/25,001 objects, 50,000/50,001 relationships, 2,000,000/2,000,001 visits, 1,000,000/1,000,001 tagged values, 256 MiB boundary; a 10M-entry mapping aborts during tagging; 5M duplicate relationship rows hit the visit cap; depth wins over the tuple cap; no hash or JSON dump after refusal; v1 uncapped |
| Explain parity and privacy | Randomized 0.2 pairs satisfy `changed == (not matched)`, including the identity pair (`matched=True`, `changed=False`); mixed and 0.3+ direct explain calls use the fixed texts; conditions presence change reports `conditions`; note redaction is unchanged (`src/runevidence/run_fingerprint_explain.py:96-122`) |

Golden digests are literals in the test file, derived twice from §5 and §7; a third check is
only for transcription errors. Only `tests/test_cli_fingerprint_v1_stability.py:124-128` asserts
a 0.2 refusal; it becomes a v2 assertion plus a separate 0.3+ assertion, and the 0.3, 0.4 and
0.5 pins stay valid. The help-text change edits `cli.py`, so the parser-contract pin is
refreshed as an exact LF/CRLF pair: `tests/test_experimental_cli_parser_contract.py:230-234`
`CLI_HASH` gains the new digests, the superseded pair moves into the historical set, and
`ROUTES` is unchanged because no route is added.

## 11. Non-goals and future decisions

- No 0.3 to 0.11 locator, structured-value, tensor, media or histogram coverage. Those schemas
  keep the delivered refusal.
- No multi-schema v2: a future multi-schema format must revisit the unhashed `schema_version`
  and add a discriminator. Open for later, not this format: configurable caps, and optional
  additive fields admitted at their defaults.
- No pre-parse byte cap, no claim that v2 bounds parsing memory, and no promise that a
  legal-but-large manifest is fingerprinted. Above the caps it exits 2.
- No artifact, directory, CSV, JSONL or TensorBoard file reads. v2 hashes the loaded
  representation only, like v1.
- No change to v1 field tables, tagging, caps, note, text or refusal texts, and no change to
  `validate`, `inspect`, `schema`, `init`, `migrate`, `conditions`, `rehash` or `add`.
- No new schema file and no change to the 0.2 JSON Schema; v2 is a projection format, not a
  manifest schema. Scalar grammar stays with the loader, and the guards cover shape and
  presence, not re-validation.
