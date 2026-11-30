"""Fail-closed v2 fingerprint contracts: guards, presence and route precedence.

Every refusal is one fixed text. Constructor-bypassed values never leak a
Python exception, and the CLI keeps fingerprint-first precedence for compare
and format-first precedence for explain.
"""
from __future__ import annotations

import json
import pytest

from runevidence.cli import main
from runevidence.manifest import dump_manifest
from runevidence.models import (
    Artifact, EvaluationProtocol, EvidenceReference, JsonlLocator, Manifest,
    MetricDefinition, Project, Relationship, RelationshipType, Result, Run,
    RunConditions,
)
from runevidence.run_fingerprint import FingerprintError, manifest_fingerprint
from runevidence.run_fingerprint_explain import (
    explain_manifest_difference, format_fingerprint_explanation,
    redact_fingerprint_explanation,
)
import runevidence.run_fingerprint_v2 as v2


def base(**kw):
    record = Manifest.model_validate(
        {"schema_version": "0.2", "project": {"id": "p", "name": "P"}}
    )
    for name, value in kw.items():
        setattr(record, name, value)
    return record


def digest(record, **kw):
    return manifest_fingerprint(record, manifest_path="x", **kw)["fingerprint"]["digest"]


def test_missing_and_non_string_schema_version_use_the_fixed_text():
    value = base()
    del value.__dict__["schema_version"]
    with pytest.raises(FingerprintError, match="^fingerprint requires a manifest schema_version string$"):
        digest(value)
    value = base()
    value.__dict__["schema_version"] = 2
    with pytest.raises(FingerprintError, match="^fingerprint requires a manifest schema_version string$"):
        digest(value)


def test_direct_v2_call_refuses_other_versions():
    value = Manifest.model_validate({"project": {"id": "p", "name": "P"}})
    with pytest.raises(FingerprintError,
                       match="fingerprint v2 only accepts manifest schema 0.2"):
        v2.manifest_fingerprint_v2(value, manifest_path="x")


def test_undeclared_stored_field_text():
    artifact = Artifact(id="a", path="x")
    artifact.__dict__["evil"] = 1
    with pytest.raises(FingerprintError,
                       match="cannot encode undeclared artifact fields; version bump required"):
        digest(base(artifacts=[artifact]))


def test_presence_outside_schema_text():
    artifact = Artifact.model_construct(id="a", path="x")
    artifact.model_fields_set.add("ghost")
    with pytest.raises(FingerprintError,
                       match="refuses presence outside the artifact schema"):
        digest(base(artifacts=[artifact]))


def test_removed_field_text(monkeypatch):
    artifact = Artifact(id="a", path="x")
    reduced = {name: field for name, field in Artifact.model_fields.items()
               if name != "path"}
    monkeypatch.setattr(Artifact, "model_fields", reduced)
    with pytest.raises(FingerprintError,
                       match="artifact schema removed fields; version bump required"):
        digest(base(artifacts=[artifact]))


def test_new_field_text(monkeypatch):
    artifact = Artifact(id="a", path="x")
    extended = dict(Artifact.model_fields)
    extended["future"] = object()
    monkeypatch.setattr(Artifact, "model_fields", extended)
    with pytest.raises(FingerprintError,
                       match="cannot encode new artifact fields; version bump required"):
        digest(base(artifacts=[artifact]))


def test_non_model_and_wrong_class_texts():
    run = Run.model_construct(id="r", conditions={"evaluation_split": "train"},
                              _fields_set={"id", "conditions"})
    with pytest.raises(FingerprintError,
                       match="cannot encode a non-model run_conditions value"):
        digest(base(runs=[run]))
    result = Result.model_construct(id="x", run_id="r", name="n",
                                    metric_definition={"definition_id": "d"},
                                    _fields_set={"id", "run_id", "name", "metric_definition"})
    with pytest.raises(FingerprintError,
                       match="cannot encode a non-model metric_definition value"):
        digest(base(results=[result]))
    with pytest.raises(FingerprintError,
                       match="cannot encode a artifact value of the wrong class"):
        digest(base(artifacts=[Run(id="r")]))


def test_manifest_subclass_is_refused_even_with_version_0_2():
    class Manifest04(Manifest):
        pass

    value = Manifest04.model_validate(
        {"schema_version": "0.2", "project": {"id": "p", "name": "P"}}
    )
    with pytest.raises(FingerprintError,
                       match="cannot encode a manifest value of the wrong class"):
        digest(value)


def test_container_shape_texts():
    value = base()
    value.__dict__["runs"] = ()
    with pytest.raises(FingerprintError,
                       match="cannot encode a manifest collection outside its recorded container shape"):
        digest(value)
    for tags in (5, {}, (1,)):
        project = Project.model_construct(id="p", name="P", tags=tags,
                                          _fields_set={"id", "name", "tags"})
        with pytest.raises(FingerprintError,
                           match="cannot encode a project collection outside its recorded container shape"):
            digest(base(project=project))
    project = Project.model_construct(id="p", name="P", tags=[1],
                                      _fields_set={"id", "name", "tags"})
    with pytest.raises(FingerprintError, match="requires string tags"):
        digest(base(project=project))


def test_stored_shape_fallback_texts():
    for artifact in (
        Artifact.model_construct(id="a", path="x", volatile=1,
                                 _fields_set={"id", "path", "volatile"}),
        Artifact.model_construct(id="a", path="x", size_bytes=True,
                                 _fields_set={"id", "path", "size_bytes"}),
        Artifact.model_construct(id="a", path="x", metadata=[],
                                 _fields_set={"id", "path", "metadata"}),
    ):
        with pytest.raises(FingerprintError,
                           match="field outside its recorded stored shape"):
            digest(base(artifacts=[artifact]))
    result = Result.model_construct(id="x", run_id="r", name="n",
                                    locator=JsonlLocator.model_construct(
                                        _fields_set=set()),
                                    _fields_set={"id", "run_id", "name", "locator"})
    with pytest.raises(FingerprintError,
                       match="field outside its recorded stored shape"):
        digest(base(results=[result]))


def test_specific_rule_beats_stored_shape():
    run = Run.model_construct(id=None, _fields_set={"id"})
    with pytest.raises(FingerprintError, match="requires a string id field"):
        digest(base(runs=[run]))
    artifact = Artifact.model_construct(id="a", path=None, _fields_set={"id", "path"})
    with pytest.raises(FingerprintError, match="field outside its recorded stored shape"):
        digest(base(artifacts=[artifact]))


@pytest.mark.parametrize("value,match", [
    (Run.model_construct(id="r", conditions=None, _fields_set={"id", "conditions"}),
     "explicit-null run conditions object"),
    (Run.model_construct(id="r", conditions=RunConditions.model_construct(
        _fields_set={"evaluation_dataset_artifact_id"},
        evaluation_dataset_artifact_id=None), _fields_set={"id", "conditions"}),
     "explicit-null condition selector"),
    (Run.model_construct(id="r", conditions=RunConditions.model_construct(
        _fields_set={"evaluation_protocol"},
        evaluation_protocol=EvaluationProtocol.model_construct(
            _fields_set={"protocol_id"}, protocol_id=None)),
        _fields_set={"id", "conditions"}),
     "explicit-null evaluation protocol member"),
    (Run.model_construct(id="r", conditions=RunConditions.model_construct(
        _fields_set={"evaluation_protocol"},
        evaluation_protocol=EvaluationProtocol.model_construct(
            _fields_set={"protocol_id", "version"}, protocol_id="p",
            version=None)), _fields_set={"id", "conditions"}),
     "explicit-null evaluation protocol member"),
])
def test_explicit_null_texts(value, match):
    with pytest.raises(FingerprintError, match=match):
        digest(base(runs=[value]))


def test_explicit_null_metric_member_text():
    for metric in (
        MetricDefinition.model_construct(
            _fields_set={"definition_id", "higher_is_better"},
            definition_id="d", higher_is_better=None),
        MetricDefinition.model_construct(
            _fields_set={"definition_id"}, definition_id=None),
        MetricDefinition.model_construct(
            _fields_set={"definition_id", "averaging"},
            definition_id="d", averaging=None),
        MetricDefinition.model_construct(
            _fields_set={"definition_id", "version"},
            definition_id="d", version=None),
    ):
        result = Result.model_construct(
            id="x", run_id="r", name="n", metric_definition=metric,
            _fields_set={"id", "run_id", "name", "metric_definition"})
        with pytest.raises(FingerprintError,
                           match="explicit-null metric definition member"):
            digest(base(results=[result]))


def test_missing_member_texts():
    conditions = RunConditions.model_construct(_fields_set=set())
    conditions.__dict__["evaluation_protocol"] = EvaluationProtocol.model_construct(
        _fields_set=set())
    with pytest.raises(FingerprintError,
                       match="refuses a missing evaluation_protocol member"):
        digest(base(runs=[Run.model_construct(
            id="r", conditions=conditions, _fields_set={"id", "conditions"})]))
    metric = MetricDefinition.model_construct(_fields_set=set())
    with pytest.raises(FingerprintError,
                       match="refuses a missing metric_definition member"):
        digest(base(results=[Result.model_construct(
            id="x", run_id="r", name="n", metric_definition=metric,
            _fields_set={"id", "run_id", "name", "metric_definition"})]))


def test_presence_without_stored_value_text():
    artifact = Artifact(id="a", path="x")
    del artifact.__dict__["path"]
    with pytest.raises(FingerprintError,
                       match="refuses artifact declared presence without a stored value"):
        digest(base(artifacts=[artifact]))


def test_stored_state_outside_presence_texts():
    conditions = RunConditions.model_construct(_fields_set=set())
    conditions.__dict__["evaluation_split"] = "train"
    run = Run.model_construct(id="r", conditions=conditions,
                              _fields_set={"id", "conditions"})
    with pytest.raises(FingerprintError,
                       match="refuses stored run_conditions state outside its presence set"):
        digest(base(runs=[run]))
    run = Run.model_construct(id="r", conditions=RunConditions(evaluation_split="train"))
    run.model_fields_set.discard("conditions")
    with pytest.raises(FingerprintError,
                       match="refuses stored run state outside its presence set"):
        digest(base(runs=[run]))


@pytest.mark.parametrize("factory,match", [
    (lambda: EvidenceReference.model_construct(id="c", claim="x", supports="r1",
                                               _fields_set={"id", "claim", "supports"}),
     "requires evidence stances as a list or tuple"),
    (lambda: EvidenceReference.model_construct(id="c", claim="x", supports=[1],
                                               _fields_set={"id", "claim", "supports"}),
     "requires string evidence entries"),
    (lambda: Project.model_construct(id="p", name="P", tags=[1],
                                     _fields_set={"id", "name", "tags"}),
     "requires string tags"),
    (lambda: Relationship.model_construct(source=1, target="r",
                                          type=RelationshipType.derived_from,
                                          _fields_set={"source", "target", "type"}),
     "requires string relationship source and target fields"),
    (lambda: Relationship.model_construct(source="r", target="r",
                                          type=RelationshipType.derived_from, note=1,
                                          _fields_set={"source", "target", "type", "note"}),
     "requires a string or null relationship note"),
    (lambda: Relationship.model_construct(source="r", target="r", type="supports",
                                          _fields_set={"source", "target", "type"}),
     "requires a relationship type member"),
])
def test_specific_container_and_member_texts(factory, match):
    value = factory()
    if isinstance(value, EvidenceReference):
        record = base(evidence=[value])
    elif isinstance(value, Project):
        record = base(project=value)
    else:
        record = base(relationships=[value])
    with pytest.raises(FingerprintError, match=match):
        digest(record)


def test_unknown_relationship_type_and_unsupported_value_texts(monkeypatch):
    relationship = Relationship(source="r", target="r",
                                type=RelationshipType.derived_from)
    monkeypatch.setattr(v2, "_REL_TYPES", frozenset({"supports"}))
    with pytest.raises(FingerprintError,
                       match="does not know this relationship type; version bump required"):
        digest(base(relationships=[relationship]))
    result = Result.model_construct(id="x", run_id="r", name="n", value={"a": 1},
                                    _fields_set={"id", "run_id", "name", "value"})
    with pytest.raises(FingerprintError, match="cannot encode a value of this type"):
        digest(base(results=[result]))


def test_non_string_mapping_key_text():
    project = Project.model_construct(id="p", name="P", metadata={1: 2},
                                      _fields_set={"id", "name", "metadata"})
    with pytest.raises(FingerprintError, match="requires string mapping keys"):
        digest(base(project=project))


def test_duplicate_id_texts_and_later_kind():
    with pytest.raises(FingerprintError,
                       match="duplicate object id in artifact; refusing ambiguous v2 fingerprint"):
        digest(base(runs=[Run(id="r")], artifacts=[Artifact(id="r", path="x")]))
    with pytest.raises(FingerprintError,
                       match="duplicate object id in run; refusing ambiguous v2 explanation"):
        explain_manifest_difference(
            base(runs=[Run(id="r"), Run(id="r")]),
            base(runs=[Run(id="r")]),
        )


def test_mixed_format_explanation_text_and_order():
    one = Manifest.model_validate({"schema_version": "0.1",
                                   "project": {"id": "p", "name": "P"}})
    two = Manifest.model_validate({"schema_version": "0.2",
                                   "project": {"id": "p", "name": "P"}})
    with pytest.raises(FingerprintError,
                       match="fingerprint explanation requires the same semantic format"):
        explain_manifest_difference(one, two)
    with pytest.raises(FingerprintError,
                       match="fingerprint explanation requires the same semantic format"):
        explain_manifest_difference(two, one)


def test_explanation_unsupported_version_comes_before_projection():
    v2_record = base(runs=[Run(id="r")])
    old = Manifest.model_validate({"schema_version": "0.3",
                                   "project": {"id": "p", "name": "P"}})
    with pytest.raises(FingerprintError,
                       match="fingerprint v1 explanation only accepts schema 0.1"):
        explain_manifest_difference(v2_record, old)
    with pytest.raises(FingerprintError,
                       match="fingerprint v1 explanation only accepts schema 0.1"):
        explain_manifest_difference(old, v2_record)


def test_explanation_deleted_version_precedes_format_comparison():
    deleted = base()
    del deleted.__dict__["schema_version"]
    with pytest.raises(FingerprintError,
                       match="fingerprint requires a manifest schema_version string"):
        explain_manifest_difference(deleted, base())
    with pytest.raises(FingerprintError,
                       match="fingerprint requires a manifest schema_version string"):
        explain_manifest_difference(base(), deleted)


def test_final_canonicalization_failure_text(monkeypatch):
    def broken(*args, **kwargs):
        raise TypeError("deliberate")

    monkeypatch.setattr(v2.hashlib, "sha256", broken)
    with pytest.raises(FingerprintError,
                       match="cannot canonically fingerprint this recorded manifest"):
        digest(base())


# --- explanation ------------------------------------------------------------


def test_v2_explanation_reports_outer_field_names_only():
    before = base(
        runs=[Run(id="r", conditions=RunConditions(evaluation_split="train"))],
        artifacts=[Artifact(id="a", path="x", dataset_id="old")],
        results=[Result(id="m", run_id="r", name="m", value=1,
                        metric_definition=MetricDefinition(definition_id="old"))],
    )
    after = base(
        runs=[Run(id="r", conditions=RunConditions(evaluation_split="test"))],
        artifacts=[Artifact(id="a", path="x", dataset_id="new")],
        results=[Result(id="m", run_id="r", name="m", value=1,
                        metric_definition=MetricDefinition(definition_id="new"))],
    )
    report = explain_manifest_difference(before, after)
    fields = {row["id"]: row["changed_fields"] for row in report["objects"]}
    assert fields == {"r": ["conditions"], "a": ["dataset_id"], "m": ["metric_definition"]}
    assert report["semantic_format"] == "recorded-manifest-v2"
    assert "evaluation_split" not in json.dumps(report)
    assert "definition_id" not in json.dumps(report)


def test_v2_explanation_parity_and_empty_sentence():
    one = base(runs=[Run(id="r", params={"x": 1})])
    two = base(runs=[Run(id="r", params={"x": 2})])
    identical = base(runs=[Run(id="r", params={"x": 1})])
    changed = explain_manifest_difference(one, two)
    empty = explain_manifest_difference(one, identical)
    assert bool(changed["summary"]["object_changes"]) is True
    assert empty["summary"]["object_changes"] == 0
    assert format_fingerprint_explanation(empty).splitlines()[-1] == "No recorded v2 changes."


def test_v2_redaction_keeps_none_and_empty_distinct_and_sorts_after():
    before = base(runs=[Run(id="r")])
    after = base(
        runs=[Run(id="r")],
        relationships=[
            Relationship(source="r", target="r", type=RelationshipType.derived_from,
                         note="secret"),
            Relationship(source="r", target="r", type=RelationshipType.derived_from,
                         note=""),
            Relationship(source="r", target="r", type=RelationshipType.derived_from,
                         note=None),
        ],
    )
    report = explain_manifest_difference(before, after)
    redacted = redact_fingerprint_explanation(report)
    notes = [row["note"] for row in redacted["relationships"]]
    assert notes == [None, "", "<redacted>"]
    assert redacted["relationships"][2]["note_redacted"] is True
    assert redacted["semantic_format"] == "recorded-manifest-v2"
    raw = redact_fingerprint_explanation(report, show_notes=True)
    assert sorted(row["note"] for row in raw["relationships"]
                  if row["note"] is not None) == ["", "secret"]


# --- CLI --------------------------------------------------------------------


def write(tmp_path, name, document):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "runevidence.json").write_text(
        dump_manifest(Manifest.model_validate(document)), encoding="utf-8",
        newline="\n",
    )
    return str(folder)


def call(argv, capsys):
    code = main(argv)
    captured = capsys.readouterr()
    assert captured.err == ""
    return code, captured.out


def v2_document(**changes):
    document = {
        "schema_version": "0.2",
        "project": {"id": "p", "name": "P"},
        "runs": [{"id": "r", "conditions": {"evaluation_split": "train"}}],
    }
    document.update(changes)
    return document


V2_RESULT_NOTE = (
    "SHA-256 of normalized recorded manifest assertions under the frozen v2 "
    "schema-0.2 projection only, not a digest of the source JSON file or any "
    "artifact contents. The v2 projection admits no additive future field; a "
    "model addition requires a fingerprint format bump. A digest does not "
    "assert that the manifest can be re-saved. Identical fingerprints are not "
    "scientific reproducibility or file-integrity proof. No files besides the "
    "manifest were read, and no data was modified. Run 'runevidence validate' "
    "separately before trusting evidence."
)
V2_COMPARE_NOTE = (
    "Equality of recorded manifest assertions under the same fingerprint v2 "
    "format only. No artifact contents were checked, and this is not "
    "scientific validation. Run 'runevidence validate' separately."
)


def test_fingerprint_cli_accepts_0_2_and_expect(tmp_path, capsys):
    folder = write(tmp_path, "exp", v2_document())
    code, output = call(["fingerprint", folder, "--json"], capsys)
    assert code == 0
    payload = json.loads(output)
    assert payload["fingerprint"]["semantic_format"] == "recorded-manifest-v2"
    assert payload["note"] == V2_RESULT_NOTE
    digest = payload["fingerprint"]["digest"]
    code, output = call(
        ["fingerprint", folder, "--expect", digest, "--json"], capsys
    )
    assert code == 0
    assert json.loads(output)["verification"]["matched"] is True


def test_fingerprint_help_drops_v1_from_expect():
    import argparse

    from runevidence.cli import build_parser

    parser = build_parser()
    sub = next(action for action in parser._actions
               if isinstance(action, argparse._SubParsersAction))
    help_text = next(action.help for action in sub.choices["fingerprint"]._actions
                     if "--expect" in action.option_strings)
    assert "v1" not in help_text
    assert "64-hex recorded fingerprint" in help_text


def test_fingerprint_compare_cli_accepts_0_2_and_reports_outer_changes(tmp_path, capsys):
    before = write(tmp_path, "before", v2_document())
    after = write(tmp_path, "after", v2_document(
        runs=[{"id": "r", "conditions": {"evaluation_split": "test"}}]
    ))
    code, output = call(
        ["fingerprint-compare", before, after, "--explain", "--json"], capsys
    )
    assert code == 1
    payload = json.loads(output)
    assert payload["comparison"]["matched"] is False
    assert payload["comparison"]["note"].startswith(V2_COMPARE_NOTE)
    assert payload["explanation"]["objects"][0]["changed_fields"] == ["conditions"]
    assert payload["explanation"]["semantic_format"] == "recorded-manifest-v2"
    code, output = call(
        ["fingerprint-compare", before, before, "--explain", "--json"], capsys
    )
    assert code == 0
    assert json.loads(output)["explanation"]["summary"]["object_changes"] == 0


def test_fingerprint_compare_mixed_0_1_and_0_2_is_refused(tmp_path, capsys):
    one = write(tmp_path, "one", {"project": {"id": "p", "name": "P"}})
    two = write(tmp_path, "two", v2_document())
    for before, after in ((one, two), (two, one)):
        code, output = call(
            ["fingerprint-compare", before, after, "--json"], capsys
        )
        assert code == 2
        assert json.loads(output)["error"] == (
            "fingerprint algorithms or semantic formats differ"
        )


def test_fingerprint_compare_keeps_0_3_refusal(tmp_path, capsys):
    one = write(tmp_path, "one", v2_document())
    old = write(tmp_path, "old", {"schema_version": "0.3",
                                  "project": {"id": "p", "name": "P"}})
    code, output = call(["fingerprint-compare", one, old, "--json"], capsys)
    assert code == 2
    assert json.loads(output)["error"] == (
        "fingerprint v1 only accepts manifest schema 0.1; explicit version decision required"
    )


def test_fingerprint_compare_operand_refusal_precedes_the_other(tmp_path, capsys):
    duplicated = write(tmp_path, "dup", v2_document(
        runs=[{"id": "r"}, {"id": "r"}]
    ))
    old = write(tmp_path, "old", {"schema_version": "0.3",
                                  "project": {"id": "p", "name": "P"}})
    code, output = call(["fingerprint-compare", duplicated, old, "--json"], capsys)
    assert code == 2
    assert "duplicate object id in run" in json.loads(output)["error"]
    code, output = call(["fingerprint-compare", old, duplicated, "--json"], capsys)
    assert code == 2
    assert "schema 0.1" in json.loads(output)["error"]


def test_v2_fingerprint_reads_no_files_or_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("fingerprint attempted file or network I/O")

    monkeypatch.setattr("builtins.open", refuse)
    monkeypatch.setattr("pathlib.Path.read_bytes", refuse)
    monkeypatch.setattr("pathlib.Path.stat", refuse)
    monkeypatch.setattr("pathlib.Path.exists", refuse)
    record = base(
        artifacts=[Artifact(id="a", path="missing.bin", sha256="ab" * 32)],
        evidence=[EvidenceReference(id="c", claim="x", supports=["a"])],
    )
    assert len(digest(record)) == 64


def test_explain_cap_precedence_is_format_first(monkeypatch):
    class Counter:
        calls = 0

        def __init__(self, size):
            Counter.calls += 1
            self.label = f"cap-{Counter.calls}"

        def visit(self, count=1):
            raise FingerprintError(f"fingerprint v2 refuses more than {self.label}")

        def charge(self, count):
            return None

        @staticmethod
        def depth(level):
            return None

    monkeypatch.setattr(v2, "_Budget", Counter)
    old = Manifest.model_validate({"schema_version": "0.3",
                                   "project": {"id": "p", "name": "P"}})
    first = base(runs=[Run(id="r")])
    second = base(runs=[Run(id="s")])
    for left, right in ((first, old), (old, first)):
        with pytest.raises(FingerprintError,
                           match="fingerprint v1 explanation only accepts schema 0.1"):
            explain_manifest_difference(left, right)
    Counter.calls = 0
    with pytest.raises(FingerprintError, match="cap-1"):
        explain_manifest_difference(first, second)


def test_cli_compare_fingerprints_before_it_compares_formats(monkeypatch, tmp_path, capsys):
    class Tiny:
        def __init__(self, size):
            pass

        def visit(self, count=1):
            raise FingerprintError("fingerprint v2 refuses more than 1 projection visits")

        def charge(self, count):
            return None

        @staticmethod
        def depth(level):
            return None

    monkeypatch.setattr(v2, "_Budget", Tiny)
    one = write(tmp_path, "one", v2_document())
    old = write(tmp_path, "old", {"schema_version": "0.3",
                                  "project": {"id": "p", "name": "P"}})
    code, output = call(["fingerprint-compare", one, old, "--json"], capsys)
    assert code == 2
    assert json.loads(output)["error"] == (
        "fingerprint v2 refuses more than 1 projection visits"
    )
    # The other operand order reaches the 0.3 refusal before any 0.2 work.
    code, output = call(["fingerprint-compare", old, one, "--json"], capsys)
    assert code == 2
    assert "schema 0.1" in json.loads(output)["error"]


def test_cli_parity_text_is_v2(monkeypatch, tmp_path, capsys):
    before = write(tmp_path, "before", v2_document())
    after = write(tmp_path, "after", v2_document(
        runs=[{"id": "r", "conditions": {"evaluation_split": "test"}}]
    ))

    def empty(*args, **kwargs):
        return {"semantic_format": "recorded-manifest-v2", "objects": [],
                "relationships": [], "summary": {
                    "object_changes": 0, "relationship_changes": 0,
                    "objects_added": 0, "objects_removed": 0,
                    "objects_retyped": 0, "objects_modified": 0,
                    "relationships_added": 0, "relationships_removed": 0,
                }}

    import runevidence.cli as cli
    monkeypatch.setattr(cli, "explain_manifest_difference", empty)
    code, output = call(
        ["fingerprint-compare", before, after, "--explain", "--json"], capsys
    )
    assert code == 2
    assert json.loads(output)["error"] == (
        "fingerprint v2 equality and its structural explanation disagree"
    )
