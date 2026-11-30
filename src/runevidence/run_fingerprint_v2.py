"""SHA-256 identity of recorded schema-0.2 manifest assertions (format v2).

The format is frozen at ``recorded-manifest-v2``: the field tables, presence
tags, guard order, byte grammar and caps in this module are the public
contract. A change to any of them needs ``recorded-manifest-v3``. The digest
covers recorded assertions only; no artifact, path, workspace or network is
read.

The caps are derived from the parsed snapshot size:

``Kv = min(32_000_000, max(2_000_000, 8 * S))`` projection visits,
``Kb = min(536_870_912, max(33_554_432, 16 * S))`` byte work,
``Kd = 1024`` value nesting depth.

``S`` is ``len(source_bytes)``. A direct call that omits ``source_size`` uses
``S = 0`` and therefore the floor caps, which is stricter than the CLI for the
same manifest and can refuse a manifest the CLI admits.
"""
from __future__ import annotations

from datetime import date, datetime
import hashlib
import math
from typing import Any, Iterator

from pydantic import BaseModel

from .models import (
    Artifact,
    EvaluationProtocol,
    EvidenceReference,
    Manifest,
    MetricDefinition,
    Project,
    Relationship,
    RelationshipType,
    Result,
    Run,
    RunConditions,
)
from .run_fingerprint import FingerprintError


_SEMANTICS = "recorded-manifest-v2"
_ALGORITHM = "sha256"
_SCHEMA_VERSION = "0.2"
_HEADER = b"runevidence\nrecorded-manifest-v2\n0.2\n"

_VISIT_FLOOR = 2_000_000
_VISIT_CEILING = 32_000_000
_BYTE_FLOOR = 33_554_432
_BYTE_CEILING = 536_870_912
_MAX_DEPTH = 1024

_RESULT_NOTE = (
    "SHA-256 of normalized recorded manifest assertions under the frozen v2 "
    "schema-0.2 projection only, not a digest of the source JSON file or any "
    "artifact contents. The v2 projection admits no additive future field; a "
    "model addition requires a fingerprint format bump. A digest does not "
    "assert that the manifest can be re-saved. Identical fingerprints are not "
    "scientific reproducibility or file-integrity proof. No files besides the "
    "manifest were read, and no data was modified. Run 'runevidence validate' "
    "separately before trusting evidence."
)
_COMPARISON_NOTE = (
    "Equality of recorded manifest assertions under the same fingerprint v2 "
    "format only. No artifact contents were checked, and this is not "
    "scientific validation. Run 'runevidence validate' separately."
)

# The v2 projection. ``schema_version`` is guard input only and is never
# emitted; it stays in the root table so additions and removals are caught.
_FIELDS_V2 = {
    "project": ("id", "name", "description", "tags", "metadata"),
    "run": ("id", "name", "started_at", "params", "metadata", "conditions"),
    "artifact": ("id", "path", "artifact_type", "digest_format", "sha256",
                 "size_bytes", "volatile", "kind", "run_id", "metadata",
                 "dataset_id"),
    "result": ("id", "run_id", "name", "value", "artifact_id", "locator",
               "metadata", "metric_definition"),
    "evidence": ("id", "claim", "supports", "contradicts", "source", "metadata"),
    "relationship": ("source", "target", "type", "note"),
    "manifest": ("schema_version", "project", "runs", "artifacts", "results",
                 "evidence", "relationships"),
    "run_conditions": ("evaluation_split", "evaluation_protocol",
                       "evaluation_dataset_artifact_id",
                       "model_checkpoint_artifact_id", "source_revision",
                       "environment"),
    "evaluation_protocol": ("protocol_id", "version"),
    "metric_definition": ("definition_id", "higher_is_better", "averaging",
                          "version"),
}

_CLASS = {
    "manifest": Manifest,
    "project": Project,
    "run": Run,
    "artifact": Artifact,
    "result": Result,
    "evidence": EvidenceReference,
    "relationship": Relationship,
    "run_conditions": RunConditions,
    "evaluation_protocol": EvaluationProtocol,
    "metric_definition": MetricDefinition,
}

_OBJECT_KINDS = ("project", "run", "artifact", "result", "evidence")
_COLLECTION_KINDS = {
    "runs": "run",
    "artifacts": "artifact",
    "results": "result",
    "evidence": "evidence",
    "relationships": "relationship",
}
_NESTED_KINDS = {
    ("manifest", "project"): "project",
    ("run", "conditions"): "run_conditions",
    ("run_conditions", "evaluation_protocol"): "evaluation_protocol",
    ("result", "metric_definition"): "metric_definition",
}
_NULLABLE_NESTED = frozenset({("run", "conditions"),
                              ("run_conditions", "evaluation_protocol"),
                              ("result", "metric_definition")})

# Presence-tagged slots: every 0.2-only field and every nested member.
_PRESENCE = frozenset(
    {
        ("run", "conditions"),
        ("artifact", "dataset_id"),
        ("result", "metric_definition"),
        *(("run_conditions", name) for name in _FIELDS_V2["run_conditions"]),
        *(("evaluation_protocol", name) for name in _FIELDS_V2["evaluation_protocol"]),
        *(("metric_definition", name) for name in _FIELDS_V2["metric_definition"]),
    }
)
_REQUIRED_MEMBERS = frozenset(
    {("evaluation_protocol", "protocol_id"),
     ("metric_definition", "definition_id")}
)

_NULL_CONDITIONS = "fingerprint v2 cannot encode an explicit-null run conditions object"
_NULL_DATASET_ID = "fingerprint v2 cannot encode an explicit-null artifact dataset_id"
_NULL_SELECTOR = "fingerprint v2 cannot encode an explicit-null condition selector"
_NULL_PROTOCOL = "fingerprint v2 cannot encode an explicit-null evaluation protocol member"
_NULL_METRIC = "fingerprint v2 cannot encode an explicit-null metric definition member"

_NULL_FORBIDDEN = {
    ("run", "conditions"): _NULL_CONDITIONS,
    ("artifact", "dataset_id"): _NULL_DATASET_ID,
    ("run_conditions", "evaluation_dataset_artifact_id"): _NULL_SELECTOR,
    ("run_conditions", "model_checkpoint_artifact_id"): _NULL_SELECTOR,
    ("evaluation_protocol", "protocol_id"): _NULL_PROTOCOL,
    ("evaluation_protocol", "version"): _NULL_PROTOCOL,
    ("metric_definition", "definition_id"): _NULL_METRIC,
    ("metric_definition", "higher_is_better"): _NULL_METRIC,
    ("metric_definition", "averaging"): _NULL_METRIC,
    ("metric_definition", "version"): _NULL_METRIC,
}

_REL_TYPES = frozenset(("produced_by", "input_to", "result_of", "reported_in",
                        "derived_from", "supports", "contradicts"))

_SCALAR_FIELDS = {
    "project": {
        "name": ("str",),
        "description": ("str", "none"),
        "metadata": ("dict",),
    },
    "run": {
        "name": ("str", "none"),
        "started_at": ("datetime", "none"),
        "params": ("dict",),
        "metadata": ("dict",),
    },
    "artifact": {
        "path": ("str",),
        "artifact_type": ("str",),
        "digest_format": ("str", "none"),
        "sha256": ("str", "none"),
        "size_bytes": ("int", "none"),
        "volatile": ("bool",),
        "kind": ("str", "none"),
        "run_id": ("str", "none"),
        "metadata": ("dict",),
        "dataset_id": ("str", "none"),
    },
    "result": {
        "run_id": ("str",),
        "name": ("str",),
        "artifact_id": ("str", "none"),
        "locator": ("str", "none"),
        "metadata": ("dict",),
    },
    "evidence": {
        "claim": ("str",),
        "source": ("str", "none"),
        "metadata": ("dict",),
    },
    "run_conditions": {
        "evaluation_split": ("str", "none"),
        "evaluation_dataset_artifact_id": ("str", "none"),
        "model_checkpoint_artifact_id": ("str", "none"),
        "source_revision": ("str", "none"),
        "environment": ("dict", "none"),
    },
    "evaluation_protocol": {
        "version": ("int", "str", "none"),
    },
    "metric_definition": {
        "higher_is_better": ("bool", "none"),
        "averaging": ("str", "none"),
        "version": ("int", "str", "none"),
    },
}

_SCALAR_TYPES = {
    "str": str,
    "int": int,
    "bool": bool,
    "dict": dict,
    "datetime": datetime,
}


class _Budget:
    """One projection's visits, byte work and depth."""

    __slots__ = ("visits", "visit_limit", "byte_work", "byte_limit")

    def __init__(self, source_size: int | None) -> None:
        size = 0 if source_size is None else max(0, int(source_size))
        self.visit_limit = min(_VISIT_CEILING, max(_VISIT_FLOOR, 8 * size))
        self.byte_limit = min(_BYTE_CEILING, max(_BYTE_FLOOR, 16 * size))
        self.visits = 0
        self.byte_work = 0

    def visit(self, count: int = 1) -> None:
        self.visits += count
        if self.visits > self.visit_limit:
            raise FingerprintError(
                f"fingerprint v2 refuses more than {self.visit_limit} projection visits"
            )

    def charge(self, count: int) -> None:
        self.byte_work += count
        if self.byte_work > self.byte_limit:
            raise FingerprintError(
                f"fingerprint v2 refuses byte work larger than {self.byte_limit} bytes"
            )

    @staticmethod
    def depth(level: int) -> None:
        if level > _MAX_DEPTH:
            raise FingerprintError(
                "fingerprint v2 exceeds maximum value nesting depth 1024"
            )


def _str_bytes(value: str) -> bytes:
    raw = value.encode("utf-8", "surrogatepass")
    return b"s" + str(len(raw)).encode("ascii") + b":" + raw


def _canonical_key(value: Any) -> Any:
    """Recursive, type-tagged equality key for presence defaults."""
    if value is None:
        return ("null",)
    if type(value) is bool:
        return ("bool", value)
    if type(value) is int:
        return ("int", value)
    if type(value) is float:
        if math.isnan(value):
            return ("float", "nan")
        return ("float", value.hex())
    if type(value) is str:
        return ("str", value)
    if type(value) is datetime:
        return ("datetime", value.isoformat())
    if type(value) is date:
        return ("date", value.isoformat())
    if type(value) is list:
        return ("list", tuple(_canonical_key(item) for item in value))
    if type(value) is dict:
        return ("dict", tuple(sorted((key, _canonical_key(item))
                                     for key, item in value.items())))
    if isinstance(value, BaseModel):
        fields = type(value).model_fields
        return ("model", type(value).__name__,
                tuple((name, _canonical_key(value.__dict__.get(name)))
                      for name in fields))
    return ("other", type(value).__name__)


def _wrong_class(kind: str) -> FingerprintError:
    return FingerprintError(
        f"fingerprint v2 cannot encode a {kind} value of the wrong class"
    )


def _non_model(kind: str) -> FingerprintError:
    return FingerprintError(f"fingerprint v2 cannot encode a non-model {kind} value")


def _container(kind: str) -> FingerprintError:
    return FingerprintError(
        f"fingerprint v2 cannot encode a {kind} collection outside its recorded "
        "container shape"
    )


def _stored_shape(kind: str) -> FingerprintError:
    return FingerprintError(
        f"fingerprint v2 cannot encode a {kind} field outside its recorded stored shape"
    )


def _stored_outside(kind: str) -> FingerprintError:
    return FingerprintError(
        f"fingerprint v2 refuses stored {kind} state outside its presence set"
    )


def _allowed(shape: tuple[str, ...], value: Any) -> bool:
    if value is None:
        return "none" in shape
    for name in shape:
        expected = _SCALAR_TYPES.get(name)
        if expected is not None and type(value) is expected:
            return True
    return False


def _guard_model(obj: Any, kind: str) -> None:
    """Run the frozen v2 guard order on one projected model."""
    if not isinstance(obj, BaseModel):
        raise _non_model(kind)

    if kind == "manifest":
        version = obj.__dict__.get("schema_version")
        if type(version) is not str:
            raise FingerprintError("fingerprint requires a manifest schema_version string")

    if (type(obj) is not _CLASS[kind]
            or getattr(obj, "__pydantic_extra__", None)
            or getattr(type(obj), "model_computed_fields", {})):
        raise _wrong_class(kind)

    model_fields = type(obj).model_fields
    table = _FIELDS_V2[kind]
    known = set(table)
    present = set(model_fields)
    if present - known:
        raise FingerprintError(
            f"fingerprint v2 cannot encode new {kind} fields; version bump required"
        )
    if known - present:
        raise FingerprintError(
            f"fingerprint v2 {kind} schema removed fields; version bump required"
        )

    stored = obj.__dict__
    if set(stored) - present:
        raise FingerprintError(
            f"fingerprint v2 cannot encode undeclared {kind} fields; version bump required"
        )
    declared = obj.model_fields_set
    if declared - present:
        raise FingerprintError(
            f"fingerprint v2 refuses presence outside the {kind} schema"
        )

    for name in declared:
        if name not in stored:
            if (kind, name) in _REQUIRED_MEMBERS:
                raise FingerprintError(f"fingerprint v2 refuses a missing {kind} member")
            raise FingerprintError(
                f"fingerprint v2 refuses {kind} declared presence without a stored value"
            )
    for name in table:
        if name not in stored:
            if (kind, name) in _REQUIRED_MEMBERS:
                raise FingerprintError(f"fingerprint v2 refuses a missing {kind} member")
            raise FingerprintError(
                f"fingerprint v2 refuses {kind} declared presence without a stored value"
            )

    for name in table:
        if ((kind, name) in _NULL_FORBIDDEN
                and name in declared
                and stored[name] is None):
            raise FingerprintError(_NULL_FORBIDDEN[(kind, name)])

    for name in table:
        _check_shape(obj, kind, name, stored[name])

    for name in table:
        if (kind, name) not in _PRESENCE or name in declared:
            continue
        if (kind, name) in _REQUIRED_MEMBERS:
            raise _stored_outside(kind)
        default = model_fields[name].get_default(call_default_factory=True)
        value = stored[name]
        if value is None or default is None:
            matches = value is default
        else:
            try:
                matches = _canonical_key(value) == _canonical_key(default)
            except (TypeError, ValueError):
                matches = False
        if not matches:
            raise _stored_outside(kind)


def _check_shape(obj: Any, kind: str, name: str, value: Any) -> None:
    """Check one stored value in the section 3.2 precedence order."""
    if kind == "manifest" and name == "schema_version":
        if type(value) is not str:
            raise FingerprintError("fingerprint requires a manifest schema_version string")
        return

    if (kind in _OBJECT_KINDS and name == "id") or (kind, name) in _REQUIRED_MEMBERS:
        if type(value) is not str:
            raise FingerprintError("fingerprint v2 requires a string id field")
        return

    if kind == "evidence" and name in ("supports", "contradicts"):
        if type(value) is not list and type(value) is not tuple:
            raise FingerprintError(
                "fingerprint v2 requires evidence stances as a list or tuple"
            )
        for entry in value:
            if type(entry) is not str:
                raise FingerprintError("fingerprint v2 requires string evidence entries")
        return

    if kind == "project" and name == "tags":
        if type(value) is not list:
            raise _container("project")
        for entry in value:
            if type(entry) is not str:
                raise FingerprintError("fingerprint v2 requires string tags")
        return

    if kind == "relationship":
        if name in ("source", "target"):
            if type(value) is not str:
                raise FingerprintError(
                    "fingerprint v2 requires string relationship source and target fields"
                )
            return
        if name == "note":
            if value is not None and type(value) is not str:
                raise FingerprintError(
                    "fingerprint v2 requires a string or null relationship note"
                )
            return
        if name == "type":
            if type(value) is not RelationshipType:
                raise FingerprintError(
                    "fingerprint v2 requires a relationship type member"
                )
            return

    if kind == "result" and name == "value":
        if value is not None and type(value) not in (bool, int, float, str):
            raise FingerprintError("fingerprint v2 cannot encode a value of this type")
        return

    if kind == "manifest" and name in _COLLECTION_KINDS:
        if type(value) is not list:
            raise _container(kind)
        child_kind = _COLLECTION_KINDS[name]
        for item in value:
            if not isinstance(item, BaseModel):
                raise _non_model(child_kind)
            if type(item) is not _CLASS[child_kind]:
                raise _wrong_class(child_kind)
        return

    nested = _NESTED_KINDS.get((kind, name))
    if nested is not None:
        if value is None:
            if (kind, name) in _NULLABLE_NESTED:
                return
            raise _non_model(nested)
        if not isinstance(value, BaseModel):
            raise _non_model(nested)
        if type(value) is not _CLASS[nested]:
            raise _wrong_class(nested)
        _guard_model(value, nested)
        return

    shape = _SCALAR_FIELDS.get(kind, {}).get(name)
    if shape is not None and _allowed(shape, value):
        return
    raise _stored_shape(kind)


def _scalar_fragment(value: Any) -> bytes:
    """The canonical bytes of one free-form or projected scalar."""
    if value is None:
        return b"n;"
    if type(value) is bool:
        return b"b1;" if value else b"b0;"
    if type(value) is int:
        return b"i" + str(value).encode("ascii") + b";"
    if type(value) is float:
        if math.isnan(value):
            text = "nan"
        elif math.isinf(value):
            text = "inf" if value > 0 else "-inf"
        else:
            text = value.hex()
        return b"f" + text.encode("ascii") + b";"
    if type(value) is str:
        return _str_bytes(value)
    if type(value) is datetime or type(value) is date:
        return b"d" + value.isoformat().encode("utf-8", "surrogatepass") + b";"
    raise FingerprintError("fingerprint v2 cannot encode a value of this type")


def _dict_pairs(mapping: dict[str, Any], keys: list[str]) -> Iterator[tuple[str, Any]]:
    """Yield sorted dict pairs with the mapping bound to this call."""
    for key in keys:
        yield key, mapping[key]


def _freeform_chunks(value: Any, level: int, budget: _Budget) -> Iterator[bytes]:
    """Walk exact dict/list free-form values iteratively, depth before visit."""
    stack: list[tuple[Any, ...]] = [("node", value, level)]
    while stack:
        item = stack.pop()
        kind = item[0]
        if kind == "key":
            key = item[1]
            budget.visit()
            fragment = _str_bytes(key)
            budget.charge(len(fragment))
            yield fragment
            continue
        if kind == "list_item":
            _, iterator, child_level = item
            try:
                child = next(iterator)
            except StopIteration:
                continue
            stack.append(item)
            stack.append(("node", child, child_level))
            continue
        if kind == "dict_item":
            _, iterator, child_level = item
            try:
                key, child = next(iterator)
            except StopIteration:
                continue
            stack.append(item)
            stack.append(("node", child, child_level))
            stack.append(("key", key))
            continue
        _, node, node_level = item
        _Budget.depth(node_level)
        if type(node) is dict:
            keys = list(node.keys())
            for key in keys:
                if type(key) is not str:
                    raise FingerprintError("fingerprint v2 requires string mapping keys")
            keys.sort()
            budget.visit()
            opening = b"D" + str(len(keys)).encode("ascii")
            budget.charge(len(opening))
            yield opening
            mapping = node
            stack.append(("dict_item", _dict_pairs(mapping, keys),
                          node_level + 1))
        elif type(node) is list:
            budget.visit()
            opening = b"L" + str(len(node)).encode("ascii")
            budget.charge(len(opening))
            yield opening
            stack.append(("list_item", iter(node), node_level + 1))
        else:
            budget.visit()
            fragment = _scalar_fragment(node)
            budget.charge(len(fragment))
            yield fragment


def _model_chunks(value: Any, kind: str, level: int, budget: _Budget) -> Iterator[bytes]:
    _Budget.depth(level)
    budget.visit()
    opening = (b"M" + _str_bytes(kind) + b"#"
               + str(len(_FIELDS_V2[kind])).encode("ascii") + b":")
    budget.charge(len(opening))
    yield opening
    for name in _FIELDS_V2[kind]:
        yield from _entry_chunks(value, kind, name, level + 1, budget)


def _entry_chunks(obj: Any, kind: str, name: str, level: int,
                  budget: _Budget) -> Iterator[bytes]:
    stored = obj.__dict__
    name_fragment = _str_bytes(name)
    budget.charge(len(name_fragment))
    yield name_fragment
    if (kind, name) in _PRESENCE:
        if name not in obj.model_fields_set:
            budget.charge(1)
            yield b"A"
            return
        value = stored[name]
        if value is None:
            budget.charge(1)
            yield b"N"
            return
        budget.charge(1)
        yield b"V"
    else:
        budget.charge(1)
        yield b"V"
        value = stored[name]
    yield from _value_chunks(obj, kind, name, value, level, budget)


def _value_chunks(obj: Any, kind: str, name: str, value: Any, level: int,
                  budget: _Budget) -> Iterator[bytes]:
    nested = _NESTED_KINDS.get((kind, name))
    if nested is not None:
        yield from _model_chunks(value, nested, level, budget)
        return

    if kind == "project" and name == "tags":
        opening = b"L" + str(len(value)).encode("ascii")
        budget.charge(len(opening))
        yield opening
        for entry in value:
            fragment = _str_bytes(entry)
            budget.charge(len(fragment))
            yield fragment
        return

    if kind == "evidence" and name in ("supports", "contradicts"):
        entries = sorted(set(value))
        opening = b"L" + str(len(entries)).encode("ascii")
        budget.charge(len(opening))
        yield opening
        # Every raw entry was charged at index time, before de-duplication.
        for entry in entries:
            yield _str_bytes(entry)
        return

    if type(value) is dict or type(value) is list:
        yield from _freeform_chunks(value, level, budget)
        return

    fragment = _scalar_fragment(value)
    budget.charge(len(fragment))
    yield fragment


def _object_chunks(obj: Any, kind: str, header: bytes,
                   budget: _Budget) -> Iterator[bytes]:
    # The object header was charged at index time.
    yield header
    for name in _FIELDS_V2[kind]:
        yield from _entry_chunks(obj, kind, name, 1, budget)


def _relationship_chunks(row: tuple[str, str, str, str | None],
                         budget: _Budget) -> Iterator[bytes]:
    typ, source, target, note = row
    budget.charge(1)
    yield b"R"
    # The four strings were charged at inspection, before de-duplication.
    yield _str_bytes(typ)
    yield _str_bytes(source)
    yield _str_bytes(target)
    budget.charge(1)
    if note is None:
        yield b"N"
    else:
        yield b"V"
        yield _str_bytes(note)


def _rel_sort_key(row: tuple[str, str, str, str | None]) -> tuple[str, str, str, bool, str]:
    typ, source, target, note = row
    return typ, source, target, note is not None, note if note is not None else ""


def _index_objects(manifest: Manifest, budget: _Budget,
                   context: str) -> dict[str, tuple[str, Any, bytes]]:
    _guard_model(manifest, "manifest")
    index: dict[str, tuple[str, Any, bytes]] = {}
    for kind, records in (
        ("project", (manifest.project,)),
        ("run", manifest.runs),
        ("artifact", manifest.artifacts),
        ("result", manifest.results),
        ("evidence", manifest.evidence),
    ):
        for obj in records:
            _guard_model(obj, kind)
            ident = obj.__dict__["id"]
            if ident in index:
                raise FingerprintError(
                    f"duplicate object id in {kind}; refusing ambiguous v2 {context}"
                )
            header = (b"O" + _str_bytes(kind) + _str_bytes(ident) + b"#"
                      + str(len(_FIELDS_V2[kind])).encode("ascii") + b":")
            budget.visit()
            budget.charge(len(header))
            index[ident] = (kind, obj, header)
            if kind == "evidence":
                for stance in ("supports", "contradicts"):
                    for entry in obj.__dict__[stance]:
                        budget.visit()
                        budget.charge(len(_str_bytes(entry)))
    return index


def _index_relationships(manifest: Manifest,
                         budget: _Budget) -> list[tuple[str, str, str, str | None]]:
    rows: set[tuple[str, str, str, str | None]] = set()
    for rel in manifest.relationships:
        _guard_model(rel, "relationship")
        typ = rel.__dict__["type"].value
        if typ not in _REL_TYPES:
            raise FingerprintError(
                "fingerprint v2 does not know this relationship type; version bump required"
            )
        source = rel.__dict__["source"]
        target = rel.__dict__["target"]
        note = rel.__dict__["note"]
        budget.visit(5)
        for text in (typ, source, target):
            budget.charge(len(_str_bytes(text)))
        if note is not None:
            budget.charge(len(_str_bytes(note)))
        rows.add((typ, source, target, note))
    return sorted(rows, key=_rel_sort_key)


def _project(manifest: Manifest, *, source_size: int | None, context: str,
             capture: bool) -> tuple[dict[str, dict[str, Any]], list[Any]]:
    budget = _Budget(source_size)
    index = _index_objects(manifest, budget, context)
    relationships = _index_relationships(manifest, budget)
    hasher = hashlib.sha256()
    hasher.update(_HEADER)
    captured: dict[str, dict[str, Any]] = {}
    for ident in sorted(index):
        kind, obj, header = index[ident]
        if capture:
            body = bytearray(header)
            fields: dict[str, bytes] = {}
            for name in _FIELDS_V2[kind]:
                entry = b"".join(_entry_chunks(obj, kind, name, 1, budget))
                fields[name] = entry
                body.extend(entry)
            captured[ident] = {"kind": kind, "body": bytes(body), "fields": fields}
        else:
            for chunk in _object_chunks(obj, kind, header, budget):
                hasher.update(chunk)
    for row in relationships:
        for chunk in _relationship_chunks(row, budget):
            if not capture:
                hasher.update(chunk)
    if capture:
        return captured, relationships
    return {"digest": hasher.hexdigest()}, relationships


def _stored_schema_version(manifest: Any) -> Any:
    stored = getattr(manifest, "__dict__", None)
    if not isinstance(stored, dict):
        return None
    return stored.get("schema_version")


def manifest_fingerprint_v2(manifest: Manifest, *, manifest_path: str,
                            source_size: int | None = None) -> dict[str, Any]:
    """Fingerprint recorded schema-0.2 assertions under the frozen v2 grammar.

    ``source_size`` selects the admission envelope; omitting it uses the floor
    caps and is stricter than the CLI for the same manifest.
    """
    try:
        version = _stored_schema_version(manifest)
        if type(version) is not str:
            raise FingerprintError("fingerprint requires a manifest schema_version string")
        if version != _SCHEMA_VERSION:
            raise FingerprintError(
                "fingerprint v2 only accepts manifest schema 0.2; "
                "explicit version decision required"
            )
        result, relationships = _project(
            manifest, source_size=source_size, context="fingerprint", capture=False
        )
    except FingerprintError:
        raise
    except (TypeError, ValueError, OverflowError, RecursionError, UnicodeError) as exc:
        raise FingerprintError("cannot canonically fingerprint this recorded manifest") from exc
    return {
        "manifest": manifest_path,
        "fingerprint": {
            "algorithm": _ALGORITHM,
            "semantic_format": _SEMANTICS,
            "digest": result["digest"],
            "objects": 1 + len(manifest.runs) + len(manifest.artifacts)
            + len(manifest.results) + len(manifest.evidence),
            "relationships": len(relationships),
        },
        "note": _RESULT_NOTE,
    }


def project_for_explanation(manifest: Manifest, *, source_size: int | None = None,
                            context: str = "explanation"
                            ) -> tuple[dict[str, dict[str, Any]],
                                       list[tuple[str, str, str, str | None]]]:
    """Return the exact hashed bodies used by the v2 explanation."""
    objects, relationships = _project(
        manifest, source_size=source_size, context=context, capture=True
    )
    return objects, relationships


def explain_v2_difference(before: Manifest, after: Manifest, *,
                          before_source_size: int | None = None,
                          after_source_size: int | None = None) -> dict[str, Any]:
    """Compare the same object and relationship bodies that the digest hashes."""
    previous, prior_rels = project_for_explanation(
        before, source_size=before_source_size
    )
    current, next_rels = project_for_explanation(
        after, source_size=after_source_size
    )
    objects = []
    tally = {"added": 0, "removed": 0, "retyped": 0, "modified": 0}
    for ident in sorted(previous.keys() | current.keys()):
        left, right = previous.get(ident), current.get(ident)
        if left is None:
            change = "added"
        elif right is None:
            change = "removed"
        elif left["kind"] != right["kind"]:
            change = "retyped"
        elif left["body"] != right["body"]:
            change = "modified"
        else:
            continue
        fields = (sorted(name for name in left["fields"].keys() | right["fields"].keys()
                         if left["fields"].get(name) != right["fields"].get(name))
                  if change == "modified" else [])
        objects.append({"id": ident, "change": change,
                        "before_kind": left["kind"] if left else None,
                        "after_kind": right["kind"] if right else None,
                        "changed_fields": fields})
        tally[change] += 1
    prior_set = set(prior_rels)
    next_set = set(next_rels)
    relationships = []
    for operation, rows in (("removed", prior_set - next_set),
                            ("added", next_set - prior_set)):
        for typ, source, target, note in sorted(rows, key=_rel_sort_key):
            relationships.append({"change": operation, "type": typ,
                                  "source": source, "target": target,
                                  "note": note})
    relationships.sort(key=lambda row: (row["type"], row["source"], row["target"],
                                         row["note"] is not None, row["note"] or "",
                                         row["change"]))
    return {
        "semantic_format": _SEMANTICS,
        "objects": objects,
        "relationships": relationships,
        "summary": {
            "object_changes": len(objects),
            "relationship_changes": len(relationships),
            "objects_added": tally["added"],
            "objects_removed": tally["removed"],
            "objects_retyped": tally["retyped"],
            "objects_modified": tally["modified"],
            "relationships_added": len(next_set - prior_set),
            "relationships_removed": len(prior_set - next_set),
        },
    }
