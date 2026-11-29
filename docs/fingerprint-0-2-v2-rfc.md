# Recorded fingerprint v2 for schema 0.2: design RFC

Status: draft for admission, no code change. Format `recorded-manifest-v2`, algorithm `sha256`, scope schema 0.2 only. Base `main` at `b1dac70`. `recorded-manifest-v1` remains the schema 0.1 format, byte for byte unchanged.

## 0. Decisions in this version

1. Add `recorded-manifest-v2`, selected only when `schema_version` is exactly `"0.2"`. 0.1 keeps v1 and its exact bytes; 0.3 through 0.11 keep the delivered refusal and text.
2. Project the v1 fields plus `Run.conditions`, `Artifact.dataset_id` and `Result.metric_definition`, with every nested model those fields reach.
3. Encode absent, explicit null and present as three distinct states for every 0.2 slot and nested member, from `model_fields_set` and stored state, never from a default-substituted value.
4. Guard every projected model in both directions between stored state and declared presence, with literal field tables and value-free fixed texts.
5. Use a type-tagged byte grammar with length-prefixed UTF-8 strings encoded with `surrogatepass`, so `validate` and `fingerprint` agree on lone surrogates and an astral code point cannot collide with a surrogate pair.
6. Bound projection with three caps derived from the exact parsed snapshot size, with a floor and a ceiling: visits, canonical bytes and depth. The envelope admits 500,000 results and depth 480 and is identical in fingerprint, explain and compare.
7. Explain from the same emitted bodies as the digest, so `changed == (not matched)` holds by construction; report nested changes at the outer field name; reuse v1 redaction and bounded formatting.
8. Freeze the format at merge and add one docs page for both algorithms. Adopt v2 for schema 0.2 only; no schema, field, locator kind, value kind, route or flag is added.

## 1. Problem and scope

`runevidence fingerprint` hashes the loaded representation of a manifest under one frozen projection and accepts exactly schema 0.1 (`src/runevidence/run_fingerprint.py:21`, `:140-141`). The refusal is deliberate: a 0.2 manifest carrying only 0.1 fields would otherwise keep a 0.1 digest, and a reader could mistake a richer record for an earlier one. The delivered text is `fingerprint v1 only accepts manifest schema 0.1; explicit version decision required` (`run_fingerprint.py:141`).

The route is therefore unusable for manifests the project now writes. `migrate --to 0.2` produces 0.2, and 0.2 adds three top-level record fields:

| Record | Field | Model anchor | Schema anchor |
| --- | --- | --- | --- |
| `Run` | `conditions` | `src/runevidence/models.py:645` | `schema/runevidence-0.2.schema.json:498-500` |
| `Artifact` | `dataset_id` | `src/runevidence/models.py:694-701` | `schema/runevidence-0.2.schema.json:121-127` |
| `Result` | `metric_definition` | `src/runevidence/models.py:1504` | `schema/runevidence-0.2.schema.json:434-444` |

The nested models are `RunConditions` (six members, `models.py:585-624`), `EvaluationProtocol` (`protocol_id`, `version`, `models.py:535-556`) and `MetricDefinition` (four members, `models.py:559-582`). `conditions.environment` is free-form `dict[str, Any]` (`models.py:611`).

In scope: the fingerprint module, its explanation module, the two CLI routes, their tests, one docs page and the parser pin the help-text change moves. Out of scope: every schema, model, reader, checker, adapter, migration target, workspace, SQLite surface and stored digest (section 11).

## 2. Format selection and field matrix

Selection reads `manifest.schema_version`, never `isinstance`. `validate_manifest` returns the base `Manifest` for 0.2 and 0.3 (`src/runevidence/manifest.py:321-347`), so a class check would misroute 0.2.

| Declared `schema_version` | Format | Behaviour |
| --- | --- | --- |
| `"0.1"` | `recorded-manifest-v1` | Delivered output, byte for byte. |
| `"0.2"` | `recorded-manifest-v2` | New. |
| `"0.3"` through `"0.11"` | none | Delivered v1 refusal and text, unchanged. |
| anything else | none | The same v1 refusal text. |

`manifest_fingerprint` becomes the dispatcher. It keeps its existing arguments and gains one optional keyword, `source_size: int | None = None`, used only by v2 for the cap envelope (section 5). A 0.1 call ignores it. A 0.2 call sends it to v2. Every other well-formed version keeps the v1 guard, so the 0.3 through 0.11 text does not move. When the stored version is missing or not a string, the dispatcher sends the object to the v2 root guard, which refuses with a fixed text instead of letting an `AttributeError` escape.

The v2 projection is the v1 object table plus three fields:

| Kind | v1 fields | v2 additions |
| --- | --- | --- |
| `project` | `id`, `name`, `description`, `tags`, `metadata` | none |
| `run` | `id`, `name`, `started_at`, `params`, `metadata` | `conditions` |
| `artifact` | `id`, `path`, `artifact_type`, `digest_format`, `sha256`, `size_bytes`, `volatile`, `kind`, `run_id`, `metadata` | `dataset_id` |
| `result` | `id`, `run_id`, `name`, `value`, `artifact_id`, `locator`, `metadata` | `metric_definition` |
| `evidence` | `id`, `claim`, `supports`, `contradicts`, `source`, `metadata` | none |
| `relationship` | `source`, `target`, `type`, `note` | none |

The v1 table is `run_fingerprint.py:27-37`; the additions are read from the same models. A 0.2 manifest cannot carry a structured result value (`Result.value` is `Scalar`) or a structured locator (`_version_specific_shape` rejects them), so v2 does not need the 0.3 through 0.11 shapes.

`schema_version` is not in the hashed payload; it is guard input only. The domain header names the format and schema (section 4.5), so a 0.2 manifest relabelled 0.1 hashes under v1 with a different domain, and a 0.2 relabel to 0.3 is refused. No collision exists, and no constant needs to be repeated in every record.

### 2.1 Legacy metadata and first-class conditions

`Run.metadata` and `Run.conditions` remain independent recorded assertions. V2 hashes both when both are present, and uses neither as a substitute for the other. The same effective split recorded only through the legacy metadata convention and recorded through `conditions.evaluation_split` produces two different digests.

This is intended. Fingerprint equality means "the same recorded assertions under the same frozen format", not "the same resolved comparability inputs". Comparability resolves legacy fallbacks and can call the two records comparable; fingerprint cannot. The docs page states the consequence: fingerprint equality is stricter than comparability equality, and migrating 0.1 to 0.2 does not backfill conditions, so a migrated manifest changes format and digest even when no scientific value changed. Operators re-take `--expect` pins after migration (section 6).

### 2.2 Stability contract

`recorded-manifest-v1` is frozen and is not touched. `recorded-manifest-v2` freezes at merge: its field tables, presence tags, grammar, ordering, texts and schema scope. A change to any of those needs `recorded-manifest-v3`. Raising a cap is an amendment; it changes no admitted digest because the cap is not hashed. Lowering a cap, or adding a refusal, is a compatibility break and needs v3. The format is adopted for schema 0.2 only; 0.1 remains on v1 and 0.3 through 0.11 remain refused.

## 3. Projection, presence and guards

### 3.1 Presence tags

Every projected field entry is a length-prefixed field name, one state byte, then the value for `V`:

```text
entry  := s<len>:<field-name> (A | N | V <value>)
```

- `A`: the name is in neither `model_fields_set` nor stored state.
- `N`: the name is in `model_fields_set` and the stored value is `None`.
- `V`: the name is in `model_fields_set` and a value is stored; the value follows.

The three states are frozen. `A` and `N` are single bytes with no trailing `;`, so neither can be confused with a value tag. A field is read only after its state is decided; an absent field's stored default never leaks into the digest.

Presence tagging is limited to 0.2-only fields and nested members. V1 fields use `V` unconditionally, exactly as v1 hashes them. This is required: the writer materialises v1 defaults on dump (`description: null`, `tags: []`, `metadata: {}`), so tagging presence for a v1 field would change the digest on a no-op dump and reload. The 0.2 dump helpers already preserve the distinction (`models.py:230-246`), and the presence rules are tested at `tests/test_manifest_0_2.py:222-232` and `:345-350`.

| Slot | Absent | Explicit null | Present |
| --- | --- | --- | --- |
| `Run.conditions` | `A` | refused, null parent | `V` + conditions model |
| `conditions.evaluation_split` | `A` | `N` | `V` + string |
| `conditions.evaluation_protocol` | `A` | `N` | `V` + protocol model |
| `conditions.evaluation_dataset_artifact_id` | `A` | refused, selector | `V` + string |
| `conditions.model_checkpoint_artifact_id` | `A` | refused, selector | `V` + string |
| `conditions.source_revision` | `A` | `N` | `V` + string |
| `conditions.environment` | `A` | `N` | `V` + free-form value |
| `Artifact.dataset_id` | `A` | refused, dataset id | `V` + string |
| `Result.metric_definition` | `A` | `N` | `V` + metric model |
| `EvaluationProtocol.protocol_id` | missing member | missing member | `V` + string |
| `EvaluationProtocol.version` | `A` | refused, protocol member | `V` + int or string |
| `MetricDefinition.definition_id` | missing member | missing member | `V` + string |
| `MetricDefinition.higher_is_better` | `A` | refused, metric member | `V` + bool |
| `MetricDefinition.averaging` | `A` | refused, metric member | `V` + string |
| `MetricDefinition.version` | `A` | refused, metric member | `V` + int or string |

The null rules are the model's rules: four condition members are nullable, the two selectors and `dataset_id` are not (`models.py:619-624`, `:648-651`, `:714-716`), and `metric_definition: null` is recorded UNKNOWN and legal. A required nested id has no absent or null spelling; either state is a programme error and gets the missing-member text. `conditions: {}` is present but empty, and is distinct from an absent parent because the empty shape is a recorded assertion (`docs/comparability-schema-0.2.md:58-64`).

### 3.2 Guard order

Every projected model has a literal field table. For one model, `T` is the table, `stored = obj.__dict__`, `declared = obj.model_fields_set`, and `fields = type(obj).model_fields`. A value that is not a Pydantic model gets the non-model text before any rule; a Pydantic model runs the rules in this order, and the root is exempt from the exact-class rule (rule 7):

1. non-empty `model_computed_fields`;
2. non-empty `__pydantic_extra__`;
3. a `stored` key outside `fields` (undeclared injection);
4. a `declared` member outside `fields` (phantom presence);
5. a table field missing from `fields` (removed field);
6. a `declared` member with no `stored` value (`del obj.field`, or a `model_construct(_fields_set=...)` hole);
7. a value that is not the exact expected class (checked after rules 1-6, so a subclass with a computed or extra field gets that text first);
8. a table field missing from `stored` (missing stored member);
9. a `fields` key outside `T` that is required or whose stored value is not its declared default (a new field);
10. a known presence slot present in `stored` but not in `declared`, where the slot is required or its stored value is not its declared default (stored state outside presence);
11. a stored, declared field whose value is `None` where null is forbidden;
12. a nested-model slot whose value is neither `None` nor the exact expected model;
13. a required `id`, `protocol_id`, `definition_id`, `source` or `target` that is not a `str`, or a `note` that is neither `str` nor `None`.

Rule 9 keeps v1's additive policy: a new optional field at its declared default is ignored because it is outside the frozen projection, and a new required or non-default field refuses. V2 is not stricter here, so a later shared model addition at its default does not break 0.2 fingerprinting. Presence is only semantic for the frozen 0.2 slots. The comparison is type-aware (`type(value) is type(default) and value == default`), so `0`, `0.0` and `False` never substitute for one another.

Rule 10 refuses a non-default presence value left outside `model_fields_set` by a direct assignment or a `model_construct(_fields_set=...)`; a stored value equal to the declared default is indistinguishable from absent and encodes `A`, which is the model's own presence contract. Rules 3 and 4 are the two directions the v1 guard does not check together. A `model_copy(update=...)` can inject `__dict__` state; a `model_construct` can leave a name in `model_fields_set` without storage. Neither may reach `getattr` or `stored[...]` unguarded, or the route would raise `AttributeError` or `KeyError` instead of a fixed refusal.

The guard runs for the root, each object, the relationship rows and every nested model, with these tables:

| `<kind>` | Model | Frozen fields |
| --- | --- | --- |
| `manifest` | `Manifest` (root only: `isinstance`) | `schema_version`, `project`, `runs`, `artifacts`, `results`, `evidence`, `relationships` |
| `project`, `run`, `artifact`, `result`, `evidence` | exact class | the section 2 table |
| `relationship` | `Relationship` | `source`, `target`, `type`, `note` |
| `run_conditions` | `RunConditions` | `evaluation_split`, `evaluation_protocol`, `evaluation_dataset_artifact_id`, `model_checkpoint_artifact_id`, `source_revision`, `environment` |
| `evaluation_protocol` | `EvaluationProtocol` | `protocol_id`, `version` |
| `metric_definition` | `MetricDefinition` | `definition_id`, `higher_is_better`, `averaging`, `version` |

The root admits any `Manifest` instance, so a future subclass reaches the non-0.2 text, and its guard runs before `schema_version` is read; the root is the only rule 7 exception. Reading the version first would raise `AttributeError` after `del obj.schema_version`. Every other record and nested model must be the exact class. The class check runs after rules 1-6, so a subclass with a computed field, an extra or an undeclared attribute gets that text, and a clean subclass gets the wrong-class text. No subclass is silently projected.

The relationship `type` must be an exact `RelationshipType` member (`models.py:2189-2196`). A plain string spelling a known name, `None`, or a subclass is the unknown-type refusal. Source, target and a non-null note must be exact `str`; this prevents a stringified source from colliding with its string spelling and a falsy non-string note from aliasing `""`.

`model_construct` cases are part of the contract: a stored value outside `_fields_set`, a presence name with no stored value, a missing `protocol_id` or `definition_id`, a `Run.conditions` holding a plain dict, a `Result.metric_definition` holding a plain dict, a non-string `id`, and a deleted `schema_version` each produce one fixed text from section 7 and never a leaked exception.

## 4. Canonicalization

### 4.1 Type-tagged grammar

V2 emits a streaming, prefix-free byte grammar. No value is serialized with `json.dumps`; the emitter writes fragments into SHA-256 as the walk visits them.

```text
null          n;
bool          b1; | b0;
int           i<decimal>;
float         f<float.hex()>;
str           s<byte-length>:<utf-8 bytes with surrogatepass>
date/datetime d<isoformat()>;
list          L<count>[ ... ]
dict          D<count>{ <key><value> ... }        keys sorted by code point
model         M s<len>:<kind> #<field-count>: <entry>...
object        O s<len>:<kind> s<len>:<id> #<field-count>: <entry>...
relationship  R <type> <source> <target> (N | V <note>)
```

`<type>`, `<source>`, `<target>` and `<note>` are string fragments. `<decimal>` is `str(int)` with no leading zeros, no `+`, and `-0` normalized to `0`. `<float.hex()>` is Python's exact hexadecimal spelling, lower case, with `nan`, `inf` and `-inf` for the three non-finite values; `-0.0` keeps its sign. All NaNs are one recorded value, as in v1 (`run_fingerprint.py:54-56`); NaN payload bits are not distinguished. Lists keep recorded order. Dict keys sort by code point. Field entries follow the frozen table order, not model order, so a table edit is a format change.

Booleans are tested before integers and tagged separately, so `true`, `1` and `1.0` are three values, and `"1"` is a fourth. Dates and datetimes use `isoformat()`, preserving the recorded offset instead of normalizing the instant, as v1 does (`tests/test_cli_fingerprint_golden.py:145-161`).

### 4.2 String encoding and lone surrogates

A string is `s`, the decimal byte length, `:`, then the bytes. The length prefix makes the grammar decodable without escaping, and the decimal has no leading zeros. The bytes are `value.encode("utf-8", "surrogatepass")`.

`surrogatepass` is injective over every Python code point, including U+D800 through U+DFFF. A lone surrogate gets its three-byte WTF-8 form (`U+D800` is `ED A0 80`); an astral code point keeps its four-byte UTF-8 form (`U+1F600` is `F0 9F 98 80`); the surrogate-pair spelling of the same astral point is two three-byte forms (`ED A0 BD ED B8 80`). The lengths differ as well, so the pair cannot collide with the astral point.

This admits the same string values that `validate` admits, including lone surrogates. `json.loads` admits a `"\ud800"` escape, and the loader's byte-level check is `source_bytes.decode("utf-8")` (`src/runevidence/manifest.py:413-414`), which already refuses a raw invalid byte sequence. A manifest can therefore carry a lone surrogate through validation, and v2 hashes it. The alternative, refusing surrogates in fingerprinting and changing `validate` to refuse them too, would narrow an admitted input and change a delivered route; it is not chosen.

Canonical bytes are not necessarily valid UTF-8 when a surrogate is present. They are an opaque byte string sent to SHA-256 and are never decoded, printed or reused as text. Presentation escapes surrogates with `ensure_ascii=True`; presentation is not identity. V1's JSON-escape form cannot separate an astral code point from its pair spelling, and that theoretical collision stays frozen in v1. V2 removes it without changing any v1 digest.

### 4.3 Ordering and de-duplication

Objects sort by `id` in one namespace over project, run, artifact, result and evidence. A repeated id is refused, never merged. Evidence `supports` and `contradicts` entries are type-checked as strings, sorted and de-duplicated before tagging, as in v1 (`run_fingerprint.py:115-117`). Relationship rows are de-duplicated on the typed `(type, source, target, note)` tuple and sorted by `(type, source, target, note-is-not-None, note-or-empty)`, so `None` and `""` stay distinct. Manifest order, JSON member order, duplicate shorthand entries and duplicate relationship rows never change the digest.

### 4.4 Iterative traversal and depth

Free-form values are walked with an explicit stack, never recursion. A field value starts at level 1; each list or dict child adds one level; a nested model wrapper occupies one level, so its member values start one level below the wrapper. A node deeper than 1024 refuses. Measured: a 1022-level environment passes at a 1024 cap and a 1023-level environment refuses, because the conditions model and the environment value occupy the two levels above the data. The loader accepts nesting to 9,000, so the cap is a fingerprint envelope, not a parse limit.

A shared DAG is walked per occurrence; every occurrence charges the counters in section 5. A cycle is caught because every back edge increases depth, and a wide container is caught by the visit pre-check before a large stack is built.

### 4.5 Digest input

```text
SHA256( "runevidence\nrecorded-manifest-v2\n0.2\n" || B(o1) || B(o2) || ... || R(r1) || R(r2) || ... )
```

`B` is an object body and `R` is one unique relationship body, in the sorted orders above. The header is a domain separator; it is excluded from the byte cap. The digest is lower-case hex. There is no second projection path: the same bytes that are hashed are the bytes explain compares (section 7.2).

## 5. Caps and enforcement

### 5.1 Formula

Caps are an admission envelope, not a parsing bound. `load_manifest` still reads and validates the whole file (`manifest.py:373-403`), and the authoritative size is the exact snapshot that was parsed (`manifest.py:206-214`, `:400-403`, `:452`). Let `S = len(source_bytes)`, or `0` when a direct API caller does not supply it:

```text
V = min(32_000_000, max(2_000_000, 8 * S))        projection visits
B = min(536_870_912, max(33_554_432, 16 * S))     canonical bytes
D = 1024                                           value nesting depth
```

The floor applies to small manifests and to direct API calls without a size; the ceiling caps the largest admitted projection. The digest does not depend on `S`: a manifest admitted under two different envelopes has the same digest. The CLI always passes the exact snapshot size. Explain and compare compute an envelope per operand from that operand's own size, so a pair cannot differ by one route enforcing a limit the other does not.

### 5.2 Counting rule

- **Visits**: one per indexed object record; one per free-form scalar, list or dict node; one per nested model body; one per dict key at enumeration (once, not again at emission); one per raw evidence entry before de-duplication (the de-duplicated list is then walked normally); five per relationship occurrence before de-duplication (the row and its four fields).
- **Canonical bytes**: the sum of emitted fragment lengths, with no separator bytes because the grammar is self-delimiting. Object headers are charged when the record is indexed and not again at emission. Field names, state bytes and value fragments are charged once when emitted. Duplicate relationship occurrences charge visits but no bytes; a unique row charges its bytes once, at emission.
- **Depth**: as section 4.4.

The order is one ordered pipeline, and the first limit crossed decides the text:

1. root non-model check, root guard, then read `schema_version` and compare;
2. index objects in the fixed order project, run, artifact, result, evidence: exact type, record guard, `id` type, duplicate, then charge one visit and the header bytes;
3. inspect relationships in recorded order: exact type, guard, typed fields, enum type, charge five visits, then de-duplicate;
4. walk objects in sorted id order; for each node a container takes the depth check first, then the node's visit, then a mapping's key type checks, key visits and key sort before any value, then the node's opening bytes; a scalar takes the visit then the bytes;
5. emit unique relationship rows in sorted order, charging bytes.

A key is inspected and charged before its value is entered, and keys are sorted before values are walked, so a map with a non-string key gets the key text before any value work. A pre-dedup occurrence never charges the bytes of a row that will collapse. The walk never continues past a refusal; no digest or partial envelope is produced.

### 5.3 Measured scale and headroom

Measured on Python 3.12 with pydantic 2.14 against the delivered loader and models. `value visits` counts free-form and nested-model nodes only; `admitted visits` adds one per object record.

| Case | Source bytes | Value visits | Admitted visits | Canonical bytes | Envelope | Outcome |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| 10,000 results | 1,349,023 | 100,012 | 110,015 | 2,738,148 | V 10,792,184, B 33,554,432 | pass, 0.22 s, 58 MB |
| 195,000 results | 26,604,023 | 1,950,012 | 2,145,015 | 53,988,148 | V 32,000,000, B 425,664,368 | pass |
| 199,998 results | 27,288,749 | 1,999,992 | 2,199,993 | 55,377,592 | V 32,000,000, B 436,619,984 | pass, last admitted under the old default |
| 500,000 results | about 68,000,000 | 5,000,012 | 5,500,015 | 138,800,000 | V 32,000,000, B 536,870,912 | pass, 11.83 s, 1.74 GB |
| depth 480 environment | about 3,000 | 960 | 960 | about 6,000 | D 1024 | pass, v1 also passes |
| depth 1022 environment | about 6,300 | 2,044 | 2,044 | about 12,000 | D 1024 | pass |
| depth 1023 environment | about 6,300 | 2,046 | 2,046 | about 12,000 | D 1024 | refuse |
| 900,000-key metadata | 17,888,999 | 1,800,011 | 1,800,012 | 19,689,256 | V 32,000,000, B 286,223,984 | pass |

Inference: a legal JSON value costs at most about 0.5 visits per source byte (`[0,0,...]` is one visit per two bytes; nested empty containers are about one per two bytes), so the 8x multiplier leaves roughly 16x headroom over measured unit costs. A source byte costs at most about 8 canonical bytes in the shortest float spelling (`1e9` is three source bytes and 23 canonical bytes), so the 16x multiplier leaves about 2x headroom. The visit ceiling refuses maximally dense values above roughly 64 MiB; that is the admitted envelope, not a claim that the manifest is invalid.

The comparison with v1 is the point of the formula. V1 has no caps and was measured at 500,000 results in 6.43 s and 1.15 GB, with depth 480 passing and 500 hitting `RecursionError`. V2 admits the same 500,000 results and depth 480, with more than twice the depth headroom, while still bounding work. The earlier defaults (2,000,000 visits, 64 MiB, 256 levels) refused 199,999 results and depth 255; those defaults are not adopted.

### 5.4 Refusal order and parsing

Above the envelope a manifest is still valid for `validate`; `fingerprint` exits 2. Parsing stays honestly unbounded: there is no `stat` check, no pre-parse size gate and no claim that the loader holds a bounded amount of memory. The caps bound projection only. V1 keeps no caps, so no delivered v1 input is newly refused.

## 6. Identity and migration consequences

The digest identifies one loaded representation: the projected recorded assertions in one canonical form. It is not a digest of the manifest file, any artifact file, the artifact set, the workspace or the truth of a claim. Artifact paths are recorded strings; nothing is resolved, opened, stat'ed or hashed. A directory artifact contributes its recorded digest and size, not a directory walk. The manifest path is envelope metadata only. The note printed by `format_fingerprint` (`run_fingerprint.py:187-197`) is presentation and never enters the payload.

`migrate --to 0.2` rewrites `schema_version` and does not backfill conditions or metric definitions. A 0.1 manifest therefore changes format (v1 to v2) and digest. A 0.2 manifest migrated to 0.3 is outside this format and keeps the delivered refusal. Operators re-take `--expect` pins after migration; a stale pin is exit 1, not a silent pass.

Because legacy metadata and first-class conditions are independent assertions, fingerprint equality is stricter than comparability equality. Two manifests can be comparability-equal and fingerprint-different. The docs page states this next to the field tables, and no attempt is made to resolve or normalize the two forms inside a fingerprint.

## 7. CLI, explanation and fixed texts

### 7.1 Routes and exit codes

Both routes call the dispatcher with the loaded manifest and its snapshot size. Exit codes are unchanged (`src/runevidence/cli.py:796-843`, `:846-935`): `0` for a produced fingerprint or a matching comparison, `1` for an `--expect` mismatch or a differing comparison, `2` for invalid input, a refusal, a cap or a mixed-format comparison. A 0.1 output is byte-identical to today's. A 0.2 output uses the same envelope keys, with `semantic_format` set to `recorded-manifest-v2` and its own note. `--expect` stays a 64-hex comparison and is format-specific through the digest; its help text (`cli.py:4239`) and the `cmd_fingerprint` docstring (`:796`) lose the word `v1`, which moves `CLI_HASH` (section 8).

`fingerprint-compare` fingerprints each operand under its own dispatch before comparing formats (`cli.py:866-882`). A 0.1 versus 0.2 pair reaches the delivered `fingerprint algorithms or semantic formats differ` refusal, unchanged. A pair holding a 0.3 through 0.11 operand gets that operand's v1 refusal first, so the 0.3 text keeps precedence over the mixed-format text.

### 7.2 Explanation and parity

`explain_manifest_difference(before, after, *, before_source_size=None, after_source_size=None)` is the dispatcher. Both 0.1 operands use the delivered v1 function and text unchanged; both 0.2 operands use v2; a mixed pair raises the same-format refusal; either unsupported operand raises the v1 refusal. The delivered `explain_fingerprint_difference` remains v1-only, so a direct 0.2 call still refuses as it does today.

The v2 explanation compares the same object and relationship bodies that were hashed. An empty report means the digest input is byte-identical; a non-empty report means it differs. This is stronger than comparing two independently derived views: there is one projection. The CLI then enforces `changed == (not matched)`, matching the delivered check (`cli.py:897-904`) with the v2 text `fingerprint v2 equality and its structural explanation disagree`.

Nested changes are reported at the outer field name. A change anywhere inside `conditions` reports `conditions`; inside `metric_definition` reports `metric_definition`; a `dataset_id` presence change reports `dataset_id`. No nested path vocabulary is introduced and no inner member name is exposed. The record id, kind and changed outer field names are enough to locate the change for an operator, and `--json` retains the complete deterministic row set. A later inner-name report would be a new explanation schema, not a silent widening.

Redaction and bounded formatting are reused unchanged (`run_fingerprint_explain.py:96-122`, `:125-158`): notes are redacted by default, a non-empty note and an empty note remain distinguishable, the presentation copy is sorted after redaction so hidden note content cannot reorder public rows, rows are capped at 640 characters and the whole text at 8192 characters, and raw notes require `--show-notes`. Only the empty-result sentence and the comparison note are selected per format; v1 bytes are unchanged when the format is v1.

### 7.3 Fixed texts

Every v2 refusal raises `FingerprintError` with one text from this table and exits 2. `<kind>` comes from the closed set in section 3.2. The only other interpolation is a computed cap number. No id, path, note, field value, key or Python type name is echoed.

| Case | Fixed text |
| --- | --- |
| Non-0.2 direct call | `fingerprint v2 only accepts manifest schema 0.2; explicit version decision required` |
| Computed field | `fingerprint v2 cannot encode computed <kind> fields; version bump required` |
| Extra field | `fingerprint v2 cannot encode extra <kind> fields; version bump required` |
| Undeclared stored field | `fingerprint v2 cannot encode undeclared <kind> fields; version bump required` |
| Presence outside schema | `fingerprint v2 refuses presence outside the <kind> schema` |
| Removed field | `fingerprint v2 <kind> schema removed fields; version bump required` |
| New field | `fingerprint v2 cannot encode new <kind> fields; version bump required` |
| Non-model value | `fingerprint v2 cannot encode a non-model <kind> value` |
| Wrong class | `fingerprint v2 cannot encode a <kind> value of the wrong class` |
| Explicit-null conditions parent | `fingerprint v2 cannot encode an explicit-null run conditions object` |
| Explicit-null dataset id | `fingerprint v2 cannot encode an explicit-null artifact dataset_id` |
| Explicit-null selector | `fingerprint v2 cannot encode an explicit-null condition selector` |
| Explicit-null protocol member | `fingerprint v2 cannot encode an explicit-null evaluation protocol member` |
| Explicit-null metric member | `fingerprint v2 cannot encode an explicit-null metric definition member` |
| Missing member | `fingerprint v2 refuses a missing <kind> member` |
| Presence without stored value | `fingerprint v2 refuses <kind> declared presence without a stored value` |
| Non-string id | `fingerprint v2 requires a string id field` |
| Stored state outside presence | `fingerprint v2 refuses stored <kind> state outside its presence set` |
| Non-string mapping key | `fingerprint v2 requires string mapping keys` |
| Non-string evidence entry | `fingerprint v2 requires string evidence entries` |
| Non-string relationship endpoint | `fingerprint v2 requires string relationship source and target fields` |
| Non-string relationship note | `fingerprint v2 requires a string or null relationship note` |
| Unknown relationship type | `fingerprint v2 does not know this relationship type; version bump required` |
| Unsupported value type | `fingerprint v2 cannot encode a value of this type` |
| Depth | `fingerprint v2 exceeds maximum value nesting depth 1024` |
| Visit cap | `fingerprint v2 refuses more than <V> projection visits` |
| Canonical byte cap | `fingerprint v2 refuses canonical payloads larger than <B> bytes` |
| Duplicate id | `duplicate object id in <kind>; refusing ambiguous v2 fingerprint` |
| Duplicate id in explain | `duplicate object id in <kind>; refusing ambiguous v2 explanation` |
| Mixed formats in explain | `fingerprint explanation requires the same semantic format for both manifests` |
| Explanation parity | `fingerprint v2 equality and its structural explanation disagree` |
| Final canonicalization failure | `cannot canonically fingerprint this recorded manifest` |

The v1 texts, including the duplicate text that echoes an id and the 0.3 through 0.11 guard text, stay byte-identical. The `--expect` shape sentence, the `--show-notes` sentence and the verification note also stay unchanged.

## 8. Per-module admission checklist

| Surface | Anchor | Change |
| --- | --- | --- |
| `models.py`, `schema/`, `migrate.py` | all | No change. |
| `run_fingerprint.py` | `:21-39`, `:42-129`, `:132-184` | Add the v2 selector, tables, guards, grammar, caps and texts; keep v1 bytes identical. |
| new `run_fingerprint_v2.py` | new | The v2 projection, canonical emitter and envelope; imported by the dispatcher. |
| `run_fingerprint_explain.py` | `:19-38`, `:46-92`, `:96-158` | Add the v2 record builder, outer-field reporting and per-format empty sentence; keep v1 bytes identical. |
| `cli.py` | `:796-843`, `:846-935`, `:4236-4249` | Pass snapshot sizes, call the explain dispatcher, select the per-format note and parity text, drop `v1` from the help and docstring. |
| `tests/test_cli_fingerprint_v2_golden.py`, `..._v2_fail_closed.py` | new | Hand-fixed goldens, presence, guards, caps, surrogates, parity. |
| `tests/test_cli_fingerprint_v1_stability.py` | `:124-128` | Move "future version never borrows v1" from 0.2 to 0.3 and add the v2 counterpart. |
| `tests/test_cli_manifest_0_5_routes.py`, `tests/test_cli_manifest_0_4_routes.py` | `:128-142`, `:132-137` | Keep the 0.3 through 0.11 refusal assertions; add a 0.2 success case without editing the 0.3 text. |
| `tests/test_experimental_cli_parser_contract.py` | `:233-236`, `:271-287` | Recompute `CLI_HASH` as an LF/CRLF pair; move the current pair to the historical set. |
| `docs/fingerprint-formats.md` | new | Both algorithms, field and presence tables, grammar, caps, stability contract, adoption decision. |
| `README.md`, `docs/comparability-schema-0.2.md` | `:411-412`, `:214-215` | State that 0.1 uses v1 and 0.2 uses v2; replace the "rejects 0.2" sentence with the new scope. |
| `tests/test_docs_contract.py` | `:14-30`, `:137-154` | Assert the new page is linked and the route flags are documented. |

No new CLI flag, route, schema file, dependency, config key or stored digest. `READER_HASH` does not move.

## 9. Verification plan

### 9.1 Goldens and invariance

Hand-fixed v2 digests are literals in the test, derived twice from sections 3 and 4, never regenerated at test time. Minimum vectors: 0.2 project only; all six conditions with a nested protocol and an environment; `dataset_id` absent and present; metric absent, null and present; empty conditions; a protocol-only and a metric-only record; the typed number set (bool, int, float, NaN, infinities, `-0.0`, null, `"1"`); a lone surrogate; an astral code point beside its surrogate-pair spelling; and all twelve v1 goldens as 0.1 controls (`tests/test_cli_fingerprint_golden.py:74-87`).

Reordering runs, artifacts, results, evidence, relationships, dict members and shorthand members must not change the digest. Duplicating a shorthand entry or a relationship row must not change it. Changing one recorded value, one presence state or one nested member must change it. A dump and reload through `dump_manifest` must keep every digest, including all three presence states.

### 9.2 Presence, guards and surrogates

Six presence cases for `conditions.evaluation_split`, `dataset_id` and `metric_definition` (absent, null where legal, present) each produce a distinct digest and survive rewrite. Null where forbidden produces the matching text. `model_construct` probes cover the root, each object kind, `RunConditions`, `EvaluationProtocol` and `MetricDefinition`: stored outside presence, presence without storage, missing member, phantom presence, undeclared injection, computed field, populated extra, new required field, new non-default field, non-model nested value, non-string id, non-string evidence entry, non-string relationship endpoint or note, and a plain-string relationship type. Each gets one fixed text and no leaked exception. A default-only new field is ignored, as in v1.

Surrogate vectors: a lone `\ud800` in a metadata value, a metadata key, a relationship note and a programmatically constructed id is accepted, hashes deterministically and survives dump and reload; a `\ud800` value and a `\udc00` value differ; `U+1F600` and the two-code-point pair differ; `validate` accepts the same manifest. A raw invalid UTF-8 byte sequence is still refused by the loader, not by v2.

### 9.3 Caps at the chosen scale

Unit tests on the envelope: `S=0` gives the floor; `S=1,349,023` gives the linear visit value; `S` at the ceiling gives the ceiling; `V`, `B` and `D` each admit exactly the limit and refuse one past it. A 200,000-result manifest is admitted by the arithmetic that refused it before, and a 199,999-result manifest is admitted. A `-m scale` vector runs 500,000 results and depth 480 under the repository scale harness (`pyproject.toml:59-62`, `docs/scale-measurement.md`) and asserts pass, deterministic digest, no partial envelope and the same envelope in fingerprint, explain and compare. A value at depth 1024 passes and 1025 refuses; the loader accepts both, and a 1022-level environment therefore passes while a 1023-level environment refuses. A 1 MiB string passes and a fragment that would cross `B` refuses before it is written. No cap test leaves a digest behind on refusal.

### 9.4 Explain, v1 stability and routes

For every v2 vector pair, including the identity pair, `changed == (not matched)` holds; summary counts equal rows; rows are deterministic; a change inside `conditions`, `environment` or `metric_definition` reports the outer name and no inner name; a presence transition reports the outer field; notes are redacted by default, `None` and `""` stay distinct, and post-redaction ordering holds. A mixed pair and a 0.3 operand use their fixed texts before either side is built.

All twelve v1 goldens, the v1 note, the envelope, the explanation text and the 0.1 refusal paths stay byte-identical, with no delivered assertion edited to accommodate v2. Both routes over 0.1, 0.2, 0.3, 0.4 and 0.5: exit 0 for 0.1 and 0.2, exit 2 for 0.3 through 0.5, correct `semantic_format`, `--json` parses, text stays bounded and escaped, and a spy on `open`, `read_bytes`, `stat`, `exists`, `urlopen` and `socket.connect` confirms no artifact or network read.

Mutation probes, each killed by a named test: drop `conditions` from the run table; drop `environment`; drop `dataset_id`; treat an absent presence slot as null; tag presence for a v1 field; remove the stored-versus-declared guard; encode a nested model as a plain dict; remove the `surrogatepass` error handler; sort strings without the length prefix; disable the visit cap; disable the byte cap; let explain use v1 records for a 0.2 pair; collapse `None` and `""` notes; echo an id in the duplicate text.

Focused tests, then the full suite on 3.12, then the full suite on Python 3.10 with pydantic 2.6. No new dependency: `hashlib`, `json`, `datetime`, `math` and the standard library only. Packaging smoke on a clean clone: build the core wheel, install it in a fresh venv, fingerprint a 0.1 and a 0.2 manifest, check exit codes, digests, the absence of any artifact read, and the docs contract.

## 10. Decisions requested

Admit `recorded-manifest-v2` as a public semantic format for schema 0.2 only, with the tables, presence tags, grammar, caps and texts in this document, and authorize the implementation and the `docs/fingerprint-formats.md` page. This adds no schema version, field, locator kind, value kind, route, flag, config key, dependency or stored digest.

1. **Scope is exactly 0.2.** 0.1 stays on v1 byte for byte; 0.3 through 0.11 keep the exact refusal and text; v1 goldens do not move.
2. **The three additions are projected with all nested members.** Legacy metadata and first-class conditions stay independent, so fingerprint equality is stricter than comparability equality.
3. **Presence is three-state for 0.2 slots and nested members,** encoded `A`, `N`, `V`, and read from stored state plus `model_fields_set`, never from a default.
4. **Lone surrogates are accepted by a length-prefixed `surrogatepass` encoding,** so `validate` and `fingerprint` agree and no astral code point collides with a pair.
5. **Caps are proportional with a floor and ceiling,** identical in fingerprint, explain and compare, and admit 500,000 results and depth 480.
6. **Explain reports outer field names and reuses v1 redaction,** with `changed == (not matched)` enforced.

## 11. Non-goals

- No new schema version, field, locator kind, value kind or finding code; no edit to a frozen schema file or byte pin.
- No change to v1: not its projection, tags, ordering, note, envelope, goldens, refusals or lack of caps, including its theoretical astral-versus-pair escape collision.
- No 0.3 through 0.11 coverage, no structured result values, no structured locators and no multi-schema v2.
- No change to `validate`, `inspect`, `schema`, `init`, `migrate`, `conditions`, `rehash`, `add` or any reader, checker or adapter.
- No digest of manifest bytes, artifact bytes, directory contents, file existence, mtimes, on-disk sizes, folder names, workspace paths, membership or a workspace digest.
- No reading, decoding, verifying or hashing of any artifact, event file, media payload or tensor.
- No computed claim state, coverage flag, review verdict, comparability verdict, checker finding, stats summary or report text in the projection.
- No cross-format comparison, cross-format equivalence map, migration of stored digests or fingerprint identity for SQLite, the workspace, a cache, a lock, dedupe or a claim route.
- No pre-parse byte cap, no parsing-memory claim and no promise that a legal but large manifest is fingerprinted; above the envelope it exits 2.
- No signing, key management, attestation or reproducibility claim. A matching digest means only "the same recorded assertions under the same frozen format".
- No Unicode normalization, path normalization, number normalization beyond `float.hex()`, or datetime normalization beyond `isoformat()`.
