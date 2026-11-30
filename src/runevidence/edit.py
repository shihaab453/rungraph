"""Changing a manifest on purpose.

* ``rehash`` accepts an intended change: it re-records the digest and size of
  chosen files, and re-reads result values that come from those files.
* ``add`` tracks new files without regenerating the whole manifest.

Edits are applied to the manifest's raw JSON rather than to a re-serialized
model, so everything the user wrote by hand (results, claims, links, field
order, fields left out) stays as it was. Nothing is written unless every
requested change can be made.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from .adapters.generic import _unique, valid_slug
from .checks import _tensorboard_cap
from .checks.files import (
    TENSORBOARD_MAX_FILE_BYTES,
    ScanLimitError,
    _is_absolute,
    _read_snapshot_parts,
    _targeted_parts,
    _within,
    iter_files,
)
from .checks.graph import check_graph
from .checks.results import (
    _MISSING,
    MAX_JSON_BYTES,
    TENSORBOARD_CAP_MESSAGE_11,
    TENSORBOARD_PROFILE_HINT,
    _check_one_tensorboard_histogram,
    _check_one_tensorboard_media,
    _check_one_tensorboard_string,
    _check_one_tf2_histogram,
    _locator_kind,
    _tensorboard_path_matches,
    resolve_pointer,
    values_match,
)
from .findings import Code
from .hashing import sha256_file
from .locator_profiles import compare_tensorboard, display_locator
from .manifest import LoadedManifest, artifact_to_dict, validate_manifest
from .models import (
    SCHEMA_VERSION_0_5,
    SCHEMA_VERSION_0_6,
    SCHEMA_VERSION_0_7,
    SCHEMA_VERSION_0_8,
    SCHEMA_VERSION_0_9,
    SCHEMA_VERSION_0_10,
    SCHEMA_VERSION_0_11,
    Artifact,
    AudioValue,
    HistogramValue,
    ImageValue,
    Manifest,
    TensorboardAudioLocator,
    TensorboardHistogramLocator,
    TensorboardImageLocator,
    TensorboardLocator,
    TensorboardStringLocator,
    TensorboardTensorLocator,
    TensorboardTf2AudioLocator,
    TensorboardTf2HistogramLocator,
    TensorboardTf2ImageLocator,
    TensorValue,
    Tf2HistogramValue,
    is_own_file,
)
from .tensorboard_events import (
    EventFileError,
    ScalarOutcome,
    scan_scalars,
    scan_tensorboard_06,
    scan_tensorboard_07,
    scan_tensorboard_08,
    scan_tensorboard_09,
    scan_tensorboard_10,
    scan_tf2_histograms,
)
from .summaries import (
    SUMMARY_SCHEMAS,
    checked_summary,
    describe_state,
    read_bounded,
    summary_owner,
    summary_shape,
)

GLOB_CHARS = set("*?[")


class EditError(Exception):
    """The edit cannot be made as asked; nothing was written."""


class LocatorRefreshUnsupported(EditError):
    """A rehash cannot accept bytes for an artifact read through an object locator."""

    code = "LOCATOR_REFRESH_UNSUPPORTED"


@dataclass
class FileChange:
    id: str
    path: str
    old_sha256: Optional[str]
    new_sha256: Optional[str]
    old_size: Optional[int]
    new_size: Optional[int]
    was_volatile: bool
    volatile: bool

    @property
    def changed(self) -> bool:
        return (self.old_sha256, self.old_size, self.was_volatile) != (
            self.new_sha256,
            self.new_size,
            self.volatile,
        )


@dataclass
class ValueChange:
    result_id: str
    name: str
    old: Any
    new: Any


@dataclass
class RehashPlan:
    files: list[FileChange] = field(default_factory=list)
    values: list[ValueChange] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # results that could not be re-read
    claims: list[str] = field(default_factory=list)  # claims resting on what changed
    kinds: dict[str, int] = field(default_factory=dict)  # verified results per locator kind

    @property
    def changed_files(self) -> list[FileChange]:
        return [f for f in self.files if f.changed]


@dataclass
class AddPlan:
    added: list[dict] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # already tracked (folder expansion only)
    inferred_runs: dict[str, str] = field(default_factory=dict)  # artifact id -> run id


# --- shared helpers --------------------------------------------------------


def _norm(raw: str) -> str:
    out = raw.replace("\\", "/")
    while out.startswith("./"):
        out = out[2:]
    return out


def _on_disk(root: Path, art: Artifact) -> Path:
    norm = _norm(art.path)
    return Path(norm) if _is_absolute(norm) else root / norm


def _key(path: Path) -> str:
    """Comparable form of a path: absolute, and case-folded where the
    filesystem ignores case."""
    return os.path.normcase(os.path.abspath(path))


def glob_match(path: str, pattern: str) -> bool:
    """Shell-style match on a manifest path. ``*`` also crosses folders, so
    ``*.log`` matches logs at any depth."""
    return fnmatch.fnmatchcase(_norm(path), _norm(pattern))


def _entry_index(entries: list[dict], entry_id: str, kind: str) -> int:
    """Bind an edit to one identity, even if the editable list was reordered."""
    hits = [i for i, entry in enumerate(entries) if entry["id"] == entry_id]
    if len(hits) != 1:
        raise EditError(f"Cannot identify a unique {kind} with ID {entry_id!r}; nothing can be re-recorded safely.")
    return hits[0]


# --- rehash ----------------------------------------------------------------


def select_artifacts(loaded: LoadedManifest, targets: list[str], cwd: Optional[Path] = None) -> list[int]:
    """Select artifacts only when every matching interpretation agrees.

    Prefixes id:, run:, path:, folder: and glob: select one interpretation.
    Paths and folders may be manifest-relative or current-folder-relative;
    if both match different sets, use an absolute path to choose one.
    """
    manifest, root = loaded.manifest, loaded.root
    cwd = cwd or Path.cwd()
    runs = {r.id for r in manifest.runs}
    keys = [_key(_on_disk(root, a)) for a in manifest.artifacts]
    paths = [_norm(a.path) for a in manifest.artifacts]
    chosen: set[int] = set()
    unmatched: list[str] = []
    for target in targets:
        prefix, separator, value = target.partition(":")
        explicit = bool(separator) and prefix in {"id", "run", "path", "folder", "glob"}
        if not explicit:
            value = target
        norm = _norm(value)
        folder = norm.rstrip("/") + "/"
        on_disk = _key(cwd / norm)
        under_on_disk = on_disk.rstrip(os.sep) + os.sep
        interpretations = [
            ("id", "id", {i for i, a in enumerate(manifest.artifacts) if value == a.id}),
            ("run", "run", {i for i, a in enumerate(manifest.artifacts) if value in runs and a.run_id == value}),
            ("path", "manifest path", {i for i, path in enumerate(paths) if norm == path}),
            ("path", "current-folder path", {i for i, key in enumerate(keys) if key == on_disk}),
            ("folder", "manifest folder", {i for i, path in enumerate(paths) if path.startswith(folder)}),
            ("folder", "current-folder folder", {i for i, key in enumerate(keys) if key.startswith(under_on_disk)}),
            ("glob", "glob", {
                i for i, path in enumerate(paths)
                if (explicit or GLOB_CHARS & set(norm)) and glob_match(path, norm)
            }),
        ]
        matches = [
            (label, hits) for kind, label, hits in interpretations
            if hits and value and (not explicit or kind == prefix)
        ]
        if not matches:
            unmatched.append(target)
            continue
        hits = matches[0][1]
        if any(other != hits for _, other in matches[1:]):
            details = "; ".join(
                f"{label}: {', '.join(manifest.artifacts[i].id for i in sorted(other))}"
                for label, other in matches
            )
            raise EditError(
                f"Ambiguous target {target!r} ({details}). "
                "Choose id:ID, run:ID, path:PATH, folder:PATH or glob:PATTERN. "
                "If manifest-relative and current-folder paths disagree, use an absolute path."
            )
        chosen.update(hits)
    if unmatched:
        raise EditError(
            "No artifact matches " + ", ".join(repr(t) for t in unmatched)
            + ". Use id:ID, run:ID, path:PATH, folder:PATH or glob:PATTERN (prefixes optional when unambiguous)."
        )
    return sorted(chosen)


def plan_rehash(
    loaded: LoadedManifest,
    raw: dict,
    indexes: list[int],
    volatile: Optional[bool] = None,
) -> RehashPlan:
    """Re-record the chosen artifacts in ``raw`` (edited in place).

    ``volatile`` True marks them existence-only (digest and size cleared),
    False makes them hash-checked again, None keeps each one as it is."""
    manifest, root = loaded.manifest, loaded.root
    plan = RehashPlan()
    selected = [manifest.artifacts[i] for i in indexes]
    targeted = {
        res.artifact_id
        for res in manifest.results
        if res.locator is not None and type(res.locator) is not str
    }
    blocked = sorted(
        {artifact.id for artifact in selected if artifact.id in targeted}
    )
    if blocked:
        # Structured locators have no refresh semantics yet, but only the
        # artifact they read is unsafe to accept. An unrelated file in the
        # same manifest can still be rehashed.
        names = ", ".join(repr(item) for item in blocked)
        verb = "them" if len(blocked) > 1 else "it"
        raise LocatorRefreshUnsupported(
            f"rehash cannot accept new bytes for {names}: recorded values read "
            f"{verb} through a structured locator. Restore the original file, or "
            "re-run the adapter into a new folder and reconcile the result; replacing "
            "this manifest with a fresh scan would discard authored values and locators."
        )
    unreadable: list[str] = []
    for i in indexes:
        art = manifest.artifacts[i]
        entry_index = _entry_index(raw["artifacts"], art.id, "artifact")
        entry = raw["artifacts"][entry_index]
        if entry["path"] != art.path:
            raise EditError(f"Artifact {art.id!r} no longer has its selected path {art.path!r}.")
        target = _on_disk(root, art)
        if not _within(root, target):
            # Refuse before touching the file: re-recording bytes from outside
            # the experiment folder would make the manifest vouch for them.
            unreadable.append(f"{art.id!r} ({art.path}): resolves outside the experiment folder")
            continue
        make_volatile = art.volatile if volatile is None else volatile
        try:
            if not target.is_file():
                raise FileNotFoundError("not a file" if target.exists() else "does not exist")
            digest = None if make_volatile else sha256_file(target)
            size = None if make_volatile else target.stat().st_size
        except OSError as exc:
            unreadable.append(f"{art.id!r} ({art.path}): {exc.strerror or exc}")
            continue
        plan.files.append(
            FileChange(art.id, art.path, art.sha256, digest, art.size_bytes, size, art.volatile, make_volatile)
        )
        if make_volatile:
            # A digest that is never checked would only mislead a reader.
            for key in ("sha256", "size_bytes"):
                if key in entry:
                    entry[key] = None
            raw["artifacts"][entry_index] = _set_volatile(entry)
        else:
            entry.pop("volatile", None)
            entry["sha256"] = digest
            entry["size_bytes"] = size
    if unreadable:
        raise EditError(
            "Cannot re-record files that are missing or unreadable:\n  "
            + "\n  ".join(unreadable)
            + "\nRestore them, or remove their entries from the manifest, then try again."
        )

    # Only a file whose bytes changed can change a value. A recorded value
    # that disagrees with an unchanged file is a typo for validate to report,
    # not something to accept.
    new_bytes = {f.id for f in plan.files if f.new_sha256 and f.new_sha256 != f.old_sha256}
    volatile_ids = {f.id for f in plan.files if f.volatile}
    for res in manifest.results:
        if res.locator is not None and res.artifact_id in volatile_ids:
            plan.notes.append(
                f"{res.id}: source is volatile, so its value was left as is; "
                "use --no-volatile to record its current digest and result value"
            )
    # A locator-less metric summary is re-read from the bytes the edit is
    # accepting (RE-10). A summary that already disagrees with an unchanged
    # file is repaired when the user selects it, so a manifest made stale by
    # the old behaviour does not require init --force.
    selected = {f.id: f for f in plan.files}
    artifacts = {a.id: a for a in manifest.artifacts}
    refresh_summaries = manifest.schema_version in SUMMARY_SCHEMAS
    for res in manifest.results:
        if res.locator is not None or res.artifact_id not in selected:
            continue
        fc, art = selected[res.artifact_id], artifacts.get(res.artifact_id)
        if art is None:
            continue
        if not refresh_summaries or not summary_shape(manifest, res):
            # Preserve the delivered NOTE for a result that matches the legacy
            # key-presence shape but is not refreshed: every 0.3-0.10 summary,
            # and a 0.1/0.2 result whose step/timestamp is not an integer.
            if (
                summary_shape(manifest, res, integer_metadata=False)
                and (fc.id in new_bytes or fc.was_volatile or fc.volatile)
            ):
                plan.notes.append(
                    f"{res.id}: MLflow metric summary (value, step, timestamp) was not re-read "
                    f"from {art.path}; follow the RE-10 safe refresh procedure"
                )
            continue
        if fc.volatile:
            plan.notes.append(
                f"{res.id}: the metric history is volatile, so its summary was left as is; "
                "use --no-volatile to record its digest and refresh the summary"
            )
            continue
        owner, reason = summary_owner(manifest, res)
        if owner is None:
            if reason == "ambiguous":
                raise EditError(
                    f"Cannot refresh metric summary {res.id!r}: more than one installed "
                    "adapter claims it. Nothing was written."
                )
            if reason == "broken":
                raise EditError(
                    f"Cannot refresh metric summary {res.id!r}: an installed adapter failed "
                    "while claiming it. Nothing was written."
                )
            plan.notes.append(
                f"{res.id}: no installed adapter can refresh this metric summary; its "
                "recorded value was accepted as is and validate will report it as unverified"
            )
            continue
        data, state = read_bounded(loaded.root, art.path)
        if data is None:
            raise EditError(
                f"Cannot refresh metric summary {res.id!r}: {art.path} could not be read "
                f"({describe_state(state)}). Nothing was written."
            )
        expected = fc.new_sha256 if fc.new_sha256 is not None else art.sha256
        if expected is not None and hashlib.sha256(data).hexdigest() != expected:
            raise EditError(
                f"Cannot refresh metric summary {res.id!r}: {art.path} changed while the "
                "manifest was being updated. Retry. Nothing was written."
            )
        try:
            summary = owner.read_summary(data)
        except Exception as exc:
            raise EditError(
                f"Cannot refresh metric summary {res.id!r}: the adapter failed "
                f"({type(exc).__name__}). Nothing was written."
            ) from None
        if summary is None:
            raise EditError(
                f"Cannot refresh metric summary {res.id!r}: the adapter did not return a usable "
                "summary (malformed or over a cap). Pick other targets, or mark it volatile "
                "with --volatile. Nothing was written."
            )
        checked = checked_summary(summary)
        if checked is None:
            raise EditError(
                f"Cannot refresh metric summary {res.id!r}: the adapter did not return a usable "
                "summary (malformed, out of range, or over a cap). Pick other targets, or mark "
                "it volatile with --volatile. Nothing was written."
            )
        value, step, timestamp = checked
        old = (res.value, res.metadata.get("step"), res.metadata.get("timestamp_ms"))
        new = checked
        if old == new:
            continue
        j = _entry_index(raw["results"], res.id, "result")
        raw["results"][j]["value"] = value
        metadata = raw["results"][j].setdefault("metadata", {})
        metadata["step"] = step
        metadata["timestamp_ms"] = timestamp
        plan.values.append(ValueChange(res.id, res.name, res.value, value))
        if old[1] != new[1] or old[2] != new[2]:
            plan.notes.append(
                f"{res.id}: step {old[1]!r} -> {new[1]!r}, timestamp_ms {old[2]!r} -> {new[2]!r}"
            )
    _reread_values(loaded, raw, new_bytes, plan)
    accepted = {f.id for f in plan.changed_files} | {v.result_id for v in plan.values}
    if accepted:
        plan.claims = sorted(
            {f.subject for f in check_graph(manifest, accepted) if f.code is Code.claim_at_risk and f.subject}
        )
    validate_manifest(raw)  # our own edit must leave a valid manifest
    return plan


_REFRESH_STATE_MESSAGES = {
    "missing": "the event file is missing",
    "unreadable": "the event file is unreadable",
    "changed": "the event file changed during the read or is not a regular file",
    "symlinked-parent": "a parent of the event file is a symlink",
    "refused-path": "the event path has a refused shape",
    "refused-alias": "the event path resolves through a refused alias",
    "escapes-root": "the event path escapes the experiment folder",
    "over-cap": "the event file exceeds the 128 MiB TensorBoard limit",
}

# Schemas this command accepts. The scanner is selected by the manifest's
# schema on the validator's ladder, so reader strictness matches ``validate``.
_REFRESH_SCHEMAS = (
    SCHEMA_VERSION_0_5,
    SCHEMA_VERSION_0_6,
    SCHEMA_VERSION_0_7,
    SCHEMA_VERSION_0_8,
    SCHEMA_VERSION_0_9,
    SCHEMA_VERSION_0_10,
    SCHEMA_VERSION_0_11,
)

# Handled locator kinds in their printed order. Every other result on a
# selected artifact refuses the artifact.
_REFRESH_KINDS = (
    "tensorboard",
    "tensorboard-string",
    "tensorboard-histogram",
    "tensorboard-image",
    "tensorboard-audio",
    "tensorboard-tensor",
    "tensorboard-tf2-image",
    "tensorboard-tf2-audio",
    "tensorboard-tf2-histogram",
)

_REFRESH_KIND_LABELS = {
    "tensorboard": "scalar",
    "tensorboard-string": "string",
    "tensorboard-histogram": "histogram",
    "tensorboard-image": "image",
    "tensorboard-audio": "audio",
    "tensorboard-tensor": "tensor",
    "tensorboard-tf2-image": "tf2 image",
    "tensorboard-tf2-audio": "tf2 audio",
    "tensorboard-tf2-histogram": "tf2 histogram",
}

# The value class each locator kind requires before its comparison runs.
_REFRESH_VALUE_TYPES = {
    "tensorboard-string": str,
    "tensorboard-histogram": HistogramValue,
    "tensorboard-image": ImageValue,
    "tensorboard-audio": AudioValue,
    "tensorboard-tensor": TensorValue,
    "tensorboard-tf2-image": ImageValue,
    "tensorboard-tf2-audio": AudioValue,
    "tensorboard-tf2-histogram": Tf2HistogramValue,
}

_REFRESH_TF2_MEDIA_KINDS = ("tensorboard-tf2-image", "tensorboard-tf2-audio")


def _refresh_locator_kind(locator: Any) -> Optional[str]:
    """Return the handled kind of ``locator``, or ``None`` when it is not one.

    The order follows the validator's own kind ladder so the most specific
    locator class wins. A string locator, an object locator outside the nine
    kinds, and a missing locator all return ``None``.
    """
    if isinstance(locator, TensorboardTf2ImageLocator):
        return "tensorboard-tf2-image"
    if isinstance(locator, TensorboardTf2HistogramLocator):
        return "tensorboard-tf2-histogram"
    if isinstance(locator, TensorboardTf2AudioLocator):
        return "tensorboard-tf2-audio"
    if isinstance(locator, TensorboardTensorLocator):
        return "tensorboard-tensor"
    if isinstance(locator, TensorboardImageLocator):
        return "tensorboard-image"
    if isinstance(locator, TensorboardAudioLocator):
        return "tensorboard-audio"
    if isinstance(locator, TensorboardHistogramLocator):
        return "tensorboard-histogram"
    if isinstance(locator, TensorboardStringLocator):
        return "tensorboard-string"
    if isinstance(locator, TensorboardLocator):
        return "tensorboard"
    return None


def _refresh_unhandled_label(locator: Any) -> str:
    """Name the result kind this command cannot verify.

    The validator's kind string is reused for every object locator. A string
    locator is a JSON pointer and a missing locator is locator-less.
    """
    if locator is None:
        return "locator-less"
    if isinstance(locator, str):
        return "JSON-pointer"
    return _locator_kind(locator)


def _refresh_requests(results: list) -> dict[str, list]:
    """Group request tuples by handled kind, keeping manifest order.

    The key is ``(tag bytes, step, occurrence)`` for every kind, plus
    ``element`` for the two TF2 media kinds.
    """
    requests: dict[str, list] = {kind: [] for kind in _REFRESH_KINDS}
    for result in results:
        kind = _refresh_locator_kind(result.locator)
        assert kind is not None
        locator = result.locator
        entry = (locator.tag.encode("utf-8"), locator.step, locator.occurrence)
        if kind in _REFRESH_TF2_MEDIA_KINDS:
            entry += (locator.element,)
        requests[kind].append(entry)
    return requests


def _refresh_selections(
    manifest: Manifest, data: bytes | bytearray, requests: dict[str, list]
) -> dict[str, dict]:
    """Select every requested kind with the scanner the validator uses.

    Dispatch follows the schema ladder, and each scanner receives every
    handled request list. A schema-0.11 file gets the 0.10 scanner and then the
    TF2 histogram scanner over the same bytes.
    """
    version = manifest.schema_version
    selections: dict[str, dict] = {kind: {} for kind in _REFRESH_KINDS}
    if version == SCHEMA_VERSION_0_5:
        selections["tensorboard"] = scan_scalars(data, requests["tensorboard"])
        return selections
    if version == SCHEMA_VERSION_0_6:
        scalar, text = scan_tensorboard_06(
            data, requests["tensorboard"], requests["tensorboard-string"]
        )
        selections["tensorboard"] = scalar
        selections["tensorboard-string"] = text
        return selections
    if version == SCHEMA_VERSION_0_7:
        scalar, text, hist = scan_tensorboard_07(
            data,
            requests["tensorboard"],
            requests["tensorboard-string"],
            requests["tensorboard-histogram"],
        )
        selections["tensorboard"] = scalar
        selections["tensorboard-string"] = text
        selections["tensorboard-histogram"] = hist
        return selections
    if version == SCHEMA_VERSION_0_8:
        scalar, text, hist, image, audio = scan_tensorboard_08(
            data,
            requests["tensorboard"],
            requests["tensorboard-string"],
            requests["tensorboard-histogram"],
            requests["tensorboard-image"],
            requests["tensorboard-audio"],
        )
        selections["tensorboard"] = scalar
        selections["tensorboard-string"] = text
        selections["tensorboard-histogram"] = hist
        selections["tensorboard-image"] = image
        selections["tensorboard-audio"] = audio
        return selections
    if version == SCHEMA_VERSION_0_9:
        scalar, text, hist, image, audio, tensor = scan_tensorboard_09(
            data,
            requests["tensorboard"],
            requests["tensorboard-string"],
            requests["tensorboard-histogram"],
            requests["tensorboard-image"],
            requests["tensorboard-audio"],
            requests["tensorboard-tensor"],
        )
        selections["tensorboard"] = scalar
        selections["tensorboard-string"] = text
        selections["tensorboard-histogram"] = hist
        selections["tensorboard-image"] = image
        selections["tensorboard-audio"] = audio
        selections["tensorboard-tensor"] = tensor
        return selections
    (
        scalar,
        text,
        hist,
        image,
        audio,
        tensor,
        tf2_image,
        tf2_audio,
    ) = scan_tensorboard_10(
        data,
        requests["tensorboard"],
        requests["tensorboard-string"],
        requests["tensorboard-histogram"],
        requests["tensorboard-image"],
        requests["tensorboard-audio"],
        requests["tensorboard-tensor"],
        requests["tensorboard-tf2-image"],
        requests["tensorboard-tf2-audio"],
    )
    selections["tensorboard"] = scalar
    selections["tensorboard-string"] = text
    selections["tensorboard-histogram"] = hist
    selections["tensorboard-image"] = image
    selections["tensorboard-audio"] = audio
    selections["tensorboard-tensor"] = tensor
    selections["tensorboard-tf2-image"] = tf2_image
    selections["tensorboard-tf2-audio"] = tf2_audio
    if version == SCHEMA_VERSION_0_11:
        selections["tensorboard-tf2-histogram"] = scan_tf2_histograms(
            data, requests["tensorboard-tf2-histogram"]
        )
    return selections


def _refresh_selection_phrase(kind: str, selection: Any) -> str:
    """Map one selection outcome to its fixed refresh phrase.

    The TF2 histogram scanner reports string outcomes; every other scanner
    reports ``ScalarOutcome``.
    """
    label = _REFRESH_KIND_LABELS[kind]
    if selection is None:
        return "was not found"
    if kind == "tensorboard-tf2-histogram":
        if selection.outcome == "missing":
            return "was not found"
        if selection.outcome == "unsupported_encoding":
            return f"selects an unsupported {label} encoding"
        return "selects an unsupported value"
    if selection.outcome is ScalarOutcome.mismatch:
        return "was not found"
    if selection.outcome is ScalarOutcome.unsupported_scalar:
        return f"selects an unsupported {label} encoding"
    return "selects an unsupported value"


def _refresh_selection_is_value(kind: str, selection: Any) -> bool:
    if selection is None:
        return False
    if kind == "tensorboard-tf2-histogram":
        return selection.outcome == "value"
    return selection.outcome is ScalarOutcome.value


def _refresh_recorded_type_matches(kind: str, recorded: Any) -> bool:
    """The recorded value must already be the kind's own value class.

    The check helpers would otherwise report a wrong class as a selection or
    comparison outcome, so refresh gates the class before calling them.
    """
    if kind == "tensorboard":
        return not isinstance(recorded, bool) and isinstance(recorded, (int, float))
    return isinstance(recorded, _REFRESH_VALUE_TYPES[kind])


def _refresh_comparison_failed(
    kind: str, result, artifact_path: str, selection: Any
) -> bool:
    """Compare one resolved selection with the validator's own verdict.

    Scalars keep the delivered tolerance comparator. Every other kind calls
    the validator's check helper and treats any finding as a failed
    comparison, because the recorded-type gate already guarantees the class.
    """
    if kind == "tensorboard":
        return not compare_tensorboard(
            result.value, selection.value, float32=selection.float32
        )
    if kind == "tensorboard-string":
        _, failed = _check_one_tensorboard_string(
            result, artifact_path, result.locator, selection
        )
        return failed
    if kind == "tensorboard-histogram":
        _, failed = _check_one_tensorboard_histogram(
            result, artifact_path, result.locator, selection
        )
        return failed
    if kind == "tensorboard-tf2-histogram":
        _, failed = _check_one_tf2_histogram(
            result, artifact_path, result.locator, selection
        )
        return failed
    if kind in _REFRESH_TF2_MEDIA_KINDS:
        _, failed = _check_one_tensorboard_media(
            result,
            artifact_path,
            result.locator,
            selection,
            kind="image" if kind.endswith("image") else "audio",
            model=ImageValue if kind.endswith("image") else AudioValue,
            label=_REFRESH_KIND_LABELS[kind],
        )
        return failed
    _, failed = _check_one_tensorboard_media(
        result,
        artifact_path,
        result.locator,
        selection,
        kind=kind.removeprefix("tensorboard-"),
        model=_REFRESH_VALUE_TYPES[kind],
    )
    return failed


def _refresh_error(artifact_id: str, message: str) -> EditError:
    return EditError(f"rehash cannot refresh {artifact_id!r}: {message}")


def _refresh_bytes_error(artifact_id: str, message: str) -> EditError:
    return EditError(f"Cannot refresh event bytes for {artifact_id!r}: {message}")


def _refresh_state_error(artifact_id: str, state: str) -> EditError:
    return _refresh_bytes_error(
        artifact_id,
        _REFRESH_STATE_MESSAGES.get(state, "the event file could not be read"),
    )


def plan_refresh(loaded: LoadedManifest, raw: dict, targets: list[str]) -> RehashPlan:
    """Verify schema-0.5 to 0.11 TensorBoard locators; record only bytes.

    Every value is read from the same protected snapshot as the digest. The
    command never rewrites a result value; a changed value is refused and must
    be recorded with ``result edit`` first.
    """
    manifest, root = loaded.manifest, loaded.root
    if manifest.schema_version not in _REFRESH_SCHEMAS:
        raise EditError(
            "rehash cannot refresh: the manifest schema is not 0.5 through 0.11"
        )

    known = {artifact.id: artifact for artifact in manifest.artifacts}
    selected: list[Artifact] = []
    seen: set[str] = set()
    for token in targets:
        if token in seen:
            continue
        seen.add(token)
        artifact = known.get(token)
        if artifact is None:
            raise EditError(
                "--refresh-locators accepts only exact artifact IDs; "
                f"no artifact has ID {token!r}"
            )
        selected.append(artifact)

    by_artifact: dict[str, list] = {}
    for result in manifest.results:
        by_artifact.setdefault(result.artifact_id, []).append(result)

    for artifact in selected:
        if artifact.volatile:
            raise _refresh_error(artifact.id, "it is volatile")
        if getattr(artifact, "artifact_type", "file") != "file":
            raise _refresh_error(artifact.id, "it is a directory artifact")
        if artifact.sha256 is None:
            raise _refresh_error(artifact.id, "it has no recorded digest")
        if not _tensorboard_path_matches(artifact.path):
            raise _refresh_error(artifact.id, "the path is not a TensorBoard event file")
        results = by_artifact.get(artifact.id, [])
        unhandled = next(
            (
                result
                for result in results
                if _refresh_locator_kind(result.locator) is None
            ),
            None,
        )
        if unhandled is not None:
            raise _refresh_error(
                artifact.id,
                f"the artifact reads a {_refresh_unhandled_label(unhandled.locator)} "
                "result, which this command does not refresh",
            )
        if not results:
            raise _refresh_error(
                artifact.id, "the artifact has no TensorBoard locator results"
            )

    capped, _ = _tensorboard_cap(manifest)
    if capped:
        raise EditError(TENSORBOARD_CAP_MESSAGE_11)

    files: list[FileChange] = []
    notes: list[str] = []
    kinds: dict[str, int] = {}
    digest_changed: set[str] = set()
    for artifact in selected:
        parts, path_state = _targeted_parts(root, artifact.path)
        if path_state != "ok":
            raise _refresh_state_error(artifact.id, path_state)
        read = _read_snapshot_parts(
            root,
            parts,
            cap=TENSORBOARD_MAX_FILE_BYTES,
            tensorboard_raised=True,
        )
        if read.state != "ok" or read.snapshot is None or read.snapshot.data is None:
            raise _refresh_state_error(artifact.id, read.state)
        snapshot = read.snapshot
        results = by_artifact[artifact.id]
        try:
            requests = _refresh_requests(results)
        except UnicodeEncodeError:
            raise _refresh_error(artifact.id, "a locator tag is not valid UTF-8") from None
        try:
            selections = _refresh_selections(manifest, snapshot.data, requests)
        except EventFileError:
            raise _refresh_bytes_error(artifact.id, TENSORBOARD_PROFILE_HINT) from None
        for result in results:
            kind = _refresh_locator_kind(result.locator)
            assert kind is not None
            locator = result.locator
            key = (locator.tag.encode("utf-8"), locator.step, locator.occurrence)
            if kind in _REFRESH_TF2_MEDIA_KINDS:
                key += (locator.element,)
            selection = selections[kind].get(key)
            if not _refresh_selection_is_value(kind, selection):
                raise EditError(
                    f"Cannot refresh result {result.id!r}: locator "
                    f"{display_locator(result.locator)} "
                    f"{_refresh_selection_phrase(kind, selection)} in {artifact.path!r}."
                )
            if not _refresh_recorded_type_matches(kind, result.value):
                raise EditError(
                    f"Cannot refresh result {result.id!r}: the recorded value is not a "
                    f"TensorBoard {_REFRESH_KIND_LABELS[kind]}. Fix it with "
                    "'runevidence result edit' first."
                )
            if _refresh_comparison_failed(kind, result, artifact.path, selection):
                raise EditError(
                    f"Cannot refresh result {result.id!r}: recorded value does not match the "
                    "current locator. Record the intended value with 'runevidence result edit' "
                    "first."
                )
            kinds[kind] = kinds.get(kind, 0) + 1
        files.append(
            FileChange(
                artifact.id,
                artifact.path,
                artifact.sha256,
                snapshot.digest,
                artifact.size_bytes,
                snapshot.size,
                artifact.volatile,
                False,
            )
        )
        if snapshot.digest != artifact.sha256:
            digest_changed.add(artifact.id)
            notes.append(
                f"{artifact.id}: accepted new event bytes; recorded TensorBoard locators "
                "are positional within their counting family, so a duplicate insertion or "
                "deletion can retarget an occurrence or a TF2 media element even when its "
                "value is unchanged"
            )
        del read, snapshot

    # Stage only digest/size after every read and value check succeeded.
    for artifact in selected:
        change = next(item for item in files if item.id == artifact.id)
        if not change.changed:
            continue
        entry = raw["artifacts"][_entry_index(raw["artifacts"], artifact.id, "artifact")]
        if entry["path"] != artifact.path:
            raise EditError(f"Artifact {artifact.id!r} no longer has its selected path {artifact.path!r}.")
        entry["sha256"] = change.new_sha256
        entry["size_bytes"] = change.new_size

    claims: list[str] = []
    if digest_changed:
        claims = sorted(
            {
                finding.subject
                for finding in check_graph(manifest, digest_changed)
                if finding.code is Code.claim_at_risk and finding.subject
            }
        )
    if any(change.changed for change in files):
        validate_manifest(raw)
    tally = {kind: kinds[kind] for kind in _REFRESH_KINDS if kinds.get(kind)}
    return RehashPlan(files=files, notes=notes, claims=claims, kinds=tally)


def _set_volatile(entry: dict) -> dict:
    """Mark an artifact volatile, placing the flag after size_bytes like a
    freshly written manifest does, so it reads next to what it overrides."""
    if "volatile" in entry or "size_bytes" not in entry:
        return {**entry, "volatile": True}
    out: dict = {}
    for key, value in entry.items():
        out[key] = value
        if key == "size_bytes":
            out["volatile"] = True
    return out


def _unreadable_json_value(artifact_id: str) -> EditError:
    """A JSON source whose recorded value cannot be re-read is a false pass."""
    return EditError(
        f"rehash cannot accept new bytes for {artifact_id!r}: its JSON locator does "
        "not resolve to a single scalar. Restore the original file, or re-run the "
        "adapter into a new folder and reconcile the result; replacing this manifest "
        "with a fresh scan would discard authored values and locators."
    )


def _reread_values(loaded: LoadedManifest, raw: dict, artifact_ids: set[str], plan: RehashPlan) -> None:
    """Results read from a re-recorded file take the value now in the file.

    Without this, accepting a new metrics file would still fail on its old
    numbers. A file that cannot be parsed, a pointer that is gone and a value
    that is not a single scalar all leave the recorded value decoupled from
    the new digest, so each is refused instead of accepted with a note."""
    manifest = loaded.manifest
    by_id = {a.id: a for a in manifest.artifacts}
    docs: dict[str, Any] = {}
    for res in manifest.results:
        if res.locator is None or res.artifact_id not in artifact_ids:
            continue
        art = by_id[res.artifact_id]
        path = _on_disk(loaded.root, art)
        if path.suffix.lower() != ".json":
            plan.notes.append(f"{res.id}: {art.path} is not a .json file, so its value was not re-read")
            continue
        if art.id not in docs:
            try:
                if path.stat().st_size > MAX_JSON_BYTES:
                    raise ValueError(f"file larger than {MAX_JSON_BYTES} bytes")
                docs[art.id] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, RecursionError) as exc:
                docs[art.id] = exc
        doc = docs[art.id]
        if isinstance(doc, Exception):
            raise _unreadable_json_value(art.id)
        actual = resolve_pointer(doc, res.locator)
        if actual is _MISSING:
            raise _unreadable_json_value(art.id)
        if isinstance(actual, (dict, list)):
            raise _unreadable_json_value(art.id)
        if not values_match(res.value, actual):
            j = _entry_index(raw["results"], res.id, "result")
            raw["results"][j]["value"] = actual
            plan.values.append(ValueChange(res.id, res.name, res.value, actual))


# --- add -------------------------------------------------------------------


def plan_add(
    loaded: LoadedManifest,
    raw: dict,
    paths: list[Path],
    *,
    art_id: Optional[str] = None,
    kind: Optional[str] = None,
    run_id: Optional[str] = None,
    infer_run: bool = True,
    volatile: bool = False,
    cwd: Optional[Path] = None,
) -> AddPlan:
    """Append new artifacts for ``paths`` to ``raw`` (edited in place).

    A folder adds every file inside it that is not tracked yet. Without
    ``run_id``, a new file joins a run only if the tracked files nearest to it
    (same folder, else the closest parent folder holding any) all belong to
    that one run."""
    manifest, root = loaded.manifest, loaded.root
    cwd = cwd or Path.cwd()
    tracked = {_key(_on_disk(root, a)): a.id for a in manifest.artifacts}
    used = (
        {manifest.project.id}
        | {r.id for r in manifest.runs}
        | {a.id for a in manifest.artifacts}
        | {r.id for r in manifest.results}
        | {e.id for e in manifest.evidence}
    )
    if run_id is not None and run_id not in {r.id for r in manifest.runs}:
        raise EditError(f"No run {run_id!r} in the manifest. Runs: {', '.join(r.id for r in manifest.runs) or 'none'}.")
    if art_id is not None and art_id in used:
        raise EditError(f"ID {art_id!r} is already used in the manifest; pick another with --id.")

    plan = AddPlan()
    rels: list[str] = []
    for given in paths:
        try:
            full = (cwd / given).resolve()
        except (OSError, RuntimeError) as exc:
            raise EditError(f"{str(given)!r} cannot be resolved safely: {exc}") from None
        if not full.exists():
            raise EditError(f"{str(given)!r} does not exist")
        if not _within(root, full):
            raise EditError(f"{str(given)!r} is outside the experiment folder {root}")
        if full.is_dir():
            try:
                tree = list(iter_files(root, full))
            except ScanLimitError as exc:
                raise EditError(f"{str(given)!r} cannot be scanned: {exc}") from None
            for rel in tree:
                if is_own_file(rel):
                    continue
                if _key(root / rel) in tracked:
                    plan.skipped.append(rel)
                elif rel not in rels:
                    rels.append(rel)
            continue
        rel = full.relative_to(root).as_posix()
        if is_own_file(rel):
            raise EditError(f"{rel} is RunEvidence's own file and cannot be tracked")
        if _key(full) in tracked:
            raise EditError(
                f"{rel} is already tracked as {tracked[_key(full)]!r}. "
                f"To accept a change to it, use: runevidence rehash <folder> {tracked[_key(full)]}"
            )
        if rel not in rels:
            rels.append(rel)

    if art_id is not None and len(rels) != 1:
        raise EditError(f"--id needs exactly one file, but {len(rels)} would be added")

    for rel in rels:
        path = root / rel
        new_id = art_id or _unique(valid_slug(rel), used)
        used.add(new_id)
        run = run_id
        if run is None and infer_run:
            run = _nearest_run(manifest, rel)
            if run:
                plan.inferred_runs[new_id] = run
        art_fields: dict[str, Any] = {
            "id": new_id,
            "path": rel,
            "sha256": None if volatile else sha256_file(path),
            "size_bytes": None if volatile else path.stat().st_size,
        }
        if volatile:
            art_fields["volatile"] = True
        if kind is not None:
            art_fields["kind"] = kind
        if run is not None:
            art_fields["run_id"] = run
        art = Artifact(**art_fields)
        plan.added.append(artifact_to_dict(art, schema_version=manifest.schema_version))
    raw.setdefault("artifacts", []).extend(plan.added)
    validate_manifest(raw)  # our own edit must leave a valid manifest
    return plan


def _nearest_run(manifest: Manifest, rel: str) -> Optional[str]:
    folders: dict[str, set[Optional[str]]] = {}
    for a in manifest.artifacts:
        parent = str(PurePosixPath(_norm(a.path)).parent)
        folders.setdefault(parent, set()).add(a.run_id)
    for folder in PurePosixPath(rel).parents:
        owners = folders.get(str(folder))
        if owners:
            return next(iter(owners)) if len(owners) == 1 else None
    return None
