"""Frozen v2 fingerprint goldens for schema 0.2.

The expected digests below are literals fixed from the published v2 byte
grammar, including the worked 390-byte record in the format design. They are
never regenerated from the production canonicalizer at test time. The twelve
v1 goldens remain the schema-0.1 control set.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib

import pytest

from runevidence.models import (
    Artifact, EvidenceReference, Manifest, Project, Relationship, RelationshipType,
    Result, Run,
)
from runevidence.manifest import dump_manifest
from runevidence.run_fingerprint import manifest_fingerprint
from runevidence.run_fingerprint_v2 import _Budget, project_for_explanation


def manifest(**kw):
    document = {"schema_version": "0.2", "project": {"id": "p", "name": "P"}}
    document.update(kw)
    return Manifest.model_validate(document)


def fingerprint(record, **kw):
    return manifest_fingerprint(
        record, manifest_path="synthetic/runevidence.json", **kw
    )["fingerprint"]


def digest(record, **kw):
    return fingerprint(record, **kw)["digest"]


# --- fixed v2 goldens -------------------------------------------------------

GOLDEN_V2 = {
    "project_only": "2fc26ca894ed5aef1e6bda58fffc6605c21f5d8a739362653e33a875ed4272d2",
    "worked_conditions": "c34df9ce53212f4de42288cc1b2d69b2b6ecc537d6bfef52d95f4bc3f802cf94",
    "all_conditions": "4749890020279540d157cc894a5debaad0f60c257e95b4ce103af9fa9a6a0e54",
    "dataset_absent": "51aa77b26e265fd05b23c698222a345a74d13c65df7b0d38453a0e2352f75428",
    "dataset_present": "4c8c723293fbb547591735d976ce1acf2915bd4184440a1f961bab784eab03af",
    "metric_absent": "99bb19c9df96f7f9e6e793424e2a1a312eeb940e6bd12e25840fa910e81b9e34",
    "metric_null": "8e0848e49771785282c78e4735b07894a2174bf8aebc20ca79589b0864d1b982",
    "metric_present": "1d0d44ddc524a643fb013332e269669b00bb6e1adcbcc6bead4e4162ec09fae0",
    "evidence_source_absent": "36bc60af639b1d045ca1f5375b1a5f4bff98563131e27317857c7704f8258b31",
    "evidence_source_null": "36bc60af639b1d045ca1f5375b1a5f4bff98563131e27317857c7704f8258b31",
    "evidence_source_present": "749fc1b4e027f082dd9b119f3f49852ab5a8ee32e4cd5e95b3f75ace02114ad9",
    "empty_conditions": "86582ab0e671e1e1f897045c614a027c14677884f54b66f0cd0b116028ced40f",
    "protocol_only": "b879421ec0601cefa40d60c2b775c88b08c90148d9c78792da2ce7c314423f40",
    "metric_only": "db9d81802fe22b16473b75ce51e1d5e8110bdc688acf46ae4db5ca134e7fe0d7",
    "number_bool": "1269bad5fe5e2d5d68204421fd820cffbc19a0679023eec2cf2955db0fb907a1",
    "number_int": "0caf24fc99d03251c39d29bf6e3cfc48b06554d63efa127245532ab4a053a79f",
    "number_float": "2b87a8ea9d6f404ae57884a7cbc0b5705644f5f6ec133ee352a9b4f37ff59f77",
    "number_nan": "8e42c4b3add57669d6be9340dae4df030191ec044804ae6ba5d416f483f3d141",
    "number_posinf": "63fa7adc5fcbfcf950d3b2a7f23e58c01d827abf78caf5f07036bb5162e65d15",
    "number_neginf": "9c21cb97bc9a209aa3501af941ed037d4452b65c77649db65a93d2bf7aff9dd3",
    "number_negative_zero": "3689aa530fa7c576cd47696043bfef9a8617df204d58f12471a4d2fdb8e5eac8",
    "number_null": "b213b9ad5cbbd17b0d685f5b52218ef7744c0bf741831117fd8e8906a0b9b135",
    "surrogate_value": "3889de3c61dce5053b24bd9a5cde696f5078f25e2e9fc26b155b343fa40b1dfe",
    "surrogate_key": "a46cc93bbf8c4e7ebb53bf13889de42592ff422b78b8186e89ad7fdcb3e08194",
    "surrogate_note": "444b6334c700bdb5d554be3955d8f5146daa6763a4e6f4f831171dbea04331a5",
    "surrogate_id": "f7af74f5eb9f3b739a594de92c3eb609ae9b716a398d12498f688d53c4248a1d",
    "astral": "bc75ecb0ff0d104f7996774915b30dd8a3e6a18ecec270f26fdd5c1a1964930a",
    "astral_pair": "205461abe7a375ff1ea5270374e375f6acd7d8a05fc8a966f0405e3b61c32942",
}

WORKED_PAYLOAD = (
    b"runevidence\nrecorded-manifest-v2\n0.2\n"
    b"Os7:projects1:p#5:s2:idVs1:ps4:nameVs1:Ps11:descriptionVn;s4:tagsVL0s8:metadataVD0"
    b"Os3:runs1:r#6:s2:idVs1:rs4:nameVn;s10:started_atVn;s6:paramsVD0s8:metadataVD0"
    b"s10:conditionsVMs14:run_conditions#6:s16:evaluation_splitVs5:trains19:evaluation_protocolA"
    b"s30:evaluation_dataset_artifact_idAs28:model_checkpoint_artifact_idAs15:source_revisionA"
    b"s11:environmentA"
)


PROJECT_ONLY_PAYLOAD = (
    b"runevidence\nrecorded-manifest-v2\n0.2\n"
    b"Os7:projects1:p#5:s2:idVs1:ps4:nameVs1:Ps11:descriptionVn;"
    b"s4:tagsVL0s8:metadataVD0"
)


def test_project_only_payload_is_derived_independently_from_the_grammar():
    assert hashlib.sha256(PROJECT_ONLY_PAYLOAD).hexdigest() == GOLDEN_V2["project_only"]
    record = manifest()
    objects, _ = project_for_explanation(record)
    payload = b"".join(item["body"] for _, item in sorted(objects.items()))
    assert b"runevidence\nrecorded-manifest-v2\n0.2\n" + payload == PROJECT_ONLY_PAYLOAD


def test_v2_goldens_are_fixed_64_hex_literals():
    assert len(set(GOLDEN_V2.values())) == len(GOLDEN_V2) - 1
    assert (GOLDEN_V2["evidence_source_absent"]
            == GOLDEN_V2["evidence_source_null"])
    assert all(len(value) == 64 and set(value) <= set("0123456789abcdef")
               for value in GOLDEN_V2.values())


def test_worked_record_is_390_bytes_and_hashes_to_the_fixed_digest():
    record = manifest(runs=[{"id": "r", "conditions": {"evaluation_split": "train"}}])
    objects, relationships = project_for_explanation(record)
    payload = b"".join(item["body"] for _, item in sorted(objects.items()))
    payload = b"runevidence\nrecorded-manifest-v2\n0.2\n" + payload
    assert payload == WORKED_PAYLOAD
    assert len(payload) == 390
    assert hashlib.sha256(payload).hexdigest() == GOLDEN_V2["worked_conditions"]
    assert digest(record) == GOLDEN_V2["worked_conditions"]


def test_project_only_v2_golden_and_envelope():
    value = fingerprint(manifest())
    assert value == {
        "algorithm": "sha256",
        "semantic_format": "recorded-manifest-v2",
        "digest": GOLDEN_V2["project_only"],
        "objects": 1,
        "relationships": 0,
    }


def test_all_conditions_v2_golden_and_shape_counts():
    record = manifest(
        runs=[{
            "id": "r",
            "conditions": {
                "evaluation_split": "test",
                "evaluation_protocol": {"protocol_id": "proto", "version": 2},
                "evaluation_dataset_artifact_id": "data",
                "model_checkpoint_artifact_id": "ckpt",
                "source_revision": "abc123",
                "environment": {"dataset": "x", "nested": {"a": [1, True, None]}},
            },
        }],
        artifacts=[{"id": "a", "path": "data.csv", "dataset_id": "data"}],
        results=[{
            "id": "loss", "run_id": "r", "name": "loss", "value": 0.5,
            "metric_definition": {
                "definition_id": "mse", "higher_is_better": False,
                "averaging": "macro", "version": "1",
            },
        }],
    )
    value = fingerprint(record)
    assert value["digest"] == GOLDEN_V2["all_conditions"]
    assert value["objects"] == 4
    assert value["relationships"] == 0


@pytest.mark.parametrize("name,kwargs", [
    ("dataset_absent", {"artifacts": [{"id": "a", "path": "data.csv"}]}),
    ("dataset_present", {"artifacts": [{"id": "a", "path": "data.csv",
                                         "dataset_id": "data"}]}),
    ("metric_absent", {"runs": [{"id": "r"}],
                       "results": [{"id": "loss", "run_id": "r", "name": "loss",
                                    "value": 0.5}]}),
    ("metric_null", {"runs": [{"id": "r"}],
                     "results": [{"id": "loss", "run_id": "r", "name": "loss",
                                  "value": 0.5, "metric_definition": None}]}),
    ("metric_present", {"runs": [{"id": "r"}],
                        "results": [{"id": "loss", "run_id": "r", "name": "loss",
                                     "value": 0.5,
                                     "metric_definition": {"definition_id": "mse"}}]}),
    ("evidence_source_absent", {"evidence": [{"id": "c", "claim": "ok"}]}),
    ("evidence_source_null", {"evidence": [{"id": "c", "claim": "ok",
                                            "source": None}]}),
    ("evidence_source_present", {"evidence": [{"id": "c", "claim": "ok",
                                               "source": "README.md"}]}),
    ("empty_conditions", {"runs": [{"id": "r", "conditions": {}}]}),
    ("protocol_only", {"runs": [{"id": "r", "conditions": {
        "evaluation_protocol": {"protocol_id": "p"}}}]}),
    ("metric_only", {"runs": [{"id": "r"}],
                     "results": [{"id": "r1", "run_id": "r", "name": "n",
                                  "metric_definition": {"definition_id": "d"}}]}),
])
def test_v2_golden_vectors(name, kwargs):
    assert digest(manifest(**kwargs)) == GOLDEN_V2[name]


@pytest.mark.parametrize("value,name", [
    (True, "number_bool"), (1, "number_int"), (1.0, "number_float"),
    (float("nan"), "number_nan"), (float("inf"), "number_posinf"),
    (float("-inf"), "number_neginf"), (-0.0, "number_negative_zero"),
    (None, "number_null"),
])
def test_v2_typed_number_goldens(value, name):
    record = manifest(runs=[{"id": "r"}],
                      results=[Result(id="r1", run_id="r", name="n", value=value)])
    assert digest(record) == GOLDEN_V2[name]


def test_v2_eight_legal_presence_states_have_distinct_digests():
    def states(**changes):
        conditions = {}
        metric = {}
        artifact = {"id": "a", "path": "x"}
        if "split" in changes:
            conditions["evaluation_split"] = changes["split"]
        if "metric" in changes:
            metric["metric_definition"] = changes["metric"]
        if "dataset" in changes:
            artifact["dataset_id"] = changes["dataset"]
        document = {
            "schema_version": "0.2",
            "project": {"id": "p", "name": "P"},
            "runs": [{"id": "r", "conditions": conditions}],
            "artifacts": [artifact],
            "results": [{"id": "x", "run_id": "r", "name": "n", **metric}],
        }
        return digest(Manifest.model_validate(document))

    digests = {
        states(),
        states(split=None),
        states(split="train"),
        states(metric=None),
        states(metric={"definition_id": "d"}),
        states(dataset="data"),
        states(split="train", metric={"definition_id": "d"}),
        states(split=None, metric=None, dataset="data"),
    }
    assert len(digests) == 8


def test_dataset_id_explicit_null_is_refused_even_though_validation_refuses_it():
    record = manifest(artifacts=[Artifact(id="a", path="x")])
    artifact = record.artifacts[0].model_copy(deep=True)
    artifact.__dict__["dataset_id"] = None
    artifact.model_fields_set.add("dataset_id")
    record.artifacts[0] = artifact
    with pytest.raises(Exception, match="explicit-null artifact dataset_id"):
        digest(record)


def test_v2_declared_null_conditions_has_its_own_refusal():
    record = manifest(runs=[Run(id="r")])
    record.runs[0].__dict__["conditions"] = None
    record.runs[0].model_fields_set.add("conditions")
    with pytest.raises(Exception, match="explicit-null run conditions object"):
        digest(record)


# --- invariance -------------------------------------------------------------


def test_v2_reordering_collections_and_dict_keys_does_not_change_digest():
    first = manifest(
        runs=[{"id": "b", "params": {"z": 1, "a": 2}},
              {"id": "a", "params": {"m": [1, {"q": 2, "p": 3}]}}],
        artifacts=[{"id": "y", "path": "y"}, {"id": "x", "path": "x"}],
        results=[{"id": "r2", "run_id": "a", "name": "n", "value": 0.5},
                 {"id": "r1", "run_id": "b", "name": "n", "value": 1}],
        evidence=[{"id": "c2", "claim": "b", "supports": ["r1", "r2"]},
                  {"id": "c1", "claim": "a", "supports": ["r1"]}],
        relationships=[
            Relationship(source="a", target="b", type=RelationshipType.derived_from,
                         note=None),
            Relationship(source="b", target="a", type=RelationshipType.derived_from,
                         note=""),
        ],
    )
    second = Manifest.model_validate(first.model_dump())
    second.runs.reverse()
    second.artifacts.reverse()
    second.results.reverse()
    second.evidence.reverse()
    second.relationships.reverse()
    second.relationships.append(second.relationships[0].model_copy(deep=True))
    second.evidence[0].supports.reverse()
    second.evidence[0].supports.append(second.evidence[0].supports[0])
    for run in second.runs:
        if run.id == "b":
            run.params = {"a": 2, "z": 1}
        else:
            run.params = {"m": [1, {"p": 3, "q": 2}]}
    assert digest(first) == digest(second)


def test_v2_list_value_order_changes_digest_except_where_rules_sort():
    base = manifest(project={"id": "p", "name": "P", "tags": ["a", "b"]})
    moved = manifest(project={"id": "p", "name": "P", "tags": ["b", "a"]})
    assert digest(base) != digest(moved)
    one = manifest(evidence=[{"id": "c", "claim": "x", "supports": ["a", "b"]}])
    two = manifest(evidence=[{"id": "c", "claim": "x", "supports": ["b", "a"]}])
    assert digest(one) == digest(two)


def test_v2_changing_one_value_presence_or_member_changes_digest():
    base = manifest(runs=[{"id": "r", "conditions": {"evaluation_split": "train"}}])
    changed = manifest(runs=[{"id": "r", "conditions": {"evaluation_split": "test"}}])
    member = manifest(runs=[{"id": "r", "conditions": {"evaluation_split": "train",
                                                         "source_revision": "abc"}}])
    absent = manifest(runs=[Run(id="r")])
    null = manifest(runs=[{"id": "r", "conditions": {}}])
    assert len({digest(base), digest(changed), digest(member),
                digest(absent), digest(null)}) == 5


# --- free-form leaves -------------------------------------------------------


def test_v2_accepts_every_freeform_leaf_type():
    record = manifest(project={
        "id": "p", "name": "P",
        "metadata": {
            "none": None, "bool": True, "int": 3, "float": 2.5, "str": "x",
            "date": date(2026, 11, 30),
            "datetime": datetime(2026, 11, 30, 9, 30, tzinfo=timezone.utc),
            "list": [1, "two", None, {"three": True}],
            "dict": {"k": [4.5]},
        },
    })
    assert len(digest(record)) == 64


def test_v2_refuses_intenum_and_datetime_subclass_leaves():
    from enum import IntEnum

    class Number(IntEnum):
        one = 1

    class SubDatetime(datetime):
        pass

    for value in (Number.one, SubDatetime(2026, 11, 30)):
        record = manifest(project=Project.model_construct(
            id="p", name="P", metadata={"leaf": value},
            _fields_set={"id", "name", "metadata"},
        ))
        with pytest.raises(Exception, match="cannot encode a value of this type"):
            digest(record)


def test_v2_accepts_a_date_and_datetime_beside_their_strings():
    string = manifest(project={"id": "p", "name": "P",
                               "metadata": {"d": "2026-11-30"}})
    day = manifest(project={"id": "p", "name": "P",
                            "metadata": {"d": date(2026, 11, 30)}})
    moment = manifest(project={"id": "p", "name": "P",
                               "metadata": {"d": datetime(2026, 11, 30)}})
    assert len({digest(string), digest(day), digest(moment)}) == 3


# --- surrogates and the writer limit ---------------------------------------


def test_v2_lone_surrogates_hash_and_do_not_collide():
    low = manifest(runs=[Run.model_construct(id="r", metadata={"k": "\ud800"})])
    high = manifest(runs=[Run.model_construct(id="r", metadata={"k": "\udc00"})])
    assert digest(low) == GOLDEN_V2["surrogate_value"]
    assert digest(low) != digest(high)
    key = manifest(runs=[Run.model_construct(id="r", metadata={"\ud800": "v"})])
    assert digest(key) == GOLDEN_V2["surrogate_key"]
    note = manifest(
        runs=[Run.model_construct(id="r")],
        relationships=[Relationship.model_construct(
            source="r", target="r", type=RelationshipType.derived_from,
            note="\ud800")],
    )
    assert digest(note) == GOLDEN_V2["surrogate_note"]
    constructed = manifest(runs=[Run.model_construct(id="\ud800")])
    assert digest(constructed) == GOLDEN_V2["surrogate_id"]


def test_v2_astral_point_cannot_collide_with_its_surrogate_pair():
    point = manifest(runs=[Run.model_construct(id="r", metadata={"k": "\U0001F600"})])
    pair = manifest(runs=[Run.model_construct(id="r", metadata={"k": "\ud83d\ude00"})])
    assert digest(point) == GOLDEN_V2["astral"]
    assert digest(pair) == GOLDEN_V2["astral_pair"]
    assert digest(point) != digest(pair)


def test_v2_surrogate_writer_residual_is_documented_by_behaviour(tmp_path):
    value = manifest(runs=[Run.model_construct(id="r", metadata={"k": "\ud800"})])
    note = manifest(
        runs=[Run.model_construct(id="r")],
        relationships=[Relationship.model_construct(
            source="r", target="r", type=RelationshipType.derived_from,
            note="\ud800")],
    )
    constructed = manifest(runs=[Run.model_construct(id="\ud800")])
    for record in (value, note, constructed):
        with pytest.raises(UnicodeEncodeError):
            dump_manifest(record).encode("utf-8")
    key = manifest(runs=[Run.model_construct(id="r", metadata={"\ud800": "v"})])
    assert "\ufffd" in dump_manifest(key)


# --- depth ------------------------------------------------------------------


def _nested_environment(depth):
    value = "leaf"
    for _ in range(depth):
        value = {"k": value}
    return value


def test_v2_environment_depth_1022_passes_and_1023_refuses():
    passing = manifest(runs=[{
        "id": "r", "conditions": {"environment": _nested_environment(1022)},
    }])
    assert len(digest(passing)) == 64
    refusing = manifest(runs=[{
        "id": "r", "conditions": {"environment": _nested_environment(1023)},
    }])
    with pytest.raises(Exception, match="maximum value nesting depth 1024"):
        digest(refusing)


def test_v2_bare_list_depth_1023_passes_and_1024_refuses():
    from runevidence.run_fingerprint_v2 import _freeform_chunks

    value = "leaf"
    for _ in range(1023):
        value = [value]
    assert b"".join(_freeform_chunks(value, 1, _Budget(None)))

    value = [value]
    with pytest.raises(Exception, match="maximum value nesting depth 1024"):
        list(_freeform_chunks(value, 1, _Budget(None)))


def test_v2_container_depth_1024_passes_and_1025_refuses():
    def nested(depth):
        value = {}
        for _ in range(depth - 1):
            value = {"k": value}
        return value

    # The environment mapping is the first dict at level 2.
    passing = manifest(runs=[{
        "id": "r", "conditions": {"environment": nested(1023)},
    }])
    assert len(digest(passing)) == 64
    refusing = manifest(runs=[{
        "id": "r", "conditions": {"environment": nested(1024)},
    }])
    with pytest.raises(Exception, match="maximum value nesting depth 1024"):
        digest(refusing)


def test_v2_depth_is_checked_for_scalars_not_only_containers():
    record = manifest(project={"id": "p", "name": "P", "metadata": {}})
    value = "leaf"
    for _ in range(1023):
        value = {"k": value}
    record.project.__dict__["metadata"] = {"root": value}
    with pytest.raises(Exception, match="maximum value nesting depth 1024"):
        digest(record)


# --- caps -------------------------------------------------------------------


def test_v2_cap_formula_floors_linear_terms_and_ceilings():
    def caps(size):
        budget = _Budget(size)
        return budget.visit_limit, budget.byte_limit

    assert caps(None) == (2_000_000, 33_554_432)
    assert caps(0) == (2_000_000, 33_554_432)
    assert caps(1_349_023) == (10_792_184, 33_554_432)
    assert caps(4_000_000) == (32_000_000, 64_000_000)
    assert caps(33_554_432) == (32_000_000, 536_870_912)
    assert caps(10**12) == (32_000_000, 536_870_912)


def test_v2_visit_cap_admits_exactly_the_limit_and_refuses_one_more():
    budget = _Budget(0)
    budget.visit(2_000_000)
    assert budget.visits == 2_000_000
    with pytest.raises(Exception, match="projection visits"):
        budget.visit()


def test_v2_byte_cap_admits_exactly_the_limit_and_refuses_one_more():
    budget = _Budget(0)
    budget.charge(33_554_432)
    assert budget.byte_work == 33_554_432
    with pytest.raises(Exception, match="byte work larger than 33554432"):
        budget.charge(1)


def test_v2_dense_visit_body_refuses_at_the_visit_boundary():
    zeros = 33_554_384
    metadata = {"d": [0] * zeros}
    record = Manifest.model_validate({
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r", "metadata": metadata}],
    })
    source_size = 95 + 2 * zeros
    with pytest.raises(Exception, match="refuses more than 32000000 projection visits"):
        digest(record, source_size=source_size)


def test_v2_dense_byte_body_refuses_at_the_byte_work_boundary():
    values = 23_342_214
    metadata = {"d": [1e9] * values}
    record = Manifest.model_validate({
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r", "metadata": metadata}],
    })
    source_size = 95 + 4 * values
    with pytest.raises(Exception, match="byte work larger than 536870912"):
        digest(record, source_size=source_size)


def test_v2_byte_work_charges_pre_dedup_relationship_notes():
    note = "x" * (1024 * 1024)
    relationships = [
        Relationship(source="r", target="r", type=RelationshipType.derived_from,
                     note=note)
        for _ in range(513)
    ]
    record = manifest(runs=[{"id": "r"}], relationships=relationships)
    with pytest.raises(Exception, match="byte work larger than 536870912"):
        digest(record, source_size=32 * 1024 * 1024)


def test_v2_sizeless_direct_call_uses_the_byte_floor_and_a_size_can_admit_it():
    record = manifest(project=Project.model_construct(
        id="p", name="P", metadata={"blob": "x" * 34_000_000},
        _fields_set={"id", "name", "metadata"},
    ))
    with pytest.raises(Exception, match="byte work larger than 33554432"):
        digest(record)
    assert len(digest(record, source_size=40_000_000)) == 64


def test_v2_one_mib_string_passes_under_the_floor():
    record = manifest(project={"id": "p", "name": "P",
                               "metadata": {"blob": "x" * (1024 * 1024)}})
    assert len(digest(record)) == 64


def test_v2_twelve_v1_goldens_remain_the_schema_01_control_set():
    from test_cli_fingerprint_golden import GOLDEN_V1, manifest as v1_manifest

    assert digest(v1_manifest()) == GOLDEN_V1["project_only"]
    assert manifest_fingerprint(
        v1_manifest(), manifest_path="synthetic/runevidence.json"
    )["fingerprint"]["semantic_format"] == "recorded-manifest-v1"
