"""The RunGraph workspace: a versioned document over several manifests.

This module owns the document format, read-only discovery and the validated
member set. It never changes a member manifest and never runs checks.
"""

from __future__ import annotations

import json
import os
import re
import stat

from array import array
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .adapters.generic import valid_slug
from .findings import Code, Finding, Severity
from .manifest import ManifestLoadError, load_manifest
from .models import ID_PATTERN, MANIFEST_FILENAME, Manifest, RelationshipType

WORKSPACE_FILENAME = "rungraph.json"
WORKSPACE_FORMAT = "rungraph-workspace"
WORKSPACE_VERSION = "0.1"
MAX_WORKSPACE_BYTES = 16 * 1024 * 1024
MAX_MEMBERS = 10_000
MAX_CLAIMS = 10_000
MAX_RELATIONSHIPS = 10_000
MAX_REFS = 1_024
MAX_DISCOVERY_MANIFESTS = 10_000
MAX_DISCOVERY_FOLDERS = 10_000
MAX_DEPTH = 64
MEMBER_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"

IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        "node_modules",
        ".tox",
        "build",
        "dist",
    }
)


class WorkspaceError(ValueError):
    """The workspace document or one of its members is unusable."""


def _is_case_insensitive() -> bool:
    return os.path.normcase("A") == os.path.normcase("a")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise WorkspaceError(f"duplicate JSON key {key!r}")
        out[key] = value
    return out


def _no_constants(text: str) -> None:
    raise WorkspaceError(f"non-finite JSON number {text!r} is not allowed")


def _check_member_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(MEMBER_ID_PATTERN, value):
        raise ValueError("member ID must start with a letter or digit and contain only A-Z a-z 0-9 . _ -")
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ref(_Strict):
    """A qualified member reference or a workspace-claim reference."""

    member: Optional[str] = None
    id: Optional[str] = None
    claim: Optional[str] = None

    @model_validator(mode="after")
    def _one_form(self) -> "Ref":
        if self.claim is not None:
            if self.member is not None or self.id is not None:
                raise ValueError("a ref is either {member, id} or {claim}, not both")
            if not re.fullmatch(MEMBER_ID_PATTERN, self.claim):
                raise ValueError("claim reference must match the claim ID pattern")
            return self
        if self.member is None or self.id is None:
            raise ValueError("a member ref needs both member and id")
        _check_member_id(self.member)
        if not re.fullmatch(ID_PATTERN, self.id):
            raise ValueError("local ID does not match the manifest ID pattern")
        return self

    def text(self) -> str:
        return f"claim:{self.claim}" if self.claim is not None else f"{self.member}#{self.id}"


class Member(_Strict):
    id: str
    path: str
    manifest: str = MANIFEST_FILENAME
    role: Optional[str] = None

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        return _check_member_id(value)

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        if not isinstance(value, str) or not value:
            raise ValueError("member path must be non-empty")
        if value == ".":
            return value
        if "\\" in value or value.startswith("/"):
            raise ValueError("member path must be relative and use forward slashes")
        parts = PurePosixPath(value).parts
        if not parts or any(part in ("", ".", "..") for part in parts):
            raise ValueError("member path may not contain '.', '..' or empty components")
        return value

    @field_validator("manifest")
    @classmethod
    def _manifest(cls, value: str) -> str:
        if (
            not isinstance(value, str)
            or not value
            or value in (".", "..")
            or "/" in value
            or "\\" in value
            or not value.endswith(".json")
        ):
            raise ValueError("manifest must be one .json file name without separators")
        return value

    @field_validator("role")
    @classmethod
    def _role(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and len(value) > 128:
            raise ValueError("role is longer than 128 characters")
        return value


class Claim(_Strict):
    id: str
    claim: str
    supports: list[Ref] = Field(default_factory=list)
    contradicts: list[Ref] = Field(default_factory=list)
    source: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        return _check_member_id(value)

    @field_validator("claim")
    @classmethod
    def _claim(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > 64 * 1024:
            raise ValueError("claim text must be non-blank and at most 64 KiB")
        return value

    @field_validator("supports", "contradicts")
    @classmethod
    def _refs(cls, value: list[Ref]) -> list[Ref]:
        if len(value) > MAX_REFS:
            raise ValueError(f"at most {MAX_REFS} refs are allowed")
        return value

    @field_validator("source")
    @classmethod
    def _source(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and len(value) > 4096:
            raise ValueError("source is longer than 4 KiB")
        return value


class Relationship(_Strict):
    id: str
    type: RelationshipType
    source: Ref
    target: Ref
    note: Optional[str] = None

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        return _check_member_id(value)

    @field_validator("type")
    @classmethod
    def _type(cls, value: RelationshipType) -> RelationshipType:
        if value in (RelationshipType.supports, RelationshipType.contradicts):
            raise ValueError("claims are the only claim-citation mechanism")
        return value

    @field_validator("note")
    @classmethod
    def _note(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and len(value) > 4096:
            raise ValueError("note is longer than 4 KiB")
        return value


class Workspace(_Strict):
    format: Literal["rungraph-workspace"]
    version: Literal["0.1"]
    id: str
    name: str
    description: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    members: list[Member]
    claims: list[Claim] = Field(default_factory=list)
    relationships: list[Relationship] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        return _check_member_id(value)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > 512:
            raise ValueError("workspace name must be non-blank and at most 512 characters")
        return value

    @model_validator(mode="after")
    def _counts(self) -> "Workspace":
        if not self.members:
            raise ValueError("a workspace needs at least one member")
        if len(self.members) > MAX_MEMBERS:
            raise ValueError(f"at most {MAX_MEMBERS} members are allowed")
        if len(self.claims) > MAX_CLAIMS:
            raise ValueError(f"at most {MAX_CLAIMS} claims are allowed")
        if len(self.relationships) > MAX_RELATIONSHIPS:
            raise ValueError(f"at most {MAX_RELATIONSHIPS} relationships are allowed")
        member_ids = [m.id for m in self.members]
        if len(set(member_ids)) != len(member_ids):
            raise ValueError("member IDs must be unique")
        claim_ids = [c.id for c in self.claims]
        if len(set(claim_ids)) != len(claim_ids):
            raise ValueError("workspace claim IDs must be unique")
        rel_ids = [r.id for r in self.relationships]
        if len(set(rel_ids)) != len(rel_ids):
            raise ValueError("relationship IDs must be unique")
        return self


@dataclass
class LoadedMember:
    member: Member
    folder: Path
    manifest_path: Path
    manifest: Optional[Manifest] = None
    manifest_digest: Optional[str] = None
    error: Optional[str] = None


@dataclass
class LoadedWorkspace:
    root: Path
    path: Path
    document: Workspace
    members: dict[str, LoadedMember] = field(default_factory=dict)


def read_member_manifest(root: Path, item: LoadedMember) -> tuple[bytes, str]:
    """Read one member manifest through the protected descriptor walk.

    The folder and file checks that run before this call cannot stop a folder
    or parent from being swapped for an outside link afterwards. The walk opens
    every component relative to its verified parent with O_NOFOLLOW, so the
    read either stays inside the workspace or fails. The digest is over the
    exact bytes that are parsed, so a later check can prove it saw the same
    snapshot the workspace graph was built from.
    """
    from .checks.files import _read_snapshot_parts

    parts = tuple(part for part in PurePosixPath(item.member.path).parts if part != ".")
    parts = parts + (item.member.manifest,)
    read = _read_snapshot_parts(root, parts)
    if read.state == "missing":
        raise ManifestLoadError(
            [
                Finding(
                    code=Code.manifest_not_found,
                    severity=Severity.error,
                    message=f"No manifest at {item.manifest_path}",
                    path=str(item.manifest_path),
                )
            ]
        )
    if read.state == "over-cap":
        raise ManifestLoadError(
            [
                Finding(
                    code=Code.manifest_unreadable,
                    severity=Severity.error,
                    message=(
                        f"member {item.member.id!r}: manifest {item.member.manifest!r} "
                        "is too large"
                    ),
                    path=str(item.manifest_path),
                )
            ]
        )
    if read.state != "ok" or read.snapshot is None or read.snapshot.data is None:
        raise ManifestLoadError(
            [
                Finding(
                    code=Code.manifest_unreadable,
                    severity=Severity.error,
                    message=(
                        f"member {item.member.id!r}: manifest {item.member.manifest!r} "
                        f"cannot be read safely inside the workspace ({read.state})"
                    ),
                    path=str(item.manifest_path),
                )
            ]
        )
    return bytes(read.snapshot.data), read.snapshot.digest


def _member_folder(root: Path, member: Member) -> Path:
    parts = PurePosixPath(member.path).parts
    folder = root.joinpath(*parts)
    if not folder.is_dir():
        raise WorkspaceError(f"member {member.id!r}: folder {member.path!r} does not exist")
    try:
        root_real = root.resolve()
        folder_real = folder.resolve(strict=True)
    except OSError:
        raise WorkspaceError(f"member {member.id!r}: folder {member.path!r} cannot be resolved") from None
    if folder_real != root_real and root_real not in folder_real.parents:
        raise WorkspaceError(
            f"member {member.id!r}: folder {member.path!r} resolves outside the workspace"
        )
    # A member folder is physical: a symlinked component could be repointed
    # after this check, so it is refused rather than followed.
    current = root
    for part in parts:
        current = current / part
        try:
            info = os.lstat(current)
        except OSError:
            raise WorkspaceError(
                f"member {member.id!r}: folder {member.path!r} cannot be inspected"
            ) from None
        if stat.S_ISLNK(info.st_mode):
            raise WorkspaceError(
                f"member {member.id!r}: folder {member.path!r} contains a symbolic link"
            )
    return folder


def _manifest_path(folder: Path, member: Member) -> Path:
    path = folder / member.manifest
    try:
        info = os.lstat(path)
    except OSError:
        raise WorkspaceError(f"member {member.id!r}: manifest {member.manifest!r} does not exist") from None
    if stat.S_ISLNK(info.st_mode):
        raise WorkspaceError(f"member {member.id!r}: manifest {member.manifest!r} is a symlink")
    if not stat.S_ISREG(info.st_mode):
        raise WorkspaceError(f"member {member.id!r}: manifest {member.manifest!r} is not a regular file")
    return path


def _resolve_members(root: Path, document: Workspace) -> dict[str, LoadedMember]:
    loaded: dict[str, LoadedMember] = {}
    seen_files: dict[tuple[int, int], str] = {}
    case_insensitive = _is_case_insensitive()
    paths: dict[str, str] = {}
    for member in document.members:
        folder = _member_folder(root, member)
        manifest_path = _manifest_path(folder, member)
        info = os.lstat(manifest_path)
        key = (info.st_dev, info.st_ino)
        if key in seen_files:
            raise WorkspaceError(
                f"members {seen_files[key]!r} and {member.id!r} resolve to the same manifest"
            )
        seen_files[key] = member.id
        normalized = folder.resolve().as_posix()
        if case_insensitive:
            normalized = normalized.casefold()
        if normalized in paths:
            raise WorkspaceError(f"members {paths[normalized]!r} and {member.id!r} resolve to the same folder")
        paths[normalized] = member.id
        loaded[member.id] = LoadedMember(member=member, folder=folder, manifest_path=manifest_path)
    # A member nested inside another member is refused. The outer declared
    # first is checked in declaration order, then the resolved map covers the
    # remaining outers.
    members = document.members
    resolved: list[Path] = []
    if members:
        resolved.append((root / members[0].path).resolve())
        for index in range(1, len(members)):
            path = (root / members[index].path).resolve()
            resolved.append(path)
            if path != resolved[0] and resolved[0] in path.parents:
                raise WorkspaceError(
                    f"member {members[index].id!r} is nested inside member {members[0].id!r}"
                )
    index_of: dict[Path, int] = {}
    for index, path in enumerate(resolved):
        index_of.setdefault(path, index)
    best = None
    for inner_index, inner_path in enumerate(resolved):
        for parent in inner_path.parents:
            outer_index = index_of.get(parent)
            if outer_index is not None and outer_index != inner_index and outer_index > 0:
                if best is None or (outer_index, inner_index) < best:
                    best = (outer_index, inner_index)
    if best is not None:
        raise WorkspaceError(
            f"member {members[best[1]].id!r} is nested inside member {members[best[0]].id!r}"
        )
    return loaded


_READ_CHUNK_BYTES = 64 * 1024


def _read_document(path: Path) -> bytes:
    """The one document-read seam: bounded, refusing oversize at the read."""
    budget = MAX_WORKSPACE_BYTES + 1
    with path.open("rb", buffering=0) as handle:
        hint = max(0, os.fstat(handle.fileno()).st_size)
        head = handle.read(min(hint + 1, budget))
        if len(head) > MAX_WORKSPACE_BYTES:
            _refuse_oversized_document(head)
        if len(head) < budget:
            chunk = handle.read(min(_READ_CHUNK_BYTES, budget - len(head)))
            if not chunk:
                _refuse_oversized_document(head)
                return head
            if len(chunk) > MAX_WORKSPACE_BYTES - len(head):
                # Refuse on the delivered text without a cap-sized copy: the
                # head alone is within the cap, and head plus chunk cannot be.
                raise WorkspaceError(
                    f"workspace document is larger than {MAX_WORKSPACE_BYTES} bytes"
                )
            data = bytearray(head)
            data += chunk
        while len(data) <= MAX_WORKSPACE_BYTES:
            chunk = handle.read(min(_READ_CHUNK_BYTES, budget - len(data)))
            if not chunk:
                break
            data += chunk
    _refuse_oversized_document(data)
    return bytes(data)


def _load_workspace_core(
    target: Path,
) -> tuple[Path, Path, Workspace, dict[str, LoadedMember]]:
    root = target if target.is_dir() else target.parent
    path = root / WORKSPACE_FILENAME if target.is_dir() else target
    try:
        data = _read_document(path)
    except OSError as exc:
        raise WorkspaceError(f"cannot read {path}: {exc.strerror or exc}") from None
    _refuse_oversized_document(data)
    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constants)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkspaceError(f"workspace document is not valid JSON: {exc}") from None
    try:
        document = Workspace.model_validate(raw)
    except Exception as exc:
        raise WorkspaceError(f"invalid workspace document: {exc}") from None
    loaded = _resolve_members(root, document)
    return root, path, document, loaded


def load_workspace(target: Path) -> LoadedWorkspace:
    root, path, document, loaded = _load_workspace_core(target)
    from .manifest import parse_manifest_source

    for item in loaded.values():
        try:
            source, digest = read_member_manifest(root, item)
            item.manifest = parse_manifest_source(item.manifest_path, source).manifest
            item.manifest_digest = digest
        except (ManifestLoadError, OSError, ValueError) as exc:
            item.error = str(exc)
    return LoadedWorkspace(root=root, path=path, document=document, members=loaded)


def _indexed_loaded(target: Path) -> tuple[LoadedWorkspace, dict]:
    """The core four-tuple, one streamed index pass, and the resolved map."""
    from ._workspace_index import _index_members

    root, path, document, members = _load_workspace_core(target)
    indexes = _index_members(root, members)
    return (
        LoadedWorkspace(root=root, path=path, document=document, members=members),
        indexes,
    )


@dataclass
class DiscoveredMember:
    path: str
    id: str
    stable: bool
    loads: bool
    schema_version: Optional[str] = None
    error: Optional[str] = None
    duplicate: bool = False
    manifest: str = MANIFEST_FILENAME


@dataclass
class Discovery:
    root: Path
    members: list[DiscoveredMember] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 2 if self.errors else 0


# --- discovery nesting preflight -------------------------------------------
#
# The nesting phase used to compare every ordered pair of resolved folders with
# ``outer in inner.parents``: n(n-1) pair tests and one Path per ancestor. The
# preflight below replaces the resolved dict with a component trie keyed from
# the volume anchor, counts the nested pairs exactly, and refuses a payload
# that cannot fit the output budget before any message or serializer copy is
# allocated. See docs/discover-preflight-budget-rfc.md (v13).

PROCESS_FLOOR_MB = 35.2
NESTING_BUDGET_MB = 200.0
PREFLIGHT_MARGIN = 1.20
MIB = 1024 * 1024

TRIE_NODE_BYTES = 73
TRIE_EDGE_BYTES = 160
TRIE_ANCHOR_BYTES = TRIE_NODE_BYTES + TRIE_EDGE_BYTES  # 233
CONSTRUCTION_LIMIT_BYTES = 144_004_437

STRING_HEADER_ASCII = 49
STRING_HEADER_WIDE = 76

MEMBER_SLOT_BYTES = 8
MEMBER_FIXED_BYTES = 512
MEMBER_JSON_TOKEN_BYTES = 896
KEY_SLOT_BYTES = 8
ERROR_SLOT_BYTES = 9
ERROR_JSON_TOKEN_BYTES = 64
PAIR_INDEX_BYTES = 4
# The pair index is charged at its exact CPython allocation, not the RFC's
# rounded ``4 B per pair, 1.06 overalloc`` plus ``64 B per outer`` terms. On a
# 64-bit build an ``array('i')`` object is 80 B, and its data block holds
# ``capacity(k) * 4`` bytes where an append-grown array steps 4, 8, 16, 25, 34,
# 44, 54, 65, 77, 89, 102, ... (CPython ``array_resize`` allocates
# ``newsize + (newsize >> 4) + (3 if size < 8 else 7)``). ``_pair_buckets``
# pre-sizes the outer list so its exact allocation is 56 B plus 8 B per bucket.
# This is an RFC erratum for the docs unit, not a cap change. The flat 96 B per
# outer term missed the short-bucket capacity: 454 22-key chains retain
# 1,425,616 B against the old 1,403,514 B charge, 909 chains 2,854,316 B
# against 2,810,119 B, 400 25-key chains 1,481,656 B against 1,468,800 B, and
# 11 nested directories 1,344 B against 1,289.20 B. The shortfall stayed inside
# the 1.20 margin, but the model claim was false.
ARRAY_OBJECT_BYTES = 80
BUCKET_LIST_OVERHEAD_BYTES = 56
BUCKET_LIST_SLOT_BYTES = 8
COUNT_METADATA_BYTES = 640

NESTED_PREFIX = "nested manifest: "
NESTED_SEPARATOR = " is inside "
NESTED_FRAMING_BYTES = len(NESTED_PREFIX) + len(NESTED_SEPARATOR)  # 28
CONSTRUCTION_REFUSAL = "discovery path index exceeds the construction budget"
NESTING_REFUSAL = "nested manifest output exceeds the discovery budget"


def _string_width(text: str) -> int:
    """The compact-``str`` width of one string: 1, 2 or 4 bytes per character."""
    if text.isascii():
        # The C-level check keeps the long ASCII rows (the P=0 error payloads)
        # from paying a Python loop per character.
        return 1
    width = 1
    for char in text:
        code = ord(char)
        if code > 0xFFFF:
            return 4
        if code > 0x7F:
            width = 2
    return width


def _internal(text: str) -> int:
    """The retained model size of one compact ``str`` (RFC section 5.1)."""
    width = _string_width(text)
    header = STRING_HEADER_ASCII if width == 1 else STRING_HEADER_WIDE
    return header + width * len(text)


def _array_capacity(count: int) -> int:
    """The allocated slot count of ``array('i')`` after ``count`` appends.

    CPython ``array_resize`` bypasses reallocation while the allocated block
    has unused slots. When it does grow, it sets the new capacity to
    ``newsize + (newsize >> 4) + (3 if size < 8 else 7)``, so the growth points
    are 4, 8, 16, 25, 34, 44, 54, 65, 77, 89, 102, ... (the sequence documented
    in ``Modules/arraymodule.c``).
    """
    capacity = 0
    while capacity < count:
        newsize = capacity + 1
        capacity = newsize + (newsize >> 4) + (3 if capacity < 8 else 7)
    return capacity


def _bucket_index_bytes(hits: list[int]) -> int:
    """The exact retained size of the pair index for the ``hits`` bucket sizes.

    One ``array('i')`` object plus its append-grown data block per outer, and
    the pre-sized outer list at 56 B plus 8 B per slot. Called before ``hits``
    is released, so the decision charges the storage the emission pass will
    actually allocate.
    """
    n = len(hits)
    total = BUCKET_LIST_OVERHEAD_BYTES + BUCKET_LIST_SLOT_BYTES * n
    capacities: dict[int, int] = {}
    for count in hits:
        capacity = capacities.get(count)
        if capacity is None:
            capacity = _array_capacity(count)
            capacities[count] = capacity
        total += ARRAY_OBJECT_BYTES + PAIR_INDEX_BYTES * capacity
    return total


def _json_char_length(char: str) -> int:
    code = ord(char)
    if code < 0x20:
        return 2 if char in "\b\f\n\r\t" else 6
    # Everything outside printable ASCII is escaped. DEL (U+007F) is not
    # printable, so ensure_ascii=True emits the six-byte \u007f for it.
    if code < 0x7F:
        return 2 if char in '"\\' else 1
    if code <= 0xFFFF:
        return 6
    return 12


def _json_escape_length(text: str) -> int:
    """The ``ensure_ascii=True`` content length of one JSON string."""
    if text.isascii() and text.isprintable():
        # Only the quote and the backslash cost two bytes in printable ASCII.
        return len(text) + text.count('"') + text.count("\\")
    return sum(_json_char_length(char) for char in text)


def _json_string_length(text: str) -> int:
    return 2 + _json_escape_length(text)


def _json_dict_length(items: list[tuple[int, int]], level: int) -> int:
    """The ``json.dumps(indent=2)`` length of a dict of item lengths."""
    count = len(items)
    if count == 0:
        return 2
    key_indent = 2 * (level + 1)
    body = sum(key_indent + key_len + 2 + value_len for key_len, value_len in items)
    return 1 + 1 + body + 2 * (count - 1) + 1 + 2 * level + 1


def _json_list_length(count: int, total: int, level: int) -> int:
    """The ``json.dumps(indent=2)`` length of a list of ``count`` item lengths."""
    if count == 0:
        return 2
    item_indent = 2 * (level + 1)
    return 1 + 1 + count * item_indent + total + 2 * (count - 1) + 1 + 2 * level + 1


def _member_json_length(item: "DiscoveredMember") -> int:
    fields = [
        (_json_string_length("path"), _json_string_length(item.path)),
        (_json_string_length("id"), _json_string_length(item.id)),
        (_json_string_length("stable"), 4 if item.stable else 5),
        (_json_string_length("loads"), 4 if item.loads else 5),
        (
            _json_string_length("schema_version"),
            4 if item.schema_version is None else _json_string_length(item.schema_version),
        ),
        (_json_string_length("duplicate"), 4 if item.duplicate else 5),
        (
            _json_string_length("error"),
            4 if item.error is None else _json_string_length(item.error),
        ),
        (_json_string_length("check"), 4),
    ]
    return _json_dict_length(fields, level=2)


def _discover_payload_length(
    root_text: str,
    members: list["DiscoveredMember"],
    earlier_errors: list[str],
    nested_count: int,
    nested_literal_total: int,
    *,
    member_json_total: Optional[int] = None,
) -> int:
    """The exact length of ``json.dumps(payload, indent=2)`` for ``discover``."""
    if member_json_total is None:
        member_json_total = sum(_member_json_length(item) for item in members)
    members_block = _json_list_length(len(members), member_json_total, level=1)
    earlier_total = sum(_json_string_length(text) for text in earlier_errors)
    error_count = len(earlier_errors) + nested_count
    errors_block = _json_list_length(
        error_count, earlier_total + nested_literal_total, level=1
    )
    exit_code = 2 if error_count else 0
    fields = [
        (_json_string_length("format"), _json_string_length("rungraph-discover")),
        (_json_string_length("version"), _json_string_length("0.1")),
        (_json_string_length("root"), _json_string_length(root_text)),
        (_json_string_length("members"), members_block),
        (_json_string_length("errors"), errors_block),
        (_json_string_length("exit_code"), len(str(exit_code))),
    ]
    return _json_dict_length(fields, level=0)


def _init_envelope_length(message_literal: int) -> int:
    """The exact length of the ``_error("init", "discovery", message)`` envelope."""
    inner = _json_dict_length(
        [
            (_json_string_length("code"), _json_string_length("discovery")),
            (_json_string_length("message"), message_literal),
        ],
        level=1,
    )
    fields = [
        (_json_string_length("format"), _json_string_length("rungraph-error")),
        (_json_string_length("version"), _json_string_length("0.1")),
        (_json_string_length("command"), _json_string_length("init")),
        (_json_string_length("error"), inner),
        (_json_string_length("exit_code"), 1),
    ]
    return _json_dict_length(fields, level=0)


class _TrieNode:
    """One distinct resolved component."""

    __slots__ = ("parent", "children", "slot")

    def __init__(self, parent: int) -> None:
        self.parent = parent
        self.children: dict[str, int] = {}
        self.slot = -1


def _component_key(part: str, windows: bool) -> str:
    """The delivered ``Path`` key for one component.

    On Windows the delivered comparison is ``component.lower()`` (``str.lower``)
    through ``PurePath._str_normcase``: never ``ntpath.normcase`` and never
    ``str.casefold``. POSIX and macOS compare the exact component.
    """
    return part.lower() if windows else part


def _split_anchor(parts: tuple[str, ...], windows: bool) -> tuple[str, tuple[str, ...]]:
    """Split a resolved path into its volume token and its components below it."""
    first = parts[0]
    if not windows:
        return first, parts[1:]
    # A drive token is ``C:`` (``parts[0]`` is ``C:\\``) and a UNC share is
    # ``\\\\server\\share`` (``parts[0]`` carries the trailing separator).
    return first.rstrip("\\"), parts[1:]


class _PathIndex:
    """The component trie, the key slot list and the construction guard."""

    def __init__(self, *, windows: Optional[bool] = None) -> None:
        self.windows = os.name == "nt" if windows is None else windows
        self.nodes: list[_TrieNode] = []
        self.slots: list[int] = []
        self.paths: list[str] = []
        self.folders: list[int] = []
        self.trie_bytes = 0
        self.cache_bytes = 0
        self._anchor: Optional[str] = None
        self._anchors: dict[str, int] = {}
        self._multi = False
        self._volumes = 0
        self._components = 0

    @property
    def g_bytes(self) -> int:
        return self.trie_bytes + self.cache_bytes

    @property
    def n(self) -> int:
        return len(self.slots)

    @property
    def c(self) -> int:
        return self._components

    @property
    def v(self) -> int:
        return self._volumes

    def _grow(self, amount: int, *, trie: bool) -> bool:
        """Check one write against the construction cap, then retain it."""
        if amount > 0 and self.g_bytes + amount > CONSTRUCTION_LIMIT_BYTES:
            return False
        if trie:
            self.trie_bytes += amount
        else:
            self.cache_bytes += amount
        return True

    def insert(self, resolved, relative_path: str, folder_index: int) -> bool:
        """Insert one resolved folder path. Returns False at a refused write."""
        anchor, components = _split_anchor(resolved.parts, self.windows)
        node = self._anchor_node(anchor)
        if node is None:
            return False
        for part in components:
            key = _component_key(part, self.windows)
            children = self.nodes[node].children
            child = children.get(key)
            if child is None:
                if not self._grow(TRIE_ANCHOR_BYTES + _internal(key), trie=True):
                    return False
                child = len(self.nodes)
                self.nodes.append(_TrieNode(node))
                children[key] = child
                self._components += 1
            node = child
        return self._record_key(node, relative_path, folder_index)

    def _anchor_node(self, anchor: str) -> Optional[int]:
        key = anchor.lower() if self.windows else anchor
        if self._anchor is None:
            # The root node and its string are one write, charged once. On
            # Windows the trie stores the lowered key, so the charge follows
            # that token, not the original spelling.
            if not self._grow(TRIE_NODE_BYTES + _internal(key), trie=True):
                return None
            self._anchor = key
            self._anchors[key] = 0
            self.nodes.append(_TrieNode(-1))
            return 0
        existing = self._anchors.get(key)
        if existing is not None:
            return existing
        if not self._multi:
            # Promote the folded volume root to an anchor under a synthetic
            # root. The promotion is one anchor write minus its string: the
            # 73 B synthetic root node and the 160 B edge to the promoted
            # anchor. The anchor string token is unchanged.
            if not self._grow(TRIE_ANCHOR_BYTES, trie=True):
                return None
            self._multi = True
            self._volumes = 1
        if not self._grow(TRIE_ANCHOR_BYTES + _internal(key), trie=True):
            return None
        index = len(self.nodes)
        self.nodes.append(_TrieNode(-1))
        self._anchors[key] = index
        self._volumes += 1
        return index

    def _record_key(self, node: int, relative_path: str, folder_index: int) -> bool:
        slot = self.nodes[node].slot
        if slot < 0:
            # The key slot and the cached path are one write: compute the
            # whole size, check it, and only then retain the slot and the
            # path. A refused key leaves no half-record behind. RFC erratum
            # for the docs unit: section 2.1 lists the slot and the cached
            # path as separate writes, but the implementation checks and
            # discards them together, which is the stronger guarantee.
            path_bytes = _internal(relative_path)
            if not self._grow(KEY_SLOT_BYTES + path_bytes, trie=False):
                return False
            slot = len(self.slots)
            self.nodes[node].slot = slot
            self.slots.append(node)
            self.paths.append(relative_path)
            self.folders.append(folder_index)
            return True
        # A repeated resolved key keeps its first slot and takes the later
        # folder as the survivor: dict last-value-wins with first-key order.
        if not self._grow(_internal(relative_path) - _internal(self.paths[slot]), trie=False):
            return False
        self.paths[slot] = relative_path
        self.folders[slot] = folder_index
        return True

    def _ancestor_slots(self, slot: int):
        """Yield the key slots of the ancestor nodes, nearest first."""
        parent = self.nodes[self.slots[slot]].parent
        while parent >= 0:
            other = self.nodes[parent].slot
            if other >= 0:
                yield other
            parent = self.nodes[parent].parent


@dataclass
class _Preflight:
    """The exact nesting preflight, including the post-refusal projection."""

    p: int
    n: int
    m: int
    c: int
    v: int
    trie_bytes: int
    cache_bytes: int
    member_bytes: int
    count_bytes: int
    error_bytes: int
    chars: int
    pair_index_bytes: int
    text_bytes: float
    json_bytes: float
    init_bytes: float
    predicted_mb: float
    error_ref_bytes: int
    text_ref_bytes: float
    json_ref_bytes: float
    init_ref_bytes: float
    predicted_ref_mb: float


def _members_bytes(members: list["DiscoveredMember"]) -> int:
    total = (MEMBER_SLOT_BYTES + MEMBER_FIXED_BYTES) * len(members)
    for item in members:
        total += _internal(item.path) + _internal(item.id) + _internal(item.manifest)
        if item.schema_version is not None:
            total += _internal(item.schema_version)
        if item.error is not None:
            total += _internal(item.error)
    return total


def _preflight(
    index: _PathIndex,
    members: list["DiscoveredMember"],
    earlier_errors: list[str],
    root_text: str,
) -> _Preflight:
    """Count the nested pairs exactly and evaluate both payload states."""
    n = index.n
    m = len(members)
    earlier_count = len(earlier_errors)
    earlier_chars = 0
    earlier_width = 1
    earlier_escape = 0
    earlier_internal = 0
    for text in earlier_errors:
        length = len(text)
        width = _string_width(text)
        earlier_chars += length
        earlier_escape += _json_escape_length(text)
        earlier_internal += _internal(text)
        if width > earlier_width:
            earlier_width = width

    # Count pass. ``metadata`` is ``Q``: one repr string per distinct key plus
    # the 640 B per-key term. It is released before the pair index is built.
    metadata: list[tuple[int, int, int]] = []
    count_bytes = COUNT_METADATA_BYTES * n
    for slot in range(n):
        path_repr = repr(index.paths[slot])
        count_bytes += _internal(path_repr)
        metadata.append(
            (len(path_repr), _string_width(path_repr), _json_escape_length(path_repr))
        )
    p = 0
    hits = [0] * n
    chars = 0
    escape_total = 0
    nested_internal = 0
    nested_width = 1
    for slot in range(n):
        inner_len, inner_width, inner_escape = metadata[slot]
        for outer in index._ancestor_slots(slot):
            outer_len, outer_width, outer_escape = metadata[outer]
            p += 1
            hits[outer] += 1
            length = NESTED_FRAMING_BYTES + inner_len + outer_len
            chars += length
            escape_total += NESTED_FRAMING_BYTES + inner_escape + outer_escape
            width = inner_width if inner_width > outer_width else outer_width
            if width > nested_width:
                nested_width = width
            header = STRING_HEADER_ASCII if width == 1 else STRING_HEADER_WIDE
            nested_internal += header + width * length
    del metadata
    # The exact bucket storage is summed while every bucket size is known.
    # ``hits`` is part of the count metadata and is released immediately after
    # the charge, before the emission pass allocates the buckets.
    pair_index = _bucket_index_bytes(hits)
    del hits

    # ``Q`` was released above (``del metadata``); ``pair_index`` is charged
    # exactly from ``hits`` before that list is released, and no serializer
    # copy exists yet.

    trie_bytes = index.trie_bytes
    cache_bytes = index.cache_bytes
    member_bytes = _members_bytes(members)
    member_json_total = sum(_member_json_length(item) for item in members)
    accepted_errors = earlier_count + p
    error_bytes = (
        ERROR_SLOT_BYTES * accepted_errors + earlier_internal + nested_internal
    )
    retained = trie_bytes + cache_bytes + member_bytes + error_bytes
    count_phase = retained + count_bytes
    text_bytes = max(count_phase, retained + pair_index + MIB)

    nested_literal_total = 2 * p + escape_total
    o_json = _discover_payload_length(
        root_text,
        members,
        earlier_errors,
        p,
        nested_literal_total,
        member_json_total=member_json_total,
    )
    json_bytes = max(
        count_phase,
        retained
        + 2 * o_json
        + MEMBER_JSON_TOKEN_BYTES * m
        + ERROR_JSON_TOKEN_BYTES * accepted_errors,
    )

    join_chars = earlier_chars + chars + 2 * max(0, accepted_errors - 1)
    join_width = max(1, earlier_width, nested_width) if accepted_errors else 1
    join_header = STRING_HEADER_ASCII if join_width == 1 else STRING_HEADER_WIDE
    join_bytes = join_header + join_width * join_chars
    o_init = _init_envelope_length(
        2 + earlier_escape + escape_total + 2 * max(0, accepted_errors - 1)
    )
    init_bytes = max(count_phase, retained + join_bytes + 2 * o_init)
    predicted_mb = PROCESS_FLOOR_MB + PREFLIGHT_MARGIN * max(
        text_bytes, json_bytes, init_bytes
    ) / MIB

    # The post-refusal projection: one 51-byte string in the nested block's
    # place, e = earlier + 1, and the count-phase term kept.
    refused_errors = earlier_count + 1
    refusal_internal = _internal(NESTING_REFUSAL)
    error_ref_bytes = (
        ERROR_SLOT_BYTES * refused_errors + earlier_internal + refusal_internal
    )
    retained_ref = trie_bytes + cache_bytes + member_bytes + error_ref_bytes
    text_ref_bytes = max(retained_ref + count_bytes, retained_ref)
    o_json_ref = _discover_payload_length(
        root_text,
        members,
        earlier_errors,
        1,
        _json_string_length(NESTING_REFUSAL),
        member_json_total=member_json_total,
    )
    json_ref_bytes = max(
        retained_ref + count_bytes,
        retained_ref
        + 2 * o_json_ref
        + MEMBER_JSON_TOKEN_BYTES * m
        + ERROR_JSON_TOKEN_BYTES * refused_errors,
    )
    refusal_escape = _json_escape_length(NESTING_REFUSAL)
    ref_join_chars = (
        earlier_chars + len(NESTING_REFUSAL) + 2 * max(0, refused_errors - 1)
    )
    ref_join_width = max(1, earlier_width, _string_width(NESTING_REFUSAL))
    ref_join_header = (
        STRING_HEADER_ASCII if ref_join_width == 1 else STRING_HEADER_WIDE
    )
    ref_join_bytes = ref_join_header + ref_join_width * ref_join_chars
    o_init_ref = _init_envelope_length(
        2 + earlier_escape + refusal_escape + 2 * max(0, refused_errors - 1)
    )
    init_ref_bytes = max(
        retained_ref + count_bytes, retained_ref + ref_join_bytes + 2 * o_init_ref
    )
    predicted_ref_mb = PROCESS_FLOOR_MB + PREFLIGHT_MARGIN * max(
        text_ref_bytes, json_ref_bytes, init_ref_bytes
    ) / MIB

    return _Preflight(
        p=p,
        n=n,
        m=m,
        c=index.c,
        v=index.v,
        trie_bytes=trie_bytes,
        cache_bytes=cache_bytes,
        member_bytes=member_bytes,
        count_bytes=count_bytes,
        error_bytes=error_bytes,
        chars=chars,
        pair_index_bytes=pair_index,
        text_bytes=text_bytes,
        json_bytes=json_bytes,
        init_bytes=init_bytes,
        predicted_mb=predicted_mb,
        error_ref_bytes=error_ref_bytes,
        text_ref_bytes=text_ref_bytes,
        json_ref_bytes=json_ref_bytes,
        init_ref_bytes=init_ref_bytes,
        predicted_ref_mb=predicted_ref_mb,
    )


def _pair_buckets(index: _PathIndex) -> list[array]:
    """Fill the outer-major pair buckets with packed 32-bit slots.

    A list of Python ``int`` objects is 8 bytes of slot plus a 28-byte int
    per pair, far above the 4 P model. ``array('i')`` stores one 4-byte slot
    per pair. The outer list is pre-sized rather than built by a comprehension,
    so the charge in ``_preflight`` is the exact ``56 + 8 * n`` allocation
    instead of the comprehension's overallocated list.
    """
    buckets: list[array] = [None] * index.n  # type: ignore[list-item]
    for slot in range(index.n):
        buckets[slot] = array("i")
    for inner in range(index.n):
        for outer in index._ancestor_slots(inner):
            buckets[outer].append(inner)
    return buckets


def _nested_messages(index: _PathIndex):
    """Yield the nested messages in delivered outer-major, inner-major order."""
    for outer, bucket in enumerate(_pair_buckets(index)):
        outer_text = index.paths[outer]
        for inner in bucket:
            yield (
                f"{NESTED_PREFIX}{index.paths[inner]!r}"
                f"{NESTED_SEPARATOR}{outer_text!r}"
            )


def _iter_manifest_folders(root: Path) -> list[Path]:
    found: list[Path] = []
    stack: list[tuple[Path, int]] = [(root, 0)]
    scanned = 0
    while stack:
        folder, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise WorkspaceError(f"discovery depth exceeds {MAX_DEPTH}")
        if folder != root:
            scanned += 1
            if scanned > MAX_DISCOVERY_FOLDERS:
                raise WorkspaceError(
                    f"more than {MAX_DISCOVERY_FOLDERS} folders were scanned"
                )
        try:
            entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False):
                continue
            if entry.name in IGNORED_DIRS:
                continue
            path = Path(entry.path)
            try:
                if stat.S_ISLNK(os.lstat(path).st_mode):
                    continue
            except OSError:
                continue
            stack.append((path, depth + 1))
        if (folder / MANIFEST_FILENAME).is_file():
            found.append(folder)
        if len(found) > MAX_DISCOVERY_MANIFESTS:
            raise WorkspaceError(f"more than {MAX_DISCOVERY_MANIFESTS} manifests found")
    return sorted(found, key=lambda item: item.relative_to(root).as_posix())


def discover(root: Path) -> Discovery:
    root = root.resolve()
    result = Discovery(root=root)
    if not root.is_dir():
        result.errors.append(f"{root} is not a folder")
        return result
    document: Optional[Workspace] = None
    declared: dict[str, Member] = {}
    if (root / WORKSPACE_FILENAME).exists():
        try:
            document = _load_workspace_core(root)[2]
            declared = {m.path: m for m in document.members}
        except WorkspaceError as exc:
            result.errors.append(str(exc))
            return result
    try:
        folders = _iter_manifest_folders(root)
    except WorkspaceError as exc:
        result.errors.append(str(exc))
        return result
    # Include declared members even under ignored folders.
    for member in declared.values():
        folder = root / member.path
        if folder.is_dir() and folder not in folders and not _inside_ignored(folder, root):
            folders.append(folder)
        elif folder.is_dir() and _inside_ignored(folder, root):
            folders.append(folder)
    folders = sorted(set(folders), key=lambda item: item.relative_to(root).as_posix())
    if not folders:
        result.errors.append("no manifests found")
        return result
    used: set[str] = set()
    by_folder: dict[Path, str] = {}
    for folder in folders:
        rel = folder.relative_to(root).as_posix()
        member = declared.get(rel)
        if member is not None:
            member_id = member.id
            stable = True
        else:
            base = "prov-root" if rel == "." else f"prov-{valid_slug(rel)}"
            member_id = base
            suffix = 2
            while member_id in used:
                member_id = f"{base}-{suffix}"
                suffix += 1
            stable = False
        used.add(member_id)
        by_folder[folder] = member_id
        manifest_name = member.manifest if member is not None else MANIFEST_FILENAME
        entry = DiscoveredMember(
            path=rel, id=member_id, stable=stable, loads=False, manifest=manifest_name
        )
        try:
            loaded = load_manifest(folder / manifest_name)
            entry.loads = True
            entry.schema_version = loaded.manifest.schema_version
        except (ManifestLoadError, OSError, ValueError) as exc:
            entry.error = str(exc)
            result.errors.append(f"{rel}: {exc}")
        result.members.append(entry)
    # Drop the last successful load before the duplicate pass and the resolved
    # map: LoadedManifest.source_bytes retains the exact parsed snapshot.
    loaded = None  # noqa: F841 - release the last manifest's source snapshot
    seen: dict[tuple[int, int], str] = {}
    for folder in folders:
        rel = folder.relative_to(root).as_posix()
        declared_member = declared.get(rel)
        manifest = folder / (
            declared_member.manifest if declared_member is not None else MANIFEST_FILENAME
        )
        try:
            info = os.lstat(manifest)
        except OSError:
            continue
        key = (info.st_dev, info.st_ino)
        if key in seen:
            by_folder[folder] = by_folder[folder]
            for entry in result.members:
                if entry.path == folder.relative_to(root).as_posix():
                    entry.duplicate = True
            result.errors.append(f"duplicate manifest: {seen[key]!r} and {folder.relative_to(root).as_posix()!r}")
        else:
            seen[key] = folder.relative_to(root).as_posix()
    # Nested member folders: a component trie keyed from the volume anchor,
    # then an exact count pass and either the delivered emission or one fixed
    # refusal. A tree refused during construction stops before the count.
    index = _PathIndex()
    for order, folder in enumerate(folders):
        relative = folder.relative_to(root).as_posix()
        if not index.insert(folder.resolve(), relative, order):
            result.errors.append(CONSTRUCTION_REFUSAL)
            return result
    preflight = _preflight(index, result.members, result.errors, str(result.root))
    if preflight.p and preflight.predicted_mb > NESTING_BUDGET_MB:
        result.errors.append(NESTING_REFUSAL)
        return result
    if preflight.p:
        result.errors.extend(_nested_messages(index))
    return result


def _inside_ignored(folder: Path, root: Path) -> bool:
    try:
        parts = folder.relative_to(root).parts
    except ValueError:
        return False
    return any(part in IGNORED_DIRS for part in parts)


# --- authoring --------------------------------------------------------------


def canonical_document(document: Workspace) -> bytes:
    return (json.dumps(document.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _refuse_oversized_document(data: bytes) -> None:
    if len(data) > MAX_WORKSPACE_BYTES:
        raise WorkspaceError(f"workspace document is larger than {MAX_WORKSPACE_BYTES} bytes")


@contextmanager
def workspace_lock(root: Path):
    try:
        import fcntl
    except ImportError:
        yield
        return
    if os.name == "nt":
        yield
        return
    try:
        fd = os.open(os.fspath(root), os.O_RDONLY)
    except OSError as exc:
        raise WorkspaceError(f"cannot lock {root}: {exc.strerror or exc}") from None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise WorkspaceError("BUSY: another writer holds the workspace") from None
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def save_workspace(document: Workspace, path: Path, expected_bytes: Optional[bytes]) -> None:
    data = canonical_document(document)
    _refuse_oversized_document(data)
    if expected_bytes is not None:
        try:
            with path.open("rb") as handle:
                limit = len(expected_bytes) + 1
                size = max(0, os.fstat(handle.fileno()).st_size)
                first = min(limit, size + 1)
                current = bytearray(first)
                count = handle.readinto(current)
                del current[count:]
                while len(current) < limit:
                    chunk = handle.read(min(_READ_CHUNK_BYTES, limit - len(current)))
                    if not chunk:
                        break
                    current += chunk
        except OSError:
            current = b""
        if current != expected_bytes:
            raise WorkspaceError("stale workspace document; retry")
    staging = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with staging.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staging, path)
    finally:
        try:
            staging.unlink()
        except OSError:
            pass


def _patch_error(message: str) -> WorkspaceError:
    return WorkspaceError(message)


def _required(operation: dict[str, Any], key: str) -> Any:
    if key not in operation:
        raise _patch_error(f"patch operation {operation.get('op')!r} needs {key!r}")
    return operation[key]


def _apply_operation(raw: dict[str, Any], operation: dict[str, Any]) -> None:
    kind = operation.get("op")
    if kind == "set-workspace":
        for key in ("id", "name", "description", "metadata"):
            if key in operation:
                raw[key] = operation[key]
        return
    if kind == "add-member":
        raw.setdefault("members", []).append(_required(operation, "member"))
        return
    if kind in ("remove-member", "move-member", "rename-member"):
        members = raw.setdefault("members", [])
        index = next((i for i, member in enumerate(members) if member.get("id") == operation.get("id")), None)
        if index is None:
            raise _patch_error(f"unknown member {operation.get('id')!r}")
        if kind == "remove-member":
            members.pop(index)
        elif kind == "move-member":
            members[index]["path"] = _required(operation, "path")
        else:
            new_id = _required(operation, "new_id")
            old_id = members[index]["id"]
            members[index]["id"] = new_id
            for claim in raw.setdefault("claims", []):
                for ref in list(claim.get("supports", [])) + list(claim.get("contradicts", [])):
                    if ref.get("member") == old_id:
                        ref["member"] = new_id
            for relationship in raw.setdefault("relationships", []):
                for side in ("source", "target"):
                    if relationship.get(side, {}).get("member") == old_id:
                        relationship[side]["member"] = new_id
        return
    if kind == "add-claim":
        raw.setdefault("claims", []).append(_required(operation, "claim"))
        return
    if kind in ("edit-claim", "remove-claim"):
        claims = raw.setdefault("claims", [])
        index = next((i for i, claim in enumerate(claims) if claim.get("id") == operation.get("id")), None)
        if index is None:
            raise _patch_error(f"unknown claim {operation.get('id')!r}")
        if kind == "remove-claim":
            claims.pop(index)
        else:
            patch = _required(operation, "claim")
            for key, value in patch.items():
                if key != "id":
                    claims[index][key] = value
        return
    if kind == "add-relationship":
        raw.setdefault("relationships", []).append(_required(operation, "relationship"))
        return
    if kind == "remove-relationship":
        relationships = raw.setdefault("relationships", [])
        index = next((i for i, item in enumerate(relationships) if item.get("id") == operation.get("id")), None)
        if index is None:
            raise _patch_error(f"unknown relationship {operation.get('id')!r}")
        relationships.pop(index)
        return
    raise _patch_error(f"unknown patch operation {kind!r}")


def _manifest_index(manifest: Manifest) -> tuple[set[str], set[str]]:
    ids: set[str] = set()
    duplicates: set[str] = set()
    for identifier in (
        [manifest.project.id]
        + [item.id for item in manifest.runs]
        + [item.id for item in manifest.artifacts]
        + [item.id for item in manifest.results]
        + [item.id for item in manifest.evidence]
    ):
        if identifier in ids:
            duplicates.add(identifier)
        ids.add(identifier)
    return ids, duplicates


def _validate_refs(
    indexes: dict[str, set[str]],
    duplicates: dict[str, set[str]],
    document: Workspace,
) -> None:
    claim_ids = {claim.id for claim in document.claims}
    for claim in document.claims:
        for ref in claim.supports + claim.contradicts:
            if ref.claim is not None:
                if ref.claim not in claim_ids:
                    raise _patch_error(f"claim {claim.id!r}: unknown workspace claim {ref.claim!r}")
            else:
                if ref.member not in indexes:
                    raise _patch_error(f"claim {claim.id!r}: unknown member {ref.member!r}")
                if duplicates[ref.member]:
                    raise _patch_error(
                        f"claim {claim.id!r}: member {ref.member!r} has duplicate IDs; "
                        "references into it cannot resolve"
                    )
                if ref.id not in indexes[ref.member]:
                    raise _patch_error(f"claim {claim.id!r}: {ref.member}#{ref.id} does not resolve")
    for relationship in document.relationships:
        for ref in (relationship.source, relationship.target):
            if ref.claim is not None:
                if ref.claim not in claim_ids:
                    raise _patch_error(f"relationship {relationship.id!r}: unknown claim {ref.claim!r}")
            else:
                if ref.member not in indexes:
                    raise _patch_error(f"relationship {relationship.id!r}: unknown member {ref.member!r}")
                if duplicates[ref.member]:
                    raise _patch_error(
                        f"relationship {relationship.id!r}: member {ref.member!r} has duplicate IDs; "
                        "references into it cannot resolve"
                    )
                if ref.id not in indexes[ref.member]:
                    raise _patch_error(f"relationship {relationship.id!r}: {ref.member}#{ref.id} does not resolve")


def apply_patch(
    loaded: LoadedWorkspace,
    patch: dict[str, Any],
    *,
    expected_sha256: Optional[str] = None,
    dry_run: bool = False,
) -> Workspace:
    if patch.get("format") != "rungraph-patch" or patch.get("version") != "0.1":
        raise _patch_error("patch must be a rungraph-patch 0.1 document")
    operations = patch.get("operations")
    if not isinstance(operations, list) or not operations:
        raise _patch_error("patch needs a non-empty operations list")
    current = _read_document(loaded.path)
    expected = expected_sha256 or patch.get("expected_sha256")
    if expected is None:
        raise _patch_error("expected_sha256 is required when the workspace document exists")
    import hashlib

    if hashlib.sha256(current).hexdigest() != expected:
        raise _patch_error("stale workspace document; retry")
    raw = loaded.document.model_dump(mode="json")
    for operation in operations:
        if not isinstance(operation, dict):
            raise _patch_error("each operation must be an object")
        try:
            _apply_operation(raw, operation)
        except WorkspaceError:
            raise
        except (KeyError, TypeError, AttributeError) as exc:
            raise _patch_error(f"invalid patch operation: {exc}") from None
    try:
        document = Workspace.model_validate(raw)
    except Exception as exc:
        raise _patch_error(f"invalid workspace after patch: {exc}") from None
    members = _resolve_members(loaded.root, document)
    from .manifest import parse_manifest_source

    indexes: dict[str, set[str]] = {}
    duplicates: dict[str, set[str]] = {}
    for member_id, item in members.items():
        try:
            source, _digest = read_member_manifest(loaded.root, item)
            manifest = parse_manifest_source(item.manifest_path, source).manifest
        except (ManifestLoadError, OSError, ValueError) as exc:
            raise _patch_error(f"member {member_id!r}: {exc}") from None
        indexes[member_id], duplicates[member_id] = _manifest_index(manifest)
        del manifest, source, _digest
    _validate_refs(indexes, duplicates, document)
    if not dry_run:
        with workspace_lock(loaded.root):
            if _read_document(loaded.path) != current:
                raise _patch_error("stale workspace document; retry")
            save_workspace(document, loaded.path, current)
    else:
        try:
            data = canonical_document(document)
        except (UnicodeEncodeError, ValueError, RecursionError):
            pass
        else:
            _refuse_oversized_document(data)
    return document
