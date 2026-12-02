"""Read-only workspace graph, claim states and consumer projections."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from itertools import islice
from pathlib import PurePosixPath
from typing import Any, Iterable, Optional

from ._workspace_index import _MemberView, _model_views
from .checks import run_checks
from .checks.graph import ALLOWED_ENDPOINTS
from .findings import Code, Finding, Severity
from .models import RelationshipType as T
from .workspace import LoadedWorkspace, Ref, WorkspaceError, read_member_manifest

OBJECT_KINDS = ("project", "run", "artifact", "result", "evidence")
NODE_KINDS = ("member", "project", "run", "artifact", "result", "evidence", "claim")
CYCLE_TYPES = {T.derived_from}
CLAIM_TYPES = {T.supports, T.contradicts}
AT_RISK_CODES = {Code.claim_at_risk, Code.dangling_reference}


@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    member: Optional[str]
    local: Optional[str]
    status: str = "recorded"
    label: str = ""


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    relation: str
    origin: str


@dataclass
class Graph:
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    context: list[dict[str, str]] = field(default_factory=list)
    cycles: list[list[str]] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    invalid_edges: list[dict[str, str]] = field(default_factory=list)
    ambiguous_members: set[str] = field(default_factory=set)

    def outgoing(self) -> dict[str, list[Edge]]:
        out: dict[str, list[Edge]] = {}
        for edge in self.edges:
            out.setdefault(edge.source, []).append(edge)
        return out


def node_id(kind: str, member: Optional[str], local: Optional[str] = None) -> str:
    if kind == "member":
        return f"member:{member}"
    if kind == "claim":
        return f"claim:{member}#{local}"
    return f"{kind}:{member}#{local}"


def _resolve_local(graph: Graph, member: str, local: str, kinds: dict[str, str]) -> str:
    if local in kinds:
        kind = kinds[local]
        return node_id(kind, member, local)
    unresolved = f"unresolved:{member}#{local}"
    graph.nodes.setdefault(unresolved, Node(unresolved, "unresolved", member, local, "unresolved"))
    if unresolved not in graph.unresolved:
        graph.unresolved.append(unresolved)
    return unresolved


def _add_edge(graph: Graph, source: str, target: str, relation: T, origin: str) -> None:
    source_node = graph.nodes.get(source)
    target_node = graph.nodes.get(target)
    if source_node is None or target_node is None:
        return
    if source_node.status == "unresolved" or target_node.status == "unresolved":
        graph.edges.append(Edge(source, target, relation.value, origin))
        return
    if source_node.kind == "claim" and relation in CLAIM_TYPES and target_node.kind in (
        "result",
        "evidence",
        "claim",
    ):
        graph.edges.append(Edge(source, target, relation.value, origin))
        return
    allowed = ALLOWED_ENDPOINTS.get(relation)
    if allowed is not None and (source_node.kind, target_node.kind) not in allowed:
        graph.invalid_edges.append(
            {"source": source, "target": target, "relation": relation.value, "origin": origin}
        )
        return
    graph.edges.append(Edge(source, target, relation.value, origin))


def _local_labels(view: _MemberView) -> dict[tuple[str, str], str]:
    """The per-kind label tuples, keyed by the first occurrence of each id."""
    labels: dict[tuple[str, str], str] = {}
    if view.project is not None:
        labels[("project", view.project[0])] = view.project[1]
    for identifier, label in view.runs:
        labels.setdefault(("run", identifier), label)
    for identifier, _run_id, label in view.artifacts:
        labels.setdefault(("artifact", identifier), label)
    for identifier, _run_id, _artifact_id, label in view.results:
        labels.setdefault(("result", identifier), label)
    for identifier, _claim, _supports, _contradicts in view.evidence:
        labels.setdefault(("evidence", identifier), identifier)
    return labels


def _inserted_keys(graph: Graph, start: int) -> list[str]:
    """The keys inserted after ``start``, in insertion order, in O(k)."""
    return list(islice(reversed(graph.nodes), len(graph.nodes) - start))[::-1]


def _build_member_block(graph: Graph, member_id: str, view: _MemberView) -> list[str]:
    """Add one member's nodes and edges; return only the inserted keys."""
    start = len(graph.nodes)
    graph.nodes[node_id("member", member_id)] = Node(
        node_id("member", member_id), "member", member_id, None, label=member_id
    )
    if view.readable is None:
        return _inserted_keys(graph, start)
    if view.duplicates:
        graph.ambiguous_members.add(member_id)
        return _inserted_keys(graph, start)
    local_kinds = dict(view.objects)
    labels = _local_labels(view)
    for identifier, kind in view.objects:
        graph.nodes[node_id(kind, member_id, identifier)] = Node(
            node_id(kind, member_id, identifier), kind, member_id, identifier,
            label=labels[(kind, identifier)],
        )
        graph.edges.append(
            Edge(
                node_id("member", member_id),
                node_id(kind, member_id, identifier),
                "contains",
                "workspace",
            )
        )
    for identifier, run_id, artifact_id, _name in view.results:
        source = node_id("result", member_id, identifier)
        _add_edge(graph, source, node_id("run", member_id, run_id), T.result_of, "inline")
        if artifact_id is not None:
            _add_edge(
                graph, source, node_id("artifact", member_id, artifact_id), T.reported_in, "inline"
            )
    for identifier, run_id, _name in view.artifacts:
        if run_id is not None:
            _add_edge(
                graph,
                node_id("artifact", member_id, identifier),
                node_id("run", member_id, run_id),
                T.produced_by,
                "inline",
            )
    for source, target, relation in view.relationships:
        _add_edge(
            graph,
            _resolve_local(graph, member_id, source, local_kinds),
            _resolve_local(graph, member_id, target, local_kinds),
            relation,
            "member-relationship",
        )
    for identifier, _claim, supports, contradicts in view.evidence:
        for target in list(supports) + list(contradicts):
            relation = T.supports if target in supports else T.contradicts
            _add_edge(
                graph,
                node_id("evidence", member_id, identifier),
                _resolve_local(graph, member_id, target, local_kinds),
                relation,
                "member-evidence",
            )
    return _inserted_keys(graph, start)


def _build_claim_block(graph: Graph, document, views: dict[str, _MemberView]) -> list[str]:
    """Add the workspace claim nodes and relationships; return the inserted keys."""
    start = len(graph.nodes)
    for claim in document.claims:
        claim_node = node_id("claim", document.id, claim.id)
        graph.nodes[claim_node] = Node(claim_node, "claim", document.id, claim.id, label=claim.id)
    for claim in document.claims:
        claim_node = node_id("claim", document.id, claim.id)
        for ref in claim.supports:
            _claim_ref(graph, document, views, claim_node, ref, T.supports, "workspace-claim")
        for ref in claim.contradicts:
            _claim_ref(graph, document, views, claim_node, ref, T.contradicts, "workspace-claim")
    for relationship in document.relationships:
        source = _claim_ref_target(graph, document, views, relationship.source)
        target = _claim_ref_target(graph, document, views, relationship.target)
        _add_edge(graph, source, target, relationship.type, "workspace-relationship")
    return _inserted_keys(graph, start)


def _build_graph_core(document, views: dict[str, _MemberView]) -> Graph:
    graph = Graph()
    for member_id, view in views.items():
        _build_member_block(graph, member_id, view)
    _build_claim_block(graph, document, views)
    _provenance_conflicts(graph)
    graph.cycles = _cycles(graph)
    return graph


def build_graph(loaded: LoadedWorkspace) -> Graph:
    return _build_graph_core(loaded.document, _model_views(loaded))


def _claim_ref_target(graph: Graph, document, views: dict[str, _MemberView], ref: Ref) -> str:
    if ref.claim is not None:
        target = node_id("claim", document.id, ref.claim)
        if target not in graph.nodes:
            graph.nodes[target] = Node(target, "claim", document.id, ref.claim, "unresolved")
            graph.unresolved.append(target)
        return target
    if (
        ref.member not in views
        or views[ref.member].readable is None
        or ref.member in graph.ambiguous_members
    ):
        unresolved = f"unresolved:{ref.member}#{ref.id}"
        graph.nodes.setdefault(
            unresolved, Node(unresolved, "unresolved", ref.member, ref.id, "unresolved")
        )
        if unresolved not in graph.unresolved:
            graph.unresolved.append(unresolved)
        return unresolved
    return _resolve_local(graph, ref.member, ref.id, dict(views[ref.member].objects))


def _claim_ref(
    graph: Graph,
    document,
    views: dict[str, _MemberView],
    source: str,
    ref: Ref,
    relation: T,
    origin: str,
) -> None:
    target = _claim_ref_target(graph, document, views, ref)
    node = graph.nodes.get(target)
    if node is None:
        return
    if node.kind in ("artifact", "run", "project"):
        graph.context.append({"source": source, "target": target, "relation": relation.value})
        return
    _add_edge(graph, source, target, relation, origin)


def _provenance_conflicts(graph: Graph) -> None:
    producers: dict[str, set[str]] = {}
    for edge in graph.edges:
        if edge.relation == T.produced_by.value:
            producers.setdefault(edge.source, set()).add(edge.target)
    for artifact, runs in producers.items():
        if len(runs) > 1:
            graph.invalid_edges.append(
                {"source": artifact, "target": ",".join(sorted(runs)), "relation": "provenance-conflict", "origin": "workspace"}
            )


def _cycles(graph: Graph) -> list[list[str]]:
    allowed = {T.derived_from.value, T.supports.value, T.contradicts.value}
    adjacency: dict[str, list[str]] = {}
    for edge in graph.edges:
        if edge.relation in allowed:
            adjacency.setdefault(edge.source, []).append(edge.target)
    for key in adjacency:
        adjacency[key] = sorted(set(adjacency[key]))
    color: dict[str, int] = {}
    cycles: list[list[str]] = []
    seen: set[frozenset[str]] = set()
    for start in sorted(adjacency):
        if start in color:
            continue
        color[start] = 1
        path = [start]
        on_path = {start}
        frames = [(start, iter(adjacency.get(start, ())))]
        while frames:
            node, children = frames[-1]
            advanced = False
            for child in children:
                if child not in color:
                    color[child] = 1
                    path.append(child)
                    on_path.add(child)
                    frames.append((child, iter(adjacency.get(child, ()))))
                    advanced = True
                    break
                if child in on_path:
                    index = path.index(child)
                    cycle = path[index:]
                    key = frozenset(cycle)
                    if key not in seen:
                        seen.add(key)
                        cycles.append(sorted(cycle))
                        if len(cycles) >= 100:
                            return cycles
            if advanced:
                continue
            frames.pop()
            on_path.discard(path.pop())
            color[node] = 2
    return cycles


@dataclass
class ClaimState:
    id: str
    member: Optional[str]
    text: str
    labels: list[str]
    path: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        order = ["unresolved", "contradiction-recorded", "at-risk", "supported", "uncited"]
        for item in order:
            if item in self.labels:
                return item
        return "uncited"


def _node_belongs_to_failed_member(node: Node, failed_members: frozenset[str] | set[str]) -> bool:
    """True only for objects owned by a member, never a workspace claim node.

    A workspace claim's ``member`` field holds the workspace ID, which may
    coincidentally equal a failed member ID. Claims are not member content, so
    they are excluded; their own citations carry the failure state."""
    return (
        node.kind in OBJECT_KINDS
        and node.member is not None
        and node.member in failed_members
    )


def _finding_touches(findings: dict[str, list[Finding]], node: str) -> bool:
    return any(item.severity == Severity.error for item in findings.get(node, ()))


def _dependency_maps(graph: Graph):
    """Recorded dependency relations, with input_to read in its dependency direction."""
    reported: dict[str, set[str]] = defaultdict(set)
    producer: dict[str, set[str]] = defaultdict(set)
    produced: dict[str, set[str]] = defaultdict(set)
    inputs: dict[str, set[str]] = defaultdict(set)
    derived: dict[str, set[str]] = defaultdict(set)
    citations: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for edge in graph.edges:
        if edge.relation == "reported_in":
            reported[edge.source].add(edge.target)
        elif edge.relation == "result_of":
            producer[edge.source].add(edge.target)
        elif edge.relation == "produced_by":
            producer[edge.source].add(edge.target)
            produced[edge.target].add(edge.source)
        elif edge.relation == "input_to":
            inputs[edge.target].add(edge.source)
        elif edge.relation == "derived_from":
            derived[edge.source].add(edge.target)
        elif edge.relation in ("supports", "contradicts"):
            citations[edge.source].append((edge.relation, edge.target))
    return reported, producer, produced, inputs, derived, citations


def claim_support_closure(graph: Graph, start: str, relations: set[str]) -> set[str]:
    """The support closure reached from one claim node through named relations.

    Mirrors the delivered manifest lineage: a result reaches its source files and
    the inputs of its run, an artifact reaches its producing run and
    derived_from ancestors, and a run reaches its inputs. ``input_to`` is read
    in its dependency direction (run to artifact), not its stored direction.
    """
    reported, producer, produced, inputs, derived, citations = _dependency_maps(graph)

    def kind(node: str) -> str:
        item = graph.nodes.get(node)
        return item.kind if item is not None else "unresolved"

    def foundations(node: str) -> set[str]:
        current = kind(node)
        if current == "result":
            found = {node} | set(reported.get(node, ()))
            for run in producer.get(node, ()):
                found |= set(inputs.get(run, ()))
            return found
        if current == "run":
            return {node} | set(produced.get(node, ())) | set(inputs.get(node, ()))
        return {node}

    def upstream(node: str) -> set[str]:
        current = kind(node)
        found: set[str] = set()
        if current == "result":
            found |= set(reported.get(node, ()))
            found |= set(producer.get(node, ()))
        elif current == "artifact":
            found |= set(producer.get(node, ()))
            found |= set(derived.get(node, ()))
        elif current == "run":
            found |= set(inputs.get(node, ())) | set(derived.get(node, ()))
        elif current in ("claim", "evidence"):
            found |= {target for relation, target in citations.get(node, ()) if relation in relations}
        return found

    seeds = [edge.target for edge in graph.edges if edge.source == start and edge.relation in relations]
    reached: set[str] = set()
    queue: deque[str] = deque()
    for seed in seeds:
        for item in sorted(foundations(seed)):
            if item not in reached:
                reached.add(item)
                queue.append(item)
    while queue:
        node = queue.popleft()
        for item in sorted(upstream(node)):
            if item not in reached:
                reached.add(item)
                queue.append(item)
    return reached


def _claim_states_core(
    document,
    views: dict[str, _MemberView],
    graph: Graph,
    findings_by_member: dict[str, list[Finding]],
    failed_members: frozenset[str] | set[str] = frozenset(),
) -> list[ClaimState]:
    by_node: dict[str, list[Finding]] = {}
    for member_id, findings in findings_by_member.items():
        for finding in findings:
            if finding.subject is not None:
                local = finding.subject
                if local.startswith("claim:"):
                    by_node.setdefault(local, []).append(finding)
                else:
                    for kind in ("evidence", "result", "artifact", "run", "project"):
                        candidate = node_id(kind, member_id, local)
                        if candidate in graph.nodes:
                            by_node.setdefault(candidate, []).append(finding)
                            break
    states: list[ClaimState] = []
    cache: dict[str, ClaimState] = {}
    for member_id, view in views.items():
        if view.readable is None or member_id in graph.ambiguous_members:
            continue
        local_kinds = dict(view.objects)
        for evidence in view.evidence:
            state = _member_state(
                member_id,
                evidence,
                local_kinds,
                graph,
                by_node,
                failed=member_id in failed_members,
            )
            states.append(state)
            cache[node_id("evidence", member_id, evidence[0])] = state
    claims_by_id = {item.id: item for item in document.claims}
    visiting: set[str] = set()

    def workspace_state(claim_id: str) -> ClaimState:
        root_key = node_id("claim", document.id, claim_id)
        if root_key in cache:
            return cache[root_key]
        # An explicit stack, not recursion: a valid chain of 10,000 claims is
        # within the document limit but past Python's recursion limit.
        # frame: [claim id, node key, refs or None, next ref, labels, cited]
        stack: list[list[Any]] = [[claim_id, root_key, None, 0, set(), False]]
        visiting.add(claim_id)
        while stack:
            frame = stack[-1]
            claim_id, key, refs, index, labels, _cited = frame
            claim = claims_by_id[claim_id]
            if refs is None:
                refs = list(claim.supports) + list(claim.contradicts)
                frame[2] = refs
            if index < len(refs):
                ref = refs[index]
                frame[3] = index + 1
                target = _claim_ref_target(graph, document, views, ref)
                node = graph.nodes.get(target)
                if node is None or node.status == "unresolved":
                    labels.add("unresolved")
                    labels.add("at-risk")
                    continue
                if _node_belongs_to_failed_member(node, failed_members):
                    labels.add("at-risk")
                if node.kind in ("artifact", "run", "project"):
                    continue
                frame[5] = True
                if node.kind == "claim":
                    dependency = node.local or ""
                    if dependency in claims_by_id:
                        dependency_key = node_id("claim", document.id, dependency)
                        if dependency_key in cache:
                            labels |= set(cache[dependency_key].labels)
                        elif dependency in visiting:
                            labels.add("unresolved")
                            labels.add("at-risk")
                        else:
                            visiting.add(dependency)
                            stack.append([dependency, dependency_key, None, 0, set(), False])
                    else:
                        inherited = cache.get(target)
                        if inherited is not None:
                            labels |= set(inherited.labels)
                if ref in claim.contradicts and node.status == "recorded":
                    labels.add("contradiction-recorded")
                continue
            whole = claim_support_closure(graph, key, {"supports", "contradicts"})
            if any(
                graph.nodes.get(node) is not None and graph.nodes[node].status == "unresolved"
                for node in whole
            ):
                labels.add("unresolved")
                labels.add("at-risk")
            if any(_finding_touches(by_node, item) for item in whole):
                labels.add("at-risk")
            if any(
                graph.nodes.get(node) is not None
                and _node_belongs_to_failed_member(graph.nodes[node], failed_members)
                for node in whole
            ):
                labels.add("at-risk")
            if labels & {"unresolved", "at-risk"}:
                labels.discard("supported")
            if not frame[5]:
                labels.add("uncited")
            if not labels:
                labels.add("supported")
            cache[key] = ClaimState(claim_id, None, claim.claim, sorted(labels))
            visiting.discard(claim_id)
            stack.pop()
            if stack:
                stack[-1][4] |= labels
        return cache[root_key]

    for claim in document.claims:
        states.append(workspace_state(claim.id))
    return states


def claim_states(
    loaded: LoadedWorkspace,
    graph: Graph,
    findings_by_member: dict[str, list[Finding]],
    failed_members: frozenset[str] | set[str] = frozenset(),
) -> list[ClaimState]:
    return _claim_states_core(
        loaded.document, _model_views(loaded), graph, findings_by_member, failed_members
    )


def _member_state(
    member_id,
    evidence: tuple[str, str, tuple[str, ...], tuple[str, ...]],
    local_kinds: dict[str, str],
    graph,
    by_node,
    *,
    failed: bool = False,
) -> ClaimState:
    identifier, claim, supports, contradicts = evidence
    labels: set[str] = set()
    if failed:
        labels.add("at-risk")
    subjects = by_node.get(node_id("evidence", member_id, identifier), [])
    for finding in subjects:
        if finding.code is Code.dangling_reference:
            labels.add("unresolved")
        if finding.code is Code.claim_at_risk:
            labels.add("at-risk")
        if finding.code is Code.unsupported_claim:
            labels.add("uncited" if finding.severity == Severity.warning else "at-risk")
        if finding.code is Code.conflicting_evidence:
            labels.add("contradiction-recorded")
    if contradicts:
        labels.add("contradiction-recorded")
    if any(ref not in local_kinds for ref in supports):
        labels.add("at-risk")
    start = node_id("evidence", member_id, identifier)
    whole = claim_support_closure(graph, start, {"supports"})
    if any(
        graph.nodes.get(node) is not None and graph.nodes[node].status == "unresolved"
        for node in whole
    ):
        labels.add("unresolved")
        labels.add("at-risk")
    if any(_finding_touches(by_node, item) for item in whole):
        labels.add("at-risk")
    if not supports:
        labels.add("uncited")
    if labels & {"unresolved", "at-risk"}:
        labels.discard("supported")
    if not labels:
        labels.add("supported")
    return ClaimState(identifier, member_id, claim, sorted(labels))


def _failed_check_findings(
    member_id: str, evidence_ids: Iterable[str], exc: Exception
) -> list[Finding]:
    """Findings for a member whose verification could not run.

    A member that loaded once but cannot be re-read or checked is never
    reported as intact. The failure itself is an error, and every evidence
    claim the member recorded is marked at risk so no consumer can read
    ``supported`` from a member the run did not actually verify.
    """

    from .manifest import ManifestLoadError

    if isinstance(exc, ManifestLoadError):
        findings = list(exc.findings)
    else:
        findings = [
            Finding(
                code=Code.member_check_failed,
                severity=Severity.error,
                message=f"member {member_id!r} could not be verified: {exc}",
            )
        ]
    message = f"member {member_id!r} could not be verified; its claims are not supported"
    for identifier in evidence_ids:
        findings.append(
            Finding(
                code=Code.claim_at_risk,
                severity=Severity.error,
                message=message,
                subject=identifier,
            )
        )
    return findings


def _run_member_checks_core(
    root, views: dict[str, _MemberView], *, directory_artifacts: bool = False
) -> dict[str, Any]:
    reports = {}
    findings = {}
    failed: set[str] = set()
    from .manifest import parse_manifest_source

    for member_id, view in views.items():
        if view.readable is None:
            # The initial load already failed; the member's load_error blocks
            # its claims, and re-reading cannot produce a checkable manifest.
            failed.add(member_id)
            continue
        try:
            source, digest = read_member_manifest(root, view)
            if view.digest is None or digest != view.digest:
                raise WorkspaceError(
                    f"member {member_id!r} manifest changed after the workspace loaded; re-run"
                )
            report = run_checks(
                parse_manifest_source(view.manifest_path, source),
                enable_directory_artifacts=directory_artifacts,
            )
        except Exception as exc:
            failed.add(member_id)
            findings[member_id] = _failed_check_findings(
                member_id, (entry[0] for entry in view.evidence), exc
            )
            continue
        reports[member_id] = report
        findings[member_id] = list(report.findings)
    return {"reports": reports, "findings": findings, "failed": failed}


def run_member_checks(loaded: LoadedWorkspace, *, directory_artifacts: bool = False) -> dict[str, Any]:
    return _run_member_checks_core(
        loaded.root, _model_views(loaded), directory_artifacts=directory_artifacts
    )
