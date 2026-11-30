# Recorded fingerprint v2 for schema 0.2: design RFC

Status: draft for admission, no code change. Format `recorded-manifest-v2`, algorithm `sha256`, scope schema 0.2 only. Base `main` at `b1dac70`. `recorded-manifest-v1` remains the schema 0.1 format, byte for byte unchanged.

## 0. Decisions in this version

1. Add `recorded-manifest-v2`, selected only when `schema_version` is exactly `"0.2"`. 0.1 keeps v1 and its exact bytes; 0.3 through 0.11 keep the delivered refusal and text.
2. Project the v1 fields plus `Run.conditions`, `Artifact.dataset_id` and `Result.metric_definition`, with every nested model those fields reach.
3. Encode absent, explicit null and present as three distinct states for every 0.2 slot and nested member. `A` requires the name to be undeclared and the stored value to equal the declared default under the canonical encoding; a stored non-default without declaration is refused.
4. Pin one allowed stored type for every projected field and every element of a projected list, checked before projection, with exactly one value-free text per condition: a specific field rule, then container shape, then per-element class and the child guard, then a generic fallback. This rejects shapes the constructors do not produce: a dict `Result.value`, a `JsonlLocator` in 0.2, a dict `runs`, or a wrong-typed condition leaf.
5. One authoritative guard order for every model including the root: schema dispatch, exact class, frozen field-name set, stored/presence consistency (including stored shape), presence encoding, value projection. A subclass, including a relabelled `Manifest04`, is refused by the exact-class rule; a model field outside the frozen table is refused even at its default.
6. Use a type-tagged byte grammar with length-prefixed UTF-8 strings encoded with `surrogatepass`, so `validate` and `fingerprint` agree on lone surrogates and an astral code point cannot collide with a surrogate pair. The digest is defined for surrogates; the delivered writer is not, and no surrogate rewrite is claimed.
7. Bound projection with three caps derived from the parsed snapshot size, with a floor and a ceiling: `Kv` visits, `Kb` byte work and `Kd` depth. Byte work charges every string occurrence, including pre-de-duplication relationship and evidence fields, so de-duplication input is bounded. The envelope admits the measured 500,000-result vector (about 68 MB) under `Kv` and `Kb` and depth 480 under `Kd`; above 32 MiB the byte cap is flat, and dense inputs beyond the visit boundary are refused by v2 where `validate` accepts them; v1, having no caps, does not refuse them by cap, though whether it completes is memory-dependent and unmeasured (section 5.3).
8. Explain from the same emitted bodies as the digest, so `changed == (not matched)` holds by construction; report nested changes at the outer field name; reuse v1 redaction and bounded formatting. Explain runs at 100,000 results with a 1.25 GB peak bound and a 50,000-result fallback; 500,000-result explain is not claimed.
9. Freeze the format at merge and add one docs page for both algorithms. Adopt v2 for schema 0.2 only; no schema, field, locator kind, value kind, route or flag is added.

## 1. Problem and scope

`runevidence fingerprint` hashes the loaded representation of a manifest under one frozen projection and accepts exactly schema 0.1 (`src/runevidence/run_fingerprint.py:21-23`, with `_SCHEMA_VERSION` at `:23`, and the check at `:140-141`). The refusal is deliberate: a 0.2 manifest carrying only 0.1 fields would otherwise keep a 0.1 digest, and a reader could mistake a richer record for an earlier one. The delivered text is `fingerprint v1 only accepts manifest schema 0.1; explicit version decision required` (`run_fingerprint.py:141`).

The route is therefore unusable for manifests the project now writes. `migrate --to 0.2` produces 0.2, and 0.2 adds three top-level record fields:

| Record | Field | Model anchor | Schema anchor |
| --- | --- | --- | --- |
| `Run` | `conditions` | `src/runevidence/models.py:645` | `schema/runevidence-0.2.schema.json:498-500` |
| `Artifact` | `dataset_id` | `src/runevidence/models.py:694-701` | `schema/runevidence-0.2.schema.json:121-127` |
| `Result` | `metric_definition` | `src/runevidence/models.py:1504` | `schema/runevidence-0.2.schema.json:434-444` |

The nested models are `RunConditions` (six members, `models.py:585-624`), `EvaluationProtocol` (`protocol_id`, `version`, `models.py:535-556`) and `MetricDefinition` (four members, `models.py:559-582`). `conditions.environment` is free-form `dict[str, Any]` (`models.py:611`). In scope: the fingerprint module, its explanation module, the two CLI routes, their tests, one docs page and the parser pin the help-text change moves. Out of scope: every schema, model, reader, checker, adapter, migration target, workspace, SQLite surface and stored digest (section 11).

## 2. Selection, projection and ambiguity

Selection reads `manifest.schema_version`, never `isinstance`. `validate_manifest` returns the base `Manifest` for 0.2 and 0.3 (`src/runevidence/manifest.py:321-347`), so a class check would misroute 0.2.

| Declared `schema_version` | Format | Behaviour |
| --- | --- | --- |
| `"0.1"` | `recorded-manifest-v1` | Delivered output, byte for byte. |
| `"0.2"` | `recorded-manifest-v2` | New. |
| `"0.3"` through `"0.11"` | none | Delivered v1 refusal and text, unchanged. |
| missing or non-string | none | `fingerprint requires a manifest schema_version string`. |
| anything else | none | The same v1 refusal text. |

Selection reads the stored `schema_version`, not an attribute that may raise: a missing or non-string value gets the missing-version text before the unknown-version fallback, so a `model_construct`-deleted field is never treated as 0.1 or as an unknown version.

`manifest_fingerprint` becomes the dispatcher. It keeps its arguments and gains one optional keyword, `source_size: int | None = None`, used only by v2 for the cap envelope (section 5). A 0.1 call ignores it. A 0.2 call sends it to v2. Every other well-formed version keeps the v1 guard, so the 0.3 through 0.11 text does not move; the CLI never shows a v2 root text for those versions because they dispatch to v1. The docs page notes that the delivered 0.3 text still names v1.

| Kind | v1 fields | v2 additions |
| --- | --- | --- |
| `project` | `id`, `name`, `description`, `tags`, `metadata` | none |
| `run` | `id`, `name`, `started_at`, `params`, `metadata` | `conditions` |
| `artifact` | `id`, `path`, `artifact_type`, `digest_format`, `sha256`, `size_bytes`, `volatile`, `kind`, `run_id`, `metadata` | `dataset_id` |
| `result` | `id`, `run_id`, `name`, `value`, `artifact_id`, `locator`, `metadata` | `metric_definition` |
| `evidence` | `id`, `claim`, `supports`, `contradicts`, `source`, `metadata` | none |
| `relationship` | `source`, `target`, `type`, `note` | none |

The v1 table is `run_fingerprint.py:27-37` and stays frozen; v2 uses a separate `_FIELDS_V2`, never a mutation of `_FIELDS`. A loaded 0.2 manifest cannot carry a structured result value (`Result.value` is `Scalar`) or a structured locator (the loader refuses an object locator below 0.3, `models.py:2481`), so v2 does not need the 0.3 through 0.11 shapes.

`schema_version` is not in the hashed payload; it is guard input only. The domain header names the format and schema (section 4.5). A 0.2 document relabelled 0.1 is rejected by the 0.1 shape check when it carries a 0.2-only field (`models.py:2239-2249`); without one it is a 0.1 document and hashes under v1.

`Run.metadata` and `Run.conditions` remain independent recorded assertions. V2 hashes both when both are present, and uses neither as a substitute for the other: the same effective split recorded through the legacy metadata convention and through `conditions.evaluation_split` produces two different digests. This is intended. Fingerprint equality means "the same recorded assertions under the same frozen format", not "the same resolved comparability inputs", so it is stricter than comparability equality. The docs page states that and that migrating 0.1 to 0.2 does not backfill conditions, so a migrated manifest changes format and digest even when no scientific value changed.

A 0.3 document whose locators and values also satisfy the 0.2 model can be relabelled `"0.2"` and loaded. After relabelling, v2 cannot tell it from a native 0.2 document, and that is accepted: `schema_version` is a recorded declaration, not hashed content, so once the document declares 0.2 the assertions are 0.2 assertions and the operator owns the relabel. A 0.3 document using a 0.3-only locator shape cannot be relabelled, because the loader refuses an object locator below 0.3. The ambiguity is confined to the overlap, whose assertions are identical; a fingerprint is not a provenance record.

`_FIELDS_V2`, the presence tags, grammar, ordering and texts freeze at merge. A change to any of those needs `recorded-manifest-v3`. Raising a cap is an amendment and changes no admitted digest; lowering a cap or adding a refusal is a compatibility break needing v3.

## 3. Projection, presence and guards

### 3.1 Presence tags

Every projected 0.2 field entry is a length-prefixed field name, one state byte, then the value for `V`:

```text
entry := s<len>:<field-name> (A | N | V <value>)
```

With `stored = obj.__dict__`, `declared = obj.model_fields_set`, `default` the field's declared default and `canon` the section 4 encoding of one value:

- `A`: the name is not declared, and `canon(stored[name]) == canon(default)`.
- `N`: the name is declared and `stored[name] is None`.
- `V`: the name is declared and `stored[name]` is not `None`; the value follows.
- Anything else is refused: a stored non-default without declaration is inconsistent (rule 4e), and a declared null where null is forbidden is refused earlier by its slot's rule or, for a field with a specific rule, by 4(d).

A stored member that is absent is refused (rule 4b), not read as `A`; the earlier "or the field is absent" spelling is deleted. `Run(id='r')` stores `conditions=None` without declaring it, and that is `A`. The default comparison is canonical, recursive and type-tagged, never `type(v) is type(d) and v == d`, so `0` and `False`, or a future default `{"strict": 0}` and a stored `False`, never compare equal. Ordinary attribute assignment updates `model_fields_set` and is declared; only a raw `__dict__` write or `model_construct(_fields_set=...)` can produce the inconsistency. `A` and `N` are single bytes, so neither can be confused with a value tag. Presence tagging is limited to 0.2-only fields and nested members; v1 fields use `V` unconditionally. This is required: the writer materialises v1 defaults on dump (`description: null`, `tags: []`, `metadata: {}`), so tagging presence for a v1 field would change the digest on a no-op dump and reload. The 0.2 dump helpers preserve the 0.2 distinction (`models.py:230-269`, `:497-510`), tested at `tests/test_manifest_0_2.py:227-232` and `:345-350`; that rewrite holds only within the writer limits of section 4.2. The root manifest is guarded but not emitted: it takes the section 3.3 checks, its `project` and its four list collections (`runs`, `artifacts`, `results`, `evidence`) are emitted as object bodies, its `relationships` are emitted as relationship bodies, and `schema_version` is guard input only, so no root body enters the digest and every root field is still checked.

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
| `EvaluationProtocol.protocol_id` | missing member | refused, protocol member | `V` + string |
| `EvaluationProtocol.version` | `A` | refused, protocol member | `V` + int or string |
| `MetricDefinition.definition_id` | missing member | refused, metric member | `V` + string |
| `MetricDefinition.higher_is_better` | `A` | refused, metric member | `V` + bool |
| `MetricDefinition.averaging` | `A` | refused, metric member | `V` + string |
| `MetricDefinition.version` | `A` | refused, metric member | `V` + int or string |

A required nested id has exactly two state refusals: absent is the missing-member text, declared null is the explicit-null protocol or metric member text. Neither is ever the stored-shape text. A required nested id that is stored but not declared, such as `EvaluationProtocol.model_construct(_fields_set=set(), protocol_id="x")`, is neither absent nor declared null: it is refused with the stored-outside-presence text, never encoded as `V` and never compared to a missing default. The null rules are the model's rules: four condition members are nullable, the two selectors and `dataset_id` are not (`models.py:619-624`, `:648-651`, `:714-716`), and `metric_definition: null` is recorded UNKNOWN and legal. `conditions: {}` is present but empty, distinct from an absent parent (`docs/comparability-schema-0.2.md:58-64`).

### 3.2 Stored shapes and one text precedence

Every projected field and every element of a projected list has exactly one allowed stored type. The check runs on `stored` before projection and before the `A` comparison, including fields that will encode `A` or `N`. "Exact" means `type(x) is` the named type, never a subclass; `bool` is not `int` and `int` is not `bool`. The checks for one value run in this order, and the first failure supplies the only text:

1. **Specific field rule.** An object `id`, `EvaluationProtocol.protocol_id` or `MetricDefinition.definition_id` is exact `str` (non-string id text). `supports` and `contradicts` are an exact `list` or `tuple` (stance container text) whose entries are exact `str` (non-string evidence entry). `tags` is an exact `list` checked before its entries, and a wrong container takes the generic container text with `<kind>` = `project`; its entries are exact `str` (non-string tag text), so `tags=5`, `tags={}` and `tags=(1,)` take the generic container text while `tags=[1]` takes the non-string tag text. Relationship `source` and `target` are exact `str`, `note` is `str` or `None`, and `type` is a `RelationshipType` member; anything else, including the plain string `"supports"` that spells a known value, takes the non-member type text (endpoint, note or non-member type text). `Result.value` is exact `bool`, `int`, `float`, `str` or `None` (unsupported value text).
2. **Container shape.** A model collection (`runs`, `artifacts`, `results`, `evidence`, `relationships`) is an exact `list`. A `dict`, `set`, generator, string or list subclass takes the generic container text with `<kind>` the owning model kind, `manifest` for these top-level collections (`fingerprint v2 cannot encode a <kind> collection outside its recorded container shape`).
3. **Exact class and child guard.** Only a field whose recorded type is a nested model (`Manifest.project`, `Run.conditions`, `RunConditions.evaluation_protocol`, `Result.metric_definition`) uses this rule; a field required to be a non-model, such as `Result.locator`, never takes the wrong-class or non-model text. A nested-model field is `None` only where the section 3.1 table allows it; otherwise a `BaseModel` of the wrong class takes the wrong-class text, a non-`BaseModel` takes the non-model text, and a right-class child then runs its own section 3.3 guard before its fields are read. Every element of a model collection takes the same per-element check, so a tuple or dict is never iterated as objects.
4. **Generic shape fallback.** Only a field with no specific rule and no container shape uses the stored-shape text, for example `volatile=1`, `size_bytes=True`, `started_at="x"`, `metadata=[]` or a `JsonlLocator` in `Result.locator`.

| Kind | Allowed stored shapes |
| --- | --- |
| `manifest` | `schema_version` str; `project` `Project`; `runs` list of `Run`; `artifacts` list of `Artifact`; `results` list of `Result`; `evidence` list of `EvidenceReference`; `relationships` list of `Relationship` |
| `project` | `id` str; `name` str; `description` str or None; `tags` list of str; `metadata` dict |
| `run` | `id` str; `name` str or None; `started_at` `datetime` or None; `params` dict; `metadata` dict; `conditions` `RunConditions` or None |
| `artifact` | `id` str; `path` str; `artifact_type` str; `digest_format` str or None; `sha256` str or None; `size_bytes` int or None; `volatile` bool; `kind` str or None; `run_id` str or None; `metadata` dict; `dataset_id` str or None |
| `result` | `id` str; `run_id` str; `name` str; `value` bool, int, float, str or None; `artifact_id` str or None; `locator` str or None; `metadata` dict; `metric_definition` `MetricDefinition` or None |
| `evidence` | `id` str; `claim` str; `supports` list or tuple of str; `contradicts` list or tuple of str; `source` str or None; `metadata` dict |
| `relationship` | `source` str; `target` str; `type` `RelationshipType`; `note` str or None |
| `run_conditions` | four scalars str or None except `evaluation_protocol` `EvaluationProtocol` or None and `environment` dict or None |
| `evaluation_protocol` | `protocol_id` str; `version` int, str or None |
| `metric_definition` | `definition_id` str; `higher_is_better` bool or None; `averaging` str or None; `version` int, str or None |

The refusal for the fallback is `fingerprint v2 cannot encode a <kind> field outside its recorded stored shape`. `RunConditions.model_construct(evaluation_split=7)`, `Artifact.model_construct(dataset_id=5)`, `MetricDefinition.model_construct(higher_is_better="yes")`, `averaging=5`, `EvaluationProtocol.model_construct(version=1.5)` and a `JsonlLocator` in a 0.2 result each get it. Container examples: `runs={}`, a tuple `runs`, `tags=5`, `tags={}` and `tags=(1,)`; `tags=[1]` is instead the non-string tag text. Class examples: a `Run` inside `artifacts` is the wrong-class text; `conditions={"evaluation_split": "train"}` and a plain-dict `metric_definition` are the non-model text. Specific examples: `Result.model_copy(update={"value": {"x": 1}})` is the unsupported-value text, `supports=[1]` the non-string evidence entry, `model_construct(id=5)` the non-string id, and `note=1` the non-string relationship note. A right-typed blank or pattern-invalid string is hashed as recorded: v2 does not re-run model validators, and such a value cannot come from a validated load. Stance containers are checked before `set()` or iteration, so a `str` stance is refused rather than walked character by character. Free-form values inside `metadata`, `params` and `environment` are not covered by this table; section 4 walks them and gives the key, type or depth text. Only exact `dict` and `list` containers are walked there; a tuple, set, `OrderedDict` or `list` subclass is refused with the unsupported-value text, never coerced. Free-form leaves are exactly `None`, `bool`, `int`, `float`, `str`, `datetime.datetime` and `datetime.date`, each matched by exact type (`type(x) is`), never a subclass, and encoded by section 4.1; an `IntEnum` member is therefore not an `int`, and a `datetime` subclass is not a `datetime.date`. Every other leaf, including `bytes`, `Decimal`, `UUID` and `complex`, takes the unsupported-value text.

### 3.3 One guard order

Every projected model, including the root, takes one order. `T` is its frozen table, `stored = obj.__dict__` and `declared = obj.model_fields_set`.

1. **Non-model**: not a `BaseModel` gets the non-model text.
2. **Schema dispatch**: root only. The dispatcher has already routed `"0.1"` to v1 and `"0.3"` through `"0.11"` to the delivered refusal (section 2); the guard's share is only the missing or non-string version check, which reads `stored.get("schema_version")` and raises the missing-version text instead of `AttributeError`. A deleted `schema_version` is therefore never treated as an unknown version and never reaches v1. This runs before the class rule so a relabelled `Manifest04` carrying `"0.2"` reaches the class text; any other root string never reaches the guard because the dispatcher routed it.
3. **Exact class**: `type(obj) is Expected` for the root (`Manifest`), `Project`, `Run`, `Artifact`, `Result`, `EvidenceReference`, `Relationship`, `RunConditions`, `EvaluationProtocol` and `MetricDefinition`. One wrong-class text covers every subclass, including one carrying a computed field, a populated extra field or extra attributes.
4. **Frozen field-name set**: `set(type(obj).model_fields) == T`, no `stored` key outside it, no `declared` name outside it, no `model_computed_fields`. Then, in this sub-order: (a) every declared name has a stored value; (b) every table field not declared has a stored value; (c) a declared null where a presence slot forbids null takes that slot's explicit-null text (including `protocol_id` and `definition_id`, which take the protocol or metric member text); 4(c) covers only presence slots, so every other declared null is left to 4(d); (d) every projected value runs the section 3.2 precedence, so a field with a specific rule takes that rule's text (`Run.model_construct(id=None)` is the non-string id text), a container takes the container text, a nested model takes its class text, and only a field with no specific rule reaches the stored-shape fallback; (e) every presence slot not declared has a stored value canonically equal to its declared default. 4(e) never compares a required id or a v1 field to a default: a required id has no default and is refused by its missing-member text when absent and by the stored-outside-presence text when stored but undeclared, so `PydanticUndefined` never reaches the canonical encoder.
5. **Presence encoding**: `A`, `N` or `V` per section 3.1.
6. **Value type and projection**: free-form mapping keys, leaf types, duplicate ids, depth, and the seven pinned relationship spellings (`produced_by`, `input_to`, `result_of`, `reported_in`, `derived_from`, `supports`, `contradicts`); any other `.value` is the unknown-type text.

| `<kind>` | Model | Frozen fields |
| --- | --- | --- |
| `manifest` | exact `Manifest` | `schema_version`, `project`, `runs`, `artifacts`, `results`, `evidence`, `relationships` |
| `project`, `run`, `artifact`, `result`, `evidence` | exact class | the section 2 table |
| `relationship` | exact `Relationship` | `source`, `target`, `type`, `note` |
| `run_conditions` | exact `RunConditions` | `evaluation_split`, `evaluation_protocol`, `evaluation_dataset_artifact_id`, `model_checkpoint_artifact_id`, `source_revision`, `environment` |
| `evaluation_protocol` | exact `EvaluationProtocol` | `protocol_id`, `version` |
| `metric_definition` | exact `MetricDefinition` | `definition_id`, `higher_is_better`, `averaging`, `version` |

Step 4's field-name refusals are: a model field outside `T` is the new-field text and is refused at any default; a `stored` key outside the model fields is the undeclared text; a declared phantom is the presence-outside-schema text; a table field missing from the model is the removed text. Because step 3 fixed the class, the computed and extra cases collapse into the wrong-class text and have no separate texts. No field outside `T` is ever compared to a default, so the `{"strict": 0}` versus `False` trap cannot apply to an unknown field; the canonical comparison exists only for step 4e inside `T`.

`model_construct` cases are part of the contract: a stored value outside `_fields_set`, a required id stored but undeclared (`protocol_id="x"` with an empty `_fields_set`), a presence name with no stored value, a missing `protocol_id` or `definition_id`, a `Run.conditions` holding a plain dict, a `Result.metric_definition` holding a plain dict, a non-string `id`, a wrong-typed leaf and a deleted `schema_version` each produce one fixed text from section 7 and never a leaked exception. A required id with no default is refused by its missing-member text when absent and by the stored-outside-presence text when stored but undeclared, never by a default comparison; a declared null on a v1 field with no specific rule, such as `Artifact.path`, gets the stored-shape text, while `Run.model_construct(id=None)` gets the non-string id text; and a deleted `schema_version` gets the missing-version text in the dispatcher before any fallback.

## 4. Canonicalization

### 4.1 Exact byte grammar

V2 emits a streaming, prefix-free byte grammar into SHA-256. Spaces, angle brackets, `|` and parentheses in the notation are metasyntax; they are never emitted. The emitted bytes are:

```text
A 41   N 4E   V 56
null n;   bool b0; | b1;   int i<decimal>;   float f<hex>;
str s<len>:<utf8>   date/datetime d<isoformat>;
list L<count><item>...   dict D<count><key><value>...
model M<str kind>#<count>:<entry>...
object O<str kind><str id>#<count>:<entry>...
relationship R<str type><str source><str target>(N | V<str note>)
entry <str field-name><state>[<value>]
```

`<str x>` is `s` + decimal bytes + `:` + `x.encode("utf-8", "surrogatepass")`, with no terminator; every other scalar tag ends in `;`. The `<len>` is the UTF-8 byte count of the encoded string, never a code-point count; every length and count is unpadded decimal, and `#` and `:` appear only where this grammar shows them. `#` and `:` after a count are literal. A list or dict emits its count then exactly that many items or pairs, with no brackets or braces. `<decimal>` is `str(int)` with no leading zeros, no `+`, and `-0` normalized to `0`. `<hex>` is `float.hex()` lower case, with `nan`, `inf` and `-inf` for the non-finite values; `-0.0` keeps its sign. All NaNs are one value, as in v1 (`run_fingerprint.py:57`). Lists keep recorded order, dict keys sort by code point, and entries follow the frozen table order, not model order.

An object id is encoded twice: as the `O` header id, which binds the object to the sorted namespace and duplicate check, and as the `id` field entry. Both are string occurrences and both charge bytes.

Booleans are tagged before integers, so `true`, `1` and `1.0` are three values and `"1"` is a fourth. Dates and datetimes use `isoformat()`, preserving the recorded offset (`tests/test_cli_fingerprint_golden.py:145-161`).

### 4.2 Strings, lone surrogates and the writer limit

`surrogatepass` is injective over every Python code point. A lone surrogate gets its three-byte WTF-8 form (`U+D800` is `ED A0 80`); an astral point keeps four-byte UTF-8 (`U+1F600` is `F0 9F 98 80`); its surrogate-pair spelling is two three-byte forms (`ED A0 BD ED B8 80`). The lengths differ, so the pair cannot collide with the astral point.

This admits the strings `validate` admits, including lone surrogates: `json.loads` accepts a `"\ud800"` escape, and the loader's byte check is `source_bytes.decode("utf-8")` (`manifest.py:413-414`), which refuses only a raw invalid byte sequence. V2 hashes such a value rather than narrowing `validate`.

The writer does not preserve surrogates, so v2 claims a digest, not a rewrite. Measured: a lone surrogate in a metadata value, a relationship note or a `model_construct` id makes both `save_manifest` and `dump_manifest(...).encode("utf-8")` raise `UnicodeEncodeError` (model validation refuses a surrogate id, so only `model_construct` produces one); a lone surrogate used as a dict key is replaced by U+FFFD by `model_dump(mode="json")`, so a dump and reload changes that key and its digest. Tests compare surrogate digests in memory only and never through the real writer. Canonical bytes with a surrogate are not valid UTF-8: they are an opaque byte string for SHA-256, never decoded or printed, and presentation escapes them with `ensure_ascii=True`. V1's JSON-escape form cannot separate an astral point from its pair, and that theoretical collision stays frozen in v1; v2 removes it without changing any v1 digest.

### 4.3 Ordering and de-duplication

Objects sort by `id` in one namespace over project, run, artifact, result and evidence. A repeated id is refused, never merged. `EvidenceReference.supports` and `.contradicts` entries are type-checked as strings, sorted and de-duplicated before tagging, as in v1 (`run_fingerprint.py:115-117`). Relationship rows are de-duplicated on `(type, source, target, note)` and sorted by `(type, source, target, note-is-not-None, note-or-empty)`, so `None` and `""` stay distinct. Recorded order in the model collections and duplicate rows never change the digest, and model field order never does either because entries follow the frozen table order. Recorded order inside a list value, including tag order, is part of the digest except where a rule sorts: evidence stances, relationship rows and the object namespace.

Every string occurrence charges its bytes to the byte-work counter, including the four fields of each relationship row and each evidence stance entry before de-duplication. A unique evidence stance string charged at index time is not charged again at emission; a unique relationship row's four strings are charged at inspection, not again at emission. The structural row bytes are charged once, at emission. De-duplication input is therefore bounded because every string it hashes or compares is charged before the sort, but a comparison sort may compare the same bytes more than once, so `Kb` bounds the input charge, not the number of comparisons or the total comparison work (section 5.2).

### 4.4 Iterative traversal and depth

Free-form values are walked with an explicit stack, never recursion. A field value starts at level 1, each list or dict child adds one level, and a nested model wrapper occupies one level so its member values start one level below. The depth rule is normative before both branches: every node, scalar or container, is checked first, then visited, then encoded. A scalar at level 1025 is refused by the depth rule, not accepted because it is not a container.

Boundary, counting the environment mapping itself as the first dict: 1022 dicts with an innermost scalar put the scalar at level 1024 and pass; 1023 put it at 1025 and refuse, because the conditions model wrapper is level 1 and the environment mapping is level 2. A bare list field value starts at level 1 with no model wrapper, so 1023 lists put the scalar at level 1024 and pass while 1024 put it at 1025 and refuse. The loader accepts nesting to 9,500, so this is an envelope, not a parse limit. A shared DAG is walked per occurrence; a cycle is caught because every back edge increases depth.

Free-form containers are exactly `dict` and `list`. A tuple, set, `OrderedDict`, `list` subclass or any other container is treated as an unsupported value and refused with the unsupported-value text; it is never coerced, flattened or walked as a mapping or sequence.

### 4.5 Digest input and a worked record

```text
SHA256( "runevidence\nrecorded-manifest-v2\n0.2\n" || body(o1) || body(o2) || ... || rel(r1) || rel(r2) || ... )
```

`body(o)` is one object body and `rel(r)` one unique relationship body, in sorted order. The 37-byte header is a domain separator excluded from the byte cap and from the byte-work charge. The digest is lower-case hex, and the same bytes explain compares.

Worked record: project `p` named `P`; run `r` with `conditions.evaluation_split = "train"`. The exact payload (Python adjacent literals; one line) is:

```python
b"runevidence\nrecorded-manifest-v2\n0.2\n"
b"Os7:projects1:p#5:s2:idVs1:ps4:nameVs1:Ps11:descriptionVn;s4:tagsVL0s8:metadataVD0"
b"Os3:runs1:r#6:s2:idVs1:rs4:nameVn;s10:started_atVn;s6:paramsVD0s8:metadataVD0"
b"s10:conditionsVMs14:run_conditions#6:s16:evaluation_splitVs5:trains19:evaluation_protocolA"
b"s30:evaluation_dataset_artifact_idAs28:model_checkpoint_artifact_idAs15:source_revisionA"
b"s11:environmentA"
```

The payload is 390 bytes including the 37-byte header, so the charged body is 353 bytes, and its digest is `c34df9ce53212f4de42288cc1b2d69b2b6ecc537d6bfef52d95f4bc3f802cf94`. The hand-fixed goldens derive from this emitter, not from a second implementation.

## 5. Caps and enforcement

### 5.1 Formula

Caps are an admission envelope, not a parsing bound. `load_manifest` still reads and validates the whole file (`manifest.py:373-403`), and the authoritative size is the exact snapshot parsed (`manifest.py:206-214`, `:400-403`, `:452`). Let `S = len(source_bytes)`, or `0` when a direct caller does not supply it:

```text
Kv = min(32_000_000, max(2_000_000, 8 * S))        projection visits
Kb = min(536_870_912, max(33_554_432, 16 * S))     byte work
Kd = 1024                                           value nesting depth
```

The floor applies to small manifests and to a direct call without a size; `S=0` therefore gives exactly `Kv=2,000,000`, `Kb=33,554,432`, `Kd=1024`. A sizeless direct call is stricter than the CLI for the same manifest: the floors are the smallest caps the formula allows, so omitting the size can only refuse more, never less, and it may refuse a manifest the CLI admits. A direct call that supplies a size gets the CLI envelope. The linear terms reach their ceilings at `S=4,000,000` bytes (`Kv`) and `S=33,554,432` bytes, exactly 32 MiB (`Kb`). Above 32 MiB `Kb` is flat at 512 MiB, so the proportional headroom argument holds only up to that boundary and the flat ceiling governs beyond it. The digest never depends on `S`; only admission does. Explain computes an envelope per operand from its own size, so neither route can enforce a limit the other does not.

### 5.2 Counting rule

`Kb` counts byte work, not only emitted bytes. Every string occurrence charges its encoded length once, wherever it appears: field values, mapping keys, evidence entries before de-duplication, and all four fields of every relationship row before de-duplication. Every structural fragment charges its emitted length once, including `;`, `:`, `#`, state bytes, counts and tags. A unique evidence stance string charged before de-duplication is not charged again at emission; a unique relationship row's strings are charged at inspection, not again at emission. Duplicate occurrences charge visits and strings but no structural bytes.

- **Visits**: one per indexed object record; one per free-form scalar, list or dict node (an empty default dict materialised into a free-form field is one such node, not an additional charge); one per nested model body; one per dict key at enumeration; one per raw evidence entry before de-duplication; five per relationship occurrence before de-duplication.
- **Byte work**: as above, capped by `Kb`. Every scalar charges its emitted bytes, so a numeric value charges its canonical form, not its source token. **Depth**: as section 4.4, capped by `Kd`.
- **Admission** is exact, with no runtime margin: a row passes when its section 5.2 visit charge is at most `Kv` and its byte work at most `Kb`, and the section 5.3 table reports the measured outcome, not a budget.

The ordered pipeline, where the first limit crossed decides the text:

1. non-model, root dispatch and the six guard steps;
2. index objects in the order project, run, artifact, result, evidence: exact type, guard, `id` type and duplicate, then one visit plus the header id string and header bytes; evidence raw stance strings charge before de-duplication;
3. inspect relationships in recorded order: exact type, guard, enum value, five visits and the four field strings, then de-duplicate;
4. walk objects by sorted id: depth check first for every node, then the visit; a container then checks, visits, charges and sorts keys before values, then emits its opening bytes; a scalar emits its bytes;
5. emit unique rows in sorted order, charging structural bytes only.

A non-string key gets the key text before any value work. A pre-dedup occurrence charges no structural bytes of a row that will collapse, but does charge its strings. The walk never continues past a refusal; no digest or partial envelope is produced.

### 5.3 Measured scale and headroom

Measured on Python 3.12 with pydantic 2.14; depth rows are derived from the grammar, not timed.

| Case | Source bytes | Byte work (approx.) | Caps | Outcome |
| --- | ---: | ---: | --- | --- |
| 10,000 results | 1,349,023 | 2,738,148 | Kv 10,792,184, Kb 33,554,432 | pass on `fingerprint`, 0.22 s, 58 MB |
| 195,000 results | 26,604,023 | 53,988,148 | Kv 32,000,000, Kb 425,664,368 | pass on `fingerprint` |
| 199,998 results | 27,288,749 | 55,377,592 | Kv 32,000,000, Kb 436,619,984 | pass on `fingerprint`; the old default refused 199,999 |
| 500,000 results | about 68,000,000 | 138,800,000 | Kv 32,000,000, Kb 536,870,912 | pass on `fingerprint`, 11.83 s, 1.74 GB; compare and explain are not claimed at this size |
| depth 480 environment | about 3,400 | about 3,400 | Kd 1024 | pass; v1 also passes |
| depth 1022 environment | about 7,200 | about 7,200 | Kd 1024 | pass |
| depth 1023 environment | about 7,200 | about 7,200 | Kd 1024 | refuse |

Admissions are checked directly against the section 5.1 `Kv`, `Kb` and `Kd`, not against a tabulated visit budget; the table reports source size, approximate byte work and the measured outcome. The visit charge depends on the structure of each record's free-form fields, so it is not tabulated; section 5.2 defines it and section 9.3 pins the boundary. A legal free-form value costs at most about 0.5 visits per source byte (`[0,0,...]` is one visit per two bytes), plus per-record overhead. The linear term reaches 32,000,000 at `S=4,000,000`, after which `Kv` is flat. Dense zero lists between 32 MiB and about 61 MiB of source pass, because the visit charge stays under the flat `Kv`; only beyond the visit boundary does v2 refuse, first at about 64,000,000 source bytes (`32,000,000 / 0.5`), not at 4 MiB. The ceiling is a visit budget, not a source-size limit.

The measured worst canonical-to-source ratio is 9.2 for a minimal run record on its own (92 canonical bytes from 10 source bytes) and 8.36 once its separating comma is counted (92 from 11). The densest float token is `1e9`: three source bytes, a 15-byte hex mantissa (`1.dcd6500000000`), and the `f` tag, `0x` prefix, `p+29` exponent and `;` terminator make a 23-byte canonical element `f0x1.dcd6500000000p+29;`, so the token expands 7.7 times; a list element also spends one comma, so a list of them expands about 5.75 times. For `S` between 2 MiB and 32 MiB the 16x multiplier leaves at least 1.7x headroom over the 9.2 standalone ratio, the larger of the two; above 32 MiB the multiplier stops applying and the flat 512 MiB `Kb` governs. The 500,000-result row above passes because its measured byte work is 138,800,000; the claim is "admits the measured 500,000-result vector", not "admits every 500,000-result manifest". This asymmetry is admitted and documented, not argued away.

Two computed single-record vectors pin the upper boundary; both are legal 0.2 input that `validate` accepts, and the same bodies relabelled `0.1` are legal 0.1 input to which v1 applies no cap text; whether v1 can complete them is a memory question, not a refusal. **`Kv`:** one minimal record `{"schema_version":"0.2","project":{"id":"p","name":"P"},"runs":[{"id":"r","metadata":{"d":[0,0,...]}}]}` with `N = 33,554,384` zeros, a 91-byte prefix, a 5-byte suffix and a comma-joined body, so the exact source is `91 + (2N - 1) + 5 = 95 + 2N = 67,108,863` bytes (64 MiB less one byte); visits are 33,554,391, which is `N + 7`: one project record, one run record, the `metadata` dict, the `d` key, the list, each scalar, and the empty default `Project.metadata` and `Run.params` dicts; `Kv` is 32,000,000 because `8S` exceeds the ceiling, so the walk refuses at visit 32,000,001 inside the list with `fingerprint v2 refuses more than 32000000 projection visits`; byte work is only about 100.7 MB (`i0;` per zero), so `Kv` binds first; measured load 3.35 s and 416 MB peak RSS. **`Kb`:** one minimal record whose metadata list holds `N = 23,342,214` values spelling `1e9`; the value tokens are 70,026,642 bytes (about 70 MB), the exact source is `91 + (4N - 1) + 5 = 95 + 4N = 93,368,951` bytes (a 91-byte prefix through the opening bracket, `N` three-byte values with their `N - 1` separating commas, the final element carrying no trailing comma, and a 5-byte suffix), and 23 canonical bytes per value give 536,870,922 emitted float bytes, ten more than `Kb` and already past it before any structural byte is charged, because scalars charge their emitted bytes rather than their source tokens, so `Kb` refuses at the crossing scalar with `fingerprint v2 refuses byte work larger than 536870912 bytes`; visits are 23,342,221 (`N + 7` by the same count), below `Kv`, so `Kb` binds first; measured load 4.53 s and 1.13 GB peak RSS, and projection streams the canonical bytes, so the fingerprint stays near the loaded model and inside the 2.5 GB child limit. Both v2 bodies were measured on this host under the default harness child and each refuses on its own cap. The v1 control is not measurable there: relabelled `0.1`, delivered v1 holds the whole body in memory and both bodies raise `MemoryError` under the 2.5 GB child limit, and no harness override is added. The v1 contrast is therefore arithmetic only, with the control marked unmeasured; no test asserts a v1 outcome for either body.

The old prototype defaults (2,000,000 visits, 64 MiB, 256 levels) refused 199,999 results and depth 255 at those limits. The crossover no longer recurs because the delivered `Kv` is 32,000,000, not 2,000,000: under section 5.2 the same 199,999-result catalog stays far below `Kv` and under `Kb`, so v2 admits it. The prototype's visit-counting differences are not the reason. V1 has no caps and was measured on a 0.1 equivalent at 500,000 results in 6.43 s and 1.15 GB, with depth 480 passing and 500 hitting `RecursionError`. Above the envelope a manifest is still valid for `validate`; `fingerprint` exits 2. Parsing stays honestly unbounded: no `stat` check, no pre-parse size gate and no parsing-memory claim. The caps bound projection work only, and v1 keeps no caps, so no delivered v1 input is newly refused, but dense v2 input above the flat ceilings is refused where v1 has no such cap.

## 6. Identity and migration consequences

The digest identifies one loaded representation: the projected recorded assertions in one canonical form. It is not a digest of the manifest file, any artifact file, the artifact set, the workspace or the truth of a claim. Artifact paths are recorded strings; nothing is resolved, opened, stat'ed or hashed. A directory artifact contributes its recorded digest and size, not a walk. The manifest path is envelope metadata only. The note printed by `format_fingerprint` (`run_fingerprint.py:187-197`) is presentation, never payload.

`migrate --to 0.2` rewrites `schema_version` and does not backfill conditions or metric definitions, so a 0.1 manifest changes format and digest. A 0.2 manifest migrated to 0.3 is outside this format and keeps the delivered refusal. Operators re-take `--expect` pins; a stale pin is exit 1, not a silent pass.

A 0.1 manifest with a dense free-form value of about 61 MiB or more is not cap-refused by v1, which has no caps, but whether v1 completes it is memory-dependent and unmeasured under the 2.5 GB harness limit; after `migrate --to 0.2` v2 refuses it at the 32,000,000-visit budget. This is an admitted envelope, not a validity claim, and the docs page states it next to the migration note.

Fingerprint equality is stricter than comparability equality because legacy metadata and first-class conditions are independent assertions; two manifests can be comparability-equal and fingerprint-different. The docs page states this and the strict policy: 0.2 admits no additive future field, unlike v1, so any model addition requires `recorded-manifest-v3`.

The delivered writer cannot persist a lone surrogate (`UnicodeEncodeError`) or free-form nesting above 255 containers (`Maximum serialization depth exceeded`; measured 255 passes, 256 fails). V2 still defines and hashes both, but the rewrite guarantee is limited to what the writer preserves, and a digest is never proof that the manifest can be written back.

## 7. CLI, explanation and fixed texts

### 7.1 Routes and precedence

Both routes call the dispatcher with the loaded manifest and its snapshot size. Exit codes are unchanged (`src/runevidence/cli.py:796-844`, `:846-934`): `0` for a produced fingerprint or a matching comparison, `1` for an `--expect` mismatch or a differing comparison, `2` for invalid input, a refusal, a cap or a mixed-format comparison. A 0.1 output is byte-identical to today's. A 0.2 output uses the same envelope keys, with `semantic_format` set to `recorded-manifest-v2` and its own note. `--expect` stays a 64-hex comparison; its help text (`cli.py:4239`) and both docstrings (`:796`, `:850`) lose the word `v1`. The whole file is pinned, so `CLI_HASH` moves (section 8).

`fingerprint-compare` loads `before` and then `after`; the precedence summary starts only after both loads succeed, because a load failure on either operand precedes everything below. From there it is fingerprint-first, and that order is authoritative: dispatch and fingerprint `before` completely, then `after`, then compare algorithm and format, then digests, then `--explain`, then redaction. An operand's own refusal precedes anything about the other, and the first operand wins between two refusals. An over-cap 0.2 `before` and a valid 0.3 `after` return the cap error; a 0.3 `before` and an over-cap 0.2 `after` return the 0.3 v1 refusal; 0.1 plus 0.2 reaches the delivered `fingerprint algorithms or semantic formats differ` text. Both orders are tested.

`explain_manifest_difference(before, after, *, before_source_size=None, after_source_size=None)` is format-first, and that order is authoritative: read `before`'s version under the root guard (unsupported gives the delivered `fingerprint v1 explanation only accepts schema 0.1`), then `after`, then refuse a mixed dispatchable pair with `fingerprint explanation requires the same semantic format for both manifests`, then project `before`, then `after`. An over-cap 0.2 plus a 0.3 returns the 0.3 explanation text in either order, because no projection runs before the version is rejected; two over-cap 0.2 operands return `before`'s cap error. A deleted `schema_version` in either operand gets the missing-version text before any format comparison. The orders differ on purpose: the CLI cannot compare formats until both digests exist, while explain asks format compatibility first. The delivered `explain_fingerprint_difference` stays v1-only, so a direct 0.2 call still refuses as today.

### 7.2 Explanation, parity and notes

The v2 explanation compares the same object and relationship bodies that were hashed, so an empty report means byte-identical digest input and a non-empty report means it differs. The CLI enforces `changed == (not matched)`, matching `cli.py:897-904` with the text `fingerprint v2 equality and its structural explanation disagree`. Nested changes report the outer field name (`conditions` or `metric_definition`); a top-level `dataset_id` change reports `dataset_id`. No inner path vocabulary is used. `--json` keeps the complete deterministic row set.

Redaction and bounded formatting are reused unchanged (`run_fingerprint_explain.py:96-123`, `:125-165`): notes redacted by default, `None` and `""` distinct, presentation sorted after redaction, rows capped at 640 characters, text at 8192, raw notes only with `--show-notes`. The v2 report gains `semantic_format`; a v1 report does not carry it, so its bytes do not move, and `format_fingerprint_explanation` selects the empty sentence from the field, defaulting to the v1 sentence when it is absent.

The literal v2 result note is: `SHA-256 of normalized recorded manifest assertions under the frozen v2 schema-0.2 projection only, not a digest of the source JSON file or any artifact contents. The v2 projection admits no additive future field; a model addition requires a fingerprint format bump. A digest does not assert that the manifest can be re-saved. Identical fingerprints are not scientific reproducibility or file-integrity proof. No files besides the manifest were read, and no data was modified. Run 'runevidence validate' separately before trusting evidence.` The v2 comparison note is `Equality of recorded manifest assertions under the same fingerprint v2 format only. No artifact contents were checked, and this is not scientific validation. Run 'runevidence validate' separately.` The v2 empty-explanation sentence is `No recorded v2 changes.`

Explain runs at 100,000 results, not 500,000: fingerprint at 500,000 already peaks at 1.74 GB, and explain holds both loaded models plus two canonical bodies, so a 500,000-result explain would not fit the harness child's 2.5 GB `RLIMIT_AS`. The 100,000-result explain vector runs under that 2.5 GB limit and must report a peak at or below 1.25 GB; the test fails if either bound is crossed. 500,000-result explain is not claimed. Fallback if the vector does not fit: drop to 50,000 results and record the lower vector, or raise the 1.25 GB bound in a separate harness change. The design never leaves a vector that may fail with no plan.

### 7.3 Fixed texts

Every v2 refusal raises `FingerprintError` with one text from this table and exits 2. `<kind>` comes from section 3.3, and the only other interpolation is a computed cap number, written as unpadded decimal (`str(int)`, so `32000000` and `536870912`), never with separators. For a duplicate id across kinds, `<kind>` is the later record in index order (project, run, artifact, result, evidence), the record whose insertion finds the id already present. No id, path, note, value, key or Python type is echoed.

| Case | Fixed text |
| --- | --- |
| Missing schema version | `fingerprint requires a manifest schema_version string` |
| Non-0.2 direct call | `fingerprint v2 only accepts manifest schema 0.2; explicit version decision required` |
| Undeclared stored field | `fingerprint v2 cannot encode undeclared <kind> fields; version bump required` |
| Presence outside schema | `fingerprint v2 refuses presence outside the <kind> schema` |
| Removed field | `fingerprint v2 <kind> schema removed fields; version bump required` |
| New field | `fingerprint v2 cannot encode new <kind> fields; version bump required` |
| Non-model value | `fingerprint v2 cannot encode a non-model <kind> value` |
| Wrong class | `fingerprint v2 cannot encode a <kind> value of the wrong class` |
| Container shape | `fingerprint v2 cannot encode a <kind> collection outside its recorded container shape` |
| Stored shape fallback | `fingerprint v2 cannot encode a <kind> field outside its recorded stored shape` |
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
| Evidence stance container | `fingerprint v2 requires evidence stances as a list or tuple` |
| Non-string evidence entry | `fingerprint v2 requires string evidence entries` |
| Non-string tag | `fingerprint v2 requires string tags` |
| Non-string relationship endpoint | `fingerprint v2 requires string relationship source and target fields` |
| Non-string relationship note | `fingerprint v2 requires a string or null relationship note` |
| Unknown relationship type | `fingerprint v2 does not know this relationship type; version bump required` |
| Non-member relationship type | `fingerprint v2 requires a relationship type member` |
| Unsupported value type | `fingerprint v2 cannot encode a value of this type` |
| Depth | `fingerprint v2 exceeds maximum value nesting depth 1024` |
| Visit cap | `fingerprint v2 refuses more than <Kv> projection visits` |
| Byte-work cap | `fingerprint v2 refuses byte work larger than <Kb> bytes` |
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
| `run_fingerprint.py` | `:17`, `:23-39`, `:132-185` | Add `source_size` to `manifest_fingerprint`, the v2 selector, the missing-version dispatcher guard and the lazy v2 import; `FingerprintError`, the v1 helpers (`:42-129`), `_FIELDS` and the v1 output stay identical. |
| new `run_fingerprint_v2.py` | new | Owns `_FIELDS_V2`, stored shapes, guards, emitter and envelope. It imports `FingerprintError` from `run_fingerprint.py`; the dispatcher imports the v2 entry point lazily inside `manifest_fingerprint`, so no module imports the other's dispatcher function and there is no cycle. |
| `run_fingerprint_explain.py` | `:19-39`, `:41-44`, `:46-94`, `:96-123`, `:125-165` | Add the v2 record builder, outer-field reporting, `semantic_format` dispatch and per-format sentence; keep v1 bytes identical. |
| `cli.py` | `:796-844`, `:846-934`, `:850`, `:4236-4249` | Pass snapshot sizes, call the explain dispatcher, select the per-format note and parity text, drop `v1` from the help and both docstrings. |
| `tests/test_cli_fingerprint_v2_golden.py`, `..._v2_fail_closed.py` | new | Hand-fixed goldens from section 4.5, presence, shapes, guards, caps, surrogates, parity. |
| `tests/test_cli_fingerprint_v1_stability.py` | `:124-129` | Move "future version never borrows v1" from 0.2 to 0.3 and add the v2 counterpart. |
| `tests/test_cli_manifest_0_5_routes.py`, `tests/test_cli_manifest_0_4_routes.py` | `:128-142`, `:123-137` | Keep the 0.3 through 0.11 refusal assertions; add a 0.2 success case without editing the 0.3 text. Both module docstrings say fingerprint v1 refuses every schema other than 0.1, which becomes stale for 0.2: update that prose only, with no assertion moving. |
| `tests/test_experimental_cli_parser_contract.py` | `:233-238`, `:271-287` | `CLI_HASH` pins the whole file; recompute it as an LF/CRLF pair and move the current pair to the historical set. |
| `docs/fingerprint-formats.md` | new | Both algorithms, field/presence/shape tables, exact grammar, caps including the 32 MiB boundary and dense refusals, stability, strict policy, writer limits, stale 0.3 text. |
| `README.md`, `docs/comparability-schema-0.2.md` | `:411-412`, `:214-215` | State that 0.1 uses v1 and 0.2 uses v2, link the new page from README, and replace the "rejects 0.2" sentence. |
| `tests/test_docs_contract.py` | `:14-30`, `:137-155` | `PAGES` is schema-keyed (schema version to TensorBoard page) and is unchanged; the new page is not a schema page, so add its own README-link assertion (`docs/fingerprint-formats.md` exists and appears in `README.md`) and one case that it names `fingerprint` and `fingerprint-compare` with `--expect`, `--explain`, `--show-notes` and `--json`; leave the route-flag sweep unchanged. |

No new CLI flag, route, schema file, dependency, config key or stored digest. `READER_HASH` does not move.

## 9. Verification plan

### 9.1 Goldens and invariance

Hand-fixed v2 digests are literals in the test, derived from the section 4.5 emitter, never regenerated at test time. Vectors: project only; all six conditions with a nested protocol and environment; `dataset_id` absent and present; metric absent, null and present; evidence `source` absent, declared null and present; empty conditions; protocol-only and metric-only; the typed number set; a lone surrogate; an astral point beside its pair; and all twelve v1 goldens as 0.1 controls (`tests/test_cli_fingerprint_golden.py:74-87`). Reordering runs, artifacts, results, evidence, relationships, dict keys or model field declarations must not change the digest; duplicating a shorthand entry or relationship row must not; reordering tags or any other list value must change it unless a rule sorts; changing one value, presence state, stored shape or nested member must. Within the writer limits only (UTF-8-encodable values, at most 255 nested containers), a dump and reload keeps every digest including all three presence states; outside them no rewrite is claimed.

### 9.2 Presence, shapes, guards and surrogates

Three presence states are exercised for `conditions.evaluation_split` and for `metric_definition` (absent, declared null, present) and two for `dataset_id`, which forbids explicit null (absent, present): eight legal states produce distinct digests, plus one refusal probe for a declared-null `dataset_id`. `Run(id='r')` encodes `A`. Null where forbidden gets the matching text; a declared null `protocol_id` gets the protocol member text and a declared null `definition_id` the metric member text, never missing-member or shape. `EvidenceReference.source` is a v1 field and has no presence tag: absent and declared null both encode `Vn;` and must not be refused. A declared null on a v1 field that forbids null, such as `Artifact.path`, gets the generic stored-shape text, not an explicit-null text; a declared null on a field with a specific rule, such as `Run.model_construct(id=None)`, gets the non-string id text instead. A relabelled `Manifest04` whose version is `"0.2"` gets the wrong-class text, as does any other `Manifest0N` subclass.

`model_construct` probes cover the root, each object kind and each nested model: stored outside presence, a required id stored but undeclared (`protocol_id="x"` with an empty `_fields_set`, which takes the stored-outside-presence text), presence without storage, missing member, missing required id with no default, phantom presence, undeclared injection, new required field, new field at its default, non-model nested value, non-string id, non-string evidence entry, non-string tag, non-string relationship endpoint or note, a plain-string relationship type that spells `supports` or any other known value (which takes the non-member type text, never the unknown-type text), deleted `schema_version`, declared null on a v1 field, and the wrong-typed leaves in section 3.2. Each gets one fixed text and no leaked exception, and no probe lets `PydanticUndefined` reach the encoder. A new field at its default is refused, and a dump-then-reload that materialises it is refused identically.

Stored-shape probes: dict `Result.value` gets the unsupported-value text; `JsonlLocator` in 0.2, `volatile=1`, `size_bytes=True` and each wrong-typed 0.2 leaf get the generic shape text; `runs={}`, tuple `runs`, `tags=5`, `tags={}` and `tags=(1,)` get the container text, while `tags=[1]` gets the non-string tag text; a `Run` inside `artifacts` gets the wrong-class text; plain-dict `conditions` and `metric_definition` get the non-model text; a tuple, set or `OrderedDict` inside `metadata` gets the unsupported-value text. A dumped 0.2 document with a locator object is refused by the loader with `object locators require schema_version 0.3`, not by v2.

Surrogate vectors: a lone `\ud800` in a metadata value, a metadata key, a relationship note and a `model_construct` id hashes deterministically in memory and differs from `\udc00`; `U+1F600` and its pair differ. A validated `id` or `claim` carrying a surrogate is refused by model validation first, so v2 sees a surrogate id only through `model_construct`. The writer residual is asserted: `save_manifest` and `dump_manifest(...).encode("utf-8")` raise `UnicodeEncodeError` for a value, note or constructed id, and a dump with a surrogate key yields U+FFFD. A raw invalid UTF-8 byte sequence is refused by the loader, not v2.

### 9.3 Caps at the chosen scale

Envelope units: `S=0` gives `Kv=2,000,000`, `Kb=33,554,432`, `Kd=1024`; `S=1,349,023` gives the linear visit value; `S` at 4,000,000 and 33,554,432 bytes gives each ceiling; each cap admits exactly its limit and refuses one past. A 199,999-result manifest is admitted on the `fingerprint` route; the prototype default refused it. The same 199,998-result vector through a direct call that omits `source_size` uses the `S=0` floors and refuses at the first cap crossed; the test pins that first crossed cap's text generically rather than asserting in prose which of `Kv` or `Kb` binds. A `-m scale` `fingerprint` vector runs 500,000 results and depth 480 under the repository harness (`pyproject.toml:59-62`, `docs/scale-measurement.md`) and asserts deterministic digest and no partial envelope; fingerprint and compare agree on the envelope at 195,000 results, where both operands fit the child limit. The same harness runs explain at 100,000 results under the 2.5 GB child limit, asserts a peak at or below 1.25 GB, and records it, with the 50,000-result fallback from section 7.2 if that bound is crossed.

Dense vectors: the section 5.3 `Kv` body (67,108,863 source bytes, 33,554,391 visits) and `Kb` body (93,368,951 source bytes, 536,870,922 emitted float bytes) are accepted by `validate` and refuse under v2 at the first crossing, the first on `Kv` and the second on `Kb`; each default-suite case asserts its text and that no digest is produced, and both cases run in the default suite on both interpreters, so the suite carries a 93 MB file and about 1.13 GB peak RSS. The default suite asserts no v1 outcome for either body: in review, the relabelled `0.1` control was observed to raise `MemoryError` under the 2.5 GB child limit for both bodies, which is an observed review fact and not a pinned test; the v1 control therefore remains the arithmetic in section 5.3 with the control marked unmeasured, no test asserts a v1 result, and no harness change or config key is added.

Depth: a node at 1024 passes and 1025 refuses, tested on a scalar and a container; the environment 1022/1023 and list 1023/1024 boundaries are pinned. Byte work: a direct call with `source_size` at least 32 MiB (so `Kb` is the 512 MiB ceiling) over 513 relationship occurrences sharing one 1 MiB note string charges about 513 MiB and refuses at the crossing occurrence, while their visit charge is only 2,565; a total charge at or under `Kb` passes and de-duplicates. A 1 MiB string passes and a fragment that would cross `Kb` refuses before it is written. No cap test leaves a digest behind on refusal.

### 9.4 Explain, v1 stability and routes

For every v2 pair, including identity, `changed == (not matched)` holds; counts equal rows; rows are deterministic; a nested change reports the outer name and no inner name; notes are redacted, `None` and `""` stay distinct, and post-redaction order holds. Precedence is tested in both operand orders for CLI and direct explain: cap-first versus 0.3-first as section 7.1 states, the mixed text for 0.1 plus 0.2, `before`'s cap for two over-cap 0.2 operands, a load failure on either operand before any fingerprint, and a deleted `schema_version` in either operand.

All twelve v1 goldens, the v1 note, envelope, explanation text and 0.1 refusal paths stay byte-identical. The only edits to existing test files are the pins and the future-version move listed in section 8, plus added 0.2 cases; no other delivered v1 assertion changes, and every 0.1 refusal text stays byte-identical. Both routes over 0.1, 0.2, 0.3, 0.4 and 0.5: exit 0 for 0.1 and 0.2, exit 2 for 0.3 through 0.5, correct `semantic_format`, `--json` parses, text stays bounded and escaped, and spies on `open`, `read_bytes`, `stat`, `exists`, `urlopen` and `socket.connect` confirm no artifact or network read.

Mutation probes, each killed by a named test: drop `conditions`, `dataset_id` or `environment`; treat an absent slot as null; tag presence for a v1 field; remove the stored/presence guard; compare defaults with `type(v) is type(d)`; count an empty default dict twice; accept a new field at its default; remove the specific-rule precedence or the stored-shape fallback; accept a `JsonlLocator` in 0.2; accept a subclass; encode a nested model as a plain dict; accept a tuple inside `metadata`; refuse an admitted `datetime` leaf, or accept an `IntEnum` or `datetime` subclass leaf; remove `surrogatepass`; encode without the length prefix; use a code-point length; charge relationship or unique evidence strings again at emission; disable the visit cap; disable the byte cap; make `Kb` keep growing above 32 MiB; run the depth check only for containers; let explain use v1 records for 0.2; explain at the 500,000-result vector; let `PydanticUndefined` reach the encoder; give a sizeless direct call the CLI size; put the CLI format comparison before the fingerprints; put the explain projection before format resolution; collapse `None` and `""`; echo an id in the duplicate text; name the earlier record for a cross-kind duplicate id.

Focused tests, then the full suite on 3.12, then on Python 3.10 with pydantic 2.6. No new dependency. Packaging smoke on a clean clone: build the core wheel, install it in a fresh venv, fingerprint a 0.1 and a 0.2 manifest, check exit codes, digests, no artifact read, and the docs contract.

## 10. Decisions requested

Admit `recorded-manifest-v2` as a public semantic format for schema 0.2 only, with the tables, presence tags, stored shapes, guard order, grammar, caps and texts in this document, and authorize the implementation and the `docs/fingerprint-formats.md` page. This adds no schema version, field, locator kind, value kind, route, flag, config key, dependency or stored digest.

1. **Scope is exactly 0.2.** 0.1 stays on v1 byte for byte; 0.3 through 0.11 keep the exact refusal and text; v1 goldens do not move.
2. **The three additions are projected with all nested members.** Legacy metadata and first-class conditions stay independent, so fingerprint equality is stricter than comparability equality.
3. **Presence is three-state for 0.2 slots and nested members,** encoded `A`, `N`, `V`; `A` requires canonical equality with the declared default, and a non-default undeclared value is refused.
4. **Stored shapes are pinned per field and list element,** with one fixed text per condition in the section 3.2 order, so constructor-bypassed dicts, locators, collections and wrong-typed leaves cannot reach the projection.
5. **One guard order, exact class first,** refuses every subclass and every field outside the frozen table, even at its default, so a model addition requires `recorded-manifest-v3`.
6. **Lone surrogates are hashed by a length-prefixed `surrogatepass` encoding,** and the writer's inability to persist them is documented rather than claimed away.
7. **Caps are proportional with a floor and ceiling,** count byte work including pre-dedup strings, and admit the measured 500,000-result vector and depth 480; above 32 MiB the flat `Kb` refuses dense inputs where v1 applies no cap, and whether v1 completes them is memory-dependent and unmeasured.
8. **Explain reports outer field names and reuses v1 redaction,** with `changed == (not matched)` enforced, at 100,000 results with a 1.25 GB peak bound and a 50,000-result fallback; 500,000-result explain is not claimed.

## 11. Non-goals

- No new schema version, field, locator kind, value kind or finding code; no edit to a frozen schema file or byte pin.
- No change to v1: not its projection, tags, ordering, note, envelope, goldens, refusals or lack of caps, including its astral-versus-pair escape collision.
- No 0.3 through 0.11 coverage, no structured result values, no structured locators and no multi-schema v2.
- No change to `validate`, `inspect`, `schema`, `init`, `migrate`, `conditions`, `rehash`, `add` or any reader, checker or adapter.
- No digest of manifest bytes, artifact bytes, directory contents, file existence, mtimes, on-disk sizes, folder names, workspace paths, membership or a workspace digest.
- No reading, decoding, verifying or hashing of any artifact, event file, media payload or tensor.
- No computed claim state, coverage flag, review verdict, comparability verdict, checker finding, stats summary or report text in the projection.
- No cross-format comparison, cross-format equivalence map, migration of stored digests or fingerprint identity for SQLite, the workspace, a cache, a lock, dedupe or a claim route.
- No pre-parse byte cap, no parsing-memory claim and no promise that a legal but large manifest is fingerprinted; above the envelope it exits 2.
- No rewrite guarantee for a manifest containing a lone surrogate or free-form nesting above 255 containers; the digest is defined, the writer is not.
- No signing, key management, attestation or reproducibility claim. A matching digest means only "the same recorded assertions under the same frozen format".
- No Unicode normalization, path normalization, number normalization beyond `float.hex()`, or datetime normalization beyond `isoformat()`.
