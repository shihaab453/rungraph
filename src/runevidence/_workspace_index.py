"""Module-private compact member index for the full-set routes.

The design is ``docs/full-set-decomposition-rfc.md`` section 3. This module is
private: it is not re-exported from ``runevidence/__init__.py`` and no public
page documents it. It holds the per-member view protocol, the frozen
``_MemberIndex``, the one streamed builder, the collector and the model
adapter. The shared cores in ``workspace_graph`` and ``workspace_consumers``
read only the attributes of this view, so the model-backed adapter and the
index-backed route cannot drift.

Nothing here reads a manifest helper at module scope: ``_streamed_indexes``
imports the read and parse helpers inside the function, so a test bootstrap can
wrap the workspace binding before the CLI is imported.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Optional, Protocol, runtime_checkable

from .models import RelationshipType

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .workspace import LoadedMember, LoadedWorkspace


@runtime_checkable
class _MemberView(Protocol):
    """The exact per-member view the shared cores read."""

    member: Any
    manifest_path: Path
    member_id: str
    path: str
    error: Optional[str]
    readable: Optional[bool]
    schema_version: Optional[str]
    digest: Optional[str]
    project: Optional[tuple[str, str]]
    runs: tuple[tuple[str, Optional[str]], ...]
    artifacts: tuple[tuple[str, str, Optional[str]], ...]
    results: tuple[tuple[str, str, Optional[str], str], ...]
    evidence: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...]
    relationships: tuple[tuple[str, str, RelationshipType], ...]
    objects: tuple[tuple[str, str], ...]
    duplicates: frozenset[str]


@dataclass(frozen=True)
class _MemberIndex:
    """One compact member: scalars, tuples and the relationship enum only.

    ``member`` and ``manifest_path`` are the locators the read helper needs.
    They are attached after construction through :func:`_locate`, so the
    dataclass field set stays the compact content set while the view protocol
    still carries the document ``Member`` and resolved ``Path``.
    """

    member_id: str
    path: str
    error: Optional[str]
    readable: Optional[bool]
    schema_version: Optional[str]
    digest: Optional[str]
    project: Optional[tuple[str, str]]
    runs: tuple[tuple[str, Optional[str]], ...]
    artifacts: tuple[tuple[str, str, Optional[str]], ...]
    results: tuple[tuple[str, str, Optional[str], str], ...]
    evidence: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...]
    relationships: tuple[tuple[str, str, RelationshipType], ...]
    objects: tuple[tuple[str, str], ...]
    duplicates: frozenset[str]

    @property
    def member(self):
        return self._member

    @property
    def manifest_path(self) -> Path:
        return self._manifest_path


def _locate(index: _MemberIndex, item: "LoadedMember") -> _MemberIndex:
    """Attach the locators the read helper reads; the content fields stay fixed."""
    object.__setattr__(index, "_member", item.member)
    object.__setattr__(index, "_manifest_path", item.manifest_path)
    return index


def _objects_and_duplicates(
    project: str,
    runs: Iterable[str],
    artifacts: Iterable[str],
    results: Iterable[str],
    evidence: Iterable[str],
) -> tuple[tuple[tuple[str, str], ...], frozenset[str]]:
    """First-occurrence source-order object kinds plus the duplicate id set."""
    objects: list[tuple[str, str]] = []
    seen: set[str] = set()
    duplicates: set[str] = set()
    for kind, identifiers in (
        ("project", (project,)),
        ("run", tuple(runs)),
        ("artifact", tuple(artifacts)),
        ("result", tuple(results)),
        ("evidence", tuple(evidence)),
    ):
        for identifier in identifiers:
            if identifier in seen:
                duplicates.add(identifier)
            else:
                seen.add(identifier)
                objects.append((identifier, kind))
    return tuple(objects), frozenset(duplicates)


def _member_index(item: "LoadedMember", manifest, digest: str) -> _MemberIndex:
    """The success arm: the exact projection of one parsed manifest."""
    project = (manifest.project.id, getattr(manifest.project, "name", manifest.project.id))
    runs = tuple((run.id, getattr(run, "name", run.id)) for run in manifest.runs)
    artifacts = tuple(
        (artifact.id, artifact.run_id, getattr(artifact, "name", artifact.id))
        for artifact in manifest.artifacts
    )
    results = tuple(
        (result.id, result.run_id, result.artifact_id, result.name)
        for result in manifest.results
    )
    evidence = tuple(
        (
            entry.id,
            entry.claim,
            tuple(entry.supports),
            tuple(entry.contradicts),
        )
        for entry in manifest.evidence
    )
    relationships = tuple(
        (relationship.source, relationship.target, relationship.type)
        for relationship in manifest.relationships
    )
    objects, duplicates = _objects_and_duplicates(
        project[0],
        (run[0] for run in runs),
        (artifact[0] for artifact in artifacts),
        (result[0] for result in results),
        (entry[0] for entry in evidence),
    )
    return _locate(
        _MemberIndex(
            member_id=item.member.id,
            path=item.member.path,
            error=None,
            readable=True,
            schema_version=manifest.schema_version,
            digest=digest,
            project=project,
            runs=runs,
            artifacts=artifacts,
            results=results,
            evidence=evidence,
            relationships=relationships,
            objects=objects,
            duplicates=duplicates,
        ),
        item,
    )


def _failed_index(item: "LoadedMember", error: Optional[str]) -> _MemberIndex:
    """The failure arm: no model, so every content field is the pinned empty value."""
    return _locate(
        _MemberIndex(
            member_id=item.member.id,
            path=item.member.path,
            error=error,
            readable=None,
            schema_version=None,
            digest=None,
            project=None,
            runs=(),
            artifacts=(),
            results=(),
            evidence=(),
            relationships=(),
            objects=(),
            duplicates=frozenset(),
        ),
        item,
    )


def _streamed_indexes(root: Path, members: dict[str, "LoadedMember"]):
    """Yield one index per resolved member, releasing each model in turn."""
    from .manifest import ManifestLoadError, parse_manifest_source
    from .workspace import read_member_manifest

    for item in members.values():
        source = None
        try:
            source, digest = read_member_manifest(root, item)
            manifest = parse_manifest_source(item.manifest_path, source).manifest
        except (ManifestLoadError, OSError, ValueError) as exc:
            source = None
            yield item, _failed_index(item, str(exc))
            continue
        index = _member_index(item, manifest, digest)
        yield item, index
        del manifest, source, digest


def _index_members(root: Path, members: dict[str, "LoadedMember"]) -> dict[str, _MemberIndex]:
    """Collect the streamed indexes; retain indexes, never models."""
    indexes: dict[str, _MemberIndex] = {}
    for item, index in _streamed_indexes(root, members):
        indexes[item.member.id] = index
        del item, index
    return indexes


def _model_views(loaded: "LoadedWorkspace") -> dict[str, _MemberIndex]:
    """The model-backed adapter: the same view derived from retained members."""
    views: dict[str, _MemberIndex] = {}
    for member_id, item in loaded.members.items():
        if item.manifest is None:
            views[member_id] = _failed_index(item, item.error)
        else:
            views[member_id] = _member_index(item, item.manifest, item.manifest_digest)
    return views
