"""Unit tests for the pure rescan merge core (RFC 2.3, 4.1, 6.3, 7.2)."""

from __future__ import annotations

import json
import os

import pytest

from runevidence import rescan
from runevidence.manifest import dump_raw, validate_manifest
from runevidence.models import (
    Artifact,
    Manifest05,
    Manifest06,
    Project,
    Result05,
    Result06,
    Run,
    TensorboardLocator,
    TensorboardStringLocator,
)
from runevidence.rescan import (
    CITED_PRUNE,
    CONFLICT,
    CHANGED_DIGEST,
    DUPLICATE_KEY,
    DUPLICATE_PATH,
    ID_COLLISION,
    NONCANONICAL_PATH,
    TYPE_CONFLICT,
    UNSUPPORTED_ARTIFACT,
    MergePlan,
    PreflightFacts,
    RecordedState,
    RescanReport,
    ScanState,
    build_merge,
    canonical_relative_path,
    first_refusal,
    is_examined,
    observation_key,
    preflight_refusal,
    recorded_surface_refusal,
    recorded_spelling_refusal,
    surface_unsupported_reason,
)
from runevidence.tag_filter import TagFilter

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


# --- fixtures -------------------------------------------------------------


def make_run(run_id: str, name: str = "logs") -> dict:
    return {
        "id": run_id,
        "name": name,
        "started_at": None,
        "params": {},
        "metadata": {},
    }


def make_artifact(
    entry_id: str,
    path: str,
    *,
    sha256: str = SHA_A,
    size_bytes: int = 1,
    run_id: str | None = "tb-run-x",
    **extra,
) -> dict:
    entry = {
        "id": entry_id,
        "path": path,
        "sha256": sha256,
        "size_bytes": size_bytes,
        "kind": None,
        "run_id": run_id,
        "metadata": {},
    }
    entry.update(extra)
    return entry


def make_result(
    entry_id: str,
    artifact_id: str | None,
    tag: str = "loss",
    step: int = 1,
    *,
    value=1.0,
    run_id: str = "tb-run-x",
    occurrence: int = 0,
    name: str | None = None,
    locator=...,
    **extra,
) -> dict:
    entry = {
        "id": entry_id,
        "run_id": run_id,
        "name": name or f"{tag} @ {step}",
        "value": value,
        "artifact_id": artifact_id,
        "locator": (
            {
                "kind": "tensorboard",
                "tag": tag,
                "step": step,
                "occurrence": occurrence,
            }
            if locator is ...
            else locator
        ),
        "metadata": {},
    }
    entry.update(extra)
    return entry


def make_raw(
    *,
    schema: str = "0.5",
    project: dict | None = None,
    runs: list[dict] | None = None,
    artifacts: list[dict] | None = None,
    results: list[dict] | None = None,
    evidence: list[dict] | None = None,
    relationships: list[dict] | None = None,
) -> dict:
    return {
        "schema_version": schema,
        "project": project
        or {"id": "p", "name": "P", "description": None, "tags": [], "metadata": {}},
        "runs": list(runs or ()),
        "artifacts": list(artifacts or ()),
        "results": list(results or ()),
        "evidence": list(evidence or ()),
        "relationships": list(relationships or ()),
    }


def make_extraction(
    *,
    schema: str = "0.5",
    runs: list[Run] | None = None,
    artifacts: list[Artifact] | None = None,
    results: list | None = None,
):
    cls = Manifest06 if schema == "0.6" else Manifest05
    return cls(
        schema_version=schema,
        project=Project(id="p", name="P"),
        runs=list(runs or ()),
        artifacts=list(artifacts or ()),
        results=list(results or ()),
        evidence=[],
    )


def event_artifact(entry_id: str, path: str = "logs/e.tfevents.1", **kwargs) -> Artifact:
    return Artifact(
        id=entry_id,
        path=path,
        sha256=kwargs.pop("sha256", SHA_A),
        size_bytes=kwargs.pop("size_bytes", 1),
        run_id=kwargs.pop("run_id", "tb-run-x"),
    )


def scalar_result(
    entry_id: str,
    artifact_id: str,
    tag: str = "loss",
    step: int = 1,
    *,
    value=1.0,
    run_id: str = "tb-run-x",
    occurrence: int = 0,
) -> Result05:
    return Result05(
        id=entry_id,
        run_id=run_id,
        name=f"{tag} @ {step}",
        value=value,
        artifact_id=artifact_id,
        locator=TensorboardLocator(
            kind="tensorboard", tag=tag, step=step, occurrence=occurrence
        ),
    )


def string_result(
    entry_id: str,
    artifact_id: str,
    tag: str = "text",
    step: int = 1,
    *,
    value="hello",
    run_id: str = "tb-run-x",
) -> Result06:
    return Result06(
        id=entry_id,
        run_id=run_id,
        name=f"{tag} @ {step}",
        value=value,
        artifact_id=artifact_id,
        locator=TensorboardStringLocator(
            kind="tensorboard-string", tag=tag, step=step, occurrence=0
        ),
    )


def scan(
    files: tuple[str, ...] | list[str],
    recorded: dict[str, RecordedState | str],
    skipped: tuple[str, ...] | list[str] = (),
) -> ScanState:
    return ScanState(
        files=tuple(files),
        recorded={path: RecordedState(state) for path, state in recorded.items()},
        skipped=tuple(skipped),
    )


def merge(
    raw: dict,
    extraction,
    state: ScanState,
    *,
    enabled_kinds=rescan.TENSORBOARD_KINDS,
    **kwargs,
) -> MergePlan:
    return build_merge(
        raw,
        extraction,
        state,
        enabled_kinds=enabled_kinds,
        **kwargs,
    )


def assert_counts(report: RescanReport) -> None:
    for key in rescan.CLASS_KEYS:
        assert report.counts[key] == len(getattr(report, key)), key
    assert set(report.counts) == set(rescan.CLASS_KEYS)


def assert_document_valid(plan: MergePlan) -> None:
    validate_manifest(plan.document)


# --- path spelling --------------------------------------------------------


def test_rescan_key_strips_leading_dot_slash():
    assert rescan._rescan_key("./logs/x") == "logs/x"
    assert rescan._rescan_key("././logs/x") == "logs/x"
    assert rescan._rescan_key("logs/x") == "logs/x"


@pytest.mark.skipif(os.name == "nt", reason="POSIX name bytes")
def test_rescan_key_does_not_fold_backslash_on_posix():
    assert rescan._rescan_key("logs\\x") == "logs\\x"


def test_canonical_relative_path_accepts_plain_spellings():
    for path in (
        "a",
        "logs/x",
        "logs/events.out.tfevents.1",
        "run 1/notes.txt",
        "café/x",
        "a.b-c_d",
        "logs/a:b.txt",
    ):
        assert canonical_relative_path(path), path


def test_a_root_level_drive_shape_is_refused():
    assert not canonical_relative_path("a:b")
    assert not canonical_relative_path("Z:runs")


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/absolute",
        "C:/drive",
        "C:relative",
        "./leading",
        "back\\slash",
        "nul\x00byte",
        "a//b",
        "trailing/",
        "dot/./component",
        "dotdot/../component",
        ".",
        "..",
        "\ud800lone-surrogate",
    ],
)
def test_canonical_relative_path_rejects_refused_shapes(path):
    assert not canonical_relative_path(path)


def test_recorded_spelling_refusal():
    raw = make_raw(
        artifacts=[make_artifact("a", "./logs/x.tfevents.1")],
        runs=[make_run("tb-run-x")],
    )
    assert recorded_spelling_refusal(raw) == NONCANONICAL_PATH
    raw["artifacts"][0]["path"] = "logs/x.tfevents.1"
    assert recorded_spelling_refusal(raw) is None


def test_rescan_key_round_trip_is_part_of_the_predicate():
    assert canonical_relative_path("logs/x") is True
    assert rescan._rescan_key("logs/x") == "logs/x"


def test_drive_spelling_is_refused_on_posix_too():
    assert not canonical_relative_path("D:/runs/x")


# --- refusals -------------------------------------------------------------


def test_first_refusal_applies_7_2_stage_order():
    assert first_refusal([]) is None
    assert first_refusal([rescan.BUSY, rescan.MISSING_MANIFEST]) == rescan.BUSY
    assert first_refusal([rescan.MISSING_MANIFEST, rescan.LOAD_FAILED]) == (
        rescan.MISSING_MANIFEST
    )
    assert first_refusal([rescan.ADAPTER_UNKNOWN, rescan.SCHEMA_MISMATCH]) == (
        rescan.ADAPTER_UNKNOWN
    )
    assert first_refusal([rescan.SCHEMA_MISMATCH, rescan.ADAPTER_UNKNOWN]) == (
        rescan.ADAPTER_UNKNOWN
    )
    assert first_refusal([CONFLICT, CHANGED_DIGEST, TYPE_CONFLICT]) == TYPE_CONFLICT
    assert first_refusal([rescan.CAP, rescan.MERGED_INVALID]) == rescan.MERGED_INVALID


def test_first_refusal_rejects_an_unknown_code():
    with pytest.raises(ValueError):
        first_refusal(["NOT_A_CODE"])


def test_preflight_refusal_order():
    assert preflight_refusal(PreflightFacts()) is None
    assert preflight_refusal(PreflightFacts(schema_mismatch=True)) == (
        rescan.SCHEMA_MISMATCH
    )
    assert preflight_refusal(
        PreflightFacts(unsupported_surface=True, noncanonical_recorded=True)
    ) == UNSUPPORTED_ARTIFACT
    assert preflight_refusal(
        PreflightFacts(noncanonical_recorded=True, non_regular_recorded=True)
    ) == NONCANONICAL_PATH
    assert preflight_refusal(
        PreflightFacts(non_regular_recorded=True, recorded_lstat_failed=True)
    ) == UNSUPPORTED_ARTIFACT
    assert preflight_refusal(
        PreflightFacts(recorded_lstat_failed=True, invalid_tags=True)
    ) == rescan.EXTRACT_FAILED
    assert preflight_refusal(
        PreflightFacts(invalid_tags=True, already_capped=True)
    ) == rescan.INVALID_TAGS
    assert preflight_refusal(PreflightFacts(already_capped=True)) == (
        rescan.ALREADY_CAPPED
    )


def test_surface_unsupported_reason():
    plain = {"path": "logs/x", "artifact_type": "file", "volatile": False}
    assert surface_unsupported_reason(plain) is None

    assert surface_unsupported_reason({"path": "d", "artifact_type": "directory"}) == (
        "directory"
    )
    assert surface_unsupported_reason({"path": "x", "volatile": True}) == "volatile"
    assert surface_unsupported_reason({"path": "runevidence.json"}) == "own-file"
    assert surface_unsupported_reason(
        {"path": "custom.json"}, own_reals={"/tmp/run/runevidence.json"},
        recorded_real="/tmp/run/runevidence.json",
    ) == "own-file"
    assert surface_unsupported_reason({"path": "x", "volatile": False}) is None


def test_recorded_surface_refusal():
    raw = make_raw(
        artifacts=[
            make_artifact("a", "runevidence.json"),
        ]
    )
    assert recorded_surface_refusal(raw) == UNSUPPORTED_ARTIFACT
    raw = make_raw(artifacts=[make_artifact("a", "logs/x.tfevents.1")])
    assert recorded_surface_refusal(raw) is None
    raw = make_raw(
        artifacts=[make_artifact("a", "custom.json", artifact_type="directory")]
    )
    assert recorded_surface_refusal(raw) == UNSUPPORTED_ARTIFACT


# --- examined predicate ---------------------------------------------------


def test_is_examined_accepts_a_parsed_selected_event_observation():
    locator = TensorboardLocator(
        kind="tensorboard", tag="loss", step=1, occurrence=0
    )
    assert is_examined(
        locator,
        artifact_path="logs/e.tfevents.1",
        event_paths={"logs/e.tfevents.1"},
        enabled_kinds={"tensorboard"},
        tag_filter=None,
    )


def test_is_examined_rejects_a_non_event_artifact():
    locator = TensorboardLocator(
        kind="tensorboard", tag="loss", step=1, occurrence=0
    )
    assert not is_examined(
        locator,
        artifact_path="notes.txt",
        event_paths={"logs/e.tfevents.1"},
        enabled_kinds={"tensorboard"},
        tag_filter=None,
    )


def test_is_examined_rejects_a_disabled_kind():
    locator = TensorboardStringLocator(
        kind="tensorboard-string", tag="text", step=1, occurrence=0
    )
    assert not is_examined(
        locator,
        artifact_path="logs/e.tfevents.1",
        event_paths={"logs/e.tfevents.1"},
        enabled_kinds={"tensorboard"},
        tag_filter=None,
    )


def test_is_examined_rejects_an_unselected_tag():
    locator = TensorboardLocator(
        kind="tensorboard", tag="loss", step=1, occurrence=0
    )
    assert not is_examined(
        locator,
        artifact_path="logs/e.tfevents.1",
        event_paths={"logs/e.tfevents.1"},
        enabled_kinds={"tensorboard"},
        tag_filter=TagFilter(["acc*"]),
    )


def test_observation_key_uses_the_recorded_spelling():
    locator = {"kind": "tensorboard", "tag": "loss", "step": 2, "occurrence": 1}
    assert observation_key("./logs/x", locator) == (
        "logs/x",
        "tensorboard",
        "loss",
        2,
        1,
        0,
    )


# --- artifact decision tree ----------------------------------------------


def test_unchanged_artifact_and_result_leave_the_document_byte_identical():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x")],
    )
    extraction = make_extraction(
        runs=[Run(id="tb-run-x", name="logs")],
        artifacts=[event_artifact("tb-art-x")],
        results=[scalar_result("tb-res-x", "tb-art-x")],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert plan.report.counts["unchanged"] == 2
    assert dump_raw(plan.document) == dump_raw(raw)
    assert_counts(plan.report)


def test_all_examined_results_allow_a_digest_refresh():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x")],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x", sha256=SHA_B, size_bytes=2)],
        results=[scalar_result("tb-res-x", "tb-art-x")],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert plan.report.counts["unchanged"] == 2
    assert plan.document["artifacts"][0]["sha256"] == SHA_B
    assert plan.document["artifacts"][0]["size_bytes"] == 2
    assert plan.report.bytes_updated == [
        {
            "kind": "artifact",
            "id": "tb-art-x",
            "sha256": [SHA_A, SHA_B],
            "size_bytes": [1, 2],
        }
    ]
    assert_counts(plan.report)


def test_digest_refresh_with_no_results():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x", sha256=SHA_B, size_bytes=2)],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert plan.report.counts["unchanged"] == 1
    assert len(plan.report.bytes_updated) == 1


def test_not_found_artifact_orphans_its_results():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x")],
    )
    plan = merge(
        raw,
        make_extraction(),
        scan([], {"logs/e.tfevents.1": "missing"}),
    )
    assert plan.refusal is None
    assert plan.report.not_found == [{"kind": "artifact", "id": "tb-art-x"}]
    assert plan.report.orphaned == [{"kind": "result", "id": "tb-res-x"}]
    assert dump_raw(plan.document) == dump_raw(raw)


def test_changed_type_conflict_preserves_the_result():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x")],
    )
    plan = merge(
        raw,
        make_extraction(),
        scan([], {"logs/e.tfevents.1": "non-regular"}),
    )
    assert plan.refusal == TYPE_CONFLICT
    assert plan.report.changed_type_conflict == [
        {"kind": "artifact", "id": "tb-art-x"}
    ]
    assert plan.report.authored_preserved == [
        {"kind": "result", "id": "tb-res-x", "reason": "type-conflict"}
    ]
    assert dump_raw(plan.document) == dump_raw(raw)
    assert_counts(plan.report)


def test_excluded_recorded_file_is_authored_preserved():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x")],
    )
    plan = merge(
        raw,
        make_extraction(),
        scan([], {"logs/e.tfevents.1": "excluded"}),
    )
    assert plan.refusal is None
    assert plan.report.authored_preserved == [
        {"kind": "artifact", "id": "tb-art-x", "reason": "excluded-path"},
        {"kind": "result", "id": "tb-res-x", "reason": "excluded-path"},
    ]
    assert dump_raw(plan.document) == dump_raw(raw)


def test_added_event_artifact_and_observation_keep_the_adapter_ids():
    raw = make_raw(runs=[make_run("tb-run-x")])
    extraction = make_extraction(
        runs=[Run(id="tb-run-x", name="logs")],
        artifacts=[event_artifact("tb-art-new", "logs/e2.tfevents.2")],
        results=[
            scalar_result("tb-res-new", "tb-art-new", tag="acc", value=0.9)
        ],
    )
    plan = merge(
        raw,
        extraction,
        scan(
            ["logs/e2.tfevents.2"],
            {"logs/e2.tfevents.2": "discovered"},
        ),
    )
    assert plan.refusal is None
    assert plan.report.added == [
        {"kind": "artifact", "id": "tb-art-new", "path": "logs/e2.tfevents.2"},
        {"kind": "result", "id": "tb-res-new", "name": "acc @ 1"},
    ]
    assert plan.document["artifacts"][-1]["id"] == "tb-art-new"
    assert plan.document["results"][-1]["id"] == "tb-res-new"
    assert plan.document["results"][-1]["artifact_id"] == "tb-art-new"
    assert plan.document["results"][-1]["run_id"] == "tb-run-x"
    assert_counts(plan.report)
    assert_document_valid(plan)


def test_added_non_event_artifact_takes_a_slug():
    raw = make_raw()
    extraction = make_extraction(
        artifacts=[
            Artifact(id="adapter-id", path="notes.txt", sha256=SHA_C, size_bytes=3)
        ]
    )
    plan = merge(
        raw,
        extraction,
        scan(["notes.txt"], {"notes.txt": "discovered"}),
    )
    assert plan.refusal is None
    assert plan.document["artifacts"][0]["id"] == "notes.txt"
    assert plan.report.added == [
        {"kind": "artifact", "id": "notes.txt", "path": "notes.txt"}
    ]


def test_digest_conflict_with_an_unexamined_result():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", locator="/eval/accuracy")],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x", sha256=SHA_B, size_bytes=2)],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal == CHANGED_DIGEST
    assert plan.report.changed_digest_conflict == [
        {
            "kind": "artifact",
            "id": "tb-art-x",
            "outside": ["tb-res-x"],
            "accepted": False,
        }
    ]
    assert plan.document["artifacts"][0]["sha256"] == SHA_A
    assert plan.report.bytes_updated == []
    assert_counts(plan.report)


def test_accept_digest_writes_the_unverified_bytes():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", locator="/eval/accuracy")],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x", sha256=SHA_B, size_bytes=2)],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
        accept_digest=True,
    )
    assert plan.refusal is None
    assert plan.report.changed_digest_conflict[0]["accepted"] is True
    assert plan.document["artifacts"][0]["sha256"] == SHA_B
    assert plan.report.bytes_updated[0]["sha256"] == [SHA_A, SHA_B]
    assert plan.report.counts["unchanged"] == 0


# --- result decision tree -------------------------------------------------


def test_out_of_scope_tag_is_preserved():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", tag="loss")],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x")],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
        tag_filter=TagFilter(["acc*"]),
    )
    assert plan.refusal is None
    assert plan.report.out_of_scope == [
        {"kind": "result", "id": "tb-res-x", "reason": "tag-not-selected"}
    ]
    assert dump_raw(plan.document) == dump_raw(raw)


def test_out_of_scope_kind_is_preserved():
    raw = make_raw(
        schema="0.6",
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[
            make_result(
                "tb-res-text",
                "tb-art-x",
                tag="text",
                locator={
                    "kind": "tensorboard-string",
                    "tag": "text",
                    "step": 1,
                    "occurrence": 0,
                },
                value="hello",
            )
        ],
    )
    extraction = make_extraction(schema="0.6", artifacts=[event_artifact("tb-art-x")])
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
        enabled_kinds={"tensorboard"},
    )
    assert plan.refusal is None
    assert plan.report.out_of_scope == [
        {"kind": "result", "id": "tb-res-text", "reason": "kind-not-enabled"}
    ]


def test_result_on_a_non_event_file_is_authored_preserved():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[
            make_artifact("tb-art-x", "logs/e.tfevents.1"),
            make_artifact("notes", "notes.txt", run_id=None),
        ],
        results=[make_result("tb-res-notes", "notes", tag="acc")],
    )
    extraction = make_extraction(
        artifacts=[
            event_artifact("tb-art-x"),
            Artifact(id="notes", path="notes.txt", sha256=SHA_A, size_bytes=1),
        ]
    )
    plan = merge(
        raw,
        extraction,
        scan(
            ["logs/e.tfevents.1", "notes.txt"],
            {"logs/e.tfevents.1": "discovered", "notes.txt": "discovered"},
        ),
    )
    assert plan.refusal is None
    assert plan.report.authored_preserved == [
        {"kind": "result", "id": "tb-res-notes", "reason": "not-event-file"}
    ]


def test_authored_locator_shapes_are_preserved():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[
            make_artifact("tb-art-x", "logs/e.tfevents.1"),
            make_artifact("csvin", "in.csv", run_id=None),
        ],
        results=[
            make_result("tb-res-none", "tb-art-x", locator=None),
            make_result("tb-res-string", "tb-art-x", locator="/eval/x"),
            make_result(
                "tb-res-foreign",
                "tb-art-x",
                locator={"kind": "jsonl", "line": 1, "pointer": ""},
            ),
            make_result("tb-res-unknown", "missing-artifact"),
            {
                "id": "tb-res-no-artifact",
                "run_id": "tb-run-x",
                "name": "aggregate",
                "value": 0.5,
                "metadata": {},
            },
        ],
    )
    extraction = make_extraction(
        artifacts=[
            event_artifact("tb-art-x"),
            Artifact(id="csvin", path="in.csv", sha256=SHA_A, size_bytes=1),
        ]
    )
    plan = merge(
        raw,
        extraction,
        scan(
            ["logs/e.tfevents.1", "in.csv"],
            {"logs/e.tfevents.1": "discovered", "in.csv": "discovered"},
        ),
    )
    assert plan.refusal is None
    reasons = {
        entry["id"]: entry["reason"] for entry in plan.report.authored_preserved
    }
    assert reasons == {
        "tb-res-none": "no-locator",
        "tb-res-string": "locator-string",
        "tb-res-foreign": "foreign-locator",
        "tb-res-unknown": "unknown-artifact",
        "tb-res-no-artifact": "no-artifact",
    }


def test_foreign_locators_with_distinct_fields_are_not_duplicate_keys():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[
            make_artifact("tb-art-x", "logs/e.tfevents.1"),
            make_artifact("in", "in.csv", run_id=None),
        ],
        results=[
            make_result(
                "tb-res-1",
                "in",
                locator={"kind": "csv-cell", "row": 1, "column": 2, "header": "acc"},
            ),
            make_result(
                "tb-res-2",
                "in",
                locator={"kind": "csv-cell", "row": 2, "column": 2, "header": "acc"},
            ),
        ],
    )
    extraction = make_extraction(
        artifacts=[
            event_artifact("tb-art-x"),
            Artifact(id="in", path="in.csv", sha256=SHA_A, size_bytes=1),
        ]
    )
    plan = merge(
        raw,
        extraction,
        scan(
            ["logs/e.tfevents.1", "in.csv"],
            {"logs/e.tfevents.1": "discovered", "in.csv": "discovered"},
        ),
    )
    assert plan.refusal is None
    assert len(plan.report.authored_preserved) == 2


def test_changed_value_refuses_without_accept_values():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", value=0.5)],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x")],
        results=[scalar_result("tb-res-x", "tb-art-x", value=0.42)],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal == CONFLICT
    assert plan.report.changed_conflict == [
        {
            "kind": "result",
            "id": "tb-res-x",
            "recorded": 0.5,
            "observed": 0.42,
            "accepted": False,
        }
    ]
    assert plan.document["results"][0]["value"] == 0.5
    assert plan.report.accepted_values == []


def test_accept_values_writes_the_observed_value():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", value=0.5)],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x")],
        results=[scalar_result("tb-res-x", "tb-art-x", value=0.42)],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
        accept_values=True,
    )
    assert plan.refusal is None
    assert plan.report.changed_conflict[0]["accepted"] is True
    assert plan.document["results"][0]["value"] == 0.42
    assert plan.report.accepted_values == [
        {
            "kind": "result",
            "id": "tb-res-x",
            "recorded": 0.5,
            "observed": 0.42,
        }
    ]
    assert plan.report.counts["unchanged"] == 1  # the artifact only


def test_integer_and_float_values_differ():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", value=5)],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x")],
        results=[scalar_result("tb-res-x", "tb-art-x", value=5.0)],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal == CONFLICT
    assert plan.report.changed_conflict[0]["recorded"] == 5


def test_nan_matches_nan_and_encodes_as_a_string():
    nan = float("nan")
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", value=nan)],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x")],
        results=[scalar_result("tb-res-x", "tb-art-x", value=nan)],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert plan.report.counts["changed_conflict"] == 0
    json.dumps(plan.report.to_json(), allow_nan=False)


def test_non_finite_observed_values_encode_as_strings():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", value=0.5)],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x")],
        results=[scalar_result("tb-res-x", "tb-art-x", value=float("inf"))],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal == CONFLICT
    payload = plan.report.to_json()
    assert payload["changed_conflict"][0]["observed"] == "Infinity"
    json.dumps(payload, allow_nan=False)


def test_stale_result_is_kept_by_default():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", tag="gone")],
    )
    extraction = make_extraction(artifacts=[event_artifact("tb-art-x")])
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert plan.report.stale == [
        {"kind": "result", "id": "tb-res-x", "cited_by": [], "pruned": False}
    ]
    assert plan.document["results"][0]["id"] == "tb-res-x"
    assert plan.report.pruned == []


def test_uncited_stale_result_is_pruned():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", tag="gone")],
    )
    extraction = make_extraction(artifacts=[event_artifact("tb-art-x")])
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
        prune_stale=True,
    )
    assert plan.refusal is None
    assert plan.report.stale == [
        {"kind": "result", "id": "tb-res-x", "cited_by": [], "pruned": True}
    ]
    assert plan.report.pruned == [{"kind": "result", "id": "tb-res-x"}]
    assert plan.document["results"] == []
    assert plan.report.counts["stale"] == 1


def test_cited_stale_result_is_kept_and_reported():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", tag="gone")],
        evidence=[
            {
                "id": "claim-baseline",
                "claim": "baseline accuracy",
                "supports": ["tb-res-x"],
            }
        ],
    )
    extraction = make_extraction(artifacts=[event_artifact("tb-art-x")])
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert plan.report.refused_cited == [
        {"kind": "result", "id": "tb-res-x", "cited_by": ["claim-baseline"]}
    ]
    assert plan.report.claims_at_risk == ["claim-baseline"]
    assert plan.document["results"][0]["id"] == "tb-res-x"


def test_prune_refuses_a_cited_stale_result():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", tag="gone")],
        evidence=[
            {
                "id": "claim-baseline",
                "claim": "baseline accuracy",
                "supports": ["tb-res-x"],
            }
        ],
    )
    extraction = make_extraction(artifacts=[event_artifact("tb-art-x")])
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
        prune_stale=True,
    )
    assert plan.refusal == CITED_PRUNE
    assert plan.report.pruned == []
    assert plan.report.stale[0]["pruned"] is False
    assert plan.report.refused_cited[0]["cited_by"] == ["claim-baseline"]
    assert plan.document["results"][0]["id"] == "tb-res-x"


def test_a_relationship_citation_is_reported_by_index():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", tag="gone")],
        relationships=[
            {"source": "tb-res-x", "target": "tb-art-x", "type": "reported_in"}
        ],
    )
    extraction = make_extraction(artifacts=[event_artifact("tb-art-x")])
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
        prune_stale=True,
    )
    assert plan.refusal == CITED_PRUNE
    assert plan.report.stale[0]["cited_by"] == ["relationship:0"]


def test_new_observation_is_appended_with_a_matched_artifact_id():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x", step=1, value=1.0)],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x")],
        results=[
            scalar_result("tb-res-x", "tb-art-x", step=1, value=1.0),
            scalar_result("tb-res-new", "tb-art-x", step=2, value=2.0),
        ],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert plan.report.added == [
        {"kind": "result", "id": "tb-res-new", "name": "loss @ 2"}
    ]
    appended = plan.document["results"][-1]
    assert appended["artifact_id"] == "tb-art-x"
    assert appended["run_id"] == "tb-run-x"
    assert appended["value"] == 2.0


# --- identity and reservation --------------------------------------------


def test_foo_tilde_takes_foo_2_when_foo_is_held():
    raw = make_raw(artifacts=[make_artifact("foo", "foo")])
    extraction = make_extraction(
        artifacts=[
            Artifact(id="foo", path="foo", sha256=SHA_A, size_bytes=1),
            Artifact(id="adapter", path="foo~", sha256=SHA_B, size_bytes=2),
        ]
    )
    plan = merge(
        raw,
        extraction,
        scan(["foo", "foo~"], {"foo": "discovered"}),
    )
    assert plan.refusal is None
    added = {
        entry["path"]: entry["id"] for entry in plan.report.added if entry["kind"] == "artifact"
    }
    assert added == {"foo~": "foo-2"}


def test_foo_tilde_takes_foo_3_when_foo_2_is_also_held():
    raw = make_raw(
        artifacts=[
            make_artifact("foo", "foo"),
            make_artifact("foo-2", "foo-2"),
        ]
    )
    extraction = make_extraction(
        artifacts=[
            Artifact(id="foo", path="foo", sha256=SHA_A, size_bytes=1),
            Artifact(id="foo-2", path="foo-2", sha256=SHA_A, size_bytes=1),
            Artifact(id="adapter", path="foo~", sha256=SHA_B, size_bytes=2),
        ]
    )
    plan = merge(
        raw,
        extraction,
        scan(["foo", "foo-2", "foo~"], {"foo": "discovered", "foo-2": "discovered"}),
    )
    assert plan.refusal is None
    added = {
        entry["path"]: entry["id"] for entry in plan.report.added if entry["kind"] == "artifact"
    }
    assert added == {"foo~": "foo-3"}


def test_a_not_found_id_still_holds_its_slug():
    raw = make_raw(artifacts=[make_artifact("foo", "foo")])
    extraction = make_extraction(
        artifacts=[Artifact(id="adapter", path="foo~", sha256=SHA_B, size_bytes=2)]
    )
    plan = merge(
        raw,
        extraction,
        scan(["foo~"], {"foo": "missing"}),
    )
    assert plan.refusal is None
    assert plan.report.not_found == [{"kind": "artifact", "id": "foo"}]
    added = {
        entry["path"]: entry["id"] for entry in plan.report.added if entry["kind"] == "artifact"
    }
    assert added == {"foo~": "foo-2"}


def test_three_slug_candidates_allocate_in_sorted_order():
    raw = make_raw(artifacts=[make_artifact("notes.txt", "notes.txt", run_id=None)])
    extraction = make_extraction(
        artifacts=[
            Artifact(id="notes.txt", path="notes.txt", sha256=SHA_A, size_bytes=1),
            Artifact(id="a", path="logs notes.txt", sha256=SHA_B, size_bytes=2),
            Artifact(id="b", path="logs-notes.txt", sha256=SHA_C, size_bytes=3),
            Artifact(id="c", path="logs/notes.txt", sha256=SHA_A, size_bytes=4),
        ]
    )
    files = ["logs notes.txt", "logs-notes.txt", "logs/notes.txt", "notes.txt"]
    plan = merge(
        raw,
        extraction,
        scan(files, {"notes.txt": "discovered"}),
    )
    assert plan.refusal is None
    added = {
        entry["path"]: entry["id"] for entry in plan.report.added if entry["kind"] == "artifact"
    }
    assert added == {
        "logs notes.txt": "logs-notes.txt",
        "logs-notes.txt": "logs-notes.txt-2",
        "logs/notes.txt": "logs-notes.txt-3",
    }


def test_a_matched_slug_holds_the_base_for_a_new_earlier_spelling():
    raw = make_raw(
        artifacts=[
            make_artifact("logs-notes.txt", "logs/notes.txt", run_id=None),
        ]
    )
    extraction = make_extraction(
        artifacts=[
            Artifact(
                id="logs-notes.txt",
                path="logs/notes.txt",
                sha256=SHA_A,
                size_bytes=1,
            ),
            Artifact(
                id="adapter", path="logs notes.txt", sha256=SHA_B, size_bytes=2
            ),
        ]
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs notes.txt", "logs/notes.txt"], {"logs/notes.txt": "discovered"}),
    )
    assert plan.refusal is None
    added = {
        entry["path"]: entry["id"] for entry in plan.report.added if entry["kind"] == "artifact"
    }
    assert added == {"logs notes.txt": "logs-notes.txt-2"}


def test_a_matched_custom_result_id_leaves_the_adapter_id_free():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[
            make_result("loss-custom", "tb-art-x", tag="loss", value=1.0)
        ],
    )
    extraction = make_extraction(
        artifacts=[
            event_artifact("tb-art-x"),
            Artifact(
                id="adapter-slug",
                path="tb-res-1f2e3d4c5b6a7089",
                sha256=SHA_C,
                size_bytes=3,
            ),
        ],
        results=[
            scalar_result(
                "tb-res-1f2e3d4c5b6a7089", "tb-art-x", tag="loss", value=1.0
            )
        ],
    )
    plan = merge(
        raw,
        extraction,
        scan(
            ["logs/e.tfevents.1", "tb-res-1f2e3d4c5b6a7089"],
            {"logs/e.tfevents.1": "discovered"},
        ),
    )
    assert plan.refusal is None
    added = {
        entry["path"]: entry["id"] for entry in plan.report.added if entry["kind"] == "artifact"
    }
    assert added == {"tb-res-1f2e3d4c5b6a7089": "tb-res-1f2e3d4c5b6a7089"}
    assert plan.document["results"][0]["id"] == "loss-custom"


def test_a_new_result_id_naming_an_existing_entry_refuses():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[
            make_artifact("tb-art-x", "logs/e.tfevents.1"),
            make_artifact("taken", "old.txt", run_id=None),
        ],
        results=[make_result("tb-res-old", "tb-art-x", step=1)],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x")],
        results=[
            scalar_result("tb-res-old", "tb-art-x", step=1),
            scalar_result("taken", "tb-art-x", step=2),
        ],
    )
    plan = merge(
        raw,
        extraction,
        scan(
            ["logs/e.tfevents.1"],
            {"logs/e.tfevents.1": "discovered", "old.txt": "missing"},
        ),
    )
    assert plan.refusal == ID_COLLISION
    assert plan.document["results"] == raw["results"]
    assert {"kind": "result", "id": "taken", "name": "loss @ 2"} in plan.report.added


def test_a_new_event_artifact_id_naming_an_existing_run_refuses():
    raw = make_raw(runs=[make_run("tb-run-x")])
    extraction = make_extraction(
        runs=[Run(id="tb-run-x", name="logs")],
        artifacts=[event_artifact("tb-run-x", "logs/e.tfevents.1")],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal == ID_COLLISION


# --- runs -----------------------------------------------------------------


def test_matched_artifact_without_a_run_records_the_adapter_run():
    raw = make_raw(
        artifacts=[
            make_artifact("tb-art-x", "logs/e.tfevents.1", run_id=None),
        ]
    )
    extraction = make_extraction(
        runs=[Run(id="tb-run-y", name="logs")],
        artifacts=[event_artifact("tb-art-x", run_id="tb-run-y")],
        results=[
            scalar_result("tb-res-new", "tb-art-x", step=5, value=1.0, run_id="tb-run-y")
        ],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert plan.report.added == [
        {"kind": "run", "id": "tb-run-y", "name": "logs"},
        {"kind": "result", "id": "tb-res-new", "name": "loss @ 5"},
    ]
    assert plan.document["runs"][-1]["id"] == "tb-run-y"
    assert plan.document["results"][-1]["run_id"] == "tb-run-y"
    assert plan.document["artifacts"][0]["run_id"] is None
    assert_document_valid(plan)


def test_matched_artifact_with_a_recorded_run_does_not_add_the_adapter_run():
    raw = make_raw(
        runs=[make_run("hand-run", name="logs")],
        artifacts=[
            make_artifact("tb-art-x", "logs/e.tfevents.1", run_id="hand-run"),
        ],
        results=[make_result("tb-res-old", "tb-art-x", step=1, run_id="hand-run")],
    )
    extraction = make_extraction(
        runs=[Run(id="tb-run-y", name="logs")],
        artifacts=[event_artifact("tb-art-x", run_id="tb-run-y")],
        results=[
            scalar_result("tb-res-old", "tb-art-x", step=1, run_id="tb-run-y"),
            scalar_result("tb-res-new", "tb-art-x", step=2, run_id="tb-run-y"),
        ],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert [entry["kind"] for entry in plan.report.added] == ["result"]
    assert plan.document["results"][-1]["run_id"] == "hand-run"
    assert [run["id"] for run in plan.document["runs"]] == ["hand-run"]
    assert plan.report.notes == []


def test_a_name_collision_with_a_kept_run_is_a_note():
    raw = make_raw(
        runs=[make_run("hand-run", name="logs")],
        artifacts=[
            make_artifact("tb-art-x", "logs/e.tfevents.1", run_id=None),
        ],
    )
    extraction = make_extraction(
        runs=[Run(id="tb-run-y", name="logs")],
        artifacts=[event_artifact("tb-art-x", run_id="tb-run-y")],
        results=[
            scalar_result("tb-res-new", "tb-art-x", step=2, run_id="tb-run-y")
        ],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert len(plan.report.notes) == 1
    assert "hand-run" in plan.report.notes[0]


# --- duplicates, case variants, skipped ----------------------------------


def test_duplicate_recorded_paths_refuse():
    raw = make_raw(
        artifacts=[
            make_artifact("a", "logs/e.tfevents.1"),
            make_artifact("b", "logs/e.tfevents.1"),
        ]
    )
    plan = merge(
        raw,
        make_extraction(),
        scan([], {"logs/e.tfevents.1": "missing"}),
    )
    assert plan.refusal == DUPLICATE_PATH


def test_duplicate_recorded_result_keys_refuse():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[
            make_result("tb-res-1", "tb-art-x", step=1),
            make_result("tb-res-2", "tb-art-x", step=1),
        ],
    )
    plan = merge(
        raw,
        make_extraction(),
        scan([], {"logs/e.tfevents.1": "missing"}),
    )
    assert plan.refusal == DUPLICATE_KEY


def test_type_conflict_precedes_duplicate_path():
    raw = make_raw(
        artifacts=[
            make_artifact("a", "logs/e.tfevents.1"),
            make_artifact("b", "logs/e.tfevents.1"),
        ]
    )
    plan = merge(
        raw,
        make_extraction(),
        scan([], {"logs/e.tfevents.1": "non-regular"}),
    )
    assert plan.refusal == TYPE_CONFLICT


def test_a_case_variant_is_not_a_match():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-upper", "logs/X.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-upper", tag="loss")],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-lower", "logs/x.tfevents.1")],
        results=[scalar_result("tb-res-new", "tb-art-lower", tag="loss")],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/x.tfevents.1"], {"logs/X.tfevents.1": "excluded"}),
    )
    assert plan.refusal is None
    assert plan.report.not_found == []
    assert plan.report.authored_preserved == [
        {"kind": "artifact", "id": "tb-art-upper", "reason": "excluded-path"},
        {"kind": "result", "id": "tb-res-x", "reason": "excluded-path"},
    ]
    added = {
        entry["path"]: entry["id"] for entry in plan.report.added if entry["kind"] == "artifact"
    }
    assert added == {"logs/x.tfevents.1": "tb-art-lower"}
    entries = {entry["id"]: entry for entry in plan.document["artifacts"]}
    assert entries["tb-art-upper"]["sha256"] == SHA_A
    assert entries["tb-art-lower"]["sha256"] == SHA_A
    assert plan.report.counts["added"] == 2


def test_skipped_paths_are_outside_the_ten_classes():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
    )
    extraction = make_extraction(artifacts=[event_artifact("tb-art-x")])
    plan = merge(
        raw,
        extraction,
        scan(
            ["logs/e.tfevents.1"],
            {"logs/e.tfevents.1": "discovered"},
            skipped=["logs/linked-events"],
        ),
    )
    assert plan.refusal is None
    assert plan.report.skipped == [
        {"path": "logs/linked-events", "reason": "not-a-regular-file"}
    ]
    assert plan.report.counts["skipped"] == 1
    assert "skipped" not in rescan.TEN_CLASSES
    for key in rescan.TEN_CLASSES:
        assert "logs/linked-events" not in json.dumps(getattr(plan.report, key))


# --- document preservation ------------------------------------------------


def test_authored_fields_and_key_order_survive_an_unchanged_merge():
    raw = {
        "schema_version": "0.5",
        "project": {
            "id": "p",
            "name": "P",
            "description": "kept",
            "tags": ["tag"],
            "metadata": {"owner": "me"},
        },
        "runs": [
            {
                "id": "tb-run-x",
                "name": "logs",
                "started_at": "2026-01-02T03:04:05Z",
                "params": {"lr": 0.1},
                "metadata": {"host": "box"},
                "conditions": {"evaluation_split": "test"},
            }
        ],
        "artifacts": [
            {
                "id": "tb-art-x",
                "path": "logs/e.tfevents.1",
                "sha256": SHA_A,
                "size_bytes": 1,
                "volatile": False,
                "kind": "log",
                "run_id": "tb-run-x",
                "metadata": {"note": "kept"},
                "dataset_id": "ds-1",
            }
        ],
        "results": [
            {
                "id": "tb-res-x",
                "run_id": "tb-run-x",
                "name": "loss @ 1",
                "value": 1.0,
                "artifact_id": "tb-art-x",
                "locator": {
                    "kind": "tensorboard",
                    "tag": "loss",
                    "step": 1,
                    "occurrence": 0,
                },
                "metadata": {"step": 1},
                "metric_definition": {"definition_id": "loss", "higher_is_better": False},
            }
        ],
        "evidence": [
            {
                "id": "claim-x",
                "claim": "loss is recorded",
                "supports": ["tb-res-x"],
                "source": "README.md#loss",
                "metadata": {},
            }
        ],
        "relationships": [
            {"source": "tb-art-x", "target": "tb-run-x", "type": "produced_by"}
        ],
    }
    validate_manifest(raw)
    extraction = make_extraction(
        runs=[Run(id="tb-run-x", name="logs")],
        artifacts=[event_artifact("tb-art-x")],
        results=[scalar_result("tb-res-x", "tb-art-x")],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal is None
    assert dump_raw(plan.document) == dump_raw(raw)


def test_the_input_raw_is_not_mutated():
    raw = make_raw(runs=[make_run("tb-run-x")])
    before = dump_raw(raw)
    extraction = make_extraction(
        runs=[Run(id="tb-run-x", name="logs")],
        artifacts=[event_artifact("tb-art-new", "logs/e2.tfevents.2")],
        results=[scalar_result("tb-res-new", "tb-art-new")],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e2.tfevents.2"], {"logs/e2.tfevents.2": "discovered"}),
    )
    assert dump_raw(raw) == before
    assert plan.document is not raw


def test_existing_top_level_and_entry_order_is_kept_when_appending():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
        results=[make_result("tb-res-x", "tb-art-x")],
    )
    extraction = make_extraction(
        runs=[Run(id="tb-run-x", name="logs")],
        artifacts=[event_artifact("tb-art-x")],
        results=[
            scalar_result("tb-res-x", "tb-art-x"),
            scalar_result("tb-res-new", "tb-art-x", step=2),
        ],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert list(plan.document) == list(raw)
    for key in ("project", "artifacts", "results"):
        if isinstance(raw[key], dict):
            assert list(plan.document[key]) == list(raw[key])
        else:
            assert list(plan.document[key][0]) == list(raw[key][0])


def test_a_missing_list_is_inserted_in_writer_order():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
    )
    del raw["results"]
    extraction = make_extraction(
        runs=[Run(id="tb-run-x", name="logs")],
        artifacts=[event_artifact("tb-art-x")],
        results=[scalar_result("tb-res-new", "tb-art-x")],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert list(plan.document) == [
        "schema_version",
        "project",
        "runs",
        "artifacts",
        "results",
        "evidence",
        "relationships",
    ]


# --- report ---------------------------------------------------------------


def rich_plan(
    *,
    accept_values: bool = False,
    prune_stale: bool = False,
    accept_digest: bool = False,
) -> MergePlan:
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[
            make_artifact("art-event", "logs/e.tfevents.1"),
            make_artifact("art-gone", "logs/gone.tfevents.1"),
            make_artifact("art-type", "logs/typed.tfevents.1"),
            make_artifact("art-excluded", "logs/excluded.tfevents.1"),
            make_artifact("art-conflict", "logs/conflict.tfevents.1"),
            make_artifact("notes", "notes.txt", run_id=None),
        ],
        results=[
            make_result("r-unchanged", "art-event", tag="acc", step=1, value=1.0),
            make_result("r-orphan", "art-gone", tag="loss", step=1),
            make_result("r-type", "art-type", tag="loss", step=1),
            make_result("r-excluded", "art-excluded", tag="loss", step=1),
            make_result("r-digest", "art-conflict", locator="/x"),
            make_result("r-stale", "art-event", tag="stale_tag", step=2),
            make_result("r-oos", "art-conflict", tag="other", step=3),
            make_result("r-changed", "art-event", tag="acc", step=4, value=0.5),
            make_result("r-notes", "notes", tag="acc", step=1),
            make_result("r-no-locator", "notes", locator=None),
        ],
    )
    extraction = make_extraction(
        runs=[Run(id="tb-run-x", name="logs")],
        artifacts=[
            event_artifact("art-event", sha256=SHA_B, size_bytes=2),
            event_artifact(
                "art-conflict",
                "logs/conflict.tfevents.1",
                sha256=SHA_B,
                size_bytes=2,
            ),
            Artifact(id="notes", path="notes.txt", sha256=SHA_A, size_bytes=1),
            Artifact(id="adapter-added", path="added.txt", sha256=SHA_C, size_bytes=3),
        ],
        results=[
            scalar_result("r-unchanged", "art-event", tag="acc", step=1, value=1.0),
            scalar_result("r-changed", "art-event", tag="acc", step=4, value=0.42),
            scalar_result("r-added", "art-event", tag="acc", step=5, value=2.0),
        ],
    )
    state = scan(
        [
            "added.txt",
            "logs/conflict.tfevents.1",
            "logs/e.tfevents.1",
            "notes.txt",
        ],
        {
            "logs/e.tfevents.1": "discovered",
            "logs/gone.tfevents.1": "missing",
            "logs/typed.tfevents.1": "non-regular",
            "logs/excluded.tfevents.1": "excluded",
            "logs/conflict.tfevents.1": "discovered",
            "notes.txt": "discovered",
        },
        skipped=["logs/linked-events"],
    )
    return merge(
        raw,
        extraction,
        state,
        tag_filter=TagFilter(["acc", "stale_tag"]),
        accept_values=accept_values,
        prune_stale=prune_stale,
        accept_digest=accept_digest,
    )


def test_report_counts_equal_array_lengths():
    plan = rich_plan()
    report = plan.report
    assert_counts(report)
    assert report.counts == {
        "added": 2,
        "unchanged": 3,
        "changed_conflict": 1,
        "changed_digest_conflict": 1,
        "changed_type_conflict": 1,
        "stale": 1,
        "out_of_scope": 1,
        "orphaned": 1,
        "authored_preserved": 6,
        "not_found": 1,
        "skipped": 1,
    }
    assert plan.refusal == TYPE_CONFLICT


def test_ten_classes_exclude_skipped_and_metrics_are_outside_counts():
    report = rich_plan().report
    assert len(rescan.TEN_CLASSES) == 10
    assert "skipped" not in rescan.TEN_CLASSES
    assert "metrics" not in report.counts
    payload = report.to_json()
    assert set(payload["counts"]) == set(rescan.CLASS_KEYS)
    assert payload["metrics"] == {
        "bytes_updated": report.bytes_updated,
        "accepted_values": report.accepted_values,
    }
    assert "metrics" not in payload["counts"]
    assert payload["counts"]["skipped"] == len(payload["skipped"])


def test_report_arrays_name_kind_and_id():
    report = rich_plan().report
    for key in rescan.TEN_CLASSES:
        for entry in getattr(report, key):
            assert "kind" in entry and "id" in entry, (key, entry)
    for entry in rescan.CLASS_KEYS:
        assert isinstance(report.counts[entry], int)


def test_subset_arrays_repeat_stale_ids():
    plan = rich_plan()
    stale_ids = {entry["id"] for entry in plan.report.stale}
    assert {entry["id"] for entry in plan.report.pruned} <= stale_ids
    assert {entry["id"] for entry in plan.report.refused_cited} <= stale_ids


def test_counts_text_uses_6_3_labels_and_plurals():
    report = RescanReport(
        counts={
            "added": 0,
            "unchanged": 337,
            "changed_conflict": 0,
            "changed_digest_conflict": 0,
            "changed_type_conflict": 0,
            "stale": 1,
            "out_of_scope": 1,
            "orphaned": 1,
            "authored_preserved": 1,
            "not_found": 1,
            "skipped": 1,
        },
        stale=[{"kind": "result", "id": "r", "cited_by": [], "pruned": False}],
    )
    assert report.counts_text() == (
        "0 added, 337 unchanged, 0 changed, 0 digest conflicts, 0 type conflicts, "
        "1 stale (0 pruned, 0 cited), 1 out of scope, 1 orphaned, "
        "1 authored-preserved, 1 not found, 1 skipped"
    )


def test_accept_values_report_keeps_the_conflict_class():
    plan = rich_plan(accept_values=True)
    assert plan.report.changed_conflict[0]["accepted"] is True
    assert plan.report.counts["changed_conflict"] == 1
    assert len(plan.report.accepted_values) == 1
    assert plan.document["results"][7]["value"] == 0.42


def test_rich_plan_digest_conflict_lists_every_uncompared_result():
    plan = rich_plan()
    assert plan.report.changed_digest_conflict == [
        {
            "kind": "artifact",
            "id": "art-conflict",
            "outside": ["r-digest", "r-oos"],
            "accepted": False,
        }
    ]
    assert plan.report.bytes_updated == [
        {
            "kind": "artifact",
            "id": "art-event",
            "sha256": [SHA_A, SHA_B],
            "size_bytes": [1, 2],
        }
    ]


def test_rich_plan_document_is_valid():
    plan = rich_plan()
    assert_document_valid(plan)


def test_rich_plan_accepts_both_opt_ins():
    plan = rich_plan(accept_values=True, prune_stale=True, accept_digest=True)
    assert plan.report.changed_conflict[0]["accepted"] is True
    assert plan.report.changed_digest_conflict[0]["accepted"] is True
    assert len(plan.report.accepted_values) == 1
    assert len(plan.report.bytes_updated) == 2
    assert plan.report.counts["unchanged"] == 3
    assert_document_valid(plan)


# --- inconsistent inputs --------------------------------------------------


def test_a_missing_recorded_state_refuses():
    raw = make_raw(
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
    )
    with pytest.raises(rescan.RescanRefused) as caught:
        merge(raw, make_extraction(), scan([], {}))
    assert caught.value.code == rescan.EXTRACT_FAILED


def test_a_discovered_recorded_path_missing_from_extraction_refuses():
    raw = make_raw(
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
    )
    with pytest.raises(rescan.RescanRefused) as caught:
        merge(
            raw,
            make_extraction(),
            scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
        )
    assert caught.value.code == rescan.EXTRACT_FAILED


def test_an_extracted_path_outside_the_discovery_set_refuses():
    raw = make_raw()
    extraction = make_extraction(artifacts=[event_artifact("tb-art-x")])
    with pytest.raises(rescan.RescanRefused) as caught:
        merge(raw, extraction, scan([], {}))
    assert caught.value.code == rescan.EXTRACT_FAILED


def test_a_noncanonical_recorded_path_is_refused_by_the_core():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("a", "./logs/e.tfevents.1")],
    )
    with pytest.raises(rescan.RescanRefused) as caught:
        merge(raw, make_extraction(), scan([], {}))
    assert caught.value.code == NONCANONICAL_PATH


def test_a_noncanonical_discovered_path_is_refused_by_the_core():
    raw = make_raw()
    extraction = make_extraction(
        artifacts=[Artifact(id="a", path="./logs/x", sha256=SHA_A, size_bytes=1)]
    )
    with pytest.raises(rescan.RescanRefused) as caught:
        merge(raw, extraction, scan(["./logs/x"], {}))
    assert caught.value.code == NONCANONICAL_PATH


def test_duplicate_extracted_paths_refuse():
    raw = make_raw()
    extraction = make_extraction(
        artifacts=[
            Artifact(id="a", path="logs/x", sha256=SHA_A, size_bytes=1),
            Artifact(id="b", path="logs/x", sha256=SHA_B, size_bytes=2),
        ]
    )
    plan = merge(raw, extraction, scan(["logs/x"], {}))
    assert plan.refusal == DUPLICATE_PATH


def test_duplicate_extracted_observation_keys_refuse():
    raw = make_raw(
        runs=[make_run("tb-run-x")],
        artifacts=[make_artifact("tb-art-x", "logs/e.tfevents.1")],
    )
    extraction = make_extraction(
        artifacts=[event_artifact("tb-art-x")],
        results=[
            scalar_result("tb-res-1", "tb-art-x", step=1),
            scalar_result("tb-res-2", "tb-art-x", step=1),
        ],
    )
    plan = merge(
        raw,
        extraction,
        scan(["logs/e.tfevents.1"], {"logs/e.tfevents.1": "discovered"}),
    )
    assert plan.refusal == DUPLICATE_KEY
