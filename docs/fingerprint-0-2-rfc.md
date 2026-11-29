# Recorded fingerprint v2 for schema 0.2: design RFC

Status: accepted for implementation.
Format: `recorded-manifest-v2`, algorithm `sha256`, scope schema 0.2 only.
Base: `acc58df`. `recorded-manifest-v1` remains the schema 0.1 format, unchanged.

## 0. Decision summary

1. Add `recorded-manifest-v2`, selected only when `schema_version` is exactly
   `"0.2"`. Schema 0.1 stays on v1 byte for byte. Schemas 0.3 to 0.11 keep the
   delivered refusal and its exact text; no locator or structured-value
   coverage is added.
2. Project the v1 fields plus `Run.conditions`, `Artifact.dataset_id` and
   `Result.metric_definition`. `conditions` and `metric_definition` are not
   Artifact fields. Encode presence for every 0.2-introduced slot whose absence
   differs from an explicit value or null, including the six `RunConditions`
   members, the `conditions` parent, `Artifact.dataset_id`,
   `Result.metric_definition`, and the members of `EvaluationProtocol` and
   `MetricDefinition`.
3. Do not hash `schema_version` and do not add a manifest row. v1 also has no
   manifest row; its manifest field table is a guard only. Add literal field
   tables and fail-closed guards for the three nested models. Any field outside
   the table, any extra, computed or undeclared field, and any shape-injected
   non-model value is refused with a fixed value-free text.
4. Keep v1 canonicalization, and add two v2 rules: mapping keys must be exact
   strings, and raw field values may nest at most 64 container levels.
5. Enforce post-parse caps before hashing: 25,000 objects, 50,000 unique typed
   relationships, 1,000,000 tagged tuple values. No pre-parse byte cap is
   claimed. v1 stays uncapped as a compatibility exception.
6. Refuse duplicate IDs in v2 with a text naming only the `id` field and the
   record kind. Route `fingerprint`, `fingerprint-compare`, `--expect` and
   `--explain` by schema string; mixed 0.1/0.2 comparison stays refused.
   Explain preserves `changed == matched` without a manifest row. Publish the
   algorithm, presence rules, guards, tagged-value unit, caps, refusal texts and
   stability contract, and record the admission decision.

## 1. Problem and scope

`runevidence fingerprint` hashes the loaded representation under schema 0.1
only. The guard is `manifest.schema_version != "0.1"` at
`src/runevidence/run_fingerprint.py:140-141`. Valid 0.2 manifests therefore
cannot be fingerprinted.

Schema 0.2 adds exactly three top-level record fields:

| Record | Field | Model anchor | Schema anchor |
| --- | --- | --- | --- |
| `Run` | `conditions` | `src/runevidence/models.py:645` | `schema/runevidence-0.2.schema.json:498-500` |
| `Artifact` | `dataset_id` | `src/runevidence/models.py:694-701` | `schema/runevidence-0.2.schema.json:121-127` |
| `Result` | `metric_definition` | `src/runevidence/models.py:1504` | `schema/runevidence-0.2.schema.json:434-444` |

`Project`, `EvidenceReference` and `Relationship` are unchanged. The 0.2
Artifact has no `conditions` and no `metric_definition`
(`src/runevidence/models.py:653-727`).

Scope is 0.2 only, which removes multi-version selection. A 0.2 manifest cannot
carry a structured result value: `Result.value` is `Scalar`, a union of bool,
int, float, string and null (`src/runevidence/models.py:129`,
`src/runevidence/models.py:1491`). It cannot carry a structured locator object:
the 0.2 branch rejects `JsonlLocator` with "object locators require
schema_version 0.3" (`src/runevidence/models.py:2478-2482`). String locators
remain legal and hash as strings.

Facts are cited to the base commit; inferences are labelled. The main
inference is that the caps are a reasonable policy envelope, not a loader
invariant.

## 2. Admission decision and stability contract

`recorded-manifest-v2` is a public, stable semantic format for schema 0.2 only.
It is not a replacement for v1 and not a multi-version format.

- The v2 field tables, presence encoding, canonicalization, refusal texts and
  cap values are frozen at merge. A change requires a new format
  (`recorded-manifest-v3`) and a new admission decision. Raising a cap may use
  an explicit amendment if every previously admitted input keeps its digest.
- v2 accepts exactly the 0.2 model surface. It has no additive tolerance: a
  future model field is refused even at its default, because presence can be
  semantic.
- The caps are an admission envelope, not a parsing bound. `load_manifest`
  reads the whole file and imposes no explicit byte, object, relationship or
  nesting limit (`src/runevidence/manifest.py:373-400`,
  `src/runevidence/manifest.py:400`). A finite cap cannot admit every
  loader-legal 0.2 manifest. Manifests above a cap stay valid for `validate`
  and are refused by `fingerprint` v2 with exit 2. That narrowing is what makes
  refusal happen before hashing.

## 3. Format selection and compatibility

Selection uses exact string equality, never numeric parsing. `"0.1"` uses
`recorded-manifest-v1` with byte-identical output; `"0.2"` uses
`recorded-manifest-v2`; `"0.3"` to `"0.11"` use no format and exit 2.

The 0.3+ text is exactly
`fingerprint v1 only accepts manifest schema 0.1; explicit version decision required`
(`src/runevidence/run_fingerprint.py:141`). Refusal is asserted for 0.3 at
`tests/test_schema_0_3.py:271-277`; the exact text is asserted for 0.4 at
`tests/test_cli_manifest_0_4_routes.py:123-136` and 0.5 at
`tests/test_cli_manifest_0_5_routes.py:128-140`. It stays byte-identical even
though it says "v1" for later schemas.

`fingerprint-compare` refuses differing algorithms or formats at
`src/runevidence/cli.py:849-855` with
`fingerprint algorithms or semantic formats differ`. A 0.1 and a 0.2 operand
therefore exit 2; they are never compared cross-format. `--expect` remains a
64-hex comparison (`src/runevidence/cli.py:772-781`); a pin from the other
format is a mismatch (exit 1).

## 4. v1 and v2 field matrix

The v1 projection is the literal table at
`src/runevidence/run_fingerprint.py:27-37`; v2 keeps every v1 field.

| Kind | v1 fields | v2 delta |
| --- | --- | --- |
| `project` | `id`, `name`, `description`, `tags`, `metadata` | none |
| `run` | `id`, `name`, `started_at`, `params`, `metadata` | `conditions` |
| `artifact` | `id`, `path`, `artifact_type`, `digest_format`, `sha256`, `size_bytes`, `volatile`, `kind`, `run_id`, `metadata` | `dataset_id` |
| `result` | `id`, `run_id`, `name`, `value`, `artifact_id`, `locator`, `metadata` | `metric_definition` |
| `evidence` | `id`, `claim`, `supports`, `contradicts`, `source`, `metadata` | none |
| `relationship` | `source`, `target`, `type`, `note` | none |

The manifest field table includes `schema_version` for guards
(`src/runevidence/run_fingerprint.py:35`), but the canonical payload contains
only `objects` and `relationships` (`src/runevidence/run_fingerprint.py:152-158`).
v2 does the same, so explain parity needs no manifest row.

Nested 0.2 models:

| Model | Fields | Anchor |
| --- | --- | --- |
| `RunConditions` | `evaluation_split`, `evaluation_protocol`, `evaluation_dataset_artifact_id`, `model_checkpoint_artifact_id`, `source_revision`, `environment` | `src/runevidence/models.py:585-624` |
| `EvaluationProtocol` | `protocol_id`, `version` | `src/runevidence/models.py:535-556` |
| `MetricDefinition` | `definition_id`, `higher_is_better`, `averaging`, `version` | `src/runevidence/models.py:559-582` |

`environment` is a free-form `dict[str, Any]`
(`src/runevidence/models.py:611`). The 16 KiB, depth 8 and 1024-character
bounds in `docs/comparability-schema-0.2.md:71-74` are comparison-time, not
model or loader bounds; v2 projects the whole value under §7.

## 5. v2 projection and presence encoding

Projection is two-phase. Raw values are tagged with the v1 value tagger
(`src/runevidence/run_fingerprint.py:42-65`); record dictionaries are then built
from already-tagged values, so presence tags are not re-tagged. Presence forms:
`("absent",)`, `("null",)`, `("present", tagged_value)` and
`("present", tagged_record)` for a parent object.

Slots that use presence tags:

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

Protocol and metric required IDs are always present. Their optional members use
the same absent/present forms; explicit null is invalid for every one of them.

Null rules are facts. The four nullable condition members are documented at
`src/runevidence/models.py:585-591`; selectors reject null at
`src/runevidence/models.py:618-624`; `Artifact.dataset_id` rejects null at
`src/runevidence/models.py:713-716`. `Result.metric_definition` accepts null and
keeps presence (`tests/test_manifest_0_2.py:345-350`,
`docs/comparability-schema-0.2.md:76-79`), so it is a fifth nullable slot.

Presence survives validation: Pydantic records supplied keys in
`model_fields_set`; the 0.2 dump helpers read it at
`src/runevidence/models.py:230-246`, the 0.2-only list is at
`src/runevidence/models.py:492-495`, and omitted, empty and present `conditions`
differ at `tests/test_manifest_0_2.py:227-237`. v2 reads `model_fields_set`
directly, not a filtered `model_dump`.

`conditions: {}` is present but empty. Absent and empty both fall back per
dimension, but the empty parent is a recorded shape and a real change
(`docs/comparability-schema-0.2.md:58-64`,
`docs/comparability-schema-0.2.md:261-264`). v2 distinguishes them. For v1
fields, absent optional values such as `Run.name` tag as `("null",)` and are
not presence-sensitive.

## 6. Nested fail-closed guards

Every model reached by the projection has a literal field table and a guard.
Tables are code literals, never derived from `model_fields` at runtime. The
guard refuses, in order: non-empty `model_computed_fields`; non-empty
`__pydantic_extra__`; keys in `__dict__` outside `model_fields`; a frozen field
missing from `model_fields`; and any `model_fields` key outside the frozen
table.

The last rule is stricter than v1. v1 ignores a new declared field at its
default (`src/runevidence/run_fingerprint.py:100-109`). v2 refuses every new
declared field because an explicit default may carry presence meaning. That is
the fail-closed choice for a single-schema format.

| `<kind>` | Model | Frozen fields |
| --- | --- | --- |
| `manifest` | `Manifest` | `schema_version`, `project`, `runs`, `artifacts`, `results`, `evidence`, `relationships` |
| `run_conditions` | `RunConditions` | the six fields in §4 |
| `evaluation_protocol` | `EvaluationProtocol` | `protocol_id`, `version` |
| `metric_definition` | `MetricDefinition` | `definition_id`, `higher_is_better`, `averaging`, `version` |
| top-level kinds | `Project`, `Run`, `Artifact`, `Result`, `EvidenceReference`, `Relationship` | their §4 tables |

Guards also cover validation bypass: a `conditions`, `evaluation_protocol` or
`metric_definition` value that is neither `None` nor the expected model is
refused with that kind's non-model text; a top-level record that is not the
expected model is refused with its kind's non-model text; a present null where
0.2 forbids null is refused with the slot's text; a required nested ID absent
from `model_fields_set` is refused with the missing-ID text; and an unknown
relationship type is refused with the fixed type text. This covers the
`conditions` parent, `dataset_id`, both condition selectors, protocol
`protocol_id` and `version`, and metric `definition_id`, `higher_is_better`,
`averaging` and `version`. The guards do not re-run scalar grammar validators;
nonblank strings, ID patterns and type unions remain the loader's authority.

## 7. Canonicalization

v2 uses the v1 value rules (`src/runevidence/run_fingerprint.py:42-65`):
mappings tag as `("dict", tuple(sorted((key, tag(value)))))`, lists and tuples
as `("list", tuple(tag(item)))`, `None` as `("null",)`, `bool` before `int`,
`int` as `("int", value)`, finite floats as `("float", repr(value))`, NaN and
infinities as `"NaN"`, `"Infinity"` and `"-Infinity"`, dates and datetimes as
`("date", value.isoformat())` with offsets preserved, and strings as
`("str", value)`. `repr` preserves `-0.0` and shortest round-trip spelling.

v2 adds two rules. First, every mapping key must satisfy `type(key) is str`; a
non-string key is refused with the fixed key text. v1 coerces with `str(key)`
(`src/runevidence/run_fingerprint.py:45`), which can collide `1` with `"1"`.
JSON objects always produce string keys; the guard covers programmatic mutation
and `model_copy` injection. Second, before tagging a raw field value, check
container depth: a scalar has depth 0, a mapping or sequence has depth
`1 + max(depth(child))`, an empty container has depth 1, and record and
presence wrappers do not count. A value deeper than 64 is refused. Depth 64 is
an inference: the v1 tagger succeeds at 64 and hits `RecursionError` at 500
under the default recursion limit of 1000.

Canonical bytes are `json.dumps(payload, ensure_ascii=True, allow_nan=False,
separators=(",", ":"), sort_keys=True).encode("ascii")`, where `payload` is
exactly `{"semantic_format": "recorded-manifest-v2", "objects": objects,
"relationships": relationships}`. Objects are `(id, kind, frozen_record)` sorted
by `id`. Relationships are unique `(type, source, target, note)` rows sorted by
`(type, source, target, note is not None, note if note is not None else "")`,
matching `src/runevidence/run_fingerprint.py:121-129`. Duplicate relationships
collapse; `None` and `""` notes stay distinct. Evidence `supports` and
`contradicts` are sorted and deduplicated before tagging
(`src/runevidence/run_fingerprint.py:115-117`).

`schema_version` is not in the payload; a future multi-schema v2 must revisit
this. For a 0.2-only format, relabelling cannot collide: 0.3 to 0.11 changes the
validation path and either fails validation or is refused by the dispatcher;
0.1 with a 0.2 field present fails the 0.1 guard at
`src/runevidence/models.py:2240-2249`; and a 0.2 manifest with no 0.2 fields
relabelled to 0.1 hashes under v1, a different `semantic_format`, never a v2
collision.

## 8. Caps and enforcement point

Caps apply after load, after a valid `Manifest` exists, before canonical JSON
and before SHA-256. They are not pre-parse limits.

| Cap | Value | Unit |
| --- | --- | --- |
| Objects | 25,000 | project plus runs, artifacts, results and evidence, one per unique ID |
| Relationships | 50,000 | unique typed rows after note-preserving dedup |
| Tagged values | 1,000,000 | every tuple in the frozen record tree |
| Depth | 64 | raw field value container levels, excluding record and presence wrappers |

The tagged-value unit is literal: count every `tuple` instance in the frozen
record tree. This includes the record's outer `("dict", ...)` tuple, its
sequence tuple, every field pair, every presence tuple
(`("absent",)`, `("null",)`, `("present", ...)`), every nested record tuple,
every mapping and sequence tuple inside `params`, `metadata` and `environment`,
and every scalar tag. Relationship rows are plain JSON arrays, not tagged, so
they are excluded. The count is:

```text
count(tuple) = 1 + sum(count(item) for each item)
count(non-tuple) = 0
```

Minimum frozen counts: project 14, run without conditions 16, run with empty
conditions 30, artifact without `dataset_id` 25, result without
`metric_definition` 19, evidence 17. At 24,999 records plus the project, the
maxima are 624,989 artifacts, 399,998 runs, 474,995 results and 424,997
evidence, all below 1,000,000. The caps are mutually consistent at the object
boundary, which is a proof about the envelope, not about every loader-legal
manifest.

Caps are checked incrementally: object count and duplicate IDs while indexing in
the fixed order `project`, `run`, `artifact`, `result`, `evidence`; tagged
counts per record in sorted ID order; relationship count as unique rows are
added. The first limit that would be exceeded wins, and no partial digest is
returned. A test should spy on `hashlib.sha256` and `json.dumps` to prove
neither runs after a cap refusal.

v1 remains uncapped. Adding caps to v1 would change v1 behaviour and is a
compatibility exception this RFC does not make. v1 already maps
`RecursionError` to `cannot canonically fingerprint this recorded manifest`
(`src/runevidence/run_fingerprint.py:161-162`). No byte cap is added before
parsing: `load_manifest` reads the whole file at
`src/runevidence/manifest.py:400`. A huge file can consume memory before v2 sees
it; the v2 caps bound projection and hashing work only.

## 9. Refusals and duplicate IDs

All v2 refusals raise `FingerprintError` with one fixed text from this table.
No recorded ID, path, note, value or type name is interpolated; `<kind>` comes
from the fixed guard set. Exit codes are unchanged: fingerprint and compare
errors exit 2 (`src/runevidence/checks/__init__.py:46-48`,
`src/runevidence/cli.py:787-792`, `src/runevidence/cli.py:840-845`); mismatch
exits 1 (`src/runevidence/cli.py:794-804`).

| Case | Fixed text |
| --- | --- |
| Non-0.2 direct call | `fingerprint v2 only accepts manifest schema 0.2; explicit version decision required` |
| Computed field | `fingerprint v2 cannot encode computed <kind> fields; version bump required` |
| Extra field | `fingerprint v2 cannot encode extra <kind> fields; version bump required` |
| Undeclared field | `fingerprint v2 cannot encode undeclared <kind> fields; version bump required` |
| Removed field | `fingerprint v2 <kind> schema removed fields; version bump required` |
| New field | `fingerprint v2 cannot encode new <kind> fields; version bump required` |
| Non-model record | `fingerprint v2 cannot encode a non-model <kind> value` |
| Explicit-null conditions parent | `fingerprint v2 cannot encode an explicit-null run conditions object` |
| Explicit-null dataset ID | `fingerprint v2 cannot encode an explicit-null artifact dataset_id` |
| Explicit-null selector | `fingerprint v2 cannot encode an explicit-null condition selector` |
| Explicit-null protocol member | `fingerprint v2 cannot encode an explicit-null evaluation protocol member` |
| Explicit-null metric member | `fingerprint v2 cannot encode an explicit-null metric definition member` |
| Missing nested ID | `fingerprint v2 cannot encode a missing required nested id` |
| Non-string mapping key | `fingerprint v2 requires string mapping keys` |
| Depth exceeded | `fingerprint v2 exceeds maximum value nesting depth 64` |
| Unsupported value type | `fingerprint v2 cannot encode a value of this type` |
| Unknown relationship type | `fingerprint v2 does not know this relationship type; version bump required` |
| Object cap | `fingerprint v2 refuses more than 25000 objects` |
| Relationship cap | `fingerprint v2 refuses more than 50000 typed relationships` |
| Tagged-value cap | `fingerprint v2 refuses more than 1000000 tagged values` |
| Duplicate ID | `duplicate <kind> id field; refusing ambiguous fingerprint v2` |
| Final canonicalization failure | `cannot canonically fingerprint this recorded manifest` |

The duplicate text names the `id` field and the kind only. v1's text at
`src/runevidence/run_fingerprint.py:149-151` includes `{obj.id!r}` and stays
unchanged, as does v1 explain at `src/runevidence/run_fingerprint_explain.py:29-30`.
v2 explain shares the v2 duplicate text, so neither v2 path echoes an ID.

## 10. CLI, explain parity and verification plan

### CLI

- `fingerprint`: dispatch by `schema_version`. v1 output is byte-identical. v2
  prints `recorded-manifest-v2` and a v2 note stating schema 0.2, the three
  added fields, constant unhashed `schema_version`, no additive tolerance, and
  the v1 disclaimers (`src/runevidence/run_fingerprint.py:172-182`).
- `fingerprint-compare`: both 0.2 operands use v2, both 0.1 use v1, and mixed
  formats keep the delivered mismatch refusal at
  `src/runevidence/cli.py:849-855`.
- `--expect` and `--explain`: `--expect` keeps its 64-hex comparison and takes
  the manifest's format. `--explain` dispatches by schema; v1 keeps its rows,
  redaction order and text, and v2 keeps the row shape, names top-level fields
  only, and says v2 in messages.
- CLI help at `src/runevidence/cli.py:4208-4220` and `README.md:411-412` must
  say `fingerprint` hashes 0.1 under v1 and 0.2 under v2, and
  `fingerprint-compare` requires the same format.
- `docs/comparability-schema-0.2.md:214-215` says the legacy fingerprint path
  rejects 0.2. That live statement must point at v2 and its scope. Historical
  RFCs that record earlier rejection remain historical.

### Explain parity

v2 explain compares the same projected records and relationship rows as v2
fingerprint. A conditions presence change is one modified run row with
`changed_fields: ["conditions"]`; `dataset_id` is one artifact row with
`["dataset_id"]`; `metric_definition` is one result row with
`["metric_definition"]`. There is no nested path row and no manifest row.

Parity follows structurally: the digest hashes exactly the object tags and
relationship rows that explain compares. Absent a SHA-256 collision,
`changed == matched` holds when both projections succeed. This is an inference
from the construction, not a proof against hash collisions. If either manifest
hits a guard or cap, compare exits 2 before parity.

### Verification plan

| Area | Vectors and assertions |
| --- | --- |
| v1 stability and dispatch | Goldens at `tests/test_cli_fingerprint_golden.py:74-105` and fail-closed tests at `tests/test_cli_fingerprint_v1_fail_closed.py:64-123` stay green; 0.1 uses v1, 0.2 uses v2, 0.3 to 0.11 keep the exact text; mixed 0.1/0.2 compare exits 2 |
| v2 goldens and presence | Hand-fixed literals for project-only, rich 0.2, conditions absent, conditions empty, each of the four condition nulls, metric absent, metric null, dataset absent, dataset present; every absent, empty and explicit-null state has a distinct digest; literals are in the test, never computed at test time |
| Guards and duplicates | Computed, extra, undeclared, new and non-model values for the three nested models; refusals contain no canary value; one duplicate case per record kind with no ID in the text |
| Depth and caps | Depth 64 admitted, 65 refused; non-string key refused; 25,000/25,001 objects, 50,000/50,001 relationships, 1,000,000/1,000,001 tagged values; no hash or JSON dump after refusal; v1 uncapped |
| Explain parity and privacy | Randomized 0.2 pairs satisfy `changed == matched`; conditions presence change reports `conditions`; no refusal echoes a value; note redaction is unchanged (`src/runevidence/run_fingerprint_explain.py:96-122`) |

Golden digests are literals in the test file. Two independent derivations from
§5 and §7 are required; a third check is only for transcription errors.

Only `tests/test_cli_fingerprint_v1_stability.py:124-128` asserts a 0.2
refusal. It becomes a v2 assertion plus a separate 0.3+ refusal assertion.
Tests pinning 0.3, 0.4 and 0.5 refusals stay valid.

## 11. Non-goals and future decisions

- No 0.3 to 0.11 locator, structured-value, tensor, media or histogram
  coverage. Those schemas keep the delivered refusal.
- No multi-schema v2. A future v2 covering more than one schema must revisit
  the unhashed `schema_version` decision and add a discriminator. Open for a
  later format, not this one: whether caps become configurable, and whether a
  future format admits optional additive fields at their defaults.
- No pre-parse byte cap, no claim that v2 bounds parsing memory, and no promise
  that a legal-but-large manifest is fingerprinted. Above the caps it exits 2.
- No artifact, directory, CSV, JSONL or TensorBoard file reads. v2 hashes the
  loaded representation only, like v1.
- No change to v1 field tables, tagging, caps, note, text or refusal texts, and
  no change to `validate`, `inspect`, `schema`, `init`, `migrate`, `conditions`,
  `rehash` or `add`.
- No new schema file and no change to the 0.2 JSON Schema. v2 is a projection
  format, not a manifest schema.
- Scalar grammar stays with the loader. The guards cover shape and presence,
  not re-validation.
