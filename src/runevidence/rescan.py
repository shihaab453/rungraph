"""Pure merge core for ``rescan`` (design: ``docs/rescan-merge-rfc.md``).

The module owns the part of a rescan that decides what to write, without
touching the filesystem:

* the platform path key and the canonical-spelling predicate (RFC 4.1);
* the observation key and the two-pass id reservation (RFC 4.1);
* the first-match artifact and result decision trees (RFC 2.3), including the
  *examined* predicate that decides whether recorded bytes may be refreshed;
* the JSON-level merge document, its report and the fixed refusal order
  (RFC 2.1, 6.3, 7.2).

Everything the decision trees need from disk arrives as data: the loaded raw
document, the extraction manifest an adapter produced, and a
:class:`ScanState` holding the post-discovery state of every recorded path and
the discovered regular files. No function here opens, stats or writes a file.

The report reasons that RFC 2.3 leaves open are named here and are stable:

* ``excluded-path``: a recorded regular file discovery legitimately did not
  yield (RFC 2.3c);
* ``type-conflict``: a recorded path is no longer a regular file;
* ``not-event-file``: the result's artifact is not an event file the adapter
  parsed;
* ``kind-not-enabled`` / ``tag-not-selected``: the result is outside the
  selected surface;
* ``no-artifact`` / ``unknown-artifact`` / ``no-locator`` /
  ``locator-string`` / ``foreign-locator``: an authored result the merge never
  compares.
"""

from __future__ import annotations

import copy
import math
import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import PureWindowsPath
from typing import Any, Collection, Iterable, Mapping, Optional, Sequence

from .adapters.generic import _unique, valid_slug
from .checks.graph import check_graph
from .checks.results import _tensorboard_path_matches
from .findings import Code
from .manifest import artifact_to_dict, validate_manifest
from .models import Manifest, is_own_file
from .tag_filter import TagFilter

#: Every locator kind the TensorBoard extraction can emit. A result whose
#: locator kind is outside this set is authored and never compared.
TENSORBOARD_KINDS = frozenset({
    "tensorboard",
    "tensorboard-string",
    "tensorboard-histogram",
    "tensorboard-image",
    "tensorboard-audio",
    "tensorboard-tensor",
    "tensorboard-tf2-image",
    "tensorboard-tf2-audio",
    "tensorboard-tf2-histogram",
})

# --- refusal keys ---------------------------------------------------------

BUSY = "BUSY"
LOCK_UNAVAILABLE = "LOCK_UNAVAILABLE"
MISSING_MANIFEST = "RESCAN_MISSING_MANIFEST"
SIZE = "RESCAN_SIZE"
LOAD_FAILED = "RESCAN_LOAD_FAILED"
ADAPTER_UNKNOWN = "RESCAN_ADAPTER_UNKNOWN"
ADAPTER_INFERENCE = "RESCAN_ADAPTER_INFERENCE"
NOT_MERGEABLE = "RESCAN_NOT_MERGEABLE"
SCHEMA_MISMATCH = "RESCAN_SCHEMA_MISMATCH"
UNSUPPORTED_ARTIFACT = "RESCAN_UNSUPPORTED_ARTIFACT"
NONCANONICAL_PATH = "RESCAN_NONCANONICAL_PATH"
INVALID_TAGS = "RESCAN_INVALID_TAGS"
ALREADY_CAPPED = "RESCAN_ALREADY_CAPPED"
SCAN_LIMIT = "RESCAN_SCAN_LIMIT"
EXTRACT_FAILED = "RESCAN_EXTRACT_FAILED"
DUPLICATE_PATH = "RESCAN_DUPLICATE_PATH"
DUPLICATE_KEY = "RESCAN_DUPLICATE_KEY"
ID_COLLISION = "RESCAN_ID_COLLISION"
TYPE_CONFLICT = "RESCAN_TYPE_CONFLICT"
CHANGED_DIGEST = "RESCAN_CHANGED_DIGEST"
CONFLICT = "RESCAN_CONFLICT"
CITED_PRUNE = "RESCAN_CITED_PRUNE"
MERGED_INVALID = "RESCAN_MERGED_INVALID"
CAP = "RESCAN_CAP"
STAGED_SIZE = "RESCAN_STAGED_SIZE"
BACKUP_FAILED = "RESCAN_BACKUP_FAILED"
WRITE_FAILED = "RESCAN_WRITE_FAILED"
#: The delivered stale-bytes sentence has no ``RESCAN_*`` key (RFC 7.2).
STALE_BYTES = "STALE_BYTES"

#: RFC 7.2, grouped by the numbered stage that owns each line. Within a stage
#: the listed order is precedence. A code's rank is its earliest occurrence.
REFUSAL_STAGES: tuple[tuple[str, ...], ...] = (
    (BUSY, LOCK_UNAVAILABLE),
    (MISSING_MANIFEST, SIZE, LOAD_FAILED),
    (ADAPTER_UNKNOWN, ADAPTER_INFERENCE, NOT_MERGEABLE),
    (SCHEMA_MISMATCH, UNSUPPORTED_ARTIFACT, NONCANONICAL_PATH, EXTRACT_FAILED,
     INVALID_TAGS, ALREADY_CAPPED),
    (SCAN_LIMIT, NONCANONICAL_PATH, EXTRACT_FAILED),
    (TYPE_CONFLICT, DUPLICATE_PATH, DUPLICATE_KEY, ID_COLLISION, CHANGED_DIGEST,
     CONFLICT, CITED_PRUNE),
    (MERGED_INVALID,),
    (CAP,),
    (STAGED_SIZE,),
    (STALE_BYTES, BACKUP_FAILED, WRITE_FAILED),
)


def _rank_table() -> dict[str, int]:
    table: dict[str, int] = {}
    rank = 0
    for stage in REFUSAL_STAGES:
        for code in stage:
            table.setdefault(code, rank)
            rank += 1
    return table


_REFUSAL_RANK = _rank_table()


def first_refusal(codes: Iterable[str]) -> Optional[str]:
    """The first code in RFC 7.2 order, or ``None``.

    The caller collects every refusal it has already detected; this function
    applies the stage order without printing or exiting.
    """
    best: Optional[tuple[int, str]] = None
    for code in codes:
        if code not in _REFUSAL_RANK:
            raise ValueError(f"unknown refusal code {code!r}")
        rank = _REFUSAL_RANK[code]
        if best is None or rank < best[0]:
            best = (rank, code)
    return None if best is None else best[1]


class RescanRefused(Exception):
    """An input the merge core cannot treat as a folder snapshot."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


# --- path spelling --------------------------------------------------------


def _rescan_key(path: str) -> str:
    """The merge's path key: separators fold on Windows alone, case never does.

    A leading ``./`` is stripped so a hand-written spelling can still match;
    RFC 4.1 requires that the recorded and the discovered side agree exactly
    otherwise. On POSIX a backslash is an ordinary name byte and stays.
    """
    key = path
    if os.name == "nt":
        key = key.replace("\\", "/")
    while key.startswith("./"):
        key = key[2:]
    return key


def canonical_relative_path(path: str) -> bool:
    """Whether ``path`` is the one canonical spelling RFC 3 step 4 accepts."""
    if not isinstance(path, str) or not path:
        return False
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    if "\x00" in path or "\\" in path:
        return False
    if path.startswith("/") or os.path.isabs(path):
        return False
    if PureWindowsPath(path).drive:
        return False
    if path.endswith("/"):
        return False
    parts = path.split("/")
    if any(part == "" or part in (".", "..") for part in parts):
        return False
    if path.startswith("./"):
        return False
    return _rescan_key(path) == path


def recorded_spelling_refusal(raw: Mapping[str, Any]) -> Optional[str]:
    """``RESCAN_NONCANONICAL_PATH`` when any recorded artifact path is not canonical."""
    for artifact in raw.get("artifacts", ()):
        if not canonical_relative_path(artifact.get("path")):
            return NONCANONICAL_PATH
    return None


def surface_unsupported_reason(
    artifact: Mapping[str, Any],
    *,
    own_reals: Collection[str] = (),
    recorded_real: Optional[str] = None,
) -> Optional[str]:
    """Why a recorded artifact is outside the merge surface, else ``None``.

    ``own_reals`` holds the resolved spellings of the loaded manifest and its
    backup generations; a path that resolves to one of them is RunEvidence's
    own file (RFC 3 step 4). The caller resolves paths, because the core never
    touches disk.
    """
    if artifact.get("artifact_type", "file") != "file":
        return "directory"
    if artifact.get("volatile") is True:
        return "volatile"
    if recorded_real is not None and recorded_real in own_reals:
        return "own-file"
    path = artifact.get("path")
    if isinstance(path, str) and is_own_file(path):
        return "own-file"
    return None


def recorded_surface_refusal(
    raw: Mapping[str, Any],
    *,
    own_reals: Collection[str] = (),
    recorded_reals: Mapping[str, Optional[str]] | None = None,
) -> Optional[str]:
    """``RESCAN_UNSUPPORTED_ARTIFACT`` for a refused recorded artifact field."""
    reals = recorded_reals or {}
    for artifact in raw.get("artifacts", ()):
        path = artifact.get("path")
        real = reals.get(path) if isinstance(path, str) else None
        if surface_unsupported_reason(
            artifact, own_reals=own_reals, recorded_real=real
        ) is not None:
            return UNSUPPORTED_ARTIFACT
    return None


@dataclass(frozen=True)
class PreflightFacts:
    """The refusal conditions preflight can detect, in no particular order."""

    schema_mismatch: bool = False
    unsupported_surface: bool = False
    noncanonical_recorded: bool = False
    non_regular_recorded: bool = False
    recorded_lstat_failed: bool = False
    invalid_tags: bool = False
    already_capped: bool = False


def preflight_refusal(facts: PreflightFacts) -> Optional[str]:
    """RFC 7.2 item 4: the first recorded-artifact refusal, in fixed order."""
    if facts.schema_mismatch:
        return SCHEMA_MISMATCH
    if facts.unsupported_surface:
        return UNSUPPORTED_ARTIFACT
    if facts.noncanonical_recorded:
        return NONCANONICAL_PATH
    if facts.non_regular_recorded:
        return UNSUPPORTED_ARTIFACT
    if facts.recorded_lstat_failed:
        return EXTRACT_FAILED
    if facts.invalid_tags:
        return INVALID_TAGS
    if facts.already_capped:
        return ALREADY_CAPPED
    return None


# --- observation identity -------------------------------------------------


def _locator_field(locator: Any, name: str, default: Any = None) -> Any:
    if isinstance(locator, dict):
        return locator.get(name, default)
    return getattr(locator, name, default)


def is_tensorboard_locator(locator: Any) -> bool:
    return _locator_field(locator, "kind") in TENSORBOARD_KINDS


def observation_key(artifact_path: str, locator: Any) -> tuple:
    """The result key of RFC 4.1, using the artifact's recorded spelling."""
    return (
        _rescan_key(artifact_path),
        _locator_field(locator, "kind"),
        _locator_field(locator, "tag"),
        _locator_field(locator, "step"),
        _locator_field(locator, "occurrence"),
        _locator_field(locator, "element", 0),
    )


def is_examined(
    locator: Any,
    *,
    artifact_path: Optional[str],
    event_paths: Collection[str],
    enabled_kinds: Collection[str],
    tag_filter: Optional[TagFilter],
) -> bool:
    """RFC 2.3: the adapter parsed this event file, the kind is enabled and the tag selected."""
    if artifact_path is None:
        return False
    if _rescan_key(artifact_path) not in event_paths:
        return False
    kind = _locator_field(locator, "kind")
    if kind not in TENSORBOARD_KINDS or kind not in enabled_kinds:
        return False
    tag = _locator_field(locator, "tag")
    if not isinstance(tag, str):
        return False
    if tag_filter is not None and not tag_filter.matches(tag):
        return False
    return True


def _values_equal(recorded: Any, observed: Any) -> bool:
    """Exact JSON kind and value, with only the NaN branch of ``values_match``."""
    if isinstance(recorded, float) and isinstance(observed, float):
        if math.isnan(recorded) or math.isnan(observed):
            return math.isnan(recorded) and math.isnan(observed)
    if type(recorded) is not type(observed):
        return False
    if isinstance(recorded, dict):
        if recorded.keys() != observed.keys():
            return False
        return all(_values_equal(recorded[key], observed[key]) for key in recorded)
    if isinstance(recorded, list):
        return len(recorded) == len(observed) and all(
            _values_equal(left, right) for left, right in zip(recorded, observed)
        )
    return recorded == observed


# --- discovery snapshot ---------------------------------------------------


class RecordedState(str, Enum):
    """The authoritative post-discovery state of one recorded artifact path."""

    DISCOVERED = "discovered"  # regular and yielded by discovery
    EXCLUDED = "excluded"  # regular and present, discovery did not yield it
    MISSING = "missing"  # lstat reported ENOENT
    NON_REGULAR = "non-regular"  # lstat found a non-regular kind


@dataclass(frozen=True)
class ScanState:
    """Everything the decision trees need to know about the folder.

    ``files`` is the post-lstat extraction set: discovered regular files,
    canonical, relative and ``/``-separated. ``recorded`` maps every recorded
    ``artifact.path`` (its exact spelling) to its state. ``skipped`` holds
    unrecorded discovered paths dropped as non-regular; RFC 2.3 reports them
    outside the ten classes.
    """

    files: tuple[str, ...]
    recorded: Mapping[str, RecordedState]
    skipped: tuple[str, ...] = ()


# --- report ---------------------------------------------------------------

TEN_CLASSES = (
    "added",
    "unchanged",
    "changed_conflict",
    "changed_digest_conflict",
    "changed_type_conflict",
    "stale",
    "out_of_scope",
    "orphaned",
    "authored_preserved",
    "not_found",
)
#: ``skipped`` is a report list and count, not a class (RFC 2.3).
CLASS_KEYS = TEN_CLASSES + ("skipped",)


def _plural(count: int, name: str) -> str:
    return f"{count} {name}" if count == 1 else f"{count} {name}s"


def _json_safe(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        if math.isnan(value):
            return "NaN"
        return "Infinity" if value > 0 else "-Infinity"
    if isinstance(value, dict):
        return {key: _json_safe(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_json_safe(child) for child in value]
    return value


@dataclass(frozen=True)
class RescanReport:
    """The merge report of RFC 6.3, with every count equal to its array length."""

    counts: Mapping[str, int]
    added: list[dict] = field(default_factory=list)
    unchanged: list[dict] = field(default_factory=list)
    changed_conflict: list[dict] = field(default_factory=list)
    changed_digest_conflict: list[dict] = field(default_factory=list)
    changed_type_conflict: list[dict] = field(default_factory=list)
    stale: list[dict] = field(default_factory=list)
    pruned: list[dict] = field(default_factory=list)
    refused_cited: list[dict] = field(default_factory=list)
    out_of_scope: list[dict] = field(default_factory=list)
    orphaned: list[dict] = field(default_factory=list)
    authored_preserved: list[dict] = field(default_factory=list)
    not_found: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    bytes_updated: list[dict] = field(default_factory=list)
    accepted_values: list[dict] = field(default_factory=list)
    claims_at_risk: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def counts_text(self) -> str:
        """The count clause of the text report, in RFC 6.3 order."""
        c = self.counts
        return (
            f"{c['added']} added, {c['unchanged']} unchanged, "
            f"{len(self.changed_conflict)} changed, "
            f"{_plural(len(self.changed_digest_conflict), 'digest conflict')}, "
            f"{_plural(len(self.changed_type_conflict), 'type conflict')}, "
            f"{c['stale']} stale ({len(self.pruned)} pruned, "
            f"{len(self.refused_cited)} cited), "
            f"{c['out_of_scope']} out of scope, {c['orphaned']} orphaned, "
            f"{c['authored_preserved']} authored-preserved, "
            f"{c['not_found']} not found, {c['skipped']} skipped"
        )

    def metrics(self) -> dict:
        return {
            "bytes_updated": _json_safe(self.bytes_updated),
            "accepted_values": _json_safe(self.accepted_values),
        }

    def to_json(self) -> dict:
        """The report fragment of the RFC 6.3 document, ready for ``allow_nan=False``."""
        return _json_safe({
            "counts": dict(self.counts),
            "added": self.added,
            "unchanged": self.unchanged,
            "changed_conflict": self.changed_conflict,
            "changed_digest_conflict": self.changed_digest_conflict,
            "changed_type_conflict": self.changed_type_conflict,
            "pruned": self.pruned,
            "stale": self.stale,
            "refused_cited": self.refused_cited,
            "out_of_scope": self.out_of_scope,
            "orphaned": self.orphaned,
            "not_found": self.not_found,
            "authored_preserved": self.authored_preserved,
            "skipped": self.skipped,
            "metrics": self.metrics(),
            "claims_at_risk": list(self.claims_at_risk),
            "notes": list(self.notes),
        })


@dataclass(frozen=True)
class MergePlan:
    """A built document, its report, and the refusal that stops a write."""

    document: dict
    report: RescanReport
    refusal: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.refusal is None


# --- recorded and extracted views ----------------------------------------


@dataclass
class _RecordedArtifact:
    index: int
    path: str
    key: str
    entry_id: str
    run_id: Optional[str]
    sha256: Optional[str]
    size_bytes: Optional[int]
    state: RecordedState
    outcome: str = ""
    reason: Optional[str] = None


@dataclass
class _RecordedResult:
    index: int
    entry: dict
    entry_id: str
    artifact_id: Optional[str]
    key: Optional[tuple]
    recorded_value: Any = None
    examined: bool = False
    outcome: str = ""
    reason: Optional[str] = None


@dataclass
class _ExtractedArtifact:
    data: dict
    path: str
    key: str
    entry_id: str
    run_id: Optional[str]
    sha256: Optional[str]
    size_bytes: Optional[int]
    is_event: bool
    new_id: Optional[str] = None


@dataclass
class _ExtractedResult:
    data: dict
    entry_id: str
    run_id: str
    artifact: _ExtractedArtifact
    key: Optional[tuple]
    value: Any


def _recorded_artifacts(raw: Mapping[str, Any]) -> list[_RecordedArtifact]:
    return [
        _RecordedArtifact(
            index=index,
            path=entry["path"],
            key=_rescan_key(entry["path"]),
            entry_id=entry["id"],
            run_id=entry.get("run_id"),
            sha256=entry.get("sha256"),
            size_bytes=entry.get("size_bytes"),
            state=RecordedState.DISCOVERED,
        )
        for index, entry in enumerate(raw.get("artifacts", ()))
    ]


def _extracted_artifacts(extraction: Manifest) -> list[_ExtractedArtifact]:
    views: list[_ExtractedArtifact] = []
    for model in extraction.artifacts:
        data = artifact_to_dict(model, schema_version=extraction.schema_version)
        path = data["path"]
        views.append(
            _ExtractedArtifact(
                data=data,
                path=path,
                key=_rescan_key(path),
                entry_id=data["id"],
                run_id=data.get("run_id"),
                sha256=data.get("sha256"),
                size_bytes=data.get("size_bytes"),
                is_event=_tensorboard_path_matches(path),
            )
        )
    return views


def _extracted_results(
    extraction: Manifest,
    artifacts_by_id: Mapping[str, _ExtractedArtifact],
    recorded_artifacts_by_key: Mapping[str, _RecordedArtifact],
) -> list[_ExtractedResult]:
    views: list[_ExtractedResult] = []
    for model in extraction.results:
        data = model.model_dump(mode="json", exclude_defaults=False)
        artifact_id = data.get("artifact_id")
        if artifact_id is None or artifact_id not in artifacts_by_id:
            raise RescanRefused(EXTRACT_FAILED)
        artifact = artifacts_by_id[artifact_id]
        matched = recorded_artifacts_by_key.get(artifact.key)
        key_path = matched.path if matched is not None else artifact.path
        key = observation_key(key_path, model.locator) if is_tensorboard_locator(
            model.locator
        ) else None
        views.append(
            _ExtractedResult(
                data=data,
                entry_id=data["id"],
                run_id=data["run_id"],
                artifact=artifact,
                key=key,
                value=data.get("value"),
            )
        )
    return views


def _result_order(item: _RecordedResult) -> tuple:
    key = item.key if item.key is not None else ("", "", "", -1, 0, 0)
    return (key, item.entry_id)


def _extracted_order(item: _ExtractedResult) -> tuple:
    key = item.key if item.key is not None else ("", "", "", -1, 0, 0)
    return (key, item.entry_id)


def _append_entries(document: dict, key: str, entries: Sequence[dict]) -> None:
    """Append to an existing list, or insert a missing one in writer order."""
    if not entries:
        return
    if key in document:
        document[key].extend(entries)
        return
    order = ("runs", "artifacts", "results", "evidence", "relationships")
    later = order[order.index(key) + 1:]
    position = len(document)
    names = list(document)
    for name in later:
        if name in names:
            position = names.index(name)
            break
    items = list(document.items())
    items.insert(position, (key, list(entries)))
    document.clear()
    document.update(items)


# --- citation index -------------------------------------------------------


def _citation_index(raw: Mapping[str, Any]) -> dict[str, list[str]]:
    """Map each cited id to the bare claim id or ``relationship:<index>`` names.

    One pass over evidence and relationships, so a stale result's citations
    cost the same as the first one's (RFC 8).
    """
    index: dict[str, list[str]] = {}

    def add(target: Any, source: str) -> None:
        if not isinstance(target, str):
            return
        found = index.setdefault(target, [])
        if source not in found:
            found.append(source)

    for evidence in raw.get("evidence", ()):
        claim = evidence.get("id")
        if not isinstance(claim, str):
            continue
        for field_name in ("supports", "contradicts"):
            for target in evidence.get(field_name) or ():
                add(target, claim)
    for position, relationship in enumerate(raw.get("relationships", ())):
        source = f"relationship:{position}"
        add(relationship.get("source"), source)
        add(relationship.get("target"), source)
    return index


def _claims_at_risk(document: dict, changed_ids: Collection[str]) -> list[str]:
    """Claim ids that rest on a changed observation."""
    changed = set(changed_ids)
    if not changed:
        return []
    cited: set[str] = set()
    for evidence in document.get("evidence", ()):
        claim = evidence.get("id")
        if not isinstance(claim, str):
            continue
        targets = set(evidence.get("supports") or ()) | set(
            evidence.get("contradicts") or ()
        )
        if targets & changed:
            cited.add(claim)
    model = validate_manifest(document)
    for finding in check_graph(model, changed):
        if finding.code is Code.claim_at_risk and finding.subject:
            cited.add(finding.subject)
    return sorted(cited)


# --- artifact classification ---------------------------------------------


def _artifact_sort_key(artifact: _RecordedArtifact) -> tuple:
    return (_rescan_key(artifact.path), artifact.entry_id)


# --- merge ----------------------------------------------------------------


def build_merge(
    raw: Mapping[str, Any],
    extraction: Manifest,
    scan: ScanState,
    *,
    enabled_kinds: Collection[str],
    tag_filter: Optional[TagFilter] = None,
    accept_values: bool = False,
    prune_stale: bool = False,
    accept_digest: bool = False,
) -> MergePlan:
    """Build the merged document and report for one rescan.

    ``raw`` is the loaded manifest's JSON and is never mutated. ``extraction``
    is the adapter's manifest for the post-lstat discovery set; ``scan`` says
    what the folder holds now. A structurally usable document is returned even
    when the plan refuses, so the caller can report every class; the caller
    writes only when :attr:`MergePlan.ok` is true.
    """
    document = copy.deepcopy(dict(raw))
    # Preflight refuses these before discovery, so reaching them here means a
    # caller skipped a step. Refusing keeps a merge from writing a spelling the
    # next run would reject.
    if recorded_spelling_refusal(document) is not None:
        raise RescanRefused(NONCANONICAL_PATH)
    for path in scan.files:
        if not canonical_relative_path(path):
            raise RescanRefused(NONCANONICAL_PATH)
    recorded_artifacts = _recorded_artifacts(document)
    extracted_artifacts = _extracted_artifacts(extraction)
    extracted_by_id = {item.entry_id: item for item in extracted_artifacts}
    extracted_by_key: dict[str, _ExtractedArtifact] = {}
    duplicate_extracted_path = False
    for item in extracted_artifacts:
        if item.key in extracted_by_key:
            duplicate_extracted_path = True
        else:
            extracted_by_key[item.key] = item

    recorded_by_key: dict[str, _RecordedArtifact] = {}
    duplicate_path = duplicate_extracted_path
    for item in recorded_artifacts:
        if item.key in recorded_by_key:
            duplicate_path = True
        else:
            recorded_by_key[item.key] = item
    recorded_by_id = {item.entry_id: item for item in recorded_artifacts}

    files = {_rescan_key(path) for path in scan.files}
    for item in recorded_artifacts:
        state = scan.recorded.get(item.path)
        if state is None:
            raise RescanRefused(EXTRACT_FAILED)
        item.state = RecordedState(state)
        if item.state is RecordedState.DISCOVERED and item.key not in files:
            raise RescanRefused(EXTRACT_FAILED)
        if item.state is RecordedState.EXCLUDED and item.key in files:
            raise RescanRefused(EXTRACT_FAILED)
        if item.state is RecordedState.DISCOVERED and item.key not in extracted_by_key:
            raise RescanRefused(EXTRACT_FAILED)
    for item in extracted_artifacts:
        if item.key not in files:
            raise RescanRefused(EXTRACT_FAILED)

    event_paths = {item.key for item in extracted_artifacts if item.is_event}
    enabled = frozenset(enabled_kinds)

    recorded_results = [
        _RecordedResult(
            index=index,
            entry=entry,
            entry_id=entry["id"],
            artifact_id=entry.get("artifact_id"),
            key=None,
            recorded_value=entry.get("value"),
        )
        for index, entry in enumerate(document.get("results", ()))
    ]
    recorded_result_keys: dict[tuple, _RecordedResult] = {}
    duplicate_key = False
    for item in recorded_results:
        artifact = recorded_by_id.get(item.artifact_id) if item.artifact_id else None
        if artifact is not None and is_tensorboard_locator(item.entry.get("locator")):
            item.key = observation_key(artifact.path, item.entry.get("locator"))
            if item.key in recorded_result_keys:
                duplicate_key = True
            else:
                recorded_result_keys[item.key] = item

    for item in recorded_results:
        artifact = recorded_by_id.get(item.artifact_id) if item.artifact_id else None
        item.examined = is_examined(
            item.entry.get("locator"),
            artifact_path=artifact.path if artifact is not None else None,
            event_paths=event_paths,
            enabled_kinds=enabled,
            tag_filter=tag_filter,
        )

    results_by_artifact: dict[str, list[_RecordedResult]] = {}
    for item in recorded_results:
        if item.artifact_id is not None:
            results_by_artifact.setdefault(item.artifact_id, []).append(item)

    extracted_results = _extracted_results(
        extraction, extracted_by_id, recorded_by_key
    )
    observed_by_key: dict[tuple, _ExtractedResult] = {}
    for item in extracted_results:
        if item.key is None:
            continue
        if item.key in observed_by_key:
            duplicate_key = True
        else:
            observed_by_key[item.key] = item

    # Artifact classes, in recorded order.
    changed_ids: set[str] = set()
    bytes_updated: list[tuple[_RecordedArtifact, Any, Any, Any, Any]] = []
    digest_conflicts: list[tuple[_RecordedArtifact, list[str], bool]] = []
    type_conflicts: list[_RecordedArtifact] = []
    not_found_artifacts: list[_RecordedArtifact] = []
    preserved_artifacts: list[_RecordedArtifact] = []
    unchanged_artifacts: list[_RecordedArtifact] = []

    for item in recorded_artifacts:
        if item.state is RecordedState.MISSING:
            item.outcome = "not_found"
            not_found_artifacts.append(item)
            changed_ids.add(item.entry_id)
            continue
        if item.state is RecordedState.NON_REGULAR:
            item.outcome = "changed_type_conflict"
            type_conflicts.append(item)
            changed_ids.add(item.entry_id)
            continue
        if item.state is RecordedState.EXCLUDED:
            item.outcome = "authored_preserved"
            item.reason = "excluded-path"
            preserved_artifacts.append(item)
            continue
        observed = extracted_by_key[item.key]
        differs = (
            observed.sha256 != item.sha256
            or observed.size_bytes != item.size_bytes
        )
        if not differs:
            item.outcome = "unchanged"
            unchanged_artifacts.append(item)
            continue
        outside = [
            result.entry_id
            for result in results_by_artifact.get(item.entry_id, ())
            if not result.examined
        ]
        if outside:
            item.outcome = "changed_digest_conflict"
            digest_conflicts.append((item, outside, accept_digest))
            changed_ids.add(item.entry_id)
            if not accept_digest:
                continue
        else:
            item.outcome = "unchanged"
            unchanged_artifacts.append(item)
        bytes_updated.append(
            (item, item.sha256, observed.sha256, item.size_bytes, observed.size_bytes)
        )

    # Result classes, in recorded order.
    unchanged_results: list[_RecordedResult] = []
    changed_conflicts: list[_RecordedResult] = []
    out_of_scope: list[tuple[_RecordedResult, str]] = []
    orphaned: list[_RecordedResult] = []
    preserved_results: list[tuple[_RecordedResult, str]] = []
    stale: list[_RecordedResult] = []
    refused_cited: list[tuple[_RecordedResult, list[str]]] = []
    withheld_prune = False

    citations = _citation_index(document)
    for item in recorded_results:
        artifact = recorded_by_id.get(item.artifact_id) if item.artifact_id else None
        if item.artifact_id is not None and artifact is None:
            item.outcome = "authored_preserved"
            item.reason = "unknown-artifact"
            preserved_results.append((item, item.reason))
            continue
        if artifact is None:
            item.outcome = "authored_preserved"
            item.reason = "no-artifact"
            preserved_results.append((item, item.reason))
            continue
        if artifact.outcome == "not_found":
            item.outcome = "orphaned"
            orphaned.append(item)
            changed_ids.add(item.entry_id)
            continue
        if artifact.outcome == "changed_type_conflict":
            item.outcome = "authored_preserved"
            item.reason = "type-conflict"
            preserved_results.append((item, item.reason))
            continue
        if artifact.outcome == "authored_preserved":
            item.outcome = "authored_preserved"
            item.reason = artifact.reason or "excluded-path"
            preserved_results.append((item, item.reason))
            continue
        locator = item.entry.get("locator")
        if locator is None:
            item.outcome = "authored_preserved"
            item.reason = "no-locator"
            preserved_results.append((item, item.reason))
            continue
        if isinstance(locator, str):
            item.outcome = "authored_preserved"
            item.reason = "locator-string"
            preserved_results.append((item, item.reason))
            continue
        if not is_tensorboard_locator(locator):
            item.outcome = "authored_preserved"
            item.reason = "foreign-locator"
            preserved_results.append((item, item.reason))
            continue
        if artifact.key not in event_paths:
            item.outcome = "authored_preserved"
            item.reason = "not-event-file"
            preserved_results.append((item, item.reason))
            continue
        kind = _locator_field(locator, "kind")
        if kind not in enabled:
            item.outcome = "out_of_scope"
            item.reason = "kind-not-enabled"
            out_of_scope.append((item, item.reason))
            continue
        if tag_filter is not None and not tag_filter.matches(
            _locator_field(locator, "tag")
        ):
            item.outcome = "out_of_scope"
            item.reason = "tag-not-selected"
            out_of_scope.append((item, item.reason))
            continue
        observed = observed_by_key.get(item.key) if item.key is not None else None
        if observed is None:
            item.outcome = "stale"
            stale.append(item)
            changed_ids.add(item.entry_id)
            cited_by = citations.get(item.entry_id, [])
            if cited_by:
                refused_cited.append((item, cited_by))
                if prune_stale:
                    withheld_prune = True
            continue
        if _values_equal(item.recorded_value, observed.value):
            item.outcome = "unchanged"
            unchanged_results.append(item)
            continue
        item.outcome = "changed_conflict"
        item.reason = None
        changed_conflicts.append(item)
        changed_ids.add(item.entry_id)

    accepted_conflicts = [item for item in changed_conflicts if accept_values]
    rejected_conflicts = [item for item in changed_conflicts if not accept_values]
    pruned = [
        item
        for item in stale
        if prune_stale and not withheld_prune and not citations.get(item.entry_id)
    ]

    # Added entries. Runs are needed by appended artifacts and by results on a
    # matched artifact that records no run.
    appended_artifacts = [
        item for item in extracted_artifacts if item.key not in recorded_by_key
    ]
    appended_results = [
        item
        for item in extracted_results
        if item.key is None or item.key not in recorded_result_keys
    ]

    needed_runs: dict[str, Any] = {}
    extracted_runs = {run.id: run for run in extraction.runs}
    recorded_run_ids = {
        run.get("id") for run in document.get("runs", ()) if isinstance(run, dict)
    }

    def need_run(run_id: Optional[str]) -> None:
        if run_id is None or run_id in recorded_run_ids:
            return
        if run_id not in extracted_runs:
            raise RescanRefused(EXTRACT_FAILED)
        needed_runs.setdefault(run_id, extracted_runs[run_id])

    for item in appended_artifacts:
        if item.is_event:
            need_run(item.run_id)
    for item in appended_results:
        matched = recorded_by_key.get(item.artifact.key)
        if matched is None:
            if item.artifact.is_event:
                need_run(item.run_id)
            continue
        if matched.run_id is not None:
            continue
        need_run(item.run_id)

    appended_runs = [needed_runs[run_id] for run_id in sorted(needed_runs)]

    # Pass 1: reserve every fixed hashed id selected to append.
    manifest_ids = {
        document.get("project", {}).get("id"),
        *recorded_run_ids,
        *(item.entry_id for item in recorded_artifacts),
        *(item.entry_id for item in recorded_results),
        *(
            entry.get("id")
            for entry in document.get("evidence", ())
            if isinstance(entry, dict)
        ),
    }
    manifest_ids.discard(None)
    reserved: set[str] = set()
    id_collision = False

    def reserve(fixed_id: str) -> None:
        nonlocal id_collision
        if fixed_id in manifest_ids or fixed_id in reserved:
            id_collision = True
            return
        reserved.add(fixed_id)

    for run in appended_runs:
        reserve(run.id)
    for item in appended_artifacts:
        if item.is_event:
            reserve(item.entry_id)
    for item in appended_results:
        reserve(item.entry_id)

    # Pass 2: slug every appended non-event artifact in sorted discovery order,
    # allocating and reserving through ``_unique``'s add-on-allocate rule.
    slug_used = set(manifest_ids) | reserved
    for item in sorted(appended_artifacts, key=lambda art: _rescan_key(art.path)):
        if item.is_event:
            item.new_id = item.entry_id
        else:
            item.new_id = _unique(valid_slug(item.path), slug_used)

    # Added report entries, in RFC 4.3 order.
    added: list[dict] = []
    added_runs: list[dict] = []
    added_artifacts: list[dict] = []
    added_results: list[dict] = []
    added_run_dicts: list[dict] = []
    added_artifact_dicts: list[dict] = []
    added_result_dicts: list[dict] = []

    for run in appended_runs:
        data = run.model_dump(mode="json", exclude_defaults=False)
        added_run_dicts.append(data)
        added_runs.append({"kind": "run", "id": run.id, "name": data.get("name")})
    for item in sorted(appended_artifacts, key=lambda art: _rescan_key(art.path)):
        data = dict(item.data)
        data["id"] = item.new_id
        added_artifact_dicts.append(data)
        added_artifacts.append(
            {"kind": "artifact", "id": item.new_id, "path": item.path}
        )
    for item in sorted(appended_results, key=_extracted_order):
        matched = recorded_by_key.get(item.artifact.key)
        if matched is not None:
            artifact_id = matched.entry_id
            run_id = matched.run_id if matched.run_id is not None else item.run_id
        else:
            artifact_id = item.artifact.new_id or item.artifact.entry_id
            run_id = item.run_id
        data = dict(item.data)
        data["id"] = item.entry_id
        data["artifact_id"] = artifact_id
        data["run_id"] = run_id
        added_result_dicts.append(data)
        added_results.append(
            {"kind": "result", "id": item.entry_id, "name": data.get("name")}
        )
    added.extend(added_runs)
    added.extend(added_artifacts)
    added.extend(added_results)

    # Notes: a new run may share a discovered folder name with a kept run.
    notes: list[str] = []
    kept_run_names: dict[str, str] = {}
    for run in document.get("runs", ()):
        if isinstance(run, dict) and isinstance(run.get("name"), str):
            kept_run_names.setdefault(run["name"], run.get("id"))
    for run in appended_runs:
        name = getattr(run, "name", None)
        if isinstance(name, str) and name in kept_run_names:
            notes.append(
                f"run {run.id} keeps the folder name {name!r}, which run "
                f"{kept_run_names[name]} also uses"
            )
        elif isinstance(name, str):
            kept_run_names[name] = run.id

    refusal = first_refusal([
        code
        for code, present in (
            (TYPE_CONFLICT, bool(type_conflicts)),
            (DUPLICATE_PATH, duplicate_path),
            (DUPLICATE_KEY, duplicate_key),
            (ID_COLLISION, id_collision),
            (CHANGED_DIGEST, any(not accepted for _, _, accepted in digest_conflicts)),
            (CONFLICT, bool(rejected_conflicts)),
            (CITED_PRUNE, withheld_prune),
        )
        if present
    ])

    structural = duplicate_path or duplicate_key or id_collision
    if not structural:
        _append_entries(document, "runs", added_run_dicts)
        _append_entries(document, "artifacts", added_artifact_dicts)
        _append_entries(document, "results", added_result_dicts)
        for item, old_sha, new_sha, old_size, new_size in bytes_updated:
            entry = document["artifacts"][item.index]
            entry["sha256"] = new_sha
            entry["size_bytes"] = new_size
        for item in accepted_conflicts:
            observed = observed_by_key[item.key]
            document["results"][item.index]["value"] = observed.value
        if pruned:
            removed = {item.index for item in pruned}
            document["results"] = [
                entry
                for index, entry in enumerate(document.get("results", ()))
                if index not in removed
            ]
    # A structurally refused document is the loaded input unchanged; it was
    # valid when it loaded, and validating it keeps this function's promise
    # that a returned document always parses.
    validate_manifest(document)

    # Report arrays. Results follow the observation key; artifacts follow the
    # path key, so a reordering of the authored lists cannot reorder a report.
    unchanged: list[dict] = [
        {"kind": "result", "id": item.entry_id}
        for item in sorted(unchanged_results, key=_result_order)
    ] + [
        {"kind": "artifact", "id": item.entry_id}
        for item in sorted(unchanged_artifacts, key=_artifact_sort_key)
    ]
    changed_conflict = [
        {
            "kind": "result",
            "id": item.entry_id,
            "recorded": item.recorded_value,
            "observed": observed_by_key[item.key].value,
            "accepted": accept_values,
        }
        for item in sorted(changed_conflicts, key=_result_order)
    ]
    changed_digest_conflict = [
        {
            "kind": "artifact",
            "id": item.entry_id,
            "outside": list(outside),
            "accepted": accepted,
        }
        for item, outside, accepted in sorted(
            digest_conflicts, key=lambda row: _artifact_sort_key(row[0])
        )
    ]
    changed_type_conflict = [
        {"kind": "artifact", "id": item.entry_id}
        for item in sorted(type_conflicts, key=_artifact_sort_key)
    ]
    pruned_ids = {item.entry_id for item in pruned}
    stale_entries = [
        {
            "kind": "result",
            "id": item.entry_id,
            "cited_by": list(citations.get(item.entry_id, [])),
            "pruned": item.entry_id in pruned_ids,
        }
        for item in sorted(stale, key=_result_order)
    ]
    pruned_entries = [
        {"kind": "result", "id": item.entry_id}
        for item in sorted(pruned, key=_result_order)
    ]
    refused_cited_entries = [
        {"kind": "result", "id": item.entry_id, "cited_by": list(cited_by)}
        for item, cited_by in sorted(refused_cited, key=lambda row: _result_order(row[0]))
    ]
    out_of_scope_entries = [
        {"kind": "result", "id": item.entry_id, "reason": reason}
        for item, reason in sorted(out_of_scope, key=lambda row: _result_order(row[0]))
    ]
    orphaned_entries = [
        {"kind": "result", "id": item.entry_id}
        for item in sorted(orphaned, key=_result_order)
    ]
    authored_preserved = [
        {"kind": "artifact", "id": item.entry_id, "reason": item.reason}
        for item in sorted(preserved_artifacts, key=_artifact_sort_key)
    ] + [
        {"kind": "result", "id": item.entry_id, "reason": reason}
        for item, reason in sorted(
            preserved_results, key=lambda row: _result_order(row[0])
        )
    ]
    not_found_entries = [
        {"kind": "artifact", "id": item.entry_id}
        for item in sorted(not_found_artifacts, key=_artifact_sort_key)
    ]
    skipped_entries = [
        {"path": path, "reason": "not-a-regular-file"}
        for path in sorted(scan.skipped)
    ]

    counts = {
        "added": len(added),
        "unchanged": len(unchanged),
        "changed_conflict": len(changed_conflict),
        "changed_digest_conflict": len(changed_digest_conflict),
        "changed_type_conflict": len(changed_type_conflict),
        "stale": len(stale_entries),
        "out_of_scope": len(out_of_scope_entries),
        "orphaned": len(orphaned_entries),
        "authored_preserved": len(authored_preserved),
        "not_found": len(not_found_entries),
        "skipped": len(skipped_entries),
    }

    report = RescanReport(
        counts=counts,
        added=added,
        unchanged=unchanged,
        changed_conflict=changed_conflict,
        changed_digest_conflict=changed_digest_conflict,
        changed_type_conflict=changed_type_conflict,
        stale=stale_entries,
        pruned=pruned_entries,
        refused_cited=refused_cited_entries,
        out_of_scope=out_of_scope_entries,
        orphaned=orphaned_entries,
        authored_preserved=authored_preserved,
        not_found=not_found_entries,
        skipped=skipped_entries,
        bytes_updated=[
            {
                "kind": "artifact",
                "id": item.entry_id,
                "sha256": [old_sha, new_sha],
                "size_bytes": [old_size, new_size],
            }
            for item, old_sha, new_sha, old_size, new_size in sorted(
                bytes_updated, key=lambda row: _artifact_sort_key(row[0])
            )
        ],
        accepted_values=[
            {
                "kind": "result",
                "id": item.entry_id,
                "recorded": item.recorded_value,
                "observed": observed_by_key[item.key].value,
            }
            for item in sorted(accepted_conflicts, key=_result_order)
        ],
        claims_at_risk=(
            [] if structural else _claims_at_risk(document, changed_ids)
        ),
        notes=notes,
    )
    return MergePlan(document=document, report=report, refusal=refusal)
