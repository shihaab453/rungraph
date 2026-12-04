"""Read-only report, impact and comparison projections for a workspace."""

from __future__ import annotations

import json
import math
import sys
from typing import Any, Optional

from pydantic import BaseModel

from ._workspace_index import (
    _MemberView,
    _failed_index,
    _member_index,
    _model_views,
)
from .findings import Severity
from .metric_steps import split_step_name
from .models import Manifest
from .workspace import LoadedWorkspace
from .workspace_graph import (
    ClaimState,
    Graph,
    _build_claim_block,
    _build_member_block,
    _cycles,
    _provenance_conflicts,
    claim_support_closure,
    node_id,
)


def _node_detail_from(
    manifest, document, node, lookup: Optional[dict[str, dict[str, Any]]] = None
) -> Optional[dict[str, Any]]:
    """The delivered per-node detail, from a live model or a first-match map."""
    if node.kind == "claim":
        claim = next((entry for entry in document.claims if entry.id == node.local), None)
        return claim.model_dump(mode="json") if claim is not None else None
    if manifest is None:
        return None
    if node.kind == "project":
        return manifest.project.model_dump(mode="json")
    if lookup is not None:
        entry = lookup.get(node.kind, {}).get(node.local)
        return entry.model_dump(mode="json") if entry is not None else None
    collections = {
        "run": manifest.runs,
        "artifact": manifest.artifacts,
        "result": manifest.results,
        "evidence": manifest.evidence,
    }
    entries = collections.get(node.kind)
    if entries is None:
        return None
    entry = next((value for value in entries if value.id == node.local), None)
    return entry.model_dump(mode="json") if entry is not None else None


def _node_detail(loaded: LoadedWorkspace, node) -> Optional[dict[str, Any]]:
    item = loaded.members.get(node.member) if node.member is not None else None
    manifest = item.manifest if item is not None else None
    return _node_detail_from(manifest, loaded.document, node)


def _first_match_lookup(manifest) -> dict[str, dict[str, Any]]:
    """One first-occurrence map per object kind, exactly what ``next`` returns."""
    lookup: dict[str, dict[str, Any]] = {}
    for kind, entries in (
        ("run", manifest.runs),
        ("artifact", manifest.artifacts),
        ("result", manifest.results),
        ("evidence", manifest.evidence),
    ):
        by_id: dict[str, Any] = {}
        for value in entries:
            by_id.setdefault(value.id, value)
        lookup[kind] = by_id
    return lookup


def _write_node_rows(out, keys, graph, manifest, document, lookup, first: bool) -> bool:
    """Write the rows for one key slice, one row dict and two strings at a time."""
    for key in keys:
        node = graph.nodes[key]
        row: dict[str, Any] = {
            "id": node.id,
            "kind": node.kind,
            "member": node.member,
            "status": node.status,
            "label": node.label,
        }
        data = _node_detail_from(manifest, document, node, lookup)
        if data is not None:
            row["data"] = data
        if not first:
            out.write(",")
        out.write("\n    ")
        text = json.dumps(row, indent=2, sort_keys=False)
        out.write(text.replace("\n", "\n    "))
        first = False
    return first


def _write_array(out, items) -> None:
    """One JSON array, each item serialized as ``json.dumps(..., indent=2)``."""
    out.write("[")
    first = True
    for item in items:
        if not first:
            out.write(",")
        out.write("\n    ")
        text = json.dumps(item, indent=2, sort_keys=False)
        out.write(text.replace("\n", "\n    "))
        first = False
    if not first:
        out.write("\n  ")
    out.write("]")


def _graph_detail_body(root, document, members, out) -> Graph:
    """One read, one parse and one model per member; emit its rows and release it."""
    from .manifest import ManifestLoadError, parse_manifest_source
    from .workspace import read_member_manifest

    graph = Graph()
    views: dict[str, _MemberView] = {}
    first = True
    for item in members.values():
        member_id = item.member.id
        lookup = None
        try:
            source, digest = read_member_manifest(root, item)
            manifest = parse_manifest_source(item.manifest_path, source).manifest
        except (ManifestLoadError, OSError, ValueError) as exc:
            source = None
            digest = None
            manifest = None
            lookup = None
            view = _failed_index(item, str(exc))
        else:
            view = _member_index(item, manifest, digest)
            del source
        views[member_id] = view
        node_keys = _build_member_block(graph, member_id, view)
        if manifest is not None and view.readable and not view.duplicates:
            lookup = _first_match_lookup(manifest)
        else:
            lookup = None
        first = _write_node_rows(out, node_keys, graph, manifest, document, lookup, first)
        del lookup, manifest, digest, view, node_keys
    node_keys = _build_claim_block(graph, document, views)
    first = _write_node_rows(out, node_keys, graph, None, document, None, first)
    del node_keys
    out.write("]" if first else "\n  ]")
    _provenance_conflicts(graph)
    graph.cycles = _cycles(graph)
    return graph


def _graph_detail_stream(
    root, document, members, *, fail_on_unresolved: bool = False, out=None
) -> int:
    """Stream the delivered ``graph --detail`` JSON envelope and return its exit code."""
    stream = sys.stdout if out is None else out
    stream.write(
        "{\n"
        '  "format": "rungraph-graph",\n'
        '  "version": "0.1",\n'
        '  "detail": true,\n'
        '  "nodes": ['
    )
    graph = _graph_detail_body(root, document, members, stream)
    stream.write(',\n  "edges": ')
    _write_array(
        stream,
        (
            {
                "source": edge.source,
                "target": edge.target,
                "relation": edge.relation,
                "origin": edge.origin,
            }
            for edge in graph.edges
        ),
    )
    stream.write(',\n  "context": ')
    _write_array(stream, graph.context)
    stream.write(',\n  "cycles": ')
    _write_array(stream, graph.cycles)
    stream.write(',\n  "unresolved": ')
    _write_array(stream, graph.unresolved)
    exit_code = 1 if fail_on_unresolved and graph.unresolved else 0
    stream.write(',\n  "exit_code": ')
    stream.write("1" if exit_code else "0")
    stream.write("\n}\n")
    # Flush here so a write or flush failure surfaces inside the route with a
    # traceback, rather than during CPython's interpreter-shutdown flush.
    stream.flush()
    return exit_code


def graph_data(loaded: LoadedWorkspace, graph: Graph, *, detail: bool = False) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    for node in graph.nodes.values():
        row: dict[str, Any] = {
            "id": node.id,
            "kind": node.kind,
            "member": node.member,
            "status": node.status,
            "label": node.label,
        }
        if detail:
            data = _node_detail(loaded, node)
            if data is not None:
                row["data"] = data
        nodes.append(row)
    return {
        "format": "rungraph-graph",
        "version": "0.1",
        "detail": detail,
        "nodes": nodes,
        "edges": [
            {
                "source": edge.source,
                "target": edge.target,
                "relation": edge.relation,
                "origin": edge.origin,
            }
            for edge in graph.edges
        ],
        "context": graph.context,
        "cycles": graph.cycles,
        "unresolved": graph.unresolved,
    }


def _claim_closure_core(document, graph: Graph, state: ClaimState) -> set[str]:
    if state.member is not None:
        start = node_id("evidence", state.member, state.id)
        relations = {"supports"}
    else:
        start = node_id("claim", document.id, state.id)
        relations = {"supports", "contradicts"}
    return claim_support_closure(graph, start, relations)


def claim_closure(loaded: LoadedWorkspace, graph: Graph, state: ClaimState) -> set[str]:
    return _claim_closure_core(loaded.document, graph, state)


def _report_data_core(
    document,
    views: dict[str, _MemberView],
    graph: Graph,
    states: list[ClaimState],
    checks: dict[str, Any],
    *,
    directory_artifacts: bool = False,
    baseline: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    members = []
    for member_id, view in views.items():
        findings = checks["findings"].get(member_id, [])
        counts = {"error": 0, "warning": 0}
        for finding in findings:
            if finding.severity == Severity.error:
                counts["error"] += 1
            else:
                counts["warning"] += 1
        members.append(
            {
                "id": member_id,
                "path": view.path,
                "schema_version": view.schema_version,
                "load_error": view.error,
                "counts": counts,
                "findings": [
                    {
                        "code": finding.code.value,
                        "severity": finding.severity.value,
                        "subject": finding.subject,
                        "path": finding.path,
                        "message": finding.message,
                    }
                    for finding in findings
                ],
            }
        )
    claims = [
        {
            "id": state.id,
            "member": state.member,
            "text": state.text,
            "labels": state.labels,
            "label": state.label,
        }
        for state in states
    ]
    impact = []
    for member_id, findings in checks["findings"].items():
        for finding in findings:
            if finding.severity != Severity.error or finding.subject is None:
                continue
            node = None
            for kind in ("evidence", "result", "artifact", "run", "project"):
                candidate = node_id(kind, member_id, finding.subject)
                if candidate in graph.nodes:
                    node = candidate
                    break
            if node is None:
                continue
            affected = [
                state.id for state in states if node in _claim_closure_core(document, graph, state)
            ]
            impact.append(
                {
                    "member": member_id,
                    "subject": finding.subject,
                    "node": node,
                    "code": finding.code.value,
                    "claims": affected,
                }
            )
    return {
        "format": "rungraph-report",
        "version": "0.1",
        "check_policy": {"directory_artifacts": directory_artifacts},
        "baseline": baseline,
        "members": members,
        "claims": claims,
        "impact": impact,
        "exit_code": 1 if any(m["counts"]["error"] or m["load_error"] for m in members) else 0,
    }


def report_data(
    loaded: LoadedWorkspace,
    graph: Graph,
    states: list[ClaimState],
    checks: dict[str, Any],
    *,
    directory_artifacts: bool = False,
    baseline_root=None,
) -> dict[str, Any]:
    baseline = baseline_diff(loaded, baseline_root) if baseline_root is not None else None
    return _report_data_core(
        loaded.document,
        _model_views(loaded),
        graph,
        states,
        checks,
        directory_artifacts=directory_artifacts,
        baseline=baseline,
    )


def impact_data(
    loaded: LoadedWorkspace,
    graph: Graph,
    states: list[ClaimState],
    node: str,
) -> dict[str, Any]:
    if node not in graph.nodes:
        return {
            "format": "rungraph-impact",
            "version": "0.1",
            "source": node,
            "claims": [],
            "unresolved": [node],
            "exit_code": 2,
        }
    affected = [
        {"id": state.id, "member": state.member, "labels": state.labels}
        for state in states
        if node in claim_closure(loaded, graph, state)
    ]
    return {
        "format": "rungraph-impact",
        "version": "0.1",
        "source": node,
        "claims": affected,
        "unresolved": [],
        "exit_code": 0,
    }


def _json_value(value: Any) -> Any:
    from .metric_stats import json_value

    return json_value(value)


def _latest_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the highest ``<name> @ <step>`` value per member, run and base name.

    Rows without a step suffix are kept only when the group has no stepped row.
    Ties at the highest step are all kept, so the matrix still reports them as
    ambiguous instead of choosing silently.
    """
    grouped: dict[tuple[str, str, str], list[tuple[Optional[int], dict[str, Any]]]] = {}
    for row in rows:
        base, step = split_step_name(row["name"])
        grouped.setdefault((row["member"], row["run"], base), []).append((step, row))
    keep: set[tuple[str, str, str, str]] = set()
    for (member, run, base), items in grouped.items():
        steps = [step for step, _ in items if step is not None]
        if steps:
            highest = max(steps)
            chosen = [row for step, row in items if step == highest]
        else:
            chosen = [row for _, row in items]
        for row in chosen:
            keep.add((member, run, base, row["result"]))
    selected: list[dict[str, Any]] = []
    for row in rows:
        base, step = split_step_name(row["name"])
        if (row["member"], row["run"], base, row["result"]) not in keep:
            continue
        latest = dict(row)
        latest["name"] = base
        latest["result_name"] = row["name"]
        if step is not None:
            latest["step"] = step
        selected.append(latest)
    return selected


def _manifest_rows(member_id: str, result) -> dict[str, Any]:
    """The one six-scalar row builder shared by every value route."""
    return {
        "member": member_id,
        "run": result.run_id,
        "result": result.id,
        "name": result.name,
        "value": _json_value(result.value),
        "numeric": isinstance(result.value, (int, float))
        and not isinstance(result.value, bool)
        and math.isfinite(result.value),
    }


def _finalize_rows(
    rows: list[dict[str, Any]],
    latest: bool,
    metric: Optional[str] = None,
    run: Optional[str] = None,
) -> list[dict[str, Any]]:
    """One row seam: latest once on the full list, then the route filters."""
    if latest:
        rows = _latest_rows(rows)
    if metric is not None:
        rows = [row for row in rows if row["name"] == metric]
    if run is not None:
        rows = [row for row in rows if f"{row['member']}#{row['run']}" == run]
    return rows


def _streamed_manifests(root, members):
    """Yield one parsed manifest per resolved member, releasing each in turn."""
    from .manifest import ManifestLoadError, parse_manifest_source
    from .workspace import read_member_manifest

    for item in members.values():
        source = None
        try:
            source, _digest = read_member_manifest(root, item)
            manifest = parse_manifest_source(item.manifest_path, source).manifest
        except (ManifestLoadError, OSError, ValueError):
            source = None
            continue
        yield item, manifest
        del manifest, source, _digest


def _stream_rows(root, members) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item, manifest in _streamed_manifests(root, members):
        for result in manifest.results:
            rows.append(_manifest_rows(item.member.id, result))
        del manifest, item
    return rows


def value_rows(loaded: LoadedWorkspace, *, latest: bool = False) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for member_id, item in loaded.members.items():
        if item.manifest is None:
            continue
        for result in item.manifest.results:
            rows.append(_manifest_rows(member_id, result))
    return _finalize_rows(rows, latest)


def _compare_envelope(
    rows: list[dict[str, Any]],
    members: dict[str, Any],
    metric: str,
    latest: bool,
) -> dict[str, Any]:
    missing = 0
    nonnumeric = 0
    out = []
    for row in rows:
        if row["value"] is None:
            missing += 1
        elif not row["numeric"]:
            nonnumeric += 1
        out.append(row)
    pairs = []
    if len(out) <= 50:
        from .run_comparability import compare_paths

        for index, left in enumerate(out):
            for right in out[index + 1 :]:
                left_member = members.get(left["member"])
                right_member = members.get(right["member"])
                if left_member is None or right_member is None:
                    continue
                try:
                    outcome = compare_paths(
                        left_member.manifest_path,
                        right_member.manifest_path,
                        baseline_result_id=left["result"],
                        target_result_id=right["result"],
                    )
                except Exception:
                    status = "unavailable"
                else:
                    status = {0: "comparable", 1: "not-comparable"}.get(outcome.exit_code, "unavailable")
                pairs.append(
                    {
                        "baseline": {"member": left["member"], "result": left["result"]},
                        "target": {"member": right["member"], "result": right["result"]},
                        "conditions": status,
                    }
                )
    else:
        pairs = [{"conditions": "unavailable: too-many-pairs"}]
    return {
        "format": "rungraph-compare",
        "version": "0.1",
        "metric": metric,
        "latest": latest,
        "rows": out,
        "missing": missing,
        "non_numeric": nonnumeric,
        "comparability": pairs,
        "exit_code": 0,
    }


def compare_data(
    loaded: LoadedWorkspace,
    metric: str,
    run: Optional[str] = None,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(value_rows(loaded), latest, metric, run)
    return _compare_envelope(rows, loaded.members, metric, latest)


def _compare_streamed(
    root,
    members,
    metric: str,
    run: Optional[str] = None,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(_stream_rows(root, members), latest, metric, run)
    return _compare_envelope(rows, members, metric, latest)


def _matrix_envelope(rows: list[dict[str, Any]], latest: bool) -> dict[str, Any]:
    metrics = sorted({row["name"] for row in rows})
    cells = []
    missing = 0
    nonnumeric = 0
    ambiguous = 0
    grouped: dict[tuple[str, str], dict[str, list[Any]]] = {}
    for row in rows:
        grouped.setdefault((row["member"], row["run"]), {}).setdefault(row["name"], []).append(row)
    for (member, run), values in sorted(grouped.items()):
        for metric in metrics:
            entries = values.get(metric)
            if entries is None:
                missing += 1
                cells.append({"member": member, "run": run, "metric": metric, "state": "missing"})
            elif len(entries) > 1:
                ambiguous += 1
                cells.append({"member": member, "run": run, "metric": metric, "state": "ambiguous"})
            else:
                row = entries[0]
                value = row["value"]
                numeric = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
                if not numeric:
                    nonnumeric += 1
                cell = {"member": member, "run": run, "metric": metric, "state": "value" if numeric else "non-numeric", "value": value}
                if latest and row.get("step") is not None:
                    cell["step"] = row["step"]
                cells.append(cell)
    return {
        "format": "rungraph-matrix",
        "version": "0.1",
        "metrics": metrics,
        "latest": latest,
        "cells": cells,
        "missing": missing,
        "non_numeric": nonnumeric,
        "ambiguous": ambiguous,
        "exit_code": 0,
    }


def matrix_data(loaded: LoadedWorkspace, *, latest: bool = False) -> dict[str, Any]:
    rows = _finalize_rows(value_rows(loaded), latest)
    return _matrix_envelope(rows, latest)


def _matrix_streamed(root, members, *, latest: bool = False) -> dict[str, Any]:
    rows = _finalize_rows(_stream_rows(root, members), latest)
    return _matrix_envelope(rows, latest)


def _leaderboard_envelope(
    rows: list[dict[str, Any]],
    metric: str,
    direction: str,
    top: int,
    latest: bool,
) -> dict[str, Any]:
    eligible = [row for row in rows if row["numeric"]]
    eligible.sort(key=lambda row: row["value"], reverse=direction == "max")
    ranked = []
    rank = 0
    previous: Any = object()
    for index, row in enumerate(eligible, 1):
        if row["value"] != previous:
            rank = index
            previous = row["value"]
        if len(ranked) >= top:
            break
        ranked.append({**row, "rank": rank})
    return {
        "format": "rungraph-leaderboard",
        "version": "0.1",
        "metric": metric,
        "direction": direction,
        "latest": latest,
        "rows": ranked,
        "excluded": {"missing": sum(1 for row in rows if row["value"] is None), "non_numeric": sum(1 for row in rows if row["value"] is not None and not row["numeric"])},
        "conditions": "available",
        "exit_code": 0,
    }


def leaderboard_data(
    loaded: LoadedWorkspace,
    metric: str,
    direction: str,
    top: int = 10,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(value_rows(loaded), latest, metric)
    return _leaderboard_envelope(rows, metric, direction, top, latest)


def _leaderboard_streamed(
    root,
    members,
    metric: str,
    direction: str,
    top: int = 10,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(_stream_rows(root, members), latest, metric)
    return _leaderboard_envelope(rows, metric, direction, top, latest)


def _projection(manifest: Manifest) -> list[dict[str, Any]]:
    items = [("project", manifest.project)]
    items += [("run", item) for item in manifest.runs]
    items += [("artifact", item) for item in manifest.artifacts]
    items += [("result", item) for item in manifest.results]
    items += [("evidence", item) for item in manifest.evidence]
    return [
        {"kind": kind, "id": obj.id, "data": obj.model_dump(mode="json")}
        for kind, obj in sorted(items, key=lambda item: (item[0], item[1].id))
    ]


def _by_key(items: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(item["kind"], item["id"]): item["data"] for item in items}


def baseline_diff(loaded: LoadedWorkspace, baseline_root) -> dict[str, Any]:
    from pathlib import Path

    from . import workspace as _workspace_module
    from .workspace import WORKSPACE_FILENAME, WorkspaceError

    baseline_root = Path(baseline_root)
    # The baseline document is the second read; the core applies the cap,
    # decode, validate and resolve, and the lookup is at call time so the
    # measurement seam can wrap the module attribute.
    base_root = baseline_root
    base_doc, base_members = None, {}
    if (baseline_root / WORKSPACE_FILENAME).exists():
        try:
            base_root, _path, base_doc, base_members = (
                _workspace_module._load_workspace_core(baseline_root)
            )
        except WorkspaceError:
            base_doc, base_members = None, {}
    base_by_id = {member.id: member for member in (base_doc.members if base_doc else [])}
    base_by_path = {member.path: member for member in (base_doc.members if base_doc else [])}
    # The match plan is built in target order before any baseline member read.
    targets_for_base: dict[str, list[str]] = {}
    rows: dict[str, dict[str, Any]] = {}
    for member_id, item in loaded.members.items():
        baseline_member = base_by_id.get(member_id) or base_by_path.get(item.member.path)
        if baseline_member is None:
            rows[member_id] = {"id": member_id, "status": "added"}
            continue
        targets_for_base.setdefault(baseline_member.id, []).append(member_id)
    # One baseline member is read, parsed, projected and compared at a time,
    # in baseline declaration order. The target projection comes from the
    # target set that stays live on ``loaded``.
    parsed: set[str] = set()
    for base_item, base_manifest in _streamed_manifests(base_root, base_members):
        base_id = base_item.member.id
        parsed.add(base_id)
        for member_id in targets_for_base.get(base_id, ()):
            item = loaded.members[member_id]
            baseline_member = base_by_id[base_id]
            status = "unchanged"
            if baseline_member.id != member_id:
                status = "re-keyed"
            elif baseline_member.path != item.member.path:
                status = "re-pathed"
            current = _projection(item.manifest) if item.manifest else []
            previous = _projection(base_manifest)
            before = _by_key(previous)
            after = _by_key(current)
            rows[member_id] = {
                "id": member_id,
                "status": status,
                "schema_changed": base_manifest.schema_version
                != (item.manifest.schema_version if item.manifest else None),
                "added": [key for key in after if key not in before],
                "removed": [key for key in before if key not in after],
                "changed": [
                    key for key in after if key in before and before[key] != after[key]
                ],
            }
            del current, previous, before, after
        # The generator drops its own binding on the next request; the consumer
        # binding is dropped here so no baseline model survives the match.
        del base_manifest, base_item
    # A matched baseline member that never parsed is ``baseline-missing``. The
    # delivered route projects the target before it learns the baseline failed,
    # so keep that projection count without keeping the rows.
    for base_id, target_ids in targets_for_base.items():
        if base_id in parsed:
            continue
        for member_id in target_ids:
            item = loaded.members[member_id]
            if item.manifest:
                current = _projection(item.manifest)
                del current
            rows[member_id] = {"id": member_id, "status": "baseline-missing"}
    members = [rows[member_id] for member_id in loaded.members]
    removed = [
        member.id for member in (base_doc.members if base_doc else []) if member.id not in loaded.members
    ]
    claims_before = {claim.id: claim.model_dump(mode="json") for claim in (base_doc.claims if base_doc else [])}
    claims_after = {claim.id: claim.model_dump(mode="json") for claim in loaded.document.claims}
    relationships_before = {
        item.id: item.model_dump(mode="json") for item in (base_doc.relationships if base_doc else [])
    }
    relationships_after = {
        item.id: item.model_dump(mode="json") for item in loaded.document.relationships
    }
    return {
        "members": members,
        "removed_members": removed,
        "claims": {
            "added": sorted(set(claims_after) - set(claims_before)),
            "removed": sorted(set(claims_before) - set(claims_after)),
            "changed": sorted(key for key in claims_after if key in claims_before and claims_after[key] != claims_before[key]),
        },
        "relationships": {
            "added": sorted(set(relationships_after) - set(relationships_before)),
            "removed": sorted(set(relationships_before) - set(relationships_after)),
            "changed": sorted(key for key in relationships_after if key in relationships_before and relationships_after[key] != relationships_before[key]),
        },
    }


def _stats_envelope(
    rows: list[dict[str, Any]],
    metric: Optional[str],
    latest: bool,
) -> dict[str, Any]:
    from .metric_stats import stats_from_rows

    return {
        "format": "rungraph-stats",
        "version": "0.1",
        "metric": metric,
        "latest": latest,
        "metrics": stats_from_rows(rows),
        "exit_code": 0,
    }


def stats_data(
    loaded: LoadedWorkspace,
    metric: Optional[str] = None,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    """Per-metric count and distribution statistics across workspace members.

    ``ambiguous`` counts a ``(member, run)`` pair that recorded the same metric
    more than once, because one aggregate cannot represent it. Distribution
    fields cover the numeric rows and are null when there are none. ``stddev``
    is the population standard deviation.
    """

    rows = _finalize_rows(value_rows(loaded), latest, metric)
    return _stats_envelope(rows, metric, latest)


def _stats_streamed(
    root,
    members,
    metric: Optional[str] = None,
    *,
    latest: bool = False,
) -> dict[str, Any]:
    rows = _finalize_rows(_stream_rows(root, members), latest, metric)
    return _stats_envelope(rows, metric, latest)


def _runs_envelope(
    rows: list[dict[str, Any]],
    member: Optional[str],
    include_metadata: bool,
    include_summaries: bool,
) -> dict[str, Any]:
    return {
        "format": "rungraph-runs",
        "version": "0.1",
        "member": member,
        "metadata": include_metadata,
        "summaries": include_summaries,
        "runs": rows,
        "exit_code": 0,
    }


def runs_data(
    loaded: LoadedWorkspace,
    member: Optional[str] = None,
    *,
    include_metadata: bool = False,
    include_summaries: bool = False,
) -> dict[str, Any]:
    """List recorded runs across members with their recorded settings.

    Metadata is opt-in: adapter note dictionaries can be large and are not part
    of the default inventory. Counts are per run and come from the loaded
    manifest snapshot, not from re-reading artifacts.
    """
    from .run_inventory import inventory_rows

    rows: list[dict[str, Any]] = []
    for member_id, item in loaded.members.items():
        if member is not None and member_id != member:
            continue
        if item.manifest is None:
            continue
        rows.extend(
            inventory_rows(
                item.manifest,
                member=member_id,
                include_metadata=include_metadata,
                include_summaries=include_summaries,
            )
        )
    rows.sort(key=lambda row: (row["member"], row["run"]))
    return _runs_envelope(rows, member, include_metadata, include_summaries)


def _runs_streamed(
    root,
    members,
    member: Optional[str] = None,
    *,
    include_metadata: bool = False,
    include_summaries: bool = False,
) -> dict[str, Any]:
    from .run_inventory import inventory_rows

    rows: list[dict[str, Any]] = []
    for item, manifest in _streamed_manifests(root, members):
        if member is None or item.member.id == member:
            rows.extend(
                inventory_rows(
                    manifest,
                    member=item.member.id,
                    include_metadata=include_metadata,
                    include_summaries=include_summaries,
                )
            )
        del manifest, item
    rows.sort(key=lambda row: (row["member"], row["run"]))
    return _runs_envelope(rows, member, include_metadata, include_summaries)
