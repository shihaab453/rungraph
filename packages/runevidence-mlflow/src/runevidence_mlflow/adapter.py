"""Read a local MLflow file store into a RunEvidence manifest.

This adapter reads only the on-disk file-store layout. That layout is either::

    <store>/<experiment>/meta.yaml
    <store>/<experiment>/<run>/meta.yaml
    <store>/<experiment>/<run>/params/...
    <store>/<experiment>/<run>/metrics/...
    <store>/<experiment>/<run>/tags/...
    <store>/<experiment>/<run>/artifacts/...

or a project folder that contains such a store in ``mlruns/``. No tracking
server is contacted, no URI is resolved, and the MLflow library is not
imported. Experiment and run ``meta.yaml`` files are read with
``yaml.safe_load`` only.

What the manifest gets:

* every ordinary file in the folder as an Artifact with sha256 and size,
  including experiment/run metadata, params, tags, artifacts, and files that
  are unrelated to MLflow;
* one Run per run folder that has valid run metadata and sits directly under
  an experiment folder with valid experiment metadata;
* ``params`` copied as the exact strings stored on disk, with nested names
  such as ``optimizer/name`` preserved;
* one Result per readable metric history. MLflow may write metric rows as
  ``timestamp value step`` or, in older stores, ``timestamp value`` (step 0).
  The recorded value is the row with the greatest ``(step, timestamp, value)``,
  not simply the last physical line;
* ``metadata.mlflow`` with a small whitelist only: experiment id, name and
  lifecycle, run id/name/lifecycle/status, the paths of metric files that
  could not be summarized, and up to three machine-validated values copied
  from the run's tag files under ``metadata.mlflow.reported``,
  ``mlflow.source.git.commit``, ``mlflow.version`` (only when a tool wrote it)
  and ``mlflow.source.type``, which are what the store reported, not
  execution truth.

Deliberately left out: user ids, source names/versions, arbitrary tags,
``artifact_uri`` and ``artifact_location``. Those URIs are never followed,
even when they point at a local folder. Links are never followed either:
symbolic links and Windows directory junctions are skipped. As a second
guard, each physical directory (device and file id) is entered at most once
per scan, so no link-like loop can make discovery repeat itself.

A metric file that is empty, malformed, non-finite, or uses an unsupported
row shape is not summarized at all. Its raw bytes are still hashed, and its
path is listed in the run's ``metadata.mlflow.unreadable``. Broken, unsafe or
wrong-shape experiment/run metadata raises ``AdapterError`` instead of being
silently ignored.
"""

from __future__ import annotations

import math
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterator, Optional

import yaml
from runevidence.adapters import Adapter, AdapterError, Discovery, Summary
from runevidence.adapters.generic import slug
from runevidence.checks.files import (
    IGNORED_DIRS,
    MAX_SCAN_DEPTH,
    MAX_SCAN_DIRECTORIES,
    MAX_SCAN_FILES,
    ScanLimitError,
)
from runevidence.summaries import MAX_SAFE_INT, MIN_SAFE_INT, read_bounded, summary_shape
from runevidence.hashing import sha256_file
from runevidence.models import Artifact, Manifest, Project, Result, Run, is_own_file

MLRUNS_DIR = "mlruns"
META_FILE = "meta.yaml"
TRASH_DIR = ".trash"
# Folders MLflow reserves inside an experiment for things that are not runs.
RESERVED_EXPERIMENT_DIRS = {"tags", "datasets", "traces"}
RUN_NAME_TAG = "mlflow.runName"

_NO_RUNS = (
    "No MLflow runs found. Expected a local MLflow file store: a folder containing "
    "mlruns/<experiment>/meta.yaml and mlruns/<experiment>/<run>/meta.yaml, or the "
    "file-store folder itself with <experiment>/meta.yaml and "
    "<experiment>/<run>/meta.yaml. Point init at the project folder or at its "
    "mlruns folder, or use --adapter generic to hash the folder without MLflow "
    "run detection. Tracking servers and remote or external artifact URIs are not "
    "supported."
)

# MLflow persists RunStatus as an integer enum in run meta.yaml. Map the known
# values to their names for readable output; keep an unknown integer as-is.
_STATUS_NAMES = {1: "RUNNING", 2: "SCHEDULED", 3: "FINISHED", 4: "FAILED", 5: "KILLED"}


class MlflowAdapter(Adapter):
    name = "mlflow"
    description = (
        "MLflow file store (mlruns/): one run per run folder, params and latest metric values."
    )

    def discover(self, root: Path) -> Discovery:
        root = Path(root)
        if not root.is_dir():
            raise AdapterError(f"{root} is not a folder")
        store = _store_dir(root)
        base = root / store if store else root
        try:
            files = sorted(_walk_files(root))
        except ScanLimitError as exc:
            raise AdapterError(f"{exc}; nothing was written") from None
        experiments = _read_experiments(root, base)
        return Discovery(
            root=root,
            files=files,
            details={"store": store, "experiments": experiments},
        )

    def extract(
        self, root: Path, discovery: Discovery, *, project_id: str, project_name: str
    ) -> Manifest:
        experiments: list[dict[str, Any]] = discovery.details.get("experiments", [])
        if not any(exp["runs"] for exp in experiments):
            raise AdapterError(_NO_RUNS)

        used: set[str] = {project_id}
        run_ids: dict[str, str] = {}
        for exp in experiments:
            for run in exp["runs"]:
                run_ids[run["dir"]] = _unique(f"run-{slug(run['dir'])}", used)

        artifacts: list[Artifact] = []
        artifact_ids: dict[str, str] = {}
        for rel in discovery.files:
            path = root / rel
            try:
                digest = sha256_file(path)
                size = path.stat().st_size
            except OSError as exc:
                raise AdapterError(f"could not read file {rel!r}: {exc}") from None
            run_dir = _owner_run(rel, run_ids)
            art_id = _unique(f"artifact-{slug(rel)}", used)
            artifact_ids[rel] = art_id
            artifacts.append(
                Artifact(
                    id=art_id,
                    path=rel,
                    sha256=digest,
                    size_bytes=size,
                    kind=_kind(rel, run_dir),
                    run_id=run_ids.get(run_dir) if run_dir is not None else None,
                )
            )

        results: list[Result] = []
        unreadable: dict[str, list[str]] = {run_dir: [] for run_dir in run_ids}
        unreadable_reasons: dict[str, dict[str, str]] = {run_dir: {} for run_dir in run_ids}
        for rel in discovery.files:
            run_dir = _owner_run(rel, run_ids)
            if run_dir is None:
                continue
            name = _metric_name(rel, run_dir)
            if name is None:
                continue
            summary, reason = _read_metric(root, rel)
            if summary is None:
                unreadable[run_dir].append(rel)
                if reason is not None:
                    unreadable_reasons[run_dir][rel] = reason
                continue
            res_id = _unique(f"metric-{slug(run_dir)}-{slug(name)}", used)
            results.append(
                Result(
                    id=res_id,
                    run_id=run_ids[run_dir],
                    name=name,
                    value=summary.value,
                    artifact_id=artifact_ids[rel],
                    metadata={"step": summary.step, "timestamp_ms": summary.timestamp},
                )
            )

        runs: list[Run] = []
        for exp in experiments:
            for info in exp["runs"]:
                run_dir = info["dir"]
                mlflow: dict[str, Any] = {
                    "experiment_id": exp["experiment_id"],
                    "experiment_name": exp["name"],
                    "run_id": info["run_id"],
                }
                if info["run_name"]:
                    mlflow["run_name"] = info["run_name"]
                if info["lifecycle_stage"]:
                    mlflow["lifecycle_stage"] = info["lifecycle_stage"]
                if info["status"] is not None:
                    mlflow["status"] = info["status"]
                if unreadable[run_dir]:
                    mlflow["unreadable"] = unreadable[run_dir]
                if unreadable_reasons[run_dir]:
                    mlflow["unreadable_reasons"] = unreadable_reasons[run_dir]
                if info.get("reported") is not None:
                    mlflow["reported"] = info["reported"]
                runs.append(
                    Run(
                        id=run_ids[run_dir],
                        name=info["run_name"] or info["run_id"],
                        started_at=info["started_at"],
                        params=_read_params(root, run_dir, discovery.files),
                        metadata={"mlflow": mlflow},
                    )
                )

        project_meta: dict[str, Any] = {"experiments": []}
        for exp in experiments:
            item = {"experiment_id": exp["experiment_id"], "name": exp["name"]}
            if exp["lifecycle_stage"]:
                item["lifecycle_stage"] = exp["lifecycle_stage"]
            project_meta["experiments"].append(item)
        return Manifest(
            project=Project(id=project_id, name=project_name, metadata={"mlflow": project_meta}),
            runs=runs,
            artifacts=artifacts,
            results=results,
        )

    def claims_summary(self, manifest, result) -> bool:
        """A result with the delivered MLflow summary shape is ours to re-read."""
        return summary_shape(manifest, result)

    def read_summary(self, data: bytes) -> Optional[Summary]:
        parsed = _parse_summary(data)
        if parsed is None:
            return None
        value, step, timestamp = parsed
        return Summary(value=value, step=step, timestamp=timestamp)


class _Summary:
    __slots__ = ("value", "step", "timestamp")

    def __init__(self, value: float, step: int, timestamp: int) -> None:
        self.value = value
        self.step = step
        self.timestamp = timestamp


def _store_dir(root: Path) -> str:
    candidate = root / MLRUNS_DIR
    if candidate.is_dir() and not _is_link(candidate) and _within(root, os.path.realpath(candidate)):
        return MLRUNS_DIR
    return ""


def _is_link(path: Path) -> bool:
    """A symbolic link or a Windows directory junction.

    ``Path.is_symlink`` is False for a junction, and ``os.walk`` descends into
    one even with ``followlinks=False``, so junctions are checked separately.
    Other Windows reparse points (for example cloud-storage placeholders) are
    ordinary folders and are not affected."""
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)  # Python 3.12+
    if isjunction is not None:
        return isjunction(path)
    if os.name != "nt":
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return getattr(st, "st_reparse_tag", 0) == stat.IO_REPARSE_TAG_MOUNT_POINT


def _dir_identity(path: Path) -> Optional[tuple[int, int]]:
    """(device, file id) of a directory, or None when the filesystem reports
    no usable id (some network shares report 0)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not st.st_ino:
        return None
    return (st.st_dev, st.st_ino)


def _walk_files(root: Path) -> Iterator[str]:
    """Regular files under root, never following a link or leaving root.

    Each physical directory is entered at most once, so even a loop that is
    not recognized as a link (for example a bind mount of an ancestor) ends
    after one pass instead of repeating the same files under longer paths."""
    seen: set[tuple[int, int]] = set()
    root_identity = _dir_identity(root)
    if root_identity is not None:
        seen.add(root_identity)
    directories = 0
    file_count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        depth = len(Path(dirpath).relative_to(root).parts)
        if depth > MAX_SCAN_DEPTH:
            raise ScanLimitError(f"folder depth exceeds {MAX_SCAN_DEPTH}")
        directories += 1
        if directories > MAX_SCAN_DIRECTORIES:
            raise ScanLimitError(f"more than {MAX_SCAN_DIRECTORIES} folders were scanned")
        kept: list[str] = []
        for name in sorted(dirnames):
            if name in IGNORED_DIRS:
                continue
            full = Path(dirpath) / name
            if _is_link(full) or not _within(root, os.path.realpath(full)):
                continue
            identity = _dir_identity(full)
            if identity is not None:
                if identity in seen:
                    continue
                seen.add(identity)
            kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            file_count += 1
            if file_count > MAX_SCAN_FILES:
                raise ScanLimitError(f"more than {MAX_SCAN_FILES} files were scanned")
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            # Only the generated manifest and its backups at the selected root
            # are omitted. A nested file with the same name is ordinary content.
            if is_own_file(rel):
                continue
            if full.is_symlink():
                continue
            try:
                st = full.stat(follow_symlinks=False)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if not _within(root, os.path.realpath(full)):
                continue
            yield rel


def _read_experiments(root: Path, base: Path) -> list[dict[str, Any]]:
    experiments: list[dict[str, Any]] = []
    for exp_dir in _safe_subdirs(base, root):
        if exp_dir.name == TRASH_DIR:
            continue
        exp_meta = exp_dir / META_FILE
        if not _safe_file(exp_meta, root):
            continue
        exp_rel = exp_meta.relative_to(root).as_posix()
        doc = _read_yaml_mapping(exp_meta, exp_rel, "experiment")
        exp_id = _id_value(doc, "experiment_id", exp_rel, "experiment")
        exp_name = _required_str(doc, "name", exp_rel, "experiment")
        exp_lifecycle = _optional_str(doc, "lifecycle_stage", exp_rel, "experiment")

        runs: list[dict[str, Any]] = []
        for run_dir in _safe_subdirs(exp_dir, root):
            run_meta = run_dir / META_FILE
            if not _safe_file(run_meta, root):
                continue
            run_rel = run_meta.relative_to(root).as_posix()
            run_doc = _read_yaml_mapping(run_meta, run_rel, "run")
            run_id = _run_id(run_doc, run_rel)
            exp_ref = _id_value(run_doc, "experiment_id", run_rel, "run")
            if exp_ref != exp_id:
                raise AdapterError(
                    f"run metadata {run_rel!r} has experiment_id {exp_ref!r}, but it is inside "
                    f"experiment {exp_id!r}. Fix the metadata or move the run folder."
                )
            runs.append(
                {
                    "dir": run_dir.relative_to(root).as_posix(),
                    "run_id": run_id,
                    "run_name": _run_name(run_doc, run_rel),
                    "lifecycle_stage": _optional_str(run_doc, "lifecycle_stage", run_rel, "run"),
                    "status": _status_value(run_doc, run_rel),
                    "started_at": _start_time(run_doc, run_rel),
                    "reported": _read_reported(root, run_dir.relative_to(root).as_posix()),
                }
            )
        experiments.append(
            {
                "dir": exp_dir.relative_to(root).as_posix(),
                "experiment_id": exp_id,
                "name": exp_name,
                "lifecycle_stage": exp_lifecycle,
                "runs": runs,
            }
        )
    return experiments


def _safe_subdirs(folder: Path, root: Path) -> list[Path]:
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name)
    except OSError as exc:
        raise AdapterError(f"could not list {folder}: {exc}") from None
    out: list[Path] = []
    for entry in entries:
        if (
            entry.name in IGNORED_DIRS
            or entry.name == TRASH_DIR
            or entry.name in RESERVED_EXPERIMENT_DIRS
        ):
            continue
        if not entry.is_dir() or _is_link(entry):
            continue
        if not _within(root, os.path.realpath(entry)):
            continue
        out.append(entry)
    return out


def _safe_file(path: Path, root: Path) -> bool:
    if _is_link(path):
        return False
    try:
        st = path.stat(follow_symlinks=False)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and _within(root, os.path.realpath(path))


def _read_yaml_mapping(path: Path, rel: str, kind: str) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AdapterError(f"could not read {kind} metadata {rel!r}: {exc}") from None
    try:
        doc = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError) as exc:
        raise AdapterError(
            f"{kind} metadata {rel!r} is not valid YAML under safe loading: {exc}. "
            "RunEvidence reads metadata with yaml.safe_load only and never executes tags."
        ) from None
    if not isinstance(doc, dict):
        raise AdapterError(
            f"{kind} metadata {rel!r} must be a YAML mapping, not {_type_name(doc)}."
        )
    return doc


def _id_value(doc: dict[str, Any], key: str, rel: str, kind: str) -> str:
    value = doc.get(key)
    if isinstance(value, bool) or not isinstance(value, (str, int)) or str(value) == "":
        raise AdapterError(
            f"{kind} metadata {rel!r} must contain a non-empty string {key!r}; "
            f"found {_type_name(value)}."
        )
    return str(value)


def _run_id(doc: dict[str, Any], rel: str) -> str:
    """Newer MLflow writes run_id; older stores also wrote run_uuid."""
    for key in ("run_id", "run_uuid"):
        if doc.get(key) is not None:
            return _id_value(doc, key, rel, "run")
    raise AdapterError(
        f"run metadata {rel!r} must contain a non-empty string 'run_id' "
        "(or the older 'run_uuid')."
    )


def _status_value(doc: dict[str, Any], rel: str) -> Optional[Any]:
    value = doc.get("status")
    if value is None:
        return None
    if isinstance(value, bool):
        raise AdapterError(f"run metadata {rel!r} has a boolean 'status'.")
    if isinstance(value, int):
        return _STATUS_NAMES.get(value, value)
    if isinstance(value, str):
        return value or None
    raise AdapterError(
        f"run metadata {rel!r} has a 'status' that is neither a string nor an "
        f"integer enum: {_type_name(value)}."
    )


def _required_str(doc: dict[str, Any], key: str, rel: str, kind: str) -> str:
    value = doc.get(key)
    if not isinstance(value, str) or not value:
        raise AdapterError(
            f"{kind} metadata {rel!r} must contain a non-empty string {key!r}; "
            f"found {_type_name(value)}."
        )
    return value


def _optional_str(doc: dict[str, Any], key: str, rel: str, kind: str) -> Optional[str]:
    value = doc.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise AdapterError(
            f"{kind} metadata {rel!r} has a non-string {key!r}: {_type_name(value)}."
        )
    return value or None


def _run_name(doc: dict[str, Any], rel: str) -> Optional[str]:
    name: Optional[str] = None
    raw = doc.get("run_name")
    if raw is not None:
        if not isinstance(raw, str):
            raise AdapterError(
                f"run metadata {rel!r} has a non-string 'run_name': {_type_name(raw)}."
            )
        name = raw or None
    tags = doc.get("tags")
    if tags is not None:
        if not isinstance(tags, list):
            raise AdapterError(
                f"run metadata {rel!r} has a 'tags' value that is not a list."
            )
        for item in tags:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                raise AdapterError(
                    f"run metadata {rel!r} has a tag entry without a string 'key'."
                )
            if item["key"] != RUN_NAME_TAG:
                continue
            value = item.get("value")
            if not isinstance(value, str):
                raise AdapterError(
                    f"run metadata {rel!r} has a non-string {RUN_NAME_TAG!r} tag value."
                )
            if name is None and value:
                name = value
    return name


def _start_time(doc: dict[str, Any], rel: str) -> Optional[datetime]:
    value = doc.get("start_time")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise AdapterError(
            f"run metadata {rel!r} has a non-integer 'start_time' (milliseconds): "
            f"{_type_name(value)}."
        )
    try:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    except (OSError, OverflowError, ValueError) as exc:
        raise AdapterError(f"run metadata {rel!r} has an unusable start_time: {exc}") from None


def _read_params(root: Path, run_dir: str, files: list[str]) -> dict[str, str]:
    prefix = f"{run_dir}/params/"
    params: dict[str, str] = {}
    for rel in files:
        if not rel.startswith(prefix):
            continue
        key = rel[len(prefix) :]
        if not key:
            continue
        try:
            params[key] = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise AdapterError(f"could not read param file {rel!r}: {exc}") from None
    return params


MAX_METRIC_BYTES = 50 * 1024 * 1024
MAX_METRIC_ROWS = 1_000_000
MAX_METRIC_LINE_BYTES = 64 * 1024

MAX_REPORTED_BYTES = 1024
REPORTED_BASIS = "mlflow-run-tag"
_GIT_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_MLFLOW_VERSION = re.compile(r"[0-9]+(\.[0-9]+)+((rc|post|dev)[0-9]+)?")
_SOURCE_TYPES = frozenset({"LOCAL", "PROJECT", "NOTEBOOK", "JOB", "RECIPE", "UNKNOWN"})
# (reported key, tag file name, whole-value acceptance test), fixed order.
_REPORTED_TAGS = (
    ("git_commit", "mlflow.source.git.commit", lambda value: bool(_GIT_COMMIT.fullmatch(value))),
    ("mlflow_version", "mlflow.version", lambda value: bool(_MLFLOW_VERSION.fullmatch(value))),
    ("source_type", "mlflow.source.type", lambda value: value in _SOURCE_TYPES),
)


def _canonical_reported_path(path: str) -> bool:
    """Whether ``path`` is the single spelling this adapter is willing to read.

    The bounded reader rewrites ``\\`` to ``/`` before opening, so a path that
    is not already canonical could name a different file than the one read.
    This mirrors core's rescan predicate without importing it."""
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
    key = path.replace("\\", "/") if os.name == "nt" else path
    while key.startswith("./"):
        key = key[2:]
    return key == path


def _read_reported(root: Path, run_dir: str) -> Optional[dict[str, Any]]:
    """The ``reported`` object for one run, or None when no value survives.

    Each tag file is read once, whole, and kept only when it matches its
    pattern. Nothing is stripped, folded, repaired or truncated, and a path
    that is not canonical omits every value for the run."""
    values: dict[str, str] = {}
    for key, tag, accept in _REPORTED_TAGS:
        rel = f"{run_dir}/tags/{tag}"
        if not _canonical_reported_path(rel):
            return None
        data, _state = read_bounded(root, rel, MAX_REPORTED_BYTES)
        if data is None:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if not accept(text):
            continue
        values[key] = text
    if not values:
        return None
    return {"basis": REPORTED_BASIS, "values": {key: values[key] for key in sorted(values)}}


# Exactly the boundaries str.splitlines() recognizes, in UTF-8 bytes.
_LINE_BREAK = re.compile(
    rb"\r\n|\r|\n|\x0b|\x0c|\x1c|\x1d|\x1e|\xc2\x85|\xe2\x80\xa8|\xe2\x80\xa9"
)


def _parse_row(raw: bytes) -> tuple[tuple[int, int, float], tuple[float, int, int]] | None:
    """One metric row as ``(key, (value, step, timestamp))``, or None if bad."""
    try:
        line = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not line.strip():
        # A blank line is not a metric row; refuse the whole history rather
        # than silently dropping a corrupt row.
        return None
    parts = line.split()
    if len(parts) == 3:
        timestamp_text, value_text, step_text = parts
    elif len(parts) == 2:
        # Legacy MLflow histories have no step column.
        timestamp_text, value_text = parts
        step_text = "0"
    else:
        return None
    try:
        timestamp = int(timestamp_text)
        step = int(step_text)
        value = float(value_text)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(value):
        return None
    if not (MIN_SAFE_INT <= step <= MAX_SAFE_INT):
        return None
    if not (MIN_SAFE_INT <= timestamp <= MAX_SAFE_INT):
        return None
    return (step, timestamp, value), (value, step, timestamp)


def _parse_summary_checked(data: bytes) -> tuple[Optional[tuple[float, int, int]], Optional[str]]:
    """The best row plus a refusal reason (``over-cap`` or ``malformed``)."""
    if len(data) > MAX_METRIC_BYTES:
        return None, "over-cap"
    best: Optional[tuple[tuple[int, int, float], tuple[float, int, int]]] = None
    rows = 0
    start = 0
    for match in _LINE_BREAK.finditer(data):
        end = match.start()
        if end - start > MAX_METRIC_LINE_BYTES:
            return None, "over-cap"
        rows += 1
        if rows > MAX_METRIC_ROWS:
            return None, "over-cap"
        parsed = _parse_row(data[start:end])
        if parsed is None:
            return None, "malformed"
        if best is None or parsed[0] > best[0]:
            best = parsed
        start = match.end()
    if start < len(data):
        if len(data) - start > MAX_METRIC_LINE_BYTES:
            return None, "over-cap"
        rows += 1
        if rows > MAX_METRIC_ROWS:
            return None, "over-cap"
        parsed = _parse_row(data[start:])
        if parsed is None:
            return None, "malformed"
        if best is None or parsed[0] > best[0]:
            best = parsed
    if best is None:
        return None, "malformed"
    return best[1], None


def _parse_summary(data: bytes) -> Optional[tuple[float, int, int]]:
    """The best row in a history, or None if it is malformed or over a cap.

    Iterates the same line boundaries as ``str.splitlines()`` without building
    a list, so a file of millions of empty lines stays at the byte cap instead
    of multiplying it."""
    return _parse_summary_checked(data)[0]


def _read_metric(root: Path, rel: str) -> tuple[Optional[_Summary], Optional[str]]:
    """The best row in an MLflow metric history and its refusal reason.

    Returns ``(summary, None)`` or ``(None, reason)`` where reason is
    ``over-cap``, ``not-regular``, ``missing``, ``unreadable`` or ``malformed``.
    The bounded read refuses symlinks and non-regular files, so ``init`` and
    ``validate`` enforce the same limits."""
    data, state = read_bounded(root, rel, MAX_METRIC_BYTES)
    if data is None:
        return None, state
    parsed, reason = _parse_summary_checked(data)
    if parsed is None:
        return None, reason
    value, step, timestamp = parsed
    return _Summary(value=value, step=step, timestamp=timestamp), None


def _owner_run(rel: str, run_ids: dict[str, str]) -> Optional[str]:
    for run_dir in run_ids:
        if rel == run_dir or rel.startswith(run_dir + "/"):
            return run_dir
    return None


def _metric_name(rel: str, run_dir: str) -> Optional[str]:
    prefix = f"{run_dir}/metrics/"
    if not rel.startswith(prefix):
        return None
    name = rel[len(prefix) :]
    return name or None


ENVIRONMENT_DECLARATIONS = frozenset({"conda.yaml", "requirements.txt", "python_env.yaml"})


def _kind(rel: str, run_dir: Optional[str]) -> Optional[str]:
    name = PurePosixPath(rel).name
    if name == META_FILE:
        return "metadata"
    if run_dir is not None:
        if rel.startswith(f"{run_dir}/artifacts/") and name in ENVIRONMENT_DECLARATIONS:
            return "environment-declaration"
        if rel.startswith(f"{run_dir}/metrics/"):
            return "metrics"
        if rel.startswith(f"{run_dir}/params/"):
            return "param"
        if rel.startswith(f"{run_dir}/tags/"):
            return "tag"
    return None


def _within(root: Path, path: Any) -> bool:
    # Callers pass a physically resolved path, so the root is resolved too.
    # Otherwise a root reached through a link or junction would contain
    # nothing at all.
    root_text = os.path.normcase(os.path.realpath(root))
    path_text = os.path.normcase(os.path.abspath(str(path)))
    return path_text == root_text or path_text.startswith(root_text.rstrip(os.sep) + os.sep)


def _type_name(value: Any) -> str:
    if value is None:
        return "nothing"
    return {
        bool: "a boolean",
        int: "an integer",
        float: "a number",
        str: "a string",
        list: "a list",
        dict: "a mapping",
    }.get(type(value), type(value).__name__)


def _unique(base: str, used: set[str]) -> str:
    candidate, n = base, 2
    while candidate in used:
        candidate, n = f"{base}-{n}", n + 1
    used.add(candidate)
    return candidate
