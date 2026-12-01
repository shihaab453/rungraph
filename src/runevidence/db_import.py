"""Import a derived manifest SQLite cache back into a new JSON manifest.

A new destination is authored from the cache. An existing destination is
replaced only when it is the document the cache was exported from and the
document rebuilt from the cache is content-equal to it, so the cache cannot
edit an existing manifest by changing rows.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import stat
from datetime import date, datetime, time
from enum import Enum
from pathlib import Path
from typing import Any, NoReturn

from pydantic import BaseModel, ValidationError

from .db_export import FORMAT as MANIFEST_EXPORT_FORMAT
from .db_export import (
    _PrivateStage,
    _cleanup_stage,
    _exclusive_flags,
    _private_dir_matches,
    _private_stage,
    _read_exact,
    _stage_close,
    _stage_create_entry,
    _stage_fstat,
    _stage_fsync,
    _stage_lseek,
    _stage_lstat,
    _stage_name_lstat,
    _stage_open,
    _stage_path,
    _stage_write,
    _write_all,
)
from .manifest import (
    ManifestLoadError,
    _NONFINITE_FLOATS,
    _NonFiniteToken,
    _finite_float,
    _nonfinite_constant,
    _unique_object,
    dump_manifest,
    parse_manifest_source,
    validate_manifest,
)
from .migrate import TARGET_VERSIONS
from .models import SCHEMA_VERSION

FORMAT = "runevidence-db-import-v1"

CACHE_UNREADABLE = "db-import: cache could not be read."
CACHE_INVALID = "db-import: cache content is not a valid manifest."
WRONG_KIND = "db-import: cache is a workspace export, not a manifest export."
NEITHER_KIND = "db-import: cache is neither a manifest export nor a workspace export."
UNSUPPORTED_SCHEMA = "db-import: cache schema version is not supported."
UNVERIFIABLE_HASH = (
    "db-import: cache has no verifiable source hash; refusing to replace an "
    "existing destination."
)
DESTINATION_MISSING = "db-import: destination is missing or unreadable."
STALE_HASH = "db-import: cache does not match the destination."
INVALID_DESTINATION = "db-import: destination is not a valid manifest."
CONTENT_MISMATCH = "db-import: cache content does not match the destination document."
COMPARE_FAILED = "db-import: document comparison or serialization failed."
DESTINATION_CHANGED = (
    "db-import: destination changed before replacement; nothing was replaced."
)
DESTINATION_APPEARED = (
    "db-import: destination appeared after the import started; nothing was written."
)
BACKUP_FAILED = (
    "db-import: could not create or verify the backup; nothing was replaced."
)
BACKUP_MISMATCH = (
    "db-import: backup does not match the destination bytes; nothing was replaced."
)
WRITE_FAILED = "db-import: could not write the destination."
MISSING_DATA = "db-import: cache is missing required data."
STAGING_UNVERIFIED = "db-import: the staging file could not be verified."
NOT_REGULAR = "db-import: destination is not a regular file."
PUBLICATION_UNCERTAIN = (
    "db-import: could not confirm the destination was published; "
    "inspect the destination and any backup."
)

MANIFEST_SCHEMA_VERSIONS = frozenset((SCHEMA_VERSION, *TARGET_VERSIONS))
_HEX_DIGITS = frozenset("0123456789abcdef")


class CacheReadError(ValueError):
    """The derived cache could not be read as a manifest export."""


class InvalidDestinationError(ValueError):
    """The destination bytes are missing, unreadable or not a valid manifest."""


class PublicationUncertain(ValueError):
    """A publish call ran and the destination could not be proven afterwards."""


class BackedUp(ValueError):
    """An import refusal after a ``.bak`` may already be on disk."""


class DocumentComparisonError(ValueError):
    """Building, comparing or serializing the document failed."""


def _canonical_text(value: Any) -> str:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Enum):
        return str(value.value)
    return str(value)


def document_tag(value: Any) -> Any:
    """Type-tagged, order-free form of a validated document value.

    Every JSON scalar keeps its own tag, so ``True``, ``1`` and ``1.0`` never
    compare equal and a finite float is tagged by its exact hex text.
    """
    if isinstance(value, BaseModel):
        return document_tag(value.model_dump(mode="python"))
    kind = type(value)
    if value is None:
        return ("null",)
    if kind is bool:
        return ("bool", value)
    if kind is int:
        return ("int", value)
    if kind is float:
        if math.isnan(value):
            return ("float", "nan")
        if value == math.inf:
            return ("float", "inf")
        if value == -math.inf:
            return ("float", "-inf")
        return ("float", value.hex())
    if kind is str:
        return ("str", value)
    if kind is dict:
        return ("dict", tuple(sorted((key, document_tag(item)) for key, item in value.items())))
    if kind is list or kind is tuple:
        return ("list", tuple(document_tag(item) for item in value))
    return (kind.__qualname__, _canonical_text(value))


def documents_equal(left: Any, right: Any) -> bool:
    return document_tag(left) == document_tag(right)


def _decode_column(text: str, *, allow_token: bool = False) -> Any:
    """Decode one JSON cache column with the loader's duplicate and float rules.

    The three legacy non-finite tokens are accepted only for the result value
    column, and there only as the whole value, exactly where the manifest
    loader permits them.
    """
    value = json.loads(
        text,
        object_pairs_hook=_unique_object,
        parse_constant=_nonfinite_constant,
        parse_float=_finite_float,
    )
    if isinstance(value, _NonFiniteToken):
        if allow_token:
            return _NONFINITE_FLOATS[value.text]
        raise ValueError("unsupported non-finite number")
    if _contains_token(value):
        raise ValueError("unsupported non-finite number")
    return value


def _contains_token(value: Any) -> bool:
    stack = [value]
    while stack:
        node = stack.pop()
        if isinstance(node, _NonFiniteToken):
            return True
        if isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return False


def _drop_none(value: dict[str, Any]) -> dict[str, Any]:
    return {key: item for key, item in value.items() if item is not None}


def _connect(database: Path) -> sqlite3.Connection:
    try:
        return sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)
    except sqlite3.Error:
        raise CacheReadError(CACHE_UNREADABLE) from None


def _read_meta(connection: sqlite3.Connection) -> dict[str, str]:
    try:
        rows = list(connection.execute("select key, value from meta"))
    except sqlite3.Error:
        raise CacheReadError(CACHE_UNREADABLE) from None
    meta: dict[str, str] = {}
    for key, value in rows:
        if type(key) is not str or type(value) is not str:
            raise CacheReadError(CACHE_UNREADABLE)
        meta[key] = value
    return meta


def _classify_format(meta: dict[str, str]) -> None:
    from .workspace_db import FORMAT as WORKSPACE_EXPORT_FORMAT

    recorded = meta.get("format")
    if recorded == MANIFEST_EXPORT_FORMAT:
        return
    if recorded == WORKSPACE_EXPORT_FORMAT:
        raise ValueError(WRONG_KIND)
    raise ValueError(NEITHER_KIND)


def _read_document(connection: sqlite3.Connection, schema_version: str) -> dict[str, Any]:
    project_columns = {
        row[1] for row in connection.execute("pragma table_info(project)")
    }
    if "tags" in project_columns:
        project = connection.execute(
            "select id, name, description, tags, metadata from project"
        ).fetchone()
    else:
        legacy = connection.execute(
            "select id, name, description, metadata from project"
        ).fetchone()
        project = legacy and (*legacy[:3], "[]", legacy[3])
    if project is None:
        raise CacheReadError(CACHE_UNREADABLE)
    document: dict[str, Any] = {
        "schema_version": schema_version,
        "project": _drop_none({
            "id": project[0], "name": project[1], "description": project[2],
            "tags": _decode_column(project[3]), "metadata": _decode_column(project[4]),
        }),
        "runs": [
            _drop_none({
                "id": row[0], "name": row[1], "started_at": row[2],
                "params": _decode_column(row[3]),
                "conditions": _decode_column(row[4]) if row[4] else None,
                "metadata": _decode_column(row[5]),
            })
            for row in connection.execute(
                "select id, name, started_at, params, conditions, metadata from runs order by rowid"
            )
        ],
        "artifacts": [
            _drop_none({
                "id": row[0], "path": row[1], "sha256": row[2], "size_bytes": row[3],
                "kind": row[4], "run_id": row[5], "volatile": bool(row[6]),
                "artifact_type": row[7], "digest_format": row[8], "dataset_id": row[9],
                "metadata": _decode_column(row[10]),
            })
            for row in connection.execute(
                "select id, path, sha256, size_bytes, kind, run_id, volatile, "
                "artifact_type, digest_format, dataset_id, metadata from artifacts order by rowid"
            )
        ],
        "results": [
            _drop_none({
                "id": row[0], "run_id": row[1], "name": row[2],
                "value": _decode_column(row[3], allow_token=True) if row[3] is not None else None,
                "artifact_id": row[4],
                "locator": _decode_column(row[5]) if row[5] is not None else None,
                "metadata": _decode_column(row[6]),
                "metric_definition": _decode_column(row[7]) if row[7] else None,
            })
            for row in connection.execute(
                "select id, run_id, name, value, artifact_id, locator, metadata, "
                "metric_definition from results order by rowid"
            )
        ],
        "relationships": [
            {"source": row[0], "target": row[1], "type": row[2], "note": row[3]}
            for row in connection.execute(
                "select source, target, type, note from relationships order by rowid"
            )
        ],
    }
    references: dict[str, dict[str, list[str]]] = {}
    for evidence_id, relation, target in connection.execute(
        "select evidence_id, relation, target from evidence_refs order by rowid"
    ):
        references.setdefault(evidence_id, {"supports": [], "contradicts": []})[relation].append(target)
    document["evidence"] = [
        _drop_none({
            "id": row[0], "claim": row[1], "source": row[2],
            "metadata": _decode_column(row[3]),
            "supports": references.get(row[0], {}).get("supports", []),
            "contradicts": references.get(row[0], {}).get("contradicts", []),
        })
        for row in connection.execute("select id, claim, source, metadata from evidence order by rowid")
    ]
    return document


def _verifiable_hash(meta: dict[str, str], key: str) -> str | None:
    recorded = meta.get(key)
    if type(recorded) is not str or len(recorded) != 64:
        return None
    if any(character not in _HEX_DIGITS for character in recorded):
        return None
    return recorded


def _read_before(output: Path) -> bytes:
    """Read the destination through one descriptor with fixed refusals."""
    try:
        fd = _open_destination(output)
    except OSError:
        _classify_open_failure(output)
    try:
        try:
            info = _destination_fstat(fd)
        except OSError:
            raise InvalidDestinationError(DESTINATION_MISSING) from None
        if not stat.S_ISREG(info.st_mode):
            raise InvalidDestinationError(NOT_REGULAR)
        if info.st_dev == 0 or info.st_ino == 0:
            raise InvalidDestinationError(DESTINATION_MISSING)
        try:
            path_info = _destination_lstat(output)
        except (FileNotFoundError, NotADirectoryError):
            raise InvalidDestinationError(DESTINATION_MISSING) from None
        except OSError:
            raise InvalidDestinationError(DESTINATION_MISSING) from None
        if path_info.st_dev == 0 or path_info.st_ino == 0:
            raise InvalidDestinationError(DESTINATION_MISSING)
        if not stat.S_ISREG(path_info.st_mode):
            raise InvalidDestinationError(NOT_REGULAR)
        if (path_info.st_dev, path_info.st_ino) != (info.st_dev, info.st_ino):
            raise InvalidDestinationError(NOT_REGULAR)
        data = bytearray()
        try:
            while True:
                chunk = _destination_read(fd, 65536)
                if not chunk:
                    break
                data.extend(chunk)
        except OSError:
            _classify_read_failure(output)
        return bytes(data)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _classify_open_failure(output: Path) -> NoReturn:
    """One ``lstat`` decides an open failure before a descriptor exists."""
    try:
        info = _destination_lstat(output)
    except (FileNotFoundError, NotADirectoryError):
        raise InvalidDestinationError(DESTINATION_MISSING) from None
    except OSError:
        raise InvalidDestinationError(DESTINATION_MISSING) from None
    if not stat.S_ISREG(info.st_mode):
        raise InvalidDestinationError(NOT_REGULAR)
    raise InvalidDestinationError(DESTINATION_MISSING)


def _classify_read_failure(output: Path) -> NoReturn:
    """One ``lstat`` decides a read error after the open."""
    try:
        info = _destination_lstat(output)
    except (FileNotFoundError, NotADirectoryError):
        raise InvalidDestinationError(DESTINATION_MISSING) from None
    except OSError:
        raise InvalidDestinationError(DESTINATION_MISSING) from None
    if not stat.S_ISREG(info.st_mode):
        raise InvalidDestinationError(NOT_REGULAR)
    raise InvalidDestinationError(DESTINATION_MISSING)


def _classify_destination(output: Path) -> bool:
    """Observe the destination once; a present non-regular entry is refused."""
    try:
        info = _destination_lstat(output)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        raise InvalidDestinationError(DESTINATION_MISSING) from None
    if not stat.S_ISREG(info.st_mode):
        raise InvalidDestinationError(NOT_REGULAR)
    return True


def _strict_destination(path: Path, before: bytes) -> Any:
    try:
        return parse_manifest_source(path, before).manifest
    except (ManifestLoadError, ValidationError, RecursionError, ValueError):
        raise InvalidDestinationError(INVALID_DESTINATION) from None


def _compare_documents(left: Any, right: Any) -> None:
    try:
        matched = documents_equal(left, right)
    except Exception:
        raise DocumentComparisonError(COMPARE_FAILED) from None
    if not matched:
        raise ValueError(CONTENT_MISMATCH)


def _serialize(manifest: Any) -> bytes:
    try:
        return dump_manifest(manifest).encode("utf-8") + b"\n"
    except Exception:
        raise DocumentComparisonError(COMPARE_FAILED) from None


def _destination_lstat(path: Path) -> os.stat_result:
    """Module-local ``os.lstat`` seam for every destination observation."""
    return os.lstat(path)


def _open_destination(path: Path) -> int:
    """Module-local ``os.open`` seam for the one destination read helper."""
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOCTTY", 0)
        | getattr(os, "O_BINARY", 0)
    )
    return os.open(path, flags)


def _destination_fstat(fd: int) -> os.stat_result:
    """Module-local ``os.fstat`` seam for the destination descriptor."""
    return os.fstat(fd)


def _destination_read(fd: int, count: int) -> bytes:
    """Module-local ``os.read`` seam for the destination read loop."""
    return os.read(fd, count)


def _link(staging: Path, output: Path) -> None:
    """Module-local ``os.link`` seam for the new-path publish."""
    os.link(staging, output)


def _replace(staging: Path, output: Path) -> None:
    """Module-local ``os.replace`` seam for the existing-path publish."""
    os.replace(staging, output)


def _stage_failure_owned(stage: _PrivateStage, fd: int) -> None:
    """Decide the ownership flag after a write or fsync failure."""
    try:
        info = _stage_fstat(fd)
        pair = (info.st_dev, info.st_ino)
        if pair[0] == 0 or pair[1] == 0:
            stage.owned = False
            return
        path_info = _stage_name_lstat(stage, "payload.json")
        if not stat.S_ISREG(path_info.st_mode):
            stage.owned = False
            return
        if (path_info.st_dev, path_info.st_ino) != pair:
            stage.owned = False
    except OSError:
        stage.owned = False


def _write_staged_payload(stage: _PrivateStage, payload: bytes) -> tuple[int, int, int, int]:
    """Write the import payload and prove the entry the run created."""
    try:
        fd = _stage_create_entry(stage, "payload.json", 0o666)
    except OSError:
        stage.owned = False
        raise ValueError(WRITE_FAILED) from None
    try:
        try:
            _write_all(fd, payload)
            _stage_fsync(fd)
            info = _stage_fstat(fd)
        except OSError:
            _stage_failure_owned(stage, fd)
            raise ValueError(WRITE_FAILED) from None
    finally:
        try:
            _stage_close(fd)
        except OSError:
            pass
    if not stat.S_ISREG(info.st_mode) or info.st_dev == 0 or info.st_ino == 0:
        stage.owned = False
        raise ValueError(STAGING_UNVERIFIED)
    creation = (info.st_dev, info.st_ino)
    try:
        path_info = _stage_name_lstat(stage, "payload.json")
    except OSError:
        stage.owned = False
        raise ValueError(STAGING_UNVERIFIED) from None
    if not stat.S_ISREG(path_info.st_mode):
        stage.owned = False
        raise ValueError(STAGING_UNVERIFIED)
    if path_info.st_dev == 0 or path_info.st_ino == 0:
        stage.owned = False
        raise ValueError(STAGING_UNVERIFIED)
    if (path_info.st_dev, path_info.st_ino) != creation:
        stage.owned = False
        raise ValueError(STAGING_UNVERIFIED)
    return (
        path_info.st_dev,
        path_info.st_ino,
        path_info.st_size,
        path_info.st_mtime_ns,
    )


def _require_staging(
    stage: _PrivateStage,
    staging_identity: tuple[int, int, int, int],
    *,
    backed_up: bool,
) -> None:
    """Re-prove the staged entry immediately before the publish call."""
    if not _private_dir_matches(stage):
        stage.owned = False
        raise (BackedUp(STAGING_UNVERIFIED) if backed_up else ValueError(STAGING_UNVERIFIED))
    try:
        info = _stage_name_lstat(stage, "payload.json")
    except OSError:
        stage.owned = False
        raise (BackedUp(STAGING_UNVERIFIED) if backed_up else ValueError(STAGING_UNVERIFIED)) from None
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_dev == 0
        or info.st_ino == 0
        or (info.st_dev, info.st_ino) != (staging_identity[0], staging_identity[1])
        or (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != staging_identity
    ):
        stage.owned = False
        raise (BackedUp(STAGING_UNVERIFIED) if backed_up else ValueError(STAGING_UNVERIFIED))


def _confirm_published(output: Path, staging_identity: tuple[int, int, int, int]) -> None:
    """Success only on a four-field match read from the disk after the call."""
    try:
        info = _destination_lstat(output)
    except OSError:
        raise PublicationUncertain(PUBLICATION_UNCERTAIN) from None
    if not stat.S_ISREG(info.st_mode):
        raise PublicationUncertain(PUBLICATION_UNCERTAIN)
    if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != staging_identity:
        raise PublicationUncertain(PUBLICATION_UNCERTAIN)


def _final_reread(output: Path, before: bytes) -> None:
    """The final pre-publish read; every refusal here no longer claims absence."""
    try:
        current = _read_before(output)
    except InvalidDestinationError as exc:
        raise BackedUp(str(exc)) from None
    if current != before:
        raise BackedUp(DESTINATION_CHANGED)


def _publish_imported(
    stage: _PrivateStage,
    output: Path,
    staging_identity: tuple[int, int, int, int],
    *,
    existed: bool,
) -> None:
    """Publish and confirm; uncertainty never claims that nothing was written."""
    staging = _stage_path(stage, "payload.json")
    if existed:
        _require_staging(stage, staging_identity, backed_up=True)
        try:
            _replace(staging, output)
        except OSError:
            pass
    else:
        _require_staging(stage, staging_identity, backed_up=False)
        try:
            _destination_lstat(output)
        except (FileNotFoundError, NotADirectoryError):
            pass
        except OSError:
            raise ValueError(WRITE_FAILED) from None
        else:
            raise ValueError(DESTINATION_APPEARED) from None
        try:
            _publish(staging, output)
        except PublicationUncertain:
            pass
    try:
        _confirm_published(output, staging_identity)
    except PublicationUncertain:
        stage.owned = False
        raise


def _before_backup_source_check(stage: _PrivateStage) -> None:
    """No-op injection point between the private readback and the source lstat."""


def _before_private_backup_readback(stage: _PrivateStage) -> None:
    """No-op injection point between the private write and its readback."""


def _before_backup_create(attempt: Path) -> None:
    """No-op injection point between the generation walk and the create."""


def _before_published_backup_readback(attempt: Path) -> None:
    """No-op injection point between the published write and its readback."""


def _before_backup_name_check(attempt: Path) -> None:
    """No-op injection point between the published readback and the name check."""


def _fail_backup(stage: _PrivateStage | None, text: str, *, backed_up: bool) -> NoReturn:
    if stage is not None:
        stage.owned = False
    if backed_up:
        raise BackedUp(text) from None
    raise ValueError(text) from None


def _backup_generation(output: Path) -> Path:
    generation = 1
    while True:
        suffix = ".bak" if generation == 1 else f".bak.{generation}"
        attempt = output.with_name(output.name + suffix)
        if not os.path.lexists(attempt):
            return attempt
        generation += 1


def _write_backup(stage: _PrivateStage, before: bytes) -> Path:
    """Build and verify a private copy, then publish it by exclusive copy."""
    try:
        private_fd = _stage_create_entry(stage, "backup.bak", 0o666)
    except OSError:
        _fail_backup(stage, BACKUP_FAILED, backed_up=False)
    try:
        try:
            _write_all(private_fd, before)
            _stage_fsync(private_fd)
            info = _stage_fstat(private_fd)
            _stage_lseek(private_fd, 0, os.SEEK_SET)
            _before_private_backup_readback(stage)
            readback = _read_exact(private_fd, len(before) + 1)
        except OSError:
            _fail_backup(stage, BACKUP_FAILED, backed_up=False)
    finally:
        try:
            _stage_close(private_fd)
        except OSError:
            pass
    if readback != before:
        _fail_backup(stage, BACKUP_MISMATCH, backed_up=False)
    _before_backup_source_check(stage)
    try:
        source_info = _stage_name_lstat(stage, "backup.bak")
    except OSError:
        _fail_backup(stage, BACKUP_FAILED, backed_up=False)
    if not stat.S_ISREG(source_info.st_mode):
        _fail_backup(stage, BACKUP_FAILED, backed_up=False)
    if source_info.st_dev == 0 or source_info.st_ino == 0:
        _fail_backup(stage, BACKUP_FAILED, backed_up=False)
    if (source_info.st_dev, source_info.st_ino) != (info.st_dev, info.st_ino):
        _fail_backup(stage, BACKUP_FAILED, backed_up=False)
    attempt = _backup_generation(stage.output)
    _before_backup_create(attempt)
    try:
        copy_fd = _stage_open(attempt, _exclusive_flags(), 0o666)
    except OSError:
        _fail_backup(None, BACKUP_FAILED, backed_up=True)
    try:
        try:
            copy_info = _stage_fstat(copy_fd)
            _write_all(copy_fd, before)
            _stage_fsync(copy_fd)
            _stage_lseek(copy_fd, 0, os.SEEK_SET)
            _before_published_backup_readback(attempt)
            published = _read_exact(copy_fd, len(before) + 1)
        except OSError:
            _fail_backup(None, BACKUP_FAILED, backed_up=True)
    finally:
        try:
            _stage_close(copy_fd)
        except OSError:
            pass
    if published != before:
        _fail_backup(None, BACKUP_MISMATCH, backed_up=True)
    _before_backup_name_check(attempt)
    try:
        name_info = _stage_lstat(attempt)
    except OSError:
        _fail_backup(None, BACKUP_FAILED, backed_up=True)
    if not stat.S_ISREG(name_info.st_mode):
        _fail_backup(None, BACKUP_FAILED, backed_up=True)
    if copy_info.st_dev == 0 or copy_info.st_ino == 0:
        _fail_backup(None, BACKUP_FAILED, backed_up=True)
    if name_info.st_dev == 0 or name_info.st_ino == 0:
        _fail_backup(None, BACKUP_FAILED, backed_up=True)
    if (name_info.st_dev, name_info.st_ino) != (copy_info.st_dev, copy_info.st_ino):
        _fail_backup(None, BACKUP_FAILED, backed_up=True)
    return attempt


def _publish(staging: Path, output: Path) -> None:
    try:
        _link(staging, output)
    except OSError:
        raise PublicationUncertain(PUBLICATION_UNCERTAIN) from None


def import_sqlite(database: Path, output: Path, *, force: bool = False) -> dict[str, Any]:
    database, output = Path(database), Path(output)
    existed = _classify_destination(output)
    if not database.is_file():
        raise ValueError("database-not-found")
    if existed and not force:
        raise ValueError(f"{output} already exists; use --force to replace it")
    connection = _connect(database)
    try:
        meta = _read_meta(connection)
        _classify_format(meta)
        schema_version = meta.get("schema_version")
        if schema_version not in MANIFEST_SCHEMA_VERSIONS:
            raise ValueError(UNSUPPORTED_SCHEMA)
        try:
            document = _read_document(connection, schema_version)
        except CacheReadError:
            raise
        except (sqlite3.Error, ManifestLoadError, ValueError, KeyError, TypeError, RecursionError):
            raise CacheReadError(CACHE_UNREADABLE) from None
    finally:
        try:
            connection.close()
        except sqlite3.Error:
            pass
    try:
        manifest = validate_manifest(document)
    except (ValidationError, ValueError, RecursionError):
        raise ValueError(CACHE_INVALID) from None
    before: bytes | None = None
    if existed:
        before = _read_before(output)
        recorded = _verifiable_hash(meta, "manifest_sha256")
        if recorded is None:
            raise ValueError(UNVERIFIABLE_HASH)
        if recorded != hashlib.sha256(before).hexdigest():
            raise ValueError(STALE_HASH)
        destination = _strict_destination(output, before)
        _compare_documents(manifest, destination)
    payload = _serialize(manifest)
    if existed and before is not None:
        try:
            round_trip = parse_manifest_source(output, payload).manifest
        except (ManifestLoadError, ValidationError, RecursionError, ValueError):
            raise DocumentComparisonError(COMPARE_FAILED) from None
        _compare_documents(manifest, round_trip)
    backup: Path | None = None
    stage = _private_stage(output, WRITE_FAILED)
    try:
        staging_identity = _write_staged_payload(stage, payload)
        if existed and before is not None:
            backup = _write_backup(stage, before)
            _final_reread(output, before)
        _publish_imported(stage, output, staging_identity, existed=existed and before is not None)
    finally:
        _cleanup_stage(stage)
    result = {
        "format": FORMAT, "version": "0.1", "path": str(output),
        "schema_version": manifest.schema_version,
        "manifest_sha256": hashlib.sha256(payload).hexdigest(),
        "counts": {
            "runs": len(manifest.runs), "artifacts": len(manifest.artifacts),
            "results": len(manifest.results), "evidence": len(manifest.evidence),
        },
        "exit_code": 0,
    }
    if backup is not None:
        result["backup"] = str(backup)
    return result
