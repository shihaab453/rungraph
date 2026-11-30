"""Manual mutation probes for the export target guard.

This module is not collected by pytest: its name does not start with ``test_``.
It runs one source mutation at a time against a throwaway copy of the package
and asserts that a named test fails, which is how section 9.4 of
``docs/export-target-guard-rfc.md`` is verified.

Run it with the repository interpreter and the usual import path::

    PYTHONPATH=src:packages/runevidence-tensorboard/src \
        .venv/bin/python tests/export_target_guard_probes.py

Every probe names the file it edits, the exact replacement or appended
override, and the single test node that must fail. A probe whose named test
still passes is reported as SURVIVED. The script never edits the working tree:
each probe copies ``src/runevidence`` to a temporary directory and points
``PYTHONPATH`` at that copy.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "src" / "runevidence"
TENSORBOARD = REPO / "packages" / "runevidence-tensorboard" / "src"


@dataclass(frozen=True)
class Probe:
    name: str
    file: str
    node: str
    replacements: tuple[tuple[str, str], ...] = ()
    append: str = ""
    note: str = ""
    platform: str | None = None


def _db_export_append(code: str) -> str:
    return "\n\n" + code.strip("\n") + "\n"


NO_GUARD = _db_export_append(
    """
def _guard_export_target(output):
    return TargetIdentity(existed=os.path.lexists(output))
"""
)

NO_RECHECK = _db_export_append(
    """
def _recheck_target(output, identity):
    return None
"""
)

NO_SOCKET_FOLLOWUP = _db_export_append(
    """
def _classify_socket_followup(output):
    raise ValueError(EXPORT_UNREADABLE)
"""
)

REGULAR_SOCKET_IS_TYPE = _db_export_append(
    """
_original_socket_followup = _classify_socket_followup


def _classify_socket_followup(output):
    try:
        return _original_socket_followup(output)
    except ValueError as exc:
        if str(exc) == EXPORT_UNREADABLE:
            raise ValueError(EXPORT_NOT_REGULAR) from None
        raise
"""
)

REGULAR_SOCKET_IS_ABSENT = _db_export_append(
    """
_original_socket_followup = _classify_socket_followup


def _classify_socket_followup(output):
    try:
        return _original_socket_followup(output)
    except ValueError as exc:
        if str(exc) == EXPORT_UNREADABLE:
            return TargetIdentity(existed=False)
        raise
"""
)

ALL_WHITESPACE_IS_NON_AUTHORITY = _db_export_append(
    """
_original_prefix_is_authority = _prefix_is_authority


def _prefix_is_authority(prefix):
    for byte in prefix:
        if byte in _JSON_WHITESPACE:
            continue
        return byte == 0x7B
    return False
"""
)

NO_BACKUP_GRAMMAR = _db_export_append(
    """
def _is_authority_name(name):
    folded = _authority_key(name)
    return folded == _authority_key(MANIFEST_FILENAME) or folded == _authority_key(WORKSPACE_FILENAME)
"""
)

REUSE_MANIFEST_BACKUP_RE = _db_export_append(
    """
def _is_authority_name(name):
    folded = _authority_key(name)
    return _BACKUP_RE.match(folded) is not None or folded == _authority_key(MANIFEST_FILENAME)
"""
)

CONDITIONAL_FOLD = _db_export_append(
    """
def _is_authority_name(name):
    folded = name.casefold() if os.path.normcase("A") == os.path.normcase("a") else name
    folded = folded.rstrip(" .")
    return (
        folded in (_authority_key(MANIFEST_FILENAME), _authority_key(WORKSPACE_FILENAME))
        or _BACKUP_RE.match(folded) is not None
        or _WORKSPACE_AUTHORITY_RE.match(folded) is not None
    )
"""
)

STOP_AT_FIRST_SHORT_READ = _db_export_append(
    """
def _read_to_eof_or_cap(fd, buffer):
    chunk = _read(fd, MAX_AUTHORITY_BYTES + 1 - len(buffer))
    if chunk:
        buffer.extend(chunk)
"""
)

HEADER_AFTER_FULL_READ = _db_export_append(
    """
_original_classify_authority = _classify_authority


def _classify_authority(fd, output, info):
    data = bytearray()
    while True:
        chunk = _read(fd, 1 << 20)
        if not chunk:
            break
        data.extend(chunk)
    return _original_classify_authority(fd, output, info)
"""
)

TRUST_LINK_RETURN = _db_export_append(
    """
def _publish_new(staging, output, staging_identity, identity):
    _recheck_target(output, identity)
    _before_publish_new()
    try:
        _link(staging, output)
    except OSError:
        pass
"""
)

EXISTING_LSTAT_ERROR_IS_UNCHANGED = _db_export_append(
    """
_original_recheck_target = _recheck_target


def _recheck_target(output, identity):
    try:
        return _original_recheck_target(output, identity)
    except NoAbsenceClaim as exc:
        if str(exc) != EXPORT_CHANGED and str(exc) != EXPORT_APPEARED:
            return None
        raise
"""
)

ABSENT_AFTER_RETURNED_REPLACE_IS_ROW_11 = _db_export_append(
    """
def _publish_existing(staging, output, staging_identity):
    try:
        _replace(staging, output)
    except OSError:
        pass
    try:
        info = _lstat(output)
    except FileNotFoundError:
        raise ValueError(EXPORT_WRITE_FAILED) from None
    except OSError:
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    if not _matches_staging(info, staging_identity):
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
"""
)

RAISED_REPLACE_ABSENT_IS_ROW_11 = _db_export_append(
    """
def _publish_existing(staging, output, staging_identity):
    raised = False
    try:
        _replace(staging, output)
    except OSError:
        raised = True
    try:
        info = _lstat(output)
    except FileNotFoundError:
        if raised:
            raise ValueError(EXPORT_WRITE_FAILED) from None
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    except OSError:
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    if not _matches_staging(info, staging_identity):
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
"""
)

EVERY_LINK_ERROR_IS_APPEARED = _db_export_append(
    """
def _publish_new(staging, output, staging_identity, identity):
    _recheck_target(output, identity)
    _before_publish_new()
    try:
        _link(staging, output)
        raised = False
    except OSError:
        raised = True
    try:
        _lstat(output)
    except (FileNotFoundError, NotADirectoryError):
        if raised:
            _publish_new_fallback(staging, output, staging_identity, True)
            return
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    if raised:
        raise NoAbsenceClaim(EXPORT_APPEARED) from None
"""
)

SKIP_SECOND_RECHECK = _db_export_append(
    """
def _publish_new_fallback(staging, output, staging_identity, existed_error):
    _publish_existing(staging, output, staging_identity)
"""
)

SECOND_RECHECK_DIFFERENT_FALLS_THROUGH = _db_export_append(
    """
def _publish_new_fallback(staging, output, staging_identity, existed_error):
    try:
        info = _lstat(output)
    except (FileNotFoundError, NotADirectoryError):
        info = None
    except OSError:
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    if info is not None and _matches_staging(info, staging_identity):
        return
    _publish_existing(staging, output, staging_identity)
"""
)

SECOND_RECHECK_MATCH_IS_ROW_12 = _db_export_append(
    """
def _publish_new_fallback(staging, output, staging_identity, existed_error):
    try:
        info = _lstat(output)
    except (FileNotFoundError, NotADirectoryError):
        info = None
    except OSError:
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    if info is not None:
        raise NoAbsenceClaim(EXPORT_UNPROVEN) from None
    _publish_existing(staging, output, staging_identity)
"""
)

SKIP_POST_REPLACE_VERIFICATION = _db_export_append(
    """
def _publish_existing(staging, output, staging_identity):
    try:
        _replace(staging, output)
    except OSError:
        pass
"""
)

RAISED_MATCHING_REPLACE_IS_AN_ERROR = _db_export_append(
    """
def _publish_existing(staging, output, staging_identity):
    _replace(staging, output)
"""
)

REPLACE_A_NEW_PATH = _db_export_append(
    """
def _publish_new(staging, output, staging_identity, identity):
    _recheck_target(output, identity)
    _before_publish_new()
    _publish_existing(staging, output, staging_identity)
"""
)

WEAK_MATCH_REQUIRES_NONZERO = _db_export_append(
    """
def _matches_staging(actual, staging_identity):
    if not stat.S_ISREG(actual.st_mode):
        return False
    device, inode, size, mtime_ns = staging_identity
    if device == 0 or inode == 0 or actual.st_dev == 0 or actual.st_ino == 0:
        return False
    if device != actual.st_dev or inode != actual.st_ino:
        return False
    return actual.st_size == size and actual.st_mtime_ns == mtime_ns
"""
)

IGNORE_INODE_WHEN_DEVICE_IS_ZERO = _db_export_append(
    """
def _matches_staging(actual, staging_identity):
    if not stat.S_ISREG(actual.st_mode):
        return False
    device, inode, size, mtime_ns = staging_identity
    if device == 0 or actual.st_dev == 0:
        return actual.st_size == size and actual.st_mtime_ns == mtime_ns
    if device != actual.st_dev or inode != actual.st_ino:
        return False
    return actual.st_size == size and actual.st_mtime_ns == mtime_ns
"""
)

ZERO_IDENTIFIERS_IGNORE_SIZE_AND_MTIME = _db_export_append(
    """
def _matches_staging(actual, staging_identity):
    if not stat.S_ISREG(actual.st_mode):
        return False
    device, inode, size, mtime_ns = staging_identity
    if device == 0 or inode == 0 or actual.st_dev == 0 or actual.st_ino == 0:
        return True
    if device != actual.st_dev or inode != actual.st_ino:
        return False
    return actual.st_size == size and actual.st_mtime_ns == mtime_ns
"""
)

NO_RECURSION_CHAIN = _db_export_append(
    """
def _is_recursion_failure(exc):
    return isinstance(exc, RecursionError)
"""
)

PROBES: tuple[Probe, ...] = (
    Probe(
        "remove the guard",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_loadable_manifest_at_a_non_canonical_name[True]",
        append=NO_GUARD,
    ),
    Probe(
        "move the guard before the input guard",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_to_replace_an_input_manifest",
        replacements=(
            (
                "    if _same_path(output, loaded.path):\n"
                "        raise ValueError(EXPORT_MANIFEST)\n"
                "    identity = _guard_export_target(output)\n",
                "    identity = _guard_export_target(output)\n"
                "    if _same_path(output, loaded.path):\n"
                "        raise ValueError(EXPORT_MANIFEST)\n",
            ),
        ),
    ),
    Probe(
        "move the guard after the existence check",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_loadable_manifest_at_a_non_canonical_name[False]",
        replacements=(
            (
                "    identity = _guard_export_target(output)\n"
                "    if identity.existed and not force:\n"
                '        raise ValueError(f"{output} already exists; use --force to replace it")\n',
                "    if os.path.lexists(output) and not force:\n"
                '        raise ValueError(f"{output} already exists; use --force to replace it")\n'
                "    identity = _guard_export_target(output)\n",
            ),
        ),
    ),
    Probe(
        "drop O_NONBLOCK",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_fifo_without_hanging",
        replacements=(('        | getattr(os, "O_NONBLOCK", 0)\n', "        | 0\n"),),
        note="the mutant blocks on the FIFO, so the named test fails on its 30 second timeout",
    ),
    Probe(
        "drop the S_ISREG check",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_character_device[True]",
        replacements=(("        if not stat.S_ISREG(info.st_mode):\n", "        if False:\n"),),
    ),
    Probe(
        "map ENXIO to unreadable",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_unix_socket[True]",
        append=NO_SOCKET_FOLLOWUP,
    ),
    Probe(
        "treat a gone ENXIO entry as unreadable",
        "db_export.py",
        "tests/test_db_export.py::test_export_publishes_a_new_path_after_a_refused_socket_open[6]",
        replacements=(
            (
                "    except FileNotFoundError:\n"
                "        return TargetIdentity(existed=False)\n"
                "    except OSError:\n"
                "        raise ValueError(EXPORT_UNREADABLE) from None\n",
                "    except FileNotFoundError:\n"
                "        raise ValueError(EXPORT_UNREADABLE) from None\n"
                "    except OSError:\n"
                "        raise ValueError(EXPORT_UNREADABLE) from None\n",
            ),
        ),
    ),
    Probe(
        "route a regular socket replacement to row 5",
        "db_export.py",
        "tests/test_db_export.py::test_export_reports_a_socket_replaced_by_a_regular_file[True]",
        append=REGULAR_SOCKET_IS_TYPE,
    ),
    Probe(
        "route a regular socket replacement to absence",
        "db_export.py",
        "tests/test_db_export.py::test_export_reports_a_socket_replaced_by_a_regular_file[True]",
        append=REGULAR_SOCKET_IS_ABSENT,
    ),
    Probe(
        "classify a refused device open as not-regular",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_device_whose_open_is_refused[True]",
        replacements=(
            (
                "            return _classify_socket_followup(output)\n"
                "        raise ValueError(EXPORT_UNREADABLE) from None\n",
                "            return _classify_socket_followup(output)\n"
                "        raise ValueError(EXPORT_NOT_REGULAR) from None\n",
            ),
        ),
    ),
    Probe(
        "accept SQLite after a manifest parse",
        "db_export.py",
        "tests/test_db_export.py::test_export_reads_only_the_header_of_a_sqlite_cache",
        replacements=(
            ('        if bytes(data) == SQLITE_HEADER:\n            return False\n', "        if False:\n"),
        ),
    ),
    Probe(
        "read the header after the full file",
        "db_export.py",
        "tests/test_db_export.py::test_export_reads_only_the_header_of_a_sqlite_cache",
        append=HEADER_AFTER_FULL_READ,
    ),
    Probe(
        "move the header read outside the single try",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_failed_header_read[error0]",
        replacements=(
            (
                "    try:\n        data = bytearray()\n        _read_upto(fd, data, 16)\n",
                "    data = bytearray()\n    _read_upto(fd, data, 16)\n    try:\n",
            ),
        ),
    ),
    Probe(
        "stop the read loop at the first short read",
        "db_export.py",
        "tests/test_db_export.py::test_export_classifies_a_document_read_one_byte_at_a_time",
        append=STOP_AT_FIRST_SHORT_READ,
    ),
    Probe(
        "flip the over-cap branch to allow",
        "db_export.py",
        "tests/test_db_export.py::test_export_replaces_an_over_cap_non_object_prefix[True]",
        replacements=(
            ("        if info.st_size > MAX_AUTHORITY_BYTES:\n", "        if False:\n"),
        ),
        note="the fixture keeps 65 leading whitespace bytes so the 16+4096 prefix and cap+1 read differ",
    ),
    Probe(
        "treat all-whitespace as non-authority",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_an_over_cap_all_whitespace_file[True]",
        append=ALL_WHITESPACE_IS_NON_AUTHORITY,
    ),
    Probe(
        "remove the .bak grammar",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_backup_generation_name[runevidence.json.bak-True]",
        append=NO_BACKUP_GRAMMAR,
    ),
    Probe(
        "reuse the manifest backup pattern for rungraph.json",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_backup_generation_name[rungraph.json.bak-True]",
        append=REUSE_MANIFEST_BACKUP_RE,
    ),
    Probe(
        "make the fold conditional again",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_case_folded_canonical_name[True]",
        append=CONDITIONAL_FOLD,
        note="posixpath.normcase is an identity function, so the conditional fold never runs there",
    ),
    Probe(
        "move the name backstop before the type check",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_canonical_directory_before_the_name_backstop[True]",
        replacements=(
            (
                "        if not stat.S_ISREG(info.st_mode):\n"
                "            raise ValueError(EXPORT_NOT_REGULAR)\n"
                "        identity = TargetIdentity(\n",
                "        if _is_authority_name(output.name):\n"
                "            raise ValueError(EXPORT_AUTHORITY)\n"
                "        if not stat.S_ISREG(info.st_mode):\n"
                "            raise ValueError(EXPORT_NOT_REGULAR)\n"
                "        identity = TargetIdentity(\n",
            ),
        ),
    ),
    Probe(
        "route a canonical-name symlink to the content path",
        "db_export.py",
        "tests/test_db_export.py::test_windows_canonical_link_to_an_ordinary_cache[True]",
        replacements=(
            (
                '        if _is_authority_name(output.name):\n            raise ValueError(EXPORT_AUTHORITY)\n',
                "        if _is_authority_name(output.name) and not os.path.islink(output):\n"
                "            raise ValueError(EXPORT_AUTHORITY)\n",
            ),
        ),
        note="Windows-only: on POSIX O_NOFOLLOW refuses the link at the open before the name test",
        platform="nt",
    ),
    Probe(
        "reintroduce os.path.lexists for the no-force check",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_target_deleted_before_the_no_force_check",
        replacements=(
            ("    if identity.existed and not force:\n", "    if os.path.lexists(output) and not force:\n"),
        ),
    ),
    Probe(
        "skip the recheck",
        "db_export.py",
        "tests/test_db_export.py::test_export_reports_an_entry_present_at_the_first_recheck",
        append=NO_RECHECK,
    ),
    Probe(
        "route a first-recheck NotADirectoryError to row 12",
        "db_export.py",
        "tests/test_db_export.py::test_export_links_when_the_first_recheck_reports_not_a_directory",
        replacements=(
            (
                "        if not identity.existed:\n            return\n",
                "        if not identity.existed:\n"
                "            raise NoAbsenceClaim(EXPORT_UNPROVEN) from None\n",
            ),
        ),
    ),
    Probe(
        "trust a link return without the lstat",
        "db_export.py",
        "tests/test_db_export.py::test_publish_new_reports_a_returned_link_with_no_entry",
        append=TRUST_LINK_RETURN,
    ),
    Probe(
        "treat an existing-target lstat error as unchanged",
        "db_export.py",
        "tests/test_db_export.py::test_existing_target_recheck_error_is_unproven[0]",
        append=EXISTING_LSTAT_ERROR_IS_UNCHANGED,
    ),
    Probe(
        "accept an absent output after a returned replace as row 11",
        "db_export.py",
        "tests/test_db_export.py::test_publish_existing_reports_a_returned_replace_with_an_absent_output",
        append=ABSENT_AFTER_RETURNED_REPLACE_IS_ROW_11,
    ),
    Probe(
        "route a raised replace with an absent output to row 11",
        "db_export.py",
        "tests/test_db_export.py::test_publish_existing_reports_a_raised_replace_with_an_absent_output",
        append=RAISED_REPLACE_ABSENT_IS_ROW_11,
    ),
    Probe(
        "treat every link error with a different entry as row 8",
        "db_export.py",
        "tests/test_db_export.py::test_publish_new_reports_a_non_eexist_error_after_losing_the_entry",
        append=EVERY_LINK_ERROR_IS_APPEARED,
    ),
    Probe(
        "skip the second absence recheck",
        "db_export.py",
        "tests/test_db_export.py::test_publish_new_second_recheck_finds_a_different_entry[0]",
        append=SKIP_SECOND_RECHECK,
    ),
    Probe(
        "route a returned-link NotADirectoryError into the second recheck",
        "db_export.py",
        "tests/test_db_export.py::test_publish_new_returned_link_with_a_not_a_directory_check",
        replacements=(
            (
                "        if not raised:\n            raise NoAbsenceClaim(EXPORT_UNPROVEN) from None\n",
                "        if not raised:\n"
                "            _publish_new_fallback(staging, output, staging_identity, already_existed)\n"
                "            return\n",
            ),
        ),
    ),
    Probe(
        "let the second recheck's different entry fall through to replace",
        "db_export.py",
        "tests/test_db_export.py::test_publish_new_second_recheck_finds_a_different_entry[0]",
        append=SECOND_RECHECK_DIFFERENT_FALLS_THROUGH,
    ),
    Probe(
        "treat a second-recheck match after a raised link as row 12",
        "db_export.py",
        "tests/test_db_export.py::test_publish_new_second_recheck_match_after_a_raised_link[0]",
        append=SECOND_RECHECK_MATCH_IS_ROW_12,
    ),
    Probe(
        "read the target through os.read instead of the seam",
        "db_export.py",
        "tests/test_db_export.py::test_export_reads_only_the_header_of_a_sqlite_cache",
        replacements=(
            ("        chunk = _read(fd, limit - len(buffer))\n", "        chunk = os.read(fd, limit - len(buffer))\n"),
            (
                "        chunk = _read(fd, MAX_AUTHORITY_BYTES + 1 - len(buffer))\n",
                "        chunk = os.read(fd, MAX_AUTHORITY_BYTES + 1 - len(buffer))\n",
            ),
        ),
    ),
    Probe(
        "classify a wrapped RecursionError as not a document",
        "db_export.py",
        "tests/test_db_export.py::test_export_refuses_a_wrapped_recursion_error[cause]",
        append=NO_RECURSION_CHAIN,
    ),
    Probe(
        "skip the post-replace verification",
        "db_export.py",
        "tests/test_db_export.py::test_publish_existing_reports_a_returned_replace_with_an_absent_output",
        append=SKIP_POST_REPLACE_VERIFICATION,
    ),
    Probe(
        "treat a raised replace with a matching output as an error",
        "db_export.py",
        "tests/test_db_export.py::test_publish_existing_accepts_a_raise_after_the_rename",
        append=RAISED_MATCHING_REPLACE_IS_AN_ERROR,
    ),
    Probe(
        "use replace for a new path",
        "db_export.py",
        "tests/test_db_export.py::test_export_reports_an_entry_that_appears_after_the_recheck",
        append=REPLACE_A_NEW_PATH,
    ),
    Probe(
        "print the absence suffix after rows 8, 9 and 12",
        "cli.py",
        "tests/test_db_export.py::test_row_8_text_mode_prints_no_absence_claim",
        replacements=(
            (
                "        print(f\"ERROR: {message}\")\n",
                "        print(f\"ERROR: {message}\\nNothing was written.\")\n",
            ),
        ),
        note="the replacement targets the dedicated no-suffix branch only",
    ),
    Probe(
        "treat a zero device or inode as no match",
        "db_export.py",
        "tests/test_db_export.py::test_matches_staging_accepts_zero_identifiers_with_equal_size_and_mtime",
        append=WEAK_MATCH_REQUIRES_NONZERO,
    ),
    Probe(
        "ignore a differing nonzero inode when the device is zero",
        "db_export.py",
        "tests/test_db_export.py::test_matches_staging_rejects_a_differing_nonzero_inode_with_a_zero_device",
        append=IGNORE_INODE_WHEN_DEVICE_IS_ZERO,
    ),
    Probe(
        "accept a zero device or inode without comparing size and mtime",
        "db_export.py",
        "tests/test_db_export.py::test_matches_staging_rejects_a_size_or_mtime_difference",
        append=ZERO_IDENTIFIERS_IGNORE_SIZE_AND_MTIME,
    ),
    Probe(
        "change a refusal text",
        "db_export.py",
        "tests/test_db_export.py::test_the_new_refusal_texts_are_exact",
        replacements=(
            (
                'EXPORT_AUTHORITY = "db-export: refusing to replace an existing authority document."',
                'EXPORT_AUTHORITY = "db-export: refusing to replace an existing document."',
            ),
        ),
    ),
)


def _apply(probe: Probe, target: Path) -> None:
    source = target.read_text(encoding="utf-8")
    for old, new in probe.replacements:
        if source.count(old) != 1:
            raise SystemExit(
                f"{probe.name}: replacement target appears {source.count(old)} times in {target}"
            )
        source = source.replace(old, new)
    if probe.append:
        source += probe.append
    target.write_text(source, encoding="utf-8")


def _run(probe: Probe) -> bool:
    with tempfile.TemporaryDirectory(prefix="guard-probe-") as directory:
        root = Path(directory)
        package = root / "src" / "runevidence"
        shutil.copytree(PACKAGE, package)
        _apply(probe, package / probe.file)
        environment = dict(os.environ)
        environment["PYTHONPATH"] = os.pathsep.join((str(root / "src"), str(TENSORBOARD)))
        environment.pop("PYTEST_ADDOPTS", None)
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", probe.node],
            cwd=REPO,
            env=environment,
            capture_output=True,
            text=True,
            timeout=300,
        )
        return result.returncode != 0


def main() -> int:
    survived = []
    unverified = []
    for probe in PROBES:
        if probe.platform is not None and os.name != probe.platform:
            print(f"UNVERIFIED {probe.name}  ->  {probe.node}")
            print(f"         note: {probe.note}")
            unverified.append(probe.name)
            continue
        killed = _run(probe)
        status = "KILLED" if killed else "SURVIVED"
        print(f"{status:8} {probe.name}  ->  {probe.node}")
        if probe.note:
            print(f"         note: {probe.note}")
        if not killed:
            survived.append(probe.name)
    print()
    print(
        f"{len(PROBES) - len(survived) - len(unverified)}/{len(PROBES)} probes killed a named test"
        f" ({len(unverified)} unverified on this platform)"
    )
    for name in survived:
        print(f"SURVIVED: {name}")
    return 1 if survived else 0


if __name__ == "__main__":
    raise SystemExit(main())
