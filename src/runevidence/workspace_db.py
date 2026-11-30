"""Derived SQLite export of a workspace document (JSON remains authority).

A new destination is authored from the cache. An existing destination is
replaced only when it is the document the cache was exported from and the
document rebuilt from the cache is content-equal to it, so the cache cannot
edit an existing workspace document by changing rows.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from .db_export import FORMAT as MANIFEST_EXPORT_FORMAT
from .db_export import (
    EXPORT_APPEARED,
    EXPORT_AUTHORITY,
    EXPORT_CHANGED,
    EXPORT_NOT_REGULAR,
    EXPORT_UNPROVEN,
    EXPORT_UNREADABLE,
    NoAbsenceClaim,
    _guard_export_target,
    _publish_existing,
    _publish_new,
    _recheck_target,
)
from .db_import import (
    CACHE_UNREADABLE,
    COMPARE_FAILED,
    CONTENT_MISMATCH,
    DESTINATION_CHANGED,
    DESTINATION_MISSING,
    STALE_HASH,
    WRITE_FAILED,
    CacheReadError,
    DocumentComparisonError,
    InvalidDestinationError,
    _publish,
    _write_backup,
    documents_equal,
)
from .workspace import (
    MAX_WORKSPACE_BYTES,
    LoadedWorkspace,
    Workspace,
    WorkspaceError,
    _no_constants,
    _no_duplicate_keys,
    canonical_document,
)

FORMAT = "rungraph-sqlite-export-v1"
SCHEMA = """
CREATE TABLE workspace (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT, metadata TEXT NOT NULL);
CREATE TABLE members (id TEXT PRIMARY KEY, path TEXT NOT NULL, manifest TEXT NOT NULL, role TEXT);
CREATE TABLE claims (id TEXT PRIMARY KEY, text TEXT NOT NULL, source TEXT, metadata TEXT NOT NULL);
CREATE TABLE claim_refs (claim_id TEXT NOT NULL, relation TEXT NOT NULL, member TEXT, target TEXT NOT NULL);
CREATE TABLE relationships (id TEXT PRIMARY KEY, type TEXT NOT NULL, source_member TEXT, source_id TEXT, target_member TEXT, target_id TEXT, note TEXT);
"""

CACHE_INVALID = "db-import: cache content is not a valid workspace document."
WRONG_KIND = "db-import: cache is a manifest export, not a workspace export."
NEITHER_KIND = "db-import: cache is neither a manifest export nor a workspace export."
UNSUPPORTED_VERSION = "db-import: cache version is not supported."
UNVERIFIABLE_HASH = (
    "db-import: cache has no verifiable workspace hash; refusing to replace "
    "an existing workspace document."
)
INVALID_DESTINATION = "db-import: destination is not a valid workspace document."

EXPORT_SYMLINK = "db-export: refusing to write the cache to a symlink."
EXPORT_DOCUMENT = (
    "db-export: refusing to write the cache over the input workspace document."
)
EXPORT_MEMBER = "db-export: refusing to write the cache over an input member manifest."
EXPORT_WRITE_FAILED = "db-export: the cache could not be written."

_HEX_DIGITS = frozenset("0123456789abcdef")


def _same_path(output: Path, source: Path) -> bool:
    try:
        if os.path.realpath(output) == os.path.realpath(source):
            return True
        return os.path.samefile(output, source)
    except OSError:
        return False


def _refuse_export_target(output: Path, loaded: LoadedWorkspace) -> None:
    if os.path.islink(output):
        raise ValueError(EXPORT_SYMLINK)
    if _same_path(output, loaded.path):
        raise ValueError(EXPORT_DOCUMENT)
    for item in loaded.members.values():
        if _same_path(output, item.manifest_path):
            raise ValueError(EXPORT_MEMBER)


def export_workspace(loaded: LoadedWorkspace, output: Path, *, force: bool = False) -> dict[str, Any]:
    output = Path(output)
    _refuse_export_target(output, loaded)
    identity = _guard_export_target(output)
    if identity.existed and not force:
        raise ValueError(f"{output} already exists; use --force to replace it")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name(f".{output.name}.tmp-{os.getpid()}")
    try:
        if staging.exists():
            staging.unlink()
        connection = sqlite3.connect(staging)
        try:
            connection.executescript(SCHEMA)
            digest = hashlib.sha256(loaded.path.read_bytes()).hexdigest()
            connection.execute("insert into workspace values (?, ?, ?, ?)", (
                loaded.document.id, loaded.document.name, loaded.document.description,
                json.dumps(loaded.document.metadata, sort_keys=True),
            ))
            connection.executemany(
                "insert into members values (?, ?, ?, ?)",
                [(m.id, m.path, m.manifest, m.role) for m in loaded.document.members],
            )
            for claim in loaded.document.claims:
                connection.execute("insert into claims values (?, ?, ?, ?)", (
                    claim.id, claim.claim, claim.source,
                    json.dumps(claim.metadata, sort_keys=True),
                ))
                for relation, refs in (("supports", claim.supports), ("contradicts", claim.contradicts)):
                    connection.executemany(
                        "insert into claim_refs values (?, ?, ?, ?)",
                        [(claim.id, relation, ref.member, ref.id or ref.claim or "") for ref in refs],
                    )
            connection.executemany(
                "insert into relationships values (?, ?, ?, ?, ?, ?, ?)",
                [
                    (r.id, r.type.value, r.source.member, r.source.id or r.source.claim,
                     r.target.member, r.target.id or r.target.claim, r.note)
                    for r in loaded.document.relationships
                ],
            )
            connection.execute("create table meta (key text primary key, value text)")
            connection.executemany("insert into meta values (?, ?)", [
                ("format", FORMAT), ("version", "0.1"), ("workspace_sha256", digest),
            ])
            connection.commit()
        finally:
            connection.close()
        with staging.open("rb+") as handle:
            info = os.fstat(handle.fileno())
            staging_identity = (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
            )
            os.fsync(handle.fileno())
        if identity.existed:
            _recheck_target(output, identity)
            _publish_existing(staging, output, staging_identity)
        else:
            _publish_new(staging, output, staging_identity, identity)
    finally:
        try:
            staging.unlink()
        except OSError:
            pass
    return {
        "format": FORMAT, "version": "0.1", "path": str(output),
        "workspace_sha256": digest,
        "counts": {
            "members": len(loaded.document.members),
            "claims": len(loaded.document.claims),
            "relationships": len(loaded.document.relationships),
        },
        "exit_code": 0,
    }


def _unreadable() -> dict[str, Any]:
    return {"format": "rungraph-db-check-v1", "ok": False,
            "error": "database-unreadable", "exit_code": 2}


def check_workspace(loaded: LoadedWorkspace, database: Path) -> dict[str, Any]:
    database = Path(database)
    if not database.is_file():
        return {"format": "rungraph-db-check-v1", "ok": False, "error": "database-not-found", "exit_code": 2}
    try:
        connection = sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)
    except (sqlite3.Error, OSError):
        return _unreadable()
    try:
        digest = hashlib.sha256(loaded.path.read_bytes()).hexdigest()
        mismatches: list[dict[str, Any]] = []
        try:
            row = connection.execute("select value from meta where key='workspace_sha256'").fetchone()
            if row is None or row[0] != digest:
                mismatches.append({"table": "meta", "reason": "workspace-changed"})
        except (sqlite3.Error, OSError):
            mismatches.append({"table": "meta", "reason": "workspace-changed"})
        expected = {
            "members": {(m.id, m.path, m.manifest, m.role) for m in loaded.document.members},
            "claims": {(c.id, c.claim, c.source) for c in loaded.document.claims},
            "relationships": {
                (r.id, r.type.value, r.source.member, r.source.id or r.source.claim,
                 r.target.member, r.target.id or r.target.claim, r.note)
                for r in loaded.document.relationships
            },
            "claim_refs": {
                (c.id, relation, ref.member, ref.id or ref.claim or "")
                for c in loaded.document.claims
                for relation, refs in (("supports", c.supports), ("contradicts", c.contradicts))
                for ref in refs
            },
        }
        queries = {
            "members": "select id, path, manifest, role from members",
            "claims": "select id, text, source from claims",
            "relationships": "select id, type, source_member, source_id, target_member, target_id, note from relationships",
            "claim_refs": "select claim_id, relation, member, target from claim_refs",
        }
        for table, expected_rows in expected.items():
            try:
                actual = {tuple(item) for item in connection.execute(queries[table])}
            except (sqlite3.Error, OSError):
                mismatches.append({"table": table, "reason": "table-missing"})
                continue
            if actual != expected_rows:
                mismatches.append({"table": table, "missing": sorted(expected_rows - actual), "extra": sorted(actual - expected_rows)})
    except (sqlite3.Error, OSError):
        return _unreadable()
    finally:
        try:
            connection.close()
        except sqlite3.Error:
            pass
    return {"format": "rungraph-db-check-v1", "ok": not mismatches, "workspace_sha256": digest,
            "mismatches": mismatches, "exit_code": 0 if not mismatches else 1}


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


def _decode(text: str) -> Any:
    return json.loads(text, object_pairs_hook=_no_duplicate_keys)


def _read_document(connection: sqlite3.Connection) -> dict[str, Any]:
    row = connection.execute(
        "select id, name, description, metadata from workspace"
    ).fetchone()
    if row is None:
        raise CacheReadError(CACHE_UNREADABLE)
    document: dict[str, Any] = {
        "format": "rungraph-workspace", "version": "0.1",
        "id": row[0], "name": row[1], "description": row[2],
        "metadata": _decode(row[3]),
        "members": [
            {"id": m[0], "path": m[1], "manifest": m[2], **({"role": m[3]} if m[3] else {})}
            for m in connection.execute("select id, path, manifest, role from members order by id")
        ],
        "claims": [],
        "relationships": [],
    }
    references: dict[str, dict[str, list[dict[str, str]]]] = {}
    for claim_id, relation, member, target in connection.execute(
        "select claim_id, relation, member, target from claim_refs order by rowid"
    ):
        ref = {"member": member, "id": target} if member else {"claim": target}
        references.setdefault(claim_id, {"supports": [], "contradicts": []})[relation].append(ref)
    for claim_id, text, source, metadata in connection.execute(
        "select id, text, source, metadata from claims order by id"
    ):
        document["claims"].append({
            "id": claim_id, "claim": text,
            **({"source": source} if source else {}),
            "metadata": _decode(metadata),
            "supports": references.get(claim_id, {}).get("supports", []),
            "contradicts": references.get(claim_id, {}).get("contradicts", []),
        })
    for item in connection.execute(
        "select id, type, source_member, source_id, target_member, target_id, note "
        "from relationships order by rowid"
    ):
        source = {"member": item[2], "id": item[3]} if item[2] else {"claim": item[3]}
        target = {"member": item[4], "id": item[5]} if item[4] else {"claim": item[5]}
        document["relationships"].append({
            "id": item[0], "type": item[1], "source": source, "target": target,
            **({"note": item[6]} if item[6] else {}),
        })
    return document


def _verifiable_hash(meta: dict[str, str]) -> str | None:
    recorded = meta.get("workspace_sha256")
    if type(recorded) is not str or len(recorded) != 64:
        return None
    if any(character not in _HEX_DIGITS for character in recorded):
        return None
    return recorded


def _read_before(output: Path) -> bytes:
    try:
        return output.read_bytes()
    except OSError:
        raise InvalidDestinationError(DESTINATION_MISSING) from None


def _strict_document(path: Path, data: bytes) -> Workspace:
    try:
        if len(data) > MAX_WORKSPACE_BYTES:
            raise WorkspaceError("workspace document is too large")
        raw = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_no_constants,
        )
        return Workspace.model_validate(raw)
    except (WorkspaceError, ValueError, RecursionError):
        raise InvalidDestinationError(INVALID_DESTINATION) from None


def _normalize(document: Workspace) -> dict[str, Any]:
    data = document.model_dump(mode="python")
    for member in data["members"]:
        member["role"] = member.get("role") or None
    data["members"].sort(key=lambda item: item["id"])
    for claim in data["claims"]:
        claim["source"] = claim.get("source") or None
    data["claims"].sort(key=lambda item: item["id"])
    for relationship in data["relationships"]:
        relationship["note"] = relationship.get("note") or None
    return data


def _serialize(document: Workspace) -> bytes:
    try:
        return canonical_document(document)
    except Exception:
        raise DocumentComparisonError(COMPARE_FAILED) from None


def import_workspace(database: Path, output: Path, *, force: bool = False) -> dict[str, Any]:
    database, output = Path(database), Path(output)
    existed = output.exists()
    if not database.is_file():
        raise ValueError("database-not-found")
    if existed and not force:
        raise ValueError(f"{output} already exists; use --force to replace it")
    connection = _connect(database)
    try:
        meta = _read_meta(connection)
        recorded_format = meta.get("format")
        if recorded_format == MANIFEST_EXPORT_FORMAT:
            raise ValueError(WRONG_KIND)
        if recorded_format != FORMAT:
            raise ValueError(NEITHER_KIND)
        if meta.get("version") != "0.1":
            raise ValueError(UNSUPPORTED_VERSION)
        try:
            document = _read_document(connection)
        except CacheReadError:
            raise
        except (sqlite3.Error, ValueError, KeyError, TypeError, RecursionError):
            raise CacheReadError(CACHE_UNREADABLE) from None
    finally:
        try:
            connection.close()
        except sqlite3.Error:
            pass
    try:
        workspace = Workspace.model_validate(document)
    except (ValueError, RecursionError):
        raise ValueError(CACHE_INVALID) from None
    before: bytes | None = None
    cache_doc: dict[str, Any] | None = None
    if existed:
        before = _read_before(output)
        recorded_hash = _verifiable_hash(meta)
        if recorded_hash is None:
            raise ValueError(UNVERIFIABLE_HASH)
        if recorded_hash != hashlib.sha256(before).hexdigest():
            raise ValueError(STALE_HASH)
        destination = _strict_document(output, before)
        try:
            cache_doc = _normalize(workspace)
            matched = documents_equal(cache_doc, _normalize(destination))
        except Exception:
            raise DocumentComparisonError(COMPARE_FAILED) from None
        if not matched:
            raise ValueError(CONTENT_MISMATCH)
    payload = _serialize(workspace)
    if existed and cache_doc is not None:
        try:
            reloaded = _strict_document(output, payload)
        except InvalidDestinationError:
            raise DocumentComparisonError(COMPARE_FAILED) from None
        try:
            matched = documents_equal(cache_doc, _normalize(reloaded))
        except Exception:
            raise DocumentComparisonError(COMPARE_FAILED) from None
        if not matched:
            raise ValueError(CONTENT_MISMATCH)
    staging = output.with_name(f".{output.name}.tmp-{os.getpid()}")
    backup: Path | None = None
    published = False
    try:
        try:
            staging.write_bytes(payload)
            with staging.open("rb+") as handle:
                os.fsync(handle.fileno())
        except OSError:
            raise ValueError(WRITE_FAILED) from None
        if existed and before is not None:
            backup = _write_backup(output, before)
            current = _read_before(output)
            if current != before:
                raise ValueError(DESTINATION_CHANGED)
            try:
                os.replace(staging, output)
            except OSError:
                raise ValueError(WRITE_FAILED) from None
        else:
            _publish(staging, output)
        published = True
    finally:
        try:
            staging.unlink()
        except OSError:
            pass
        if backup is not None and not published:
            try:
                backup.unlink()
            except OSError:
                pass
    result = {"format": "rungraph-db-import-v1", "version": "0.1", "path": str(output),
              "workspace_sha256": hashlib.sha256(payload).hexdigest(),
              "counts": {"members": len(workspace.members), "claims": len(workspace.claims),
                         "relationships": len(workspace.relationships)}, "exit_code": 0}
    if backup is not None:
        result["backup"] = str(backup)
    return result
