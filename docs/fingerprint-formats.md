# Fingerprint formats

`runevidence fingerprint` and `runevidence fingerprint-compare` hash the
*loaded representation* of a manifest. They never read artifact contents, event
files, media payloads or the network, and the digest is not a file-integrity or
scientific-reproducibility proof.

Two frozen semantic formats exist:

| Declared `schema_version` | Format | Behaviour |
| --- | --- | --- |
| `0.1` | `recorded-manifest-v1` | Delivered v1 output, byte for byte. |
| `0.2` | `recorded-manifest-v2` | New in this format. |
| `0.3` through `0.11` | none | The delivered v1 refusal text. |
| missing or non-string | none | `fingerprint requires a manifest schema_version string`. |

A document that declares another version keeps the delivered refusal. The 0.3
through 0.11 text still names v1 because that is the frozen text those versions
have always returned; it is not a statement that the dispatcher ignores 0.2.

## Format v1 (schema 0.1)

V1 projects the original schema-0.1 fields, normalizes each value into a typed
JSON representation, sorts the object namespace by id, de-duplicates typed
relationship rows and emits one SHA-256 over that representation. Its frozen
fields are:

| Kind | Fields |
| --- | --- |
| `project` | `id`, `name`, `description`, `tags`, `metadata` |
| `run` | `id`, `name`, `started_at`, `params`, `metadata` |
| `artifact` | `id`, `path`, `artifact_type`, `digest_format`, `sha256`, `size_bytes`, `volatile`, `kind`, `run_id`, `metadata` |
| `result` | `id`, `run_id`, `name`, `value`, `artifact_id`, `locator`, `metadata` |
| `evidence` | `id`, `claim`, `supports`, `contradicts`, `source`, `metadata` |
| `relationship` | `source`, `target`, `type`, `note` |

V1 tolerates an additive future field only while the field is still equal to
its declared default; a new non-default value needs a format bump. Its lone
surrogate and astral-point escape forms are not distinguished, so an astral
code point and its surrogate-pair spelling can collide. That theoretical
collision is frozen in v1 and is never repaired by changing a v1 digest.

## Format v2 (schema 0.2)

V2 projects the v1 fields plus the three schema-0.2 additions, with every
nested model they reach:

| Kind | Additions |
| --- | --- |
| `run` | `conditions` (`evaluation_split`, `evaluation_protocol`, `evaluation_dataset_artifact_id`, `model_checkpoint_artifact_id`, `source_revision`, `environment`) |
| `artifact` | `dataset_id` |
| `result` | `metric_definition` (`definition_id`, `higher_is_better`, `averaging`, `version`) |

Legacy `Run.metadata` and first-class `Run.conditions` are independent recorded
assertions. Two manifests can be comparability-equal and fingerprint-different,
because fingerprint equality means "the same recorded assertions under the same
frozen format", not "the same resolved comparability inputs".

### Presence is three-state

Every v2-only field and nested member records one of three states:

- `A`: the name was not declared and the stored value still equals its declared
  default under the canonical comparison.
- `N`: the name was declared with an explicit null where null is legal.
- `V`: the name was declared with a value, which follows the tag.

`Run(id='r')` therefore encodes an absent `conditions` as `A`, not as null.
`conditions: {}` is present-but-empty and is distinct from an absent parent.
`dataset_id` and the two condition selectors refuse an explicit null, and
`conditions: null` is refused. A stored non-default value that was never
declared is refused rather than guessed. V1 fields use `V` unconditionally,
because the writer materialises their defaults on dump.

### Guards and stored shapes

Every projected model, including the root, follows one order: non-model check,
schema dispatch, exact class, frozen field-name set, stored/presence
consistency, presence encoding, then value projection. A subclass, a relabelled
0.2 manifest class, a computed or extra field, or any field outside the frozen
table is refused. A model addition requires `recorded-manifest-v3`; v2 does not
admit the additive default tolerance that v1 used.

Every projected field and every list element has one allowed stored type,
checked before projection. Specific rules (ids, tags, evidence stances,
relationship endpoints and type members, `Result.value`) come first, then
container shape, then nested-model class and the child guard, then a stored
shape fallback. Constructor-bypassed dictionaries, a 0.3 locator object in a
0.2 result, a wrong-typed leaf or a non-model nested value therefore gets one
value-free refusal instead of a misleading digest.

### Canonical byte grammar

V2 emits a prefix-free, type-tagged byte stream into SHA-256:

```text
SHA256("runevidence\nrecorded-manifest-v2\n0.2\n" || body(o1) || ... || rel(r1) || ...)

A 41   N 4E   V 56
null n;   bool b0; | b1;   int i<decimal>;   float f<hex>;
str s<len>:<utf8>   date/datetime d<isoformat>;
list L<count><item>...   dict D<count><key><value>...
model M<str kind>#<count>:<entry>...
object O<str kind><str id>#<count>:<entry>...
relationship R<str type><str source><str target>(N | V<str note>)
entry <str field-name><state>[<value>]
```

`<str x>` is `s`, the UTF-8 byte count, `:`, then the value encoded with
`surrogatepass`. The length is a byte count, never a code-point count. Every
other scalar tag ends in `;`. Booleans are tagged before integers, so `true`,
`1`, `1.0` and `"1"` are four values. Floats use lower-case `float.hex()` with
`nan`, `inf` and `-inf` for the non-finite values; `-0.0` keeps its sign. All
NaNs are one value, as in v1.

Objects sort by id in one namespace over project, run, artifact, result and
evidence. A repeated id is refused, never merged. Evidence stances are sorted
and de-duplicated as strings. Relationship rows are de-duplicated on
`(type, source, target, note)` and sorted with `None` and `""` distinct. List
values keep recorded order except where a rule sorts, and model field order
never changes the digest because entries follow the frozen table order.

### Namespace and rewrite limits

`surrogatepass` is injective over Python code points, so a lone surrogate has
one deterministic digest and an astral code point cannot collide with its
surrogate-pair spelling. The delivered writer cannot persist every accepted
value:

- `save_manifest` and `dump_manifest(...).encode("utf-8")` raise
  `UnicodeEncodeError` for a lone surrogate in a value, a relationship note or a
  constructed id.
- A lone surrogate used as a mapping key is written as U+FFFD, so a dump and
  reload changes that key and its digest.
- Free-form nesting above 255 containers raises a serialization-depth error.

V2 defines and hashes those values, but a digest is not a promise that the
manifest can be written back. Tests for surrogate digests compare in-memory
bytes only.

### Caps and the admission envelope

The caps bound projection work, not parsing. The loader still reads and
validates the whole file. Let `S` be the exact parsed snapshot size, or `0` for
a direct call that omits `source_size`:

```text
Kv = min(32_000_000, max(2_000_000, 8 * S))        projection visits
Kb = min(536_870_912, max(33_554_432, 16 * S))     byte work
Kd = 1024                                           value nesting depth
```

The floors apply to small manifests and to a sizeless direct call, so a direct
call is never looser than the CLI and can refuse a manifest the CLI admits.
The linear terms reach their ceilings at `S = 4,000,000` bytes (`Kv`) and
`S = 33,554,432` bytes, exactly 32 MiB (`Kb`). Above 32 MiB the byte cap is
flat at 512 MiB.

Byte work charges every string occurrence once, including mapping keys,
evidence entries before de-duplication and all four fields of every
relationship row before de-duplication, plus every emitted structural
fragment. Visits count object records, free-form scalar/list/dict nodes, dict
keys, evidence entries before de-duplication, nested model bodies and five per
relationship occurrence. Depth is checked before both scalar and container
branches, so a scalar at level 1025 is refused too. Free-form traversal is
iterative; a shared DAG is walked per occurrence and a cycle is caught because
every back edge raises the level.

The envelope admits the measured 500,000-result vector (about 68 MB) and depth
480. Above the envelope a manifest is still valid for `validate`;
`fingerprint` exits 2. A 0.1 manifest with a dense free-form value of about
61 MiB or more is not cap-refused by v1, which has no caps, but whether v1
completes it is memory-dependent. After `migrate --to 0.2`, v2 refuses it at the
32,000,000-visit budget.

### Explanation

`fingerprint-compare --explain` compares the same object and relationship
bodies that the digest hashes, so `changed == (not matched)` holds by
construction. A nested change under `conditions` or `metric_definition` reports
the outer field name; a `dataset_id` change reports `dataset_id`. There is no
inner-path vocabulary. Notes are redacted by default, `None` and `""` remain
distinct, and output is bounded; `--show-notes` exposes raw notes and requires
`--explain`. `--json` keeps the complete deterministic row set. The empty v2
sentence is `No recorded v2 changes.`

## Stability contract

The v1 projection, tags, ordering, note, envelope and goldens are frozen. The
v2 field tables, presence tags, guard order, byte grammar, fixed texts and caps
are frozen at merge. Any change to a table, tag, grammar or text needs
`recorded-manifest-v3`. Raising a cap is an amendment and changes no admitted
digest; lowering a cap or adding a refusal is a compatibility break that needs
v3. The digest never depends on `S`; only admission does.

## Migration notes

`migrate --to 0.2` rewrites `schema_version` and does not backfill conditions
or metric definitions. A migrated 0.1 manifest therefore changes format and
digest even when no scientific value changed. Operators retake `--expect`
pins; a stale pin is exit 1, not a silent pass.

A 0.2 document migrated to 0.3 is outside both formats and keeps the delivered
refusal. A 0.3 document whose locators and values also satisfy the 0.2 model can
be relabelled `"0.2"` and loaded; v2 then treats it as a 0.2 declaration,
because `schema_version` is a recorded declaration and is not hashed. The
ambiguity is confined to the overlap, whose assertions are identical; a
fingerprint is not a provenance record.

## Command reference

```text
runevidence fingerprint PATH [--json] [--expect SHA256]
runevidence fingerprint-compare BEFORE AFTER [--json] [--explain] [--show-notes]
```

Exit codes are unchanged: `0` for a produced fingerprint or a matching
comparison, `1` for an `--expect` mismatch or a differing comparison, `2` for
invalid input, a refusal, a cap or a mixed-format comparison.
