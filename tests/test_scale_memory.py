"""Scale and memory measurement vectors (Linux, opt-in via ``-m scale``).

Each vector runs one fresh child built by :mod:`scale_harness`. The parent
writes the fixture and ``spec.json`` first, then launches with an absolute
prepare deadline. The child prepares, resets ``/proc/self/clear_refs``, runs
exactly one operation and reports post-reset ``VmHWM`` values.

The default suite excludes every node here through the ``scale`` marker. The
advisory CI job runs ``python -m pytest -m scale -q`` with
``RUNEVIDENCE_SCALE_REQUIRED=1`` so an unavailable ``/proc`` fails instead of
skipping.
"""

from __future__ import annotations

import inspect
import json
import os
import platform
import time
from pathlib import Path

import pytest

import scale_harness as harness
import scale_vectors as vectors
from scale_vectors import scale_fixtures  # noqa: F401 - pytest fixture

pytestmark = [
    pytest.mark.scale,
    pytest.mark.skipif(platform.system() != "Linux", reason=harness.LINUX_ONLY_REASON),
]

PEAK_BUDGET_MB = 300.0
RATIO_BUDGET = 2.5


def _child(
    spec_path: Path,
    prepare_deadline: float,
    operation_deadline_s: float,
    *,
    fixed_timeout_s: float | None = None,
    allow_failure: bool = False,
) -> dict:
    try:
        return harness.run_child(
            spec_path,
            prepare_deadline,
            operation_deadline_s,
            fixed_timeout_s=fixed_timeout_s,
        )
    except harness.ScaleUnavailable as exc:
        if os.environ.get(harness.REQUIRED_ENV) == "1":
            pytest.fail(
                f"scale measurement unavailable under {harness.REQUIRED_ENV}=1: {exc}"
            )
        pytest.skip(f"scale measurement unavailable: {exc}")
    except (harness.ScaleFailure, harness.PrepareDeadlineExceeded) as exc:
        # Only a caller that explicitly accepts the pre-declared OOM residual
        # sees a ScaleFailure; a deadline stays a failed row either way.
        if allow_failure and isinstance(exc, harness.ScaleFailure):
            raise
        pytest.fail(str(exc))


def _measure(
    fixtures: vectors.ScaleFixtures,
    name: str,
    root: Path,
    *,
    vector: str,
    prepare_budget_s: float,
    operation_deadline_s: float,
    extra: dict | None = None,
    fixed_timeout_s: float | None = None,
    allow_failure: bool = False,
) -> dict:
    prepare_deadline = time.monotonic() + prepare_budget_s
    spec = {
        "vector": vector,
        "root": str(root),
        "operation_deadline_s": operation_deadline_s,
    }
    spec.update(extra or {})
    spec_path = fixtures.write_spec(name, spec)
    return _child(
        spec_path,
        prepare_deadline,
        operation_deadline_s,
        fixed_timeout_s=fixed_timeout_s,
        allow_failure=allow_failure,
    )


def _assert_report(report: dict, *, wall_s: float | None, input_mb: float | None) -> None:
    assert harness.REPORT_KEYS <= set(report), sorted(report)
    assert report["outcome"] == "ok", report
    assert report["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, report
    assert report["delta_mb"] >= harness.DELTA_FLOOR_MB, report
    assert report["delta_mb"] <= PEAK_BUDGET_MB, report
    assert report["peak_kb"] >= report["baseline_kb"] - harness.RESET_TOLERANCE_KB
    assert report["nproc"] >= 1
    assert report["mem_total_kb"] > 0
    if input_mb is not None:
        assert report["delta_mb"] <= RATIO_BUDGET * input_mb, report
    if wall_s is not None:
        assert report["seconds"] <= wall_s, report


# --- V1: combined worst case ----------------------------------------------


def test_v1_check(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v1-check",
        scale_fixtures.event_root("v1_check"),
        vector="v1_check",
        prepare_budget_s=180,
        operation_deadline_s=90,
    )
    _assert_report(report, wall_s=60, input_mb=128)
    facts = report["facts"]
    assert facts["findings"] == 0, facts
    assert facts["results"] == vectors.RESULT_COUNT


def test_v1_adapter(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v1-adapter",
        scale_fixtures.event_root("v1_adapter"),
        vector="v1_adapter",
        prepare_budget_s=180,
        operation_deadline_s=90,
    )
    _assert_report(report, wall_s=60, input_mb=128)
    facts = report["facts"]
    assert facts["results"] == vectors.RESULT_COUNT, facts
    assert facts["artifacts"] == 1
    assert facts["schema"] == "0.5"


# --- V2: exact file boundaries --------------------------------------------


def test_v2_tb_accept(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v2-tb-accept",
        scale_fixtures.event_root("v2_tb_accept"),
        vector="v2_tb_accept",
        prepare_budget_s=180,
        operation_deadline_s=90,
    )
    _assert_report(report, wall_s=60, input_mb=128)
    assert report["facts"]["findings"] == 0, report["facts"]


def test_v2_tb_refuse(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v2-tb-refuse",
        scale_fixtures.event_root("v2_tb_refuse"),
        vector="v2_tb_refuse",
        prepare_budget_s=180,
        operation_deadline_s=90,
    )
    _assert_report(report, wall_s=60, input_mb=None)
    facts = report["facts"]
    assert facts["codes"] == ["hash-mismatch", "locator-unreadable"], facts
    assert facts["messages"].count(
        "result 'r1' locator tensorboard:step=0,occurrence=0 was not read "
        "because the artifact exceeds 128 MiB in 'events.tfevents.probe'"
    ) == 1
    post = report["post"]
    assert post["state"] == "over-cap", post
    assert post["parts_state"] == "ok"
    assert post["data_is_none"] is True
    assert post["size"] == vectors.PLUS_ONE_EVENT_BYTES
    assert post["reader_digest"] == post["oracle_digest"]


def test_v2_csv_accept(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v2-csv-accept",
        scale_fixtures.csv_root("v2_csv_accept"),
        vector="v2_csv_accept",
        prepare_budget_s=120,
        operation_deadline_s=60,
    )
    _assert_report(report, wall_s=60, input_mb=50)
    assert report["facts"]["findings"] == 0, report["facts"]


def test_v2_csv_refuse(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v2-csv-refuse",
        scale_fixtures.csv_root("v2_csv_refuse"),
        vector="v2_csv_refuse",
        prepare_budget_s=120,
        operation_deadline_s=60,
    )
    _assert_report(report, wall_s=60, input_mb=None)
    facts = report["facts"]
    assert facts["codes"] == ["locator-unreadable"], facts
    assert len(facts["messages"]) == 1
    assert "exceeds 50 MiB" in facts["messages"][0]


# --- V3: workspace scale --------------------------------------------------


def _assert_workspace_members(facts: dict, expected: int) -> None:
    assert facts["members"] == expected, facts
    assert facts["errors"] == [], facts["errors"][:5]
    assert len(facts["run_ids"]) == expected
    for member_id, run_id in facts["run_ids"].items():
        assert run_id == f"run-{member_id}", (member_id, run_id)


def test_v3_load(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v3-load",
        scale_fixtures.workspace(vectors.CI_MEMBER_COUNT),
        vector="v3_load",
        prepare_budget_s=240,
        operation_deadline_s=240,
    )
    _assert_report(report, wall_s=240, input_mb=None)
    _assert_workspace_members(report["facts"], vectors.CI_MEMBER_COUNT)


def test_v3_members(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v3-members",
        scale_fixtures.workspace(vectors.CI_MEMBER_COUNT),
        vector="v3_members",
        prepare_budget_s=300,
        operation_deadline_s=60,
    )
    _assert_report(report, wall_s=60, input_mb=None)
    facts = report["facts"]
    _assert_workspace_members(facts, vectors.CI_MEMBER_COUNT)
    assert facts["reports"] == vectors.CI_MEMBER_COUNT
    assert facts["failed"] == []
    assert facts["findings"] == 0


def test_v3_doc_load(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v3-doc-load",
        scale_fixtures.document_workspace(),
        vector="v3_doc_load",
        prepare_budget_s=120,
        operation_deadline_s=60,
    )
    _assert_report(report, wall_s=60, input_mb=None)
    facts = report["facts"]
    assert facts["members"] == 1
    assert facts["claims"] == vectors.CLAIM_COUNT


def test_v3_claims(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v3-claims",
        scale_fixtures.document_workspace(),
        vector="v3_claims",
        prepare_budget_s=120,
        operation_deadline_s=60,
    )
    _assert_report(report, wall_s=60, input_mb=None)
    facts = report["facts"]
    assert facts["states"] == vectors.CLAIM_COUNT
    assert set(facts["labels"]) == {"uncited"}
    assert facts["members"] == 1


@pytest.mark.skipif(
    os.environ.get(harness.WORKSPACE_FULL_ENV) != "1",
    reason=f"set {harness.WORKSPACE_FULL_ENV}=1 to load 10,000 workspace members",
)
def test_v3_load_cap(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v3-load-cap",
        scale_fixtures.workspace(vectors.FULL_MEMBER_COUNT),
        vector="v3_load",
        prepare_budget_s=600,
        operation_deadline_s=2700,
    )
    _assert_report(report, wall_s=None, input_mb=None)
    _assert_workspace_members(report["facts"], vectors.FULL_MEMBER_COUNT)


# --- V4: tag inventory ----------------------------------------------------


def test_v4_tag_inventory(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "v4-tags",
        scale_fixtures.event_root("v4"),
        vector="v4_tags",
        prepare_budget_s=180,
        operation_deadline_s=90,
    )
    _assert_report(report, wall_s=60, input_mb=128)
    facts = report["facts"]
    assert facts["status"] == "ok", facts
    assert facts["event_files"] == 1
    assert len(facts["rows"]) == vectors.RESULT_COUNT
    expected = [[f"m{index:05d}", 1] for index in range(vectors.RESULT_COUNT)]
    assert sorted(facts["rows"]) == sorted(expected)


# --- discover: the nesting preflight rows ----------------------------------


DISCOVER_PEAK_MB = 300.0


def _assert_discover_report(report: dict, *, peak_mb: float | None = DISCOVER_PEAK_MB,
                            wall_s: float | None = None) -> None:
    """A discover row asserts the absolute post-reset peak, not a delta."""
    assert harness.REPORT_KEYS <= set(report), sorted(report)
    assert report["outcome"] == "ok", report
    assert report["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, report
    if peak_mb is not None:
        assert report["peak_kb"] / 1024.0 <= peak_mb, report
    # The report's own post-reset baseline is the absolute floor, not a
    # hard-coded F0 constant. It includes whatever the prepare phase retained.
    baseline_mb = report["baseline_kb"] / 1024.0
    assert baseline_mb >= 20.0, report
    assert report["peak_kb"] >= report["baseline_kb"] - harness.RESET_TOLERANCE_KB, report
    if wall_s is not None:
        assert report["seconds"] <= wall_s, report


def _discover_measure(scale_fixtures, name: str, root: Path, *, vector: str,
                      flow: str, operation_deadline_s: float,
                      capture: bool = False):
    return _measure(
        scale_fixtures,
        name,
        root,
        vector=vector,
        prepare_budget_s=600,
        operation_deadline_s=operation_deadline_s,
        extra={"discover_flow": flow, "capture": capture},
    )


def _measured_peak_mb(
    report: dict, facts: dict, *, prediction: str = "predicted_mb"
) -> float:
    """Record the measured peak against the row's prediction."""
    peak_mb = report["peak_kb"] / 1024.0
    assert peak_mb <= facts[prediction], (peak_mb, facts)
    print(
        f"discover peak {peak_mb:.2f} MiB vs {prediction} {facts[prediction]:.2f} MiB "
        f"(flow={facts.get('flow')}, P={facts.get('P')})"
    )
    return peak_mb


def _record_refused_peak(report: dict, facts: dict) -> float:
    """Record a refused row's peak without asserting the pre-refusal model.

    ``predicted_mb`` is the accepted-state prediction the refusal prevents, so
    comparing the measured peak with it cannot fail. The absolute cap check in
    ``_assert_discover_report`` is the real assertion here, and
    ``predicted_ref_mb`` is printed for context. The report's own baseline is
    the post-reset prepare-phase floor rather than the RFC's ``F0``, so the
    delta is not comparable to an absolute prediction either.
    """
    peak_mb = report["peak_kb"] / 1024.0
    print(
        f"discover refused peak {peak_mb:.2f} MiB vs accepted-state "
        f"predicted_mb {facts['predicted_mb']:.2f} MiB and post-refusal "
        f"predicted_ref_mb {facts['predicted_ref_mb']:.2f} MiB "
        f"(baseline {report['baseline_kb'] / 1024.0:.2f} MiB, "
        f"P={facts.get('P')})"
    )
    return peak_mb


def test_discover_boundary_json(scale_fixtures):
    root = scale_fixtures.discover_root(
        "discover-boundary-json", vectors.build_discover_boundary
    )
    report = _discover_measure(
        scale_fixtures,
        "discover-boundary-json",
        root,
        vector="discover_boundary",
        flow="json",
        operation_deadline_s=300,
        capture=True,
    )
    _assert_discover_report(report, peak_mb=200.0, wall_s=300)
    facts = report["facts"]
    peak_mb = _measured_peak_mb(report, facts)
    assert facts["flow"] == "json"
    assert facts["P"] == 7_045
    assert facts["predicted_mb"] <= 200.0, facts
    assert peak_mb < 200.0, report
    assert facts["exit_code"] == 2
    # The accepted row emits the nested block, not the refusal.
    assert facts["error_count"] == 7_045, facts
    assert all(
        error.startswith("nested manifest: ") for error in facts["errors"]
    ), facts["errors"][:3]
    assert vectors.NESTING_REFUSAL not in facts["errors"]
    assert facts["output_bytes"] > 0


def test_discover_boundary_init(scale_fixtures):
    root = scale_fixtures.discover_root(
        "discover-boundary-init", vectors.build_discover_boundary
    )
    report = _discover_measure(
        scale_fixtures,
        "discover-boundary-init",
        root,
        vector="discover_boundary",
        flow="init",
        operation_deadline_s=300,
        capture=True,
    )
    _assert_discover_report(report, peak_mb=200.0, wall_s=300)
    facts = report["facts"]
    peak_mb = _measured_peak_mb(report, facts)
    assert facts["flow"] == "init"
    assert facts["predicted_mb"] <= 200.0, facts
    assert peak_mb < 200.0, report
    assert facts["exit_code"] == 2
    message = facts["message"]
    assert message.count("nested manifest: ") == 7_045, message[:80]
    assert vectors.NESTING_REFUSAL not in message
    assert facts["output_bytes"] > 0


def test_discover_boundary_710_json_is_refused(scale_fixtures):
    root = scale_fixtures.discover_root(
        "discover-boundary-710", vectors.build_discover_boundary_refused
    )
    report = _discover_measure(
        scale_fixtures,
        "discover-boundary-710-json",
        root,
        vector="discover_boundary",
        flow="json",
        operation_deadline_s=300,
        capture=True,
    )
    _assert_discover_report(report, peak_mb=200.0, wall_s=300)
    facts = report["facts"]
    _record_refused_peak(report, facts)
    assert facts["P"] == 7_145
    assert facts["predicted_mb"] > 200.0, facts
    assert facts["predicted_ref_mb"] <= 200.0, facts
    assert facts["exit_code"] == 2
    assert facts["error_count"] == 1
    assert facts["errors"] == [vectors.NESTING_REFUSAL], facts["errors"][:3]


def test_discover_boundary_710_init_is_refused(scale_fixtures):
    root = scale_fixtures.discover_root(
        "discover-boundary-710", vectors.build_discover_boundary_refused
    )
    report = _discover_measure(
        scale_fixtures,
        "discover-boundary-710-init",
        root,
        vector="discover_boundary",
        flow="init",
        operation_deadline_s=300,
        capture=True,
    )
    _assert_discover_report(report, peak_mb=200.0, wall_s=300)
    facts = report["facts"]
    _record_refused_peak(report, facts)
    assert facts["P"] == 7_145
    assert facts["predicted_mb"] > 200.0, facts
    assert facts["predicted_ref_mb"] <= 200.0, facts
    assert facts["exit_code"] == 2
    assert facts["message"] == vectors.NESTING_REFUSAL


def test_discover_fan_refuses_before_emission(scale_fixtures):
    root = scale_fixtures.discover_root("discover-fan", vectors.build_discover_fan)
    report = _discover_measure(
        scale_fixtures,
        "discover-fan",
        root,
        vector="discover_fan",
        flow="json",
        operation_deadline_s=600,
        capture=True,
    )
    _assert_discover_report(report, wall_s=600)
    facts = report["facts"]
    assert facts["P"] == 627_984
    assert facts["predicted_mb"] > 200.0, facts
    assert facts["exit_code"] == 2
    _record_refused_peak(report, facts)
    # The refusal payload is the one fixed 51-byte string, so the capped run
    # never allocates the nested block it predicted.
    assert facts["error_count"] == 1, facts
    assert facts["errors"] == [vectors.NESTING_REFUSAL], facts
    assert len(vectors.NESTING_REFUSAL.encode("utf-8")) == 51
    assert len(facts["errors"][0].encode("utf-8")) == 51
    # The member list still dominates this payload (about 7.2 MiB); the nested
    # block it replaced was 272 MiB of JSON.
    assert facts["output_bytes"] < 16 * 1024 * 1024, facts


def test_discover_fan_reference_emitter(scale_fixtures):
    root = scale_fixtures.discover_root("discover-fan", vectors.build_discover_fan)
    report = _measure(
        scale_fixtures,
        "discover-fan-reference",
        root,
        vector="discover_fan_reference",
        prepare_budget_s=600,
        operation_deadline_s=600,
    )
    assert report["outcome"] == "ok", report
    facts = report["facts"]
    peak_mb = report["peak_kb"] / 1024.0
    assert facts["P"] == 627_984
    assert peak_mb <= facts["predicted_mb"], (peak_mb, facts)
    # The uncapped emitter is the reference the prediction must cover.
    assert peak_mb > 200.0, report


def test_discover_p65_refused_json(scale_fixtures):
    root = scale_fixtures.discover_root("discover-p65", vectors.build_discover_p65)
    report = _discover_measure(
        scale_fixtures,
        "discover-p65-json",
        root,
        vector="discover_boundary",
        flow="json",
        operation_deadline_s=600,
        capture=True,
    )
    _assert_discover_report(report, peak_mb=None, wall_s=600)
    facts = report["facts"]
    assert facts["P"] == 65
    assert facts["predicted_ref_mb"] > 200.0, facts
    # The local fixture's three-field error text predicts 529.32 MiB against
    # the RFC's 522.63. The 6.69 MiB gap is dependency text in the validation
    # error, not a model difference, so the tolerance stays 10 MiB.
    assert facts["predicted_ref_mb"] == pytest.approx(529.32, abs=10.0), facts
    assert facts["exit_code"] == 2
    _measured_peak_mb(report, facts, prediction="predicted_ref_mb")
    # The refused row carries the one refusal string, not the 65 nested pairs.
    assert facts["errors"][-1] == vectors.NESTING_REFUSAL, facts["errors"][-1]
    assert vectors.NESTING_REFUSAL in facts["errors"]
    assert not any(
        error.startswith("nested manifest: ") for error in facts["errors"]
    ), facts["errors"][:3]
    assert facts["error_count"] == 66, facts


def test_discover_p65_refused_init(scale_fixtures):
    root = scale_fixtures.discover_root("discover-p65", vectors.build_discover_p65)
    report = _discover_measure(
        scale_fixtures,
        "discover-p65-init",
        root,
        vector="discover_boundary",
        flow="init",
        operation_deadline_s=600,
        capture=True,
    )
    _assert_discover_report(report, peak_mb=None, wall_s=600)
    facts = report["facts"]
    assert facts["P"] == 65
    assert facts["predicted_ref_mb"] > 200.0, facts
    assert facts["exit_code"] == 2
    _measured_peak_mb(report, facts, prediction="predicted_ref_mb")
    message = facts["message"]
    assert message.endswith("; " + vectors.NESTING_REFUSAL), message[-80:]
    assert "nested manifest: " not in message


@pytest.mark.parametrize("size_mb", [160, 180])
def test_discover_last_manifest_release(scale_fixtures, size_mb):
    root = scale_fixtures.scratch_root(f"discover-last-{size_mb}")
    spec_path = scale_fixtures.write_spec(
        f"discover-last-{size_mb}",
        {
            "mode": "probe",
            "probe": "discover_last_manifest",
            "root": str(root),
            "source_bytes": size_mb * 1024 * 1024,
        },
    )
    report = _child(spec_path, time.monotonic() + 900, 0, fixed_timeout_s=900)
    assert report["outcome"] == "ok", report
    facts = report["facts"]
    assert facts["errors"] == 1, facts
    # The probe samples inside discover: the last LoadedManifest must already
    # be dead at the start of the duplicate pass, or the release was removed.
    assert facts["last_load_alive"] is False, facts
    assert facts["control_rss_kb"] > 150 * 1024, facts
    assert facts["released_rss_kb"] < 50 * 1024, facts
    assert facts["control_rss_kb"] - facts["released_rss_kb"] > 100 * 1024, facts


# --- the reset proof ------------------------------------------------------


def test_reset_proof(scale_fixtures):
    spec_path = scale_fixtures.write_spec(
        "reset-proof", {"mode": "probe", "probe": "reset_proof"}
    )
    report = _child(
        spec_path,
        time.monotonic() + 120,
        0,
        fixed_timeout_s=120,
    )
    assert report["outcome"] == "ok", report
    facts = report["facts"]
    assert facts["stale_gap_kb"] >= 60 * 1024, facts
    assert facts["rss_fall_kb"] >= 32 * 1024, facts
    assert facts["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, facts


# --- harness contract -----------------------------------------------------


def test_report_keys_and_seconds_exclude_prepare(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "contract-report",
        Path("."),
        vector="contract_sleep",
        prepare_budget_s=30,
        operation_deadline_s=30,
        extra={"prepare_seconds": 0.2},
    )
    _assert_report(report, wall_s=30, input_mb=None)
    assert report["prepare_seconds"] >= 0.2, report
    assert report["seconds"] < report["prepare_seconds"], report


def test_prepare_deadline_is_absolute_and_cannot_be_restarted(scale_fixtures):
    deadline = time.monotonic() + 0.8
    spec_path = scale_fixtures.write_spec(
        "contract-prepare-deadline",
        {
            "vector": "contract_sleep",
            "root": ".",
            "operation_deadline_s": 30,
            "prepare_seconds": 2.0,
        },
    )
    with pytest.raises(harness.ScaleFailure) as caught:
        harness.run_child(spec_path, deadline, 30)
    assert caught.value.payload["outcome"] == "prepare-deadline", caught.value.payload
    # The same absolute deadline cannot be restarted: the parent refuses to
    # launch rather than giving the child a fresh budget.
    with pytest.raises(harness.PrepareDeadlineExceeded):
        harness.run_child(spec_path, deadline, 30)
    assert "prepare_budget" not in harness.CHILD_SOURCE
    assert (
        harness.CHILD_SOURCE.count(
            "signal.setitimer(signal.ITIMER_REAL, remaining_prepare_s)"
        )
        == 1
    )


def test_operation_deadline_fires_on_its_own_phase(scale_fixtures):
    spec_path = scale_fixtures.write_spec(
        "contract-operation-deadline",
        {
            "vector": "contract_sleep",
            "root": ".",
            "operation_deadline_s": 0.3,
            "operation_seconds": 5.0,
        },
    )
    with pytest.raises(harness.ScaleFailure) as caught:
        harness.run_child(spec_path, time.monotonic() + 30, 0.3)
    assert caught.value.payload["outcome"] == "operation-deadline", caught.value.payload


def test_a_build_past_the_deadline_launches_nothing():
    deadline = time.monotonic() - 0.05
    with pytest.raises(harness.PrepareDeadlineExceeded):
        harness.run_child(Path("never-read.json"), deadline, 10)


def test_launch_timeout_shrinks_with_delay():
    first = harness.child_timeout(1000.0, 60, now=100.0)
    second = harness.child_timeout(1000.0, 60, now=105.0)
    assert first == 1000.0
    assert second == 995.0
    assert second < first


def test_the_reset_helper_is_the_one_every_vector_and_the_self_test_use():
    helper_source = inspect.getsource(harness.reset_peak)
    assert 'b"5\\n"' in helper_source
    assert "clear_refs" in helper_source
    assert "scale_harness.reset_peak()" in harness.CHILD_SOURCE
    assert "scale_harness.reset_peak()" in inspect.getsource(
        vectors._probe_reset_proof
    )
    assert "clear_refs" not in Path(vectors.__file__).read_text(encoding="utf-8")


# --- fingerprint 0.2 vectors -------------------------------------------------

FINGERPRINT_PEAK_MB = 2_500.0
EXPLAIN_PEAK_MB = 1_250.0


def _assert_bound_report(report: dict, *, peak_mb: float, wall_s: float) -> None:
    assert harness.REPORT_KEYS <= set(report), sorted(report)
    assert report["outcome"] == "ok", report
    assert report["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, report
    assert report["peak_kb"] <= peak_mb * 1024.0, report
    assert report["seconds"] <= wall_s, report
    assert report["nproc"] >= 1
    assert report["mem_total_kb"] > 0


def test_fingerprint_500k(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "fingerprint-500k",
        scale_fixtures.scratch_root("fingerprint-500k"),
        vector="fingerprint_500k",
        prepare_budget_s=300,
        operation_deadline_s=180,
        extra={"results": 500_000},
    )
    _assert_bound_report(report, peak_mb=FINGERPRINT_PEAK_MB, wall_s=180)
    facts = report["facts"]
    assert facts["semantic_format"] == "recorded-manifest-v2"
    assert facts["objects"] == 500_002
    assert len(facts["digest"]) == 64


def test_fingerprint_195k_compare(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "fingerprint-195k-compare",
        scale_fixtures.scratch_root("fingerprint-195k"),
        vector="fingerprint_195k_compare",
        prepare_budget_s=180,
        operation_deadline_s=120,
        extra={"results": 195_000},
    )
    _assert_bound_report(report, peak_mb=FINGERPRINT_PEAK_MB, wall_s=120)
    facts = report["facts"]
    assert facts["matched"] is True
    assert facts["before_digest"] == facts["after_digest"]
    assert facts["objects"] == 195_002


def test_fingerprint_depth_480(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "fingerprint-depth-480",
        scale_fixtures.scratch_root("fingerprint-depth"),
        vector="fingerprint_depth_480",
        prepare_budget_s=60,
        operation_deadline_s=30,
        extra={"depth": 480},
    )
    _assert_bound_report(report, peak_mb=FINGERPRINT_PEAK_MB, wall_s=30)
    assert len(report["facts"]["digest"]) == 64


def test_explain_100k(scale_fixtures):
    report = _measure(
        scale_fixtures,
        "explain-100k",
        scale_fixtures.scratch_root("explain-100k"),
        vector="explain_100k",
        prepare_budget_s=240,
        operation_deadline_s=180,
        extra={"results": 100_000},
    )
    _assert_bound_report(report, peak_mb=EXPLAIN_PEAK_MB, wall_s=180)
    facts = report["facts"]
    assert facts["semantic_format"] == "recorded-manifest-v2"
    assert facts["object_changes"] == 2
    assert facts["relationship_changes"] == 0


# --- declared-manifest load (docs/discover-declared-load-rfc.md) ------------
#
# Record-only rows: they assert the report shape, the outcome, the reset gap,
# the exit code and the row's own facts. They never call _assert_report and
# never read or compare PEAK_BUDGET_MB or RATIO_BUDGET. Every row is opt-in.

DECLARED_LOAD_ENV = "RUNEVIDENCE_SCALE_DECLARED_LOAD"
DECLARED_LOAD_REASON = (
    f"set {DECLARED_LOAD_ENV}=1 to run the declared-load scale rows"
)
declared_load = pytest.mark.skipif(
    os.environ.get(DECLARED_LOAD_ENV) != "1", reason=DECLARED_LOAD_REASON
)


def _declared_measure(
    scale_fixtures,
    name: str,
    root: Path,
    *,
    flow: str = "json",
    prepare_budget_s: float = 30,
    operation_deadline_s: float,
) -> dict:
    return _measure(
        scale_fixtures,
        name,
        root,
        vector="declared_discover",
        prepare_budget_s=prepare_budget_s,
        operation_deadline_s=operation_deadline_s,
        extra={"flow": flow},
    )


def _record_only(report: dict, *, exit_code: int = 0) -> dict:
    assert harness.REPORT_KEYS <= set(report), sorted(report)
    assert report["outcome"] == "ok", report
    assert report["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, report
    assert report["peak_kb"] >= report["baseline_kb"] - harness.RESET_TOLERANCE_KB, report
    facts = report["facts"]
    assert facts["exit_code"] == exit_code, facts
    print(
        f"declared-load {facts.get('flow', facts.get('stage'))}: "
        f"baseline {report['baseline_kb']} KiB, peak {report['peak_kb']} KiB, "
        f"delta {report['delta_mb']:.3f} MiB, {report['seconds']:.1f} s, "
        f"source {report.get('source_root') or 'head'}"
        + (
            f", reads {facts['read_member_manifest']}, "
            f"loads {facts['load_manifest']}, resolves {facts['resolve_members']}"
            if "read_member_manifest" in facts
            else ""
        )
    )
    return facts


@pytest.mark.parametrize(
    ("members", "deadline"),
    [(2_000, 240), (4_000, 480), (10_000, 900)],
    ids=["2000", "4000", "10000"],
)
@declared_load
def test_declared_row_a(scale_fixtures, members, deadline):
    root = scale_fixtures.discover_root(
        f"declared-row-a-{members}",
        lambda path, count=members: vectors.build_declared_row_a(path, count),
    )
    report = _declared_measure(
        scale_fixtures,
        f"declared-row-a-{members}",
        root,
        operation_deadline_s=deadline,
    )
    facts = _record_only(report)
    assert facts["members"] == members
    assert report["seconds"] <= deadline, report


@declared_load
@pytest.mark.parametrize(
    ("name", "builder", "expected"),
    [
        ("wide150", vectors.build_declared_wide150, vectors.WIDE150_DOCUMENT_BYTES),
        ("cjk50", vectors.build_declared_cjk50, vectors.CJK50_DOCUMENT_BYTES),
        ("d100w2", vectors.build_declared_d100w2, vectors.D100W2_DOCUMENT_BYTES),
        ("d100w15", vectors.build_declared_d100w15, vectors.D100W15_DOCUMENT_BYTES),
    ],
    ids=["wide150", "cjk50", "d100w2", "d100w15"],
)
def test_declared_attribution_controls(scale_fixtures, name, builder, expected):
    root = scale_fixtures.discover_root(f"declared-{name}", builder)
    assert (root / vectors.WORKSPACE_FILENAME).stat().st_size == expected
    report = _declared_measure(
        scale_fixtures, f"declared-{name}", root, operation_deadline_s=60
    )
    facts = _record_only(report)
    assert facts["members"] == vectors.DECLARED_WIDTH_MEMBERS
    assert report["seconds"] <= 60, report


@declared_load
@pytest.mark.parametrize(
    ("name", "builder"),
    [
        ("heavy", vectors.build_declared_heavy),
        ("heavy-padded", vectors.build_declared_heavy_padded),
    ],
    ids=["heavy", "heavy-padded"],
)
def test_declared_heavy(scale_fixtures, name, builder):
    root = scale_fixtures.discover_root(f"declared-{name}", builder)
    report = _declared_measure(
        scale_fixtures, f"declared-{name}", root, operation_deadline_s=120
    )
    facts = _record_only(report)
    assert facts["members"] == vectors.HEAVY_MEMBERS
    assert report["seconds"] <= 120, report


# --- db-check and db-export declared load (docs/db-check-export-load-rfc.md) --
#
# Six opt-in record-only rows: three fixtures across two routes. The cache for
# a db-check row is built in the parent, from the core, before the child
# starts. These rows assert the report shape, the reset gap, the exit code and
# the row's own facts; they never read PEAK_BUDGET_MB or RATIO_BUDGET.

DECLARED_DB_FIXTURES = (
    ("heavy", vectors.build_declared_heavy),
    ("heavy-padded", vectors.build_declared_heavy_padded),
    ("small", vectors.build_declared_small),
)


def _record_only_db(report: dict, *, route: str) -> dict:
    assert harness.REPORT_KEYS <= set(report), sorted(report)
    assert report["outcome"] == "ok", report
    assert report["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, report
    assert report["peak_kb"] >= report["baseline_kb"] - harness.RESET_TOLERANCE_KB, report
    facts = report["facts"]
    assert facts["route"] == route, facts
    assert facts["exit_code"] == 0, facts
    assert facts["read_member_manifest"] == 0, facts
    assert facts["parse_manifest_source"] == 0, facts
    assert facts["output_bytes"] > 0, facts
    assert facts["source_root"], facts
    print(
        f"declared-db {route} {facts.get('cache_sha256', '')[:12]}: "
        f"baseline {report['baseline_kb']} KiB, peak {report['peak_kb']} KiB, "
        f"delta {report['delta_mb']:.3f} MiB, {report['seconds']:.1f} s, "
        f"reads {facts['read_member_manifest']}, "
        f"parses {facts['parse_manifest_source']}, "
        f"source {facts['source_root']}"
    )
    return facts


@declared_load
@pytest.mark.parametrize(
    ("name", "builder"),
    DECLARED_DB_FIXTURES,
    ids=[name for name, _builder in DECLARED_DB_FIXTURES],
)
@pytest.mark.parametrize("route", ["db-check", "db-export"])
def test_declared_db(scale_fixtures, name, builder, route):
    root = scale_fixtures.discover_root(f"declared-db-{name}", builder)
    assert (root / vectors.WORKSPACE_FILENAME).stat().st_size == (
        vectors.HEAVY_DOCUMENT_BYTES
    )
    cache_path = root.parent / f"declared-db-{name}.sqlite"
    output_path = root.parent / f"declared-db-{name}-{route}.sqlite"
    cache_sha256 = None
    if route == "db-check":
        cache_sha256 = vectors.build_declared_db_cache(root, cache_path)
    report = _measure(
        scale_fixtures,
        f"declared-db-{name}-{route}",
        root,
        vector="declared_db",
        prepare_budget_s=30,
        operation_deadline_s=120,
        extra={
            "route": route,
            "db": str(cache_path),
            "output": str(output_path),
            "cache_sha256": cache_sha256,
        },
    )
    facts = _record_only_db(report, route=route)
    if cache_sha256 is not None:
        assert facts["cache_sha256"] == cache_sha256, facts
    assert report["seconds"] <= 120, report


@declared_load
@pytest.mark.parametrize(
    ("name", "builder"),
    [
        ("doc-ascii", vectors.build_declared_doc_ascii),
        ("doc-astral", vectors.build_declared_doc_astral),
    ],
    ids=["doc-ascii", "doc-astral"],
)
def test_declared_document_rows(scale_fixtures, name, builder):
    root = scale_fixtures.discover_root(f"declared-{name}", builder)
    assert (
        root / vectors.WORKSPACE_FILENAME
    ).stat().st_size == vectors.DECLARED_DOCUMENT_ROW_BYTES
    report = _declared_measure(
        scale_fixtures, f"declared-{name}", root, operation_deadline_s=120
    )
    facts = _record_only(report)
    assert facts["members"] == 1
    assert report["seconds"] <= 120, report


def _declared_probe(
    scale_fixtures,
    name: str,
    root: Path,
    *,
    stage: str,
    operation_deadline_s: float,
) -> dict:
    spec_path = scale_fixtures.write_spec(
        name,
        {
            "mode": "declared_probe",
            "vector": "declared_probe",
            "root": str(root),
            "stage": stage,
            "operation_deadline_s": operation_deadline_s,
        },
    )
    return _child(
        spec_path,
        time.monotonic() + 30,
        operation_deadline_s,
        fixed_timeout_s=30 + harness.RESET_DEADLINE_S + operation_deadline_s + 30,
    )


def _assert_declared_probe(
    report: dict,
    *,
    expected_members: int,
    expected_stage: str,
    deadline: float,
) -> dict:
    facts = _record_only(report)
    assert facts["stage"] == expected_stage
    assert facts["resolve_members"] == 1, facts
    assert facts["load_manifest"] == expected_members, facts
    sample = facts["sample_kb"]
    assert report["baseline_kb"] <= sample, (sample, report)
    assert sample <= report["peak_kb"] + harness.RESET_TOLERANCE_KB, (
        sample,
        report,
    )
    assert facts["output_bytes"] > 0, facts
    assert report["seconds"] <= deadline, report
    return facts


def _measured_head(report: dict) -> bool:
    source = report.get("source_root") or report["facts"].get("source_root")
    if not source:
        return True
    head_src = (harness.REPO / "src").resolve()
    try:
        return Path(source).resolve().is_relative_to(head_src)
    except AttributeError:  # Python 3.8 fallback, not used here
        return head_src in Path(source).resolve().parents


@declared_load
@pytest.mark.parametrize("stage", ["resolve", "scan"])
def test_declared_probe_a10k(scale_fixtures, stage):
    root = scale_fixtures.discover_root(
        "declared-row-a-10000",
        lambda path: vectors.build_declared_row_a(path, 10_000),
    )
    report = _declared_probe(
        scale_fixtures,
        f"probe-a10k-{stage}",
        root,
        stage=stage,
        operation_deadline_s=900,
    )
    facts = _assert_declared_probe(
        report, expected_members=10_000, expected_stage=stage, deadline=900
    )
    if _measured_head(report):
        assert facts["read_member_manifest"] == 0, facts


@declared_load
@pytest.mark.parametrize(
    ("label", "fixture", "builder"),
    [
        ("heavy", "declared-heavy", vectors.build_declared_heavy),
        ("control", "declared-heavy-padded", vectors.build_declared_heavy_padded),
    ],
    ids=["heavy", "control"],
)
@pytest.mark.parametrize("stage", ["resolve", "scan"])
def test_declared_probe_heavy(scale_fixtures, label, fixture, builder, stage):
    root = scale_fixtures.discover_root(fixture, builder)
    report = _declared_probe(
        scale_fixtures,
        f"probe-{label}-{stage}",
        root,
        stage=stage,
        operation_deadline_s=300,
    )
    facts = _assert_declared_probe(
        report, expected_members=vectors.HEAVY_MEMBERS, expected_stage=stage,
        deadline=300,
    )
    if _measured_head(report):
        assert facts["read_member_manifest"] == 0, facts


# --- row-route streamed load (docs/row-route-streamed-load-rfc.md) ----------
#
# Opt-in record-only rows. Each row records baseline, peak, delta, wall, exit,
# output bytes and counters. These rows never call _assert_report and never
# read or compare PEAK_BUDGET_MB or RATIO_BUDGET.

ROW_ROUTE_ENV = "RUNEVIDENCE_SCALE_ROW_ROUTE"
ROW_ROUTE_REASON = f"set {ROW_ROUTE_ENV}=1 to run the row-route scale rows"
row_route = pytest.mark.skipif(
    os.environ.get(ROW_ROUTE_ENV) != "1", reason=ROW_ROUTE_REASON
)


def _row_route_measure(
    scale_fixtures,
    name: str,
    root: Path,
    *,
    route: str,
    members: int,
    metric: str = "loss",
    prepare_budget_s: float = 30,
    operation_deadline_s: float,
) -> dict:
    return _measure(
        scale_fixtures,
        name,
        root,
        vector="row_route",
        prepare_budget_s=prepare_budget_s,
        operation_deadline_s=operation_deadline_s,
        extra={"route": route, "members": members, "metric": metric},
    )


def _record_only_row_route(
    report: dict,
    *,
    route: str,
    members: int,
    reads: int,
    parses: int,
    loads: int = 0,
) -> dict:
    assert harness.REPORT_KEYS <= set(report), sorted(report)
    assert report["outcome"] == "ok", report
    assert report["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, report
    assert report["peak_kb"] >= report["baseline_kb"] - harness.RESET_TOLERANCE_KB, report
    facts = report["facts"]
    assert facts["route"] == route, facts
    assert facts["exit_code"] == 0, facts
    assert facts["members"] == members, facts
    assert facts["read_member_manifest"] == reads, facts
    assert facts["parse_manifest_source"] == parses, facts
    assert facts["load_manifest"] == loads, facts
    assert facts["output_bytes"] > 0, facts
    assert facts["source_root"], facts
    print(
        f"row-route {route} m={members}: baseline {report['baseline_kb']} KiB, "
        f"peak {report['peak_kb']} KiB, delta {report['delta_mb']:.3f} MiB, "
        f"{report['seconds']:.1f} s, exit {facts['exit_code']}, "
        f"out {facts['output_bytes']} B, reads {reads}, parses {parses}, "
        f"loads {loads}, source {facts['source_root']}"
    )
    return facts


@row_route
@pytest.mark.parametrize("members", [250, 1_000])
@pytest.mark.parametrize("fixture,builder", [
    ("heavy", vectors.build_row_route_heavy),
    ("tiny", vectors.build_row_route_tiny),
])
def test_row_route_heavy_and_tiny(scale_fixtures, members, fixture, builder):
    root = scale_fixtures.discover_root(
        f"row-route-{fixture}-{members}",
        lambda path, count=members: builder(path, count),
    )
    report = _row_route_measure(
        scale_fixtures,
        f"row-route-{fixture}-{members}",
        root,
        route="stats",
        members=members,
        prepare_budget_s=60,
        operation_deadline_s=120,
    )
    _record_only_row_route(
        report,
        route="stats",
        members=members,
        reads=members,
        parses=members,
    )
    assert report["seconds"] <= 120, report


@row_route
@pytest.mark.parametrize("members", [250, 1_000])
@pytest.mark.parametrize("fixture,builder", [
    ("heavy", vectors.build_row_route_heavy),
    ("tiny", vectors.build_row_route_tiny),
])
def test_row_route_leaderboard_heavy_and_tiny(scale_fixtures, members, fixture, builder):
    root = scale_fixtures.discover_root(
        f"row-route-leaderboard-{fixture}-{members}",
        lambda path, count=members: builder(path, count),
    )
    report = _row_route_measure(
        scale_fixtures,
        f"row-route-leaderboard-{fixture}-{members}",
        root,
        route="leaderboard",
        members=members,
        metric="R",
        prepare_budget_s=60,
        operation_deadline_s=120,
    )
    _record_only_row_route(
        report,
        route="leaderboard",
        members=members,
        reads=members,
        parses=members,
    )
    assert report["seconds"] <= 120, report


@row_route
@pytest.mark.parametrize("members", [250, 1_000])
@pytest.mark.parametrize("fixture,builder", [
    ("heavy", vectors.build_row_route_heavy),
    ("tiny", vectors.build_row_route_tiny),
])
def test_row_route_compare_heavy_and_tiny(scale_fixtures, members, fixture, builder):
    root = scale_fixtures.discover_root(
        f"row-route-compare-{fixture}-{members}",
        lambda path, count=members: builder(path, count),
    )
    report = _row_route_measure(
        scale_fixtures,
        f"row-route-compare-{fixture}-{members}",
        root,
        route="compare",
        members=members,
        metric="R",
        prepare_budget_s=60,
        operation_deadline_s=120,
    )
    _record_only_row_route(
        report,
        route="compare",
        members=members,
        reads=members,
        parses=members,
    )
    assert report["seconds"] <= 120, report


@row_route
def test_row_route_single_large_manifest(scale_fixtures):
    root = scale_fixtures.discover_root(
        "row-route-single-large",
        vectors.build_row_route_single_large,
    )
    report = _row_route_measure(
        scale_fixtures,
        "row-route-single-large",
        root,
        route="stats",
        members=20,
        prepare_budget_s=60,
        operation_deadline_s=180,
    )
    _record_only_row_route(
        report, route="stats", members=20, reads=20, parses=20
    )
    assert report["seconds"] <= 180, report


@row_route
def test_row_route_compare_near_cap_pair(scale_fixtures):
    root = scale_fixtures.discover_root(
        "row-route-near-cap",
        vectors.build_row_route_near_cap_pair,
    )
    report = _row_route_measure(
        scale_fixtures,
        "row-route-near-cap",
        root,
        route="compare",
        members=2,
        metric="pair",
        prepare_budget_s=60,
        operation_deadline_s=180,
    )
    _record_only_row_route(
        report, route="compare", members=2, reads=2, parses=4, loads=2
    )
    assert report["seconds"] <= 180, report


@row_route
def test_row_route_matrix_record_only(scale_fixtures):
    root = scale_fixtures.discover_root(
        "row-route-matrix-250",
        lambda path: vectors.build_row_route_heavy(path, 250),
    )
    report = _row_route_measure(
        scale_fixtures,
        "row-route-matrix-250",
        root,
        route="matrix",
        members=250,
        prepare_budget_s=60,
        operation_deadline_s=120,
    )
    _record_only_row_route(
        report, route="matrix", members=250, reads=250, parses=250
    )
    assert report["seconds"] <= 120, report


@row_route
def test_row_route_runs_metadata_record_only(scale_fixtures):
    root = scale_fixtures.discover_root(
        "row-route-runs-metadata-250",
        lambda path: vectors.build_row_route_heavy(path, 250),
    )
    report = _row_route_measure(
        scale_fixtures,
        "row-route-runs-metadata-250",
        root,
        route="runs-metadata",
        members=250,
        prepare_budget_s=60,
        operation_deadline_s=120,
    )
    _record_only_row_route(
        report, route="runs-metadata", members=250, reads=250, parses=250
    )
    assert report["seconds"] <= 120, report


@row_route
@pytest.mark.parametrize("placement,route", [
    ("params", "runs"),
    ("conditions", "runs"),
    ("summaries", "runs-summaries"),
])
def test_row_route_runs_payload_record_only(scale_fixtures, placement, route):
    name = f"row-route-runs-{placement}-250"
    root = scale_fixtures.discover_root(
        name,
        lambda path: vectors.build_row_route_payload(path, 250, placement=placement),
    )
    report = _row_route_measure(
        scale_fixtures,
        name,
        root,
        route=route,
        members=250,
        prepare_budget_s=60,
        operation_deadline_s=120,
    )
    facts = _record_only_row_route(
        report, route=route, members=250, reads=250, parses=250
    )
    assert facts["output_bytes"] > 0, facts
    assert report["seconds"] <= 120, report


# --- full-set decomposition (docs/full-set-decomposition-rfc.md) -----------
#
# Opt-in, record-only rows. Each row records baseline, peak, delta, wall time,
# exit code, output bytes, counters and the eight phase stage marks. These rows
# never call _assert_report and never read or compare PEAK_BUDGET_MB or
# RATIO_BUDGET. The band below is the only admission test; the split is
# diagnosis and can neither admit nor withdraw a route.
#
# The rows are head-only: no base child runs here. The RFC 7.2 band compares the
# head heavy median against the head heavy-padded (tiny-metadata) median, and
# the head-below-base formula below is exercised synthetically. The RFC's base
# figures, 1,400.35 MiB for validate and 2,779.99 MiB for _author, are the
# memo's indicative one-run numbers, not a 1,000-member base differential.

FULL_SET_ENV = "RUNEVIDENCE_SCALE_FULL_SET"
FULL_SET_REASON = f"set {FULL_SET_ENV}=1 to run the full-set scale rows"
full_set = pytest.mark.skipif(
    os.environ.get(FULL_SET_ENV) != "1", reason=FULL_SET_REASON
)

FULL_SET_BAND_FLOOR_MB = 8.0
# The single-pass detail route streams each member and keeps only the graph and
# the compact views, so the 250-member shape no longer overflows the delivered
# 2.5 GiB child ceiling. The delivered base still does, so the base differential
# rows stay at the smaller shapes and the detail control runs at 100 members:
# the delivered dump measured 1081.9 MiB delta and 36.2 MB of output, while the
# streamed route is about 6.3 MiB at the same shape (RFC section 5). This row
# still admits or withdraws nothing.
FULL_SET_DETAIL_MEMBERS = 100
FULL_SET_SEAMS = (
    "core",
    "stream",
    "graph",
    "check",
    "state",
    "projection",
    "before_emit",
    "after_emit",
)
FULL_SET_ARMS = (
    ("core",),
    ("stream",),
    ("stream", "graph"),
    ("stream", "graph", "check"),
    ("stream", "graph", "check", "state"),
    ("stream", "graph", "check", "state", "projection"),
    ("full",),
)
FULL_SET_ROUTES = ("validate", "report", "impact", "graph", "author")


def full_set_band(
    head_heavy_delta: float,
    head_padded_delta: float,
    padded_spread: float = 0.0,
) -> bool:
    """The section 7.2 band: head heavy against the head tiny-metadata control."""
    return head_heavy_delta <= max(
        head_padded_delta + max(padded_spread, FULL_SET_BAND_FLOOR_MB),
        2.0 * head_padded_delta,
    )


def full_set_head_below_base(head_heavy_delta: float, base_heavy_delta: float) -> bool:
    """The head-below-base formula, exercised on synthetic inputs.

    The opt-in rows are head-only and do not run a base child, so this is the
    rule and not a measured 1,000-member base comparison.
    """
    return head_heavy_delta < base_heavy_delta


def full_set_rich_withdrawn(
    head_delta: float, base_delta: float, base_spread: float
) -> bool:
    """The one rich-object withdrawal rule."""
    return head_delta > base_delta + max(base_spread, FULL_SET_BAND_FLOOR_MB)


def test_full_set_band_formula_is_the_section_7_rule():
    assert full_set_band(10.0, 9.0) is True
    assert full_set_band(18.1, 9.0) is False
    assert full_set_band(18.0, 9.0) is True
    assert full_set_band(40.0, 15.0) is False
    assert full_set_band(29.0, 15.0) is True
    assert full_set_head_below_base(10.0, 10.0) is False
    assert full_set_head_below_base(9.9, 10.0) is True
    assert full_set_rich_withdrawn(20.0, 9.0, 2.0) is True
    assert full_set_rich_withdrawn(16.9, 9.0, 2.0) is False


def _full_set_measure(
    scale_fixtures,
    name: str,
    root: Path,
    *,
    route: str,
    members: int | None,
    arms: tuple[str, ...] | list[str] | None = None,
    source: str | None = None,
    baseline: str | None = None,
    trace: bool | None = None,
    prepare_budget_s: float = 900,
    operation_deadline_s: float = 300,
    allow_oom: bool = False,
) -> dict:
    extra: dict = {"route": route, "members": members}
    if arms is not None:
        extra["arms"] = list(arms)
    if source is not None:
        extra["source"] = source
    if baseline is not None:
        extra["baseline"] = baseline
    if trace is not None:
        extra["trace"] = trace
    try:
        return _measure(
            scale_fixtures,
            name,
            root,
            vector="full_set",
            prepare_budget_s=prepare_budget_s,
            operation_deadline_s=operation_deadline_s,
            extra=extra,
            allow_failure=allow_oom,
        )
    except harness.ScaleFailure as exc:
        # A child that runs out of memory fails the row and is recorded; it
        # never skips. Only the caller of a pre-declared residual row may
        # accept the recorded OOM, and it asserts the exit and class itself.
        if not allow_oom:
            print(f"full-set row {name} FAILED: {exc} payload={exc.payload}")
        raise


# The two empty-document controls refuse inside the core, before any later
# seam: the core finally still records it, then the route's error is emitted.
FULL_SET_REFUSAL_STAGES = ("core", "before_emit", "after_emit")


def _full_set_stages(
    route: str, arms: tuple[str, ...], *, refused: bool = False
) -> list[str]:
    """The seam order each route and arm must produce."""
    if refused:
        return list(FULL_SET_REFUSAL_STAGES)
    if arms == ("full",):
        mapping = {
            "validate": list(FULL_SET_SEAMS),
            "report": list(FULL_SET_SEAMS),
            "impact": [
                "core", "stream", "graph", "check", "state",
                "before_emit", "after_emit",
            ],
            "graph": ["core", "stream", "graph", "before_emit", "after_emit"],
            "graph-detail": [
                "core", "before_emit", "graph", "after_emit",
            ],
            "author": ["core", "before_emit", "after_emit"],
            "report-baseline": [
                "core", "graph", "check", "state", "core", "projection",
                "before_emit", "after_emit",
            ],
        }
        return mapping[route]
    return ["core", *[stage for stage in arms if stage != "core"]]


def _record_only_full_set(
    report: dict,
    *,
    route: str,
    members: int,
    arms: tuple[str, ...],
    refused: bool = False,
) -> dict:
    assert harness.REPORT_KEYS <= set(report), sorted(report)
    assert report["outcome"] == "ok", report
    assert report["reset_gap_kb"] <= harness.RESET_TOLERANCE_KB, report
    assert report["peak_kb"] >= report["baseline_kb"] - harness.RESET_TOLERANCE_KB, report
    facts = report["facts"]
    assert facts["route"] == route, facts
    assert facts["members"] == members, facts
    if arms == ("full",):
        assert facts["output_bytes"] >= 1, facts
    if refused:
        assert facts["exit_code"] == 2, facts
    assert facts["source_root"], facts
    stages = facts.get("stages") or []
    expected = _full_set_stages(route, arms, refused=refused)
    assert [item["stage"] for item in stages] == expected, (route, arms, stages)
    for item in stages:
        assert item["vm_hwm_kb"] >= report["baseline_kb"], item
        assert item["trace_peak"] >= item["trace_current"], item
    print(
        f"full-set {route} m={members} arms={'+'.join(arms)}: "
        f"baseline {report['baseline_kb']} KiB, peak {report['peak_kb']} KiB, "
        f"delta {report['delta_mb']:.3f} MiB, {report['seconds']:.1f} s, "
        f"exit {facts['exit_code']}, out {facts['output_bytes']} B, "
        f"sha256 {facts['output_sha256']}, "
        f"reads {facts['read_member_manifest']}, "
        f"parses {facts['parse_manifest_source']}, "
        f"target {facts['target_reads']}/{facts['target_parses']} r/p, "
        f"baseline {facts['baseline_reads']}/{facts['baseline_parses']} r/p, "
        f"docs {facts['document_reads']}, source {facts['source_root']}"
    )
    if arms == ("full",):
        for item in stages:
            print(
                f"  seam {item['stage']}: VmHWM {item['vm_hwm_kb']} KiB, "
                f"traced current {item['trace_current']} B, "
                f"peak {item['trace_peak']} B"
            )
    return facts


def _record_full_set_oom(
    exc: harness.ScaleFailure, *, fixture: str, route: str, members: int
) -> dict:
    """Assert and print the one accepted record: a residual child OOM.

    The record pins the child outcome ``error``, the ``MemoryError`` class and
    exit 6. Any deadline, source-root or other failure is not this shape and
    fails through the caller's re-raise or this assertion.
    """
    record = harness.memory_failure(exc)
    assert record is not None, (fixture, route, members, str(exc), exc.payload)
    print(
        f"full-set {route} m={members} fixture={fixture}: recorded OOM residual "
        f"(child exit {record['exit_code']}, {record['error']}), record-only"
    )
    return record


@full_set
def test_full_set_heavy_builder_is_unambiguous_and_exact(scale_fixtures):
    """The full-set heavy builder keeps 59,000 bytes and unique run/result ids.

    The delivered ``_heavy_manifest_bytes`` reuses ``"r"`` for the run and the
    result, so every heavy member is ambiguous and the graph skips its object
    graph. The full-set copy must keep the exact bytes and the canonical
    document size while resolving ``result.run_id``.
    """
    from runevidence import _workspace_index as index_module
    from runevidence import workspace as workspace_module

    root = scale_fixtures.discover_root(
        "full-set-heavy-builder",
        lambda path: vectors.build_full_set_heavy(path, vectors.HEAVY_MEMBERS),
    )
    document = (root / "rungraph.json").read_bytes()
    assert len(document) == vectors.HEAVY_DOCUMENT_BYTES, len(document)
    manifest = (root / "member-00000" / "runevidence.json").read_bytes()
    assert len(manifest) == vectors.HEAVY_MANIFEST_BYTES, len(manifest)
    parsed = json.loads(manifest)
    assert parsed["runs"][0]["id"] != parsed["results"][0]["id"], parsed
    assert parsed["results"][0]["run_id"] == parsed["runs"][0]["id"], parsed
    assert (
        len(parsed["results"][0]["metadata"]["rows"])
        == vectors.HEAVY_MANIFEST_ROWS
    ), parsed
    _root, _path, _document, members = workspace_module._load_workspace_core(root)
    indexes = index_module._index_members(root, members)
    ambiguous = [member for member, item in indexes.items() if item.duplicates]
    assert not ambiguous, ambiguous


@full_set
@pytest.mark.parametrize("members", [250, 1_000])
@pytest.mark.parametrize(
    "fixture,builder",
    [
        ("heavy", vectors.build_full_set_heavy),
        ("heavy-padded", vectors.build_full_set_heavy_padded),
    ],
    ids=["heavy", "heavy-padded"],
)
@pytest.mark.parametrize("route", FULL_SET_ROUTES)
def test_full_set_route_rows(scale_fixtures, members, fixture, builder, route):
    """The route-by-fixture matrix at 250 and 1,000 members."""
    root = scale_fixtures.discover_root(
        f"full-set-{fixture}-{members}",
        lambda path: builder(path, members),
    )
    source = {
        "validate": None,
        "report": None,
        "impact": "result:m00000#result-0",
        "graph": None,
        "author": None,
    }[route]
    report = _full_set_measure(
        scale_fixtures,
        f"full-set-{fixture}-{members}-{route}",
        root,
        route=route,
        members=members,
        source=source,
        prepare_budget_s=900,
        operation_deadline_s=300 if members == 1_000 else 120,
    )
    facts = _record_only_full_set(
        report, route=route, members=members, arms=("full",)
    )
    if route == "impact":
        # A drifted selector exits 2 with the source under "unresolved". The
        # resolved empty-claim document is 146 B (the old refusal was 164 B),
        # so the exit code is the refusal guard and the byte floor only
        # catches a truncated document.
        assert facts["exit_code"] == 0, facts
        assert facts["output_bytes"] > 120, facts
    assert report["seconds"] <= (300 if members == 1_000 else 120), report


@full_set
@pytest.mark.parametrize("arms", FULL_SET_ARMS, ids=["+".join(item) for item in FULL_SET_ARMS])
def test_full_set_phase_arms(scale_fixtures, arms):
    """Seven marginal arms, each in its own fresh child at 1,000 members."""
    root = scale_fixtures.discover_root(
        "full-set-heavy-1000",
        lambda path: vectors.build_full_set_heavy(path, 1_000),
    )
    report = _full_set_measure(
        scale_fixtures,
        f"full-set-phase-{'-'.join(arms)}",
        root,
        route="validate",
        members=1_000,
        arms=arms,
        prepare_budget_s=900,
        operation_deadline_s=300,
    )
    _record_only_full_set(report, route="validate", members=1_000, arms=arms)
    assert report["seconds"] <= 300, report


@full_set
def test_full_set_graph_detail_control(scale_fixtures):
    """The streamed detail route: record its peak and output, admit nothing."""
    members = FULL_SET_DETAIL_MEMBERS
    root = scale_fixtures.discover_root(
        f"full-set-heavy-{members}",
        lambda path: vectors.build_full_set_heavy(path, members),
    )
    report = _full_set_measure(
        scale_fixtures,
        f"full-set-graph-detail-{members}",
        root,
        route="graph-detail",
        members=members,
        prepare_budget_s=900,
        operation_deadline_s=120,
    )
    _record_only_full_set(
        report, route="graph-detail", members=members, arms=("full",)
    )
    # The streamed route keeps the graph and the compact views, never a model
    # set, so the row must still measure a real output-bound delta, not a
    # failed or empty run.
    assert report["delta_mb"] >= 1.0, report
    assert report["seconds"] <= 120, report


@full_set
@pytest.mark.parametrize("route", ["validate", "report", "graph"])
def test_full_set_rich_object(scale_fixtures, route):
    """Rich-object arm: many objects, little metadata; withdrawal rule applies."""
    root = scale_fixtures.discover_root(
        "full-set-rich-3", lambda path: vectors.build_full_set_rich(path, 3)
    )
    report = _full_set_measure(
        scale_fixtures,
        f"full-set-rich-{route}",
        root,
        route=route,
        members=3,
        source="result:m00000#x0",
        prepare_budget_s=120,
        operation_deadline_s=120,
    )
    _record_only_full_set(report, route=route, members=3, arms=("full",))
    assert report["seconds"] <= 120, report


@full_set
@pytest.mark.parametrize("route", ["validate", "graph"])
def test_full_set_near_cap(scale_fixtures, route):
    """Near-cap arm: one member near the 50 MiB protected read cap.

    The object-dense regime is a pre-declared residual (RFC section 2), so the
    ``graph`` child runs out of memory over the 800,000-result member under the
    2.5 GiB harness. That outcome is recorded as the residual: child exit 6,
    ``MemoryError``, never a skip and never a deleted row. ``validate`` stays a
    measured parse-transient row. On a host with more address space the graph
    child completes and the measured record is used instead.
    """
    root = scale_fixtures.discover_root(
        "full-set-near-cap", vectors.build_full_set_near_cap
    )
    allow_oom = route == "graph"
    try:
        report = _full_set_measure(
            scale_fixtures,
            f"full-set-near-cap-{route}",
            root,
            route=route,
            members=2,
            prepare_budget_s=120,
            operation_deadline_s=120,
            allow_oom=allow_oom,
        )
    except harness.ScaleFailure as exc:
        assert allow_oom, (route, exc)
        record = _record_full_set_oom(
            exc, fixture="full-set-near-cap", route=route, members=2
        )
        assert record["outcome"] == "oom"
        assert record["exit_code"] == harness.OOM_EXIT_CODE
        return
    _record_only_full_set(report, route=route, members=2, arms=("full",))
    assert report["seconds"] <= 120, report


@full_set
@pytest.mark.parametrize("route", FULL_SET_ROUTES)
def test_full_set_small_failed_duplicate(scale_fixtures, route):
    """Small failed/duplicate shape: invalid, duplicate and empty members."""
    root = scale_fixtures.discover_root(
        "full-set-small-failed", vectors.build_full_set_small_failed
    )
    report = _full_set_measure(
        scale_fixtures,
        f"full-set-small-failed-{route}",
        root,
        route=route,
        members=5,
        source="result:m00000#loss-0",
        prepare_budget_s=120,
        operation_deadline_s=120,
    )
    _record_only_full_set(report, route=route, members=5, arms=("full",))
    assert report["seconds"] <= 120, report


@full_set
@pytest.mark.parametrize(
    "name,builder,route,members,refused",
    [
        ("one-member", vectors.build_full_set_one_member, "validate", 1, False),
        ("empty-members", vectors.build_full_set_empty_members, "validate", 0, True),
        ("zero-byte", vectors.build_full_set_zero_byte, "validate", 0, True),
    ],
    ids=["one-member", "empty-members", "zero-byte"],
)
def test_full_set_controls(scale_fixtures, name, builder, route, members, refused):
    """One-member and both empty-document controls are absolute sanity checks."""
    root = scale_fixtures.discover_root(f"full-set-{name}", builder)
    report = _full_set_measure(
        scale_fixtures,
        f"full-set-{name}",
        root,
        route=route,
        members=members,
        prepare_budget_s=120,
        operation_deadline_s=120,
    )
    _record_only_full_set(
        report, route=route, members=members, arms=("full",), refused=refused
    )
    assert report["seconds"] <= 120, report


@full_set
@pytest.mark.parametrize(
    "variant",
    ["identical", "changed", "re-keyed", "re-pathed", "baseline-missing"],
)
def test_full_set_baseline_rows(scale_fixtures, variant):
    """Five report --baseline rows on the streamed baseline path."""
    root = scale_fixtures.discover_root(
        f"full-set-baseline-{variant}",
        lambda path: vectors.build_full_set_baseline(path, variant),
    )
    report = _full_set_measure(
        scale_fixtures,
        f"full-set-baseline-{variant}",
        root,
        route="report-baseline",
        members=5,
        baseline="baseline",
        prepare_budget_s=120,
        operation_deadline_s=120,
    )
    _record_only_full_set(report, route="report-baseline", members=5, arms=("full",))
    assert report["seconds"] <= 120, report


@full_set
@pytest.mark.parametrize(
    "variant,output_bytes,projections,output_sha256",
    [
        # One-run pins, not bounds: the exact stdout digests from one run each.
        ("identical", 161_424, 500,
         "3416a56dc9a7f53e44efdcf39ee163fd81d428c1c69df4ae03b7dff590960343"),
        ("changed", 161_502, 500,
         "cf560371a49a1d50b0239ec8f2e891e61ab54b6333ccf2a5d08b2bd39ed91a6a"),
        ("re-keyed", 165_178, 500,
         "958540e236bef1506563244d5fd0822752489ce8ac371264c00e5a6fa600785a"),
        ("re-pathed", 161_424, 500,
         "3517e677750937ec55d3ccfa6ddb8bb146ea2acd7d5d6a8f85c4f453aadb21ef"),
        ("baseline-missing", 161_331, 499,
         "b237368514c30455d2cae575d15d351f34e5cf6efa3fece4dfed395bcf5676d4"),
    ],
    ids=["identical", "changed", "re-keyed", "re-pathed", "baseline-missing"],
)
def test_full_set_baseline_250_rows(
    scale_fixtures, variant, output_bytes, projections, output_sha256
):
    """The 250 heavy cells: 2N + N_b counters, match-counted projections, bytes."""
    root = scale_fixtures.discover_root(
        f"full-set-baseline-250-{variant}",
        lambda path: vectors.build_full_set_baseline_heavy(path, variant, members=250),
    )
    report = _full_set_measure(
        scale_fixtures,
        f"full-set-baseline-250-{variant}",
        root,
        route="report-baseline",
        members=250,
        baseline="baseline",
        # tracemalloc stays off on the 250 cells: the delta is resident memory, per the memo.
        trace=False,
        prepare_budget_s=300,
        operation_deadline_s=300,
    )
    facts = _record_only_full_set(
        report, route="report-baseline", members=250, arms=("full",)
    )
    assert facts["exit_code"] == 0, facts
    assert facts["output_bytes"] == output_bytes, facts
    assert facts["output_sha256"] == output_sha256, facts
    assert facts["read_member_manifest"] == 750, facts
    assert facts["parse_manifest_source"] == 750, facts
    assert facts["target_reads"] == 500, facts
    assert facts["target_parses"] == 500, facts
    assert facts["baseline_reads"] == 250, facts
    assert facts["baseline_parses"] == 250, facts
    assert facts["document_reads"] == 2, facts
    assert facts["projection_calls"] == projections, facts
    assert report["seconds"] <= 300, report


@full_set
def test_full_set_baseline_1000_completion(scale_fixtures):
    """The 1,000 heavy completion. One run: not a median, not a bound.

    The delivered route cannot complete this shape: the measurement wrapper
    records ``exit_code: 6`` when it catches ``MemoryError`` and its process
    exits 0, and the pinned CLI exit itself is unconfirmed. This row records
    one completion at 1,401.38 MiB delta and 120.3 s in the prototype, under
    the 2,441.4 MiB ceiling and the 300 s operation deadline. It fails if the
    deadline is exceeded and it asserts the 2,441.4 MiB address-space ceiling,
    not a per-route memory budget.
    """
    root = scale_fixtures.discover_root(
        "full-set-baseline-1000-identical",
        lambda path: vectors.build_full_set_baseline_heavy(
            path, "identical", members=vectors.HEAVY_MEMBERS
        ),
    )
    report = _full_set_measure(
        scale_fixtures,
        "full-set-baseline-1000-identical",
        root,
        route="report-baseline",
        members=vectors.HEAVY_MEMBERS,
        baseline="baseline",
        trace=False,
        prepare_budget_s=900,
        operation_deadline_s=300,
    )
    facts = _record_only_full_set(
        report,
        route="report-baseline",
        members=vectors.HEAVY_MEMBERS,
        arms=("full",),
    )
    assert facts["exit_code"] == 0, facts
    assert facts["output_bytes"] == 644_424, facts
    # One-run pin, not a bound: the exact stdout digest from one completion.
    assert (
        facts["output_sha256"]
        == "dfd38722be908748f0d7b90fc48987eb9675e16e21a0aeebc40a3cab3c5fc602"
    ), facts
    assert facts["read_member_manifest"] == 3_000, facts
    assert facts["parse_manifest_source"] == 3_000, facts
    assert facts["target_reads"] == 2_000, facts
    assert facts["target_parses"] == 2_000, facts
    assert facts["baseline_reads"] == 1_000, facts
    assert facts["baseline_parses"] == 1_000, facts
    assert facts["document_reads"] == 2, facts
    assert facts["projection_calls"] == 2_000, facts
    assert report["peak_kb"] / 1024 <= 2_441.4, report
    assert report["seconds"] <= 300, report


def test_declared_source_root_guard_rejects_a_head_fallback(
    scale_fixtures, monkeypatch, tmp_path
):
    """A requested source root that loses the import fails, never labels head."""
    missing = tmp_path / "missing-source-root"
    monkeypatch.setenv(harness.SOURCE_ROOT_ENV, str(missing))
    spec_path = scale_fixtures.write_spec(
        "declared-wrong-source",
        {
            "vector": "declared_discover",
            "root": str(tmp_path),
            "flow": "json",
            "operation_deadline_s": 1,
        },
    )
    with pytest.raises(harness.ScaleFailure) as error:
        harness.run_child(
            spec_path, time.monotonic() + 30, 1, fixed_timeout_s=60
        )
    payload = error.value.payload or {}
    assert payload["outcome"] == "wrong-source-root", payload
    assert "is not under the requested source root" in str(error.value)
    assert payload["imported_package"]
    assert Path(payload["imported_package"]).resolve() != (
        missing / "src" / "runevidence" / "__init__.py"
    )

