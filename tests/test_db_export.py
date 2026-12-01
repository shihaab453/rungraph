"""Derived SQLite export of a validated manifest."""

from __future__ import annotations

import errno
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from runevidence import db_export, models
from runevidence.cli import main
from runevidence.db_export import NoAbsenceClaim

MANIFEST = Path("examples/generic-experiment")
MANIFEST_BYTES = (MANIFEST / "runevidence.json").read_bytes()

IS_WINDOWS = os.name == "nt"
posix_only = pytest.mark.skipif(
    IS_WINDOWS, reason="POSIX-only filesystem entry: a device, FIFO or socket node"
)
windows_only = pytest.mark.skipif(
    not IS_WINDOWS,
    reason="Windows-only link semantics: O_NOFOLLOW is absent, so the guard follows the link",
)
not_root = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="a privileged user can read a mode-000 file",
)


def _manifest_document() -> dict:
    return json.loads(MANIFEST_BYTES)


def _workspace_document(**overrides) -> dict:
    document = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "A workspace",
        "members": [{"id": "member", "path": "member"}],
    }
    document.update(overrides)
    return document


def _write_json(path: Path, document: dict) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _run(output: Path, *, force: bool = False, root: Path = MANIFEST) -> int:
    argv = ["db-export", str(root), "--output", str(output)]
    if force:
        argv.append("--force")
    return main(argv)


def _no_staging(output: Path) -> None:
    try:
        leftovers = list(output.parent.glob(f".{output.name}.tmp-*"))
    except OSError:
        return
    assert not leftovers


def _refusal(
    capsys,
    output: Path,
    *,
    force: bool,
    text: str,
    suffix: bool,
    root: Path = MANIFEST,
) -> None:
    code = _run(output, force=force, root=root)
    lines = capsys.readouterr().out.splitlines()
    expected = [f"ERROR: {text}"]
    if suffix:
        expected.append("Nothing was written.")
    assert code == 2
    assert lines == expected
    _no_staging(output)


def _unchanged(path: Path, before: bytes) -> None:
    assert path.read_bytes() == before


def _stat(
    *,
    mode: int = stat.S_IFREG,
    device: int = 1,
    inode: int = 1,
    size: int = 0,
    mtime_ns: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        st_mode=mode,
        st_dev=device,
        st_ino=inode,
        st_size=size,
        st_mtime_ns=mtime_ns,
    )


def _identity_stat(identity: tuple[int, int, int, int]) -> SimpleNamespace:
    device, inode, size, mtime_ns = identity
    return _stat(device=device, inode=inode, size=size, mtime_ns=mtime_ns)


def _staging_file(tmp_path: Path, payload: bytes = b"cache-bytes") -> tuple[Path, tuple]:
    staging = tmp_path / ".output.sqlite.tmp-1"
    staging.write_bytes(payload)
    info = os.stat(staging)
    return staging, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _publish_output(tmp_path: Path, payload: bytes = b"old-bytes") -> Path:
    output = tmp_path / "output.sqlite"
    output.write_bytes(payload)
    return output


def _expect_unproven(callable_, *args) -> None:
    with pytest.raises(NoAbsenceClaim) as record:
        callable_(*args)
    assert str(record.value) == db_export.EXPORT_UNPROVEN


def _expect_appeared(callable_, *args) -> None:
    with pytest.raises(NoAbsenceClaim) as record:
        callable_(*args)
    assert str(record.value) == db_export.EXPORT_APPEARED


def _sequence_lstat(monkeypatch, plan: list) -> list:
    """Plan entries: an exception to raise, None to delegate, a stat, or a callable."""
    real = db_export._lstat
    calls: list[Path] = []

    def fake(path):
        calls.append(path)
        index = len(calls) - 1
        if index < len(plan):
            step = plan[index]
            if isinstance(step, BaseException):
                raise step
            if callable(step):
                return step(path)
            if step is not None:
                return step
        return real(path)

    monkeypatch.setattr(db_export, "_lstat", fake)
    return calls


def _after_first_lstat(monkeypatch, transform) -> list:
    real = db_export._lstat
    calls: list[Path] = []

    def fake(path):
        calls.append(path)
        info = real(path)
        if len(calls) == 1:
            return info
        return transform(info)

    monkeypatch.setattr(db_export, "_lstat", fake)
    return calls


def _patch_open(monkeypatch, target: Path, error: OSError, before=None) -> None:
    real_open = os.open
    target_name = os.fspath(target)

    def fake_open(path, flags, *args, **kwargs):
        try:
            same = os.fspath(path) == target_name
        except TypeError:
            same = False
        if same:
            if before is not None:
                before()
            raise error
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", fake_open)


def _patch_read_failure(monkeypatch, *, call: int, error: BaseException) -> list:
    real = db_export._read
    calls: list[int] = []

    def fake(fd, count):
        calls.append(count)
        if len(calls) == call:
            raise error
        return real(fd, count)

    monkeypatch.setattr(db_export, "_read", fake)
    return calls


def test_export_builds_query_tables_without_touching_the_manifest(tmp_path: Path, capsys):
    before = (MANIFEST / "runevidence.json").read_bytes()
    output = tmp_path / "export.sqlite"
    assert main(["db-export", str(MANIFEST), "--output", str(output), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["format"] == "runevidence-db-export-v1"
    assert data["counts"]["runs"] == 2
    assert (MANIFEST / "runevidence.json").read_bytes() == before

    import sqlite3

    connection = sqlite3.connect(output)
    try:
        assert connection.execute("select value from meta where key='schema_version'").fetchone()[0] == "0.1"
        assert connection.execute("select count(*) from runs").fetchone()[0] == 2
        assert connection.execute("select count(*) from artifacts").fetchone()[0] == 9
        assert connection.execute("select count(*) from evidence_refs").fetchone()[0] >= 2
    finally:
        connection.close()
    assert _private_dirs(tmp_path) == []


def test_export_refuses_to_replace_without_force(tmp_path: Path, capsys):
    output = tmp_path / "export.sqlite"
    output.write_bytes(b"keep")
    assert main(["db-export", str(MANIFEST), "--output", str(output)]) == 2
    assert output.read_bytes() == b"keep"
    assert main(["validate", str(MANIFEST)]) == 0


def test_export_refuses_to_replace_an_input_manifest(tmp_path: Path, capsys):
    root = tmp_path / "experiment"
    shutil.copytree(MANIFEST, root)
    manifest = root / "runevidence.json"
    before = manifest.read_bytes()
    assert main(["db-export", str(root), "--output", str(manifest), "--force"]) == 2
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "ERROR: db-export: refusing to write the cache over the input manifest.",
        "Nothing was written.",
    ]
    assert manifest.read_bytes() == before


def test_export_refuses_a_hard_link_to_the_input(tmp_path: Path, capsys):
    root = tmp_path / "experiment"
    shutil.copytree(MANIFEST, root)
    manifest = root / "runevidence.json"
    alias = tmp_path / "alias.sqlite"
    os.link(manifest, alias)
    assert main(["db-export", str(root), "--output", str(alias), "--force", "--json"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False
    assert data["error"] == "db-export: refusing to write the cache over the input manifest."
    assert os.stat(manifest).st_nlink == 2


@pytest.mark.parametrize("target", ("missing", "live", "loop"))
def test_export_refuses_a_symlink_output(tmp_path: Path, capsys, target):
    output = tmp_path / "cache.sqlite"
    if target == "missing":
        os.symlink(tmp_path / "absent.sqlite", output)
    elif target == "live":
        os.symlink(MANIFEST / "runevidence.json", output)
    else:
        os.symlink("cache.sqlite", output)
    assert main(["db-export", str(MANIFEST), "--output", str(output), "--force", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == (
        "db-export: refusing to write the cache to a symlink."
    )
    assert os.path.islink(output)
    assert not list(tmp_path.glob(".cache.sqlite*"))


def test_export_maps_a_write_failure_to_the_fixed_text(tmp_path: Path, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"not a directory")
    output = blocker / "cache.sqlite"
    assert main(["db-export", str(MANIFEST), "--output", str(output), "--force"]) == 2
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "ERROR: db-export: the cache could not be written.",
        "Nothing was written.",
    ]


# ---------------------------------------------------------------------------
# Refusal texts
# ---------------------------------------------------------------------------


def test_the_new_refusal_texts_are_exact():
    assert db_export.EXPORT_NOT_REGULAR == (
        "db-export: refusing to write the cache to a target that is not a regular file."
    )
    assert db_export.EXPORT_AUTHORITY == (
        "db-export: refusing to replace an existing authority document."
    )
    assert db_export.EXPORT_UNREADABLE == (
        "db-export: refusing to replace an output that cannot be read."
    )
    assert db_export.EXPORT_APPEARED == (
        "db-export: the output path appeared after the export started."
    )
    assert db_export.EXPORT_CHANGED == (
        "db-export: the output target changed before replacement; nothing was replaced."
    )
    assert db_export.EXPORT_UNPROVEN == (
        "db-export: could not confirm the cache was published; inspect the output."
    )


def test_no_absence_claim_is_a_value_error():
    assert issubclass(NoAbsenceClaim, ValueError)
    assert str(NoAbsenceClaim(db_export.EXPORT_UNPROVEN)) == db_export.EXPORT_UNPROVEN


# ---------------------------------------------------------------------------
# Content classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_loadable_manifest_at_a_non_canonical_name(
    tmp_path: Path, capsys, force
):
    output = tmp_path / "payload.json"
    output.write_bytes(MANIFEST_BYTES)
    before = output.read_bytes()
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)
    _unchanged(output, before)


@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_loadable_workspace_document(tmp_path: Path, capsys, force):
    output = _write_json(tmp_path / "other.document", _workspace_document())
    before = output.read_bytes()
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)
    _unchanged(output, before)


def test_export_refuses_legacy_non_finite_values_at_result_values(tmp_path: Path, capsys):
    document = _manifest_document()
    document["results"][0]["value"] = float("nan")
    document["results"][1]["value"] = float("inf")
    document["results"].append(
        {
            "id": "baseline-negative",
            "run_id": "run-baseline",
            "name": "negative_control",
            "value": float("-inf"),
            "metadata": {},
        }
    )
    output = tmp_path / "payload.json"
    output.write_text(json.dumps(document, allow_nan=True), encoding="utf-8")
    assert b"NaN" in output.read_bytes()
    assert b"Infinity" in output.read_bytes()
    assert b"-Infinity" in output.read_bytes()
    _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)


@pytest.mark.parametrize("force", (False, True))
def test_export_replaces_a_non_finite_value_outside_result_values(
    tmp_path: Path, capsys, force
):
    document = _manifest_document()
    document["project"]["metadata"] = {"scale": float("nan")}
    output = tmp_path / "payload.json"
    output.write_text(json.dumps(document, allow_nan=True), encoding="utf-8")
    if force:
        assert _run(output, force=True) == 0
        assert output.read_bytes().startswith(b"SQLite format 3\x00")
    else:
        _refusal(
            capsys,
            output,
            force=False,
            text=f"{output} already exists; use --force to replace it",
            suffix=True,
        )


@pytest.mark.parametrize(
    "name",
    (
        "runevidence.json.bak",
        "runevidence.json.bak.2",
        "rungraph.json.bak",
        "rungraph.json.bak.3",
    ),
)
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_backup_generation_name(tmp_path: Path, capsys, name, force):
    output = tmp_path / name
    output.write_bytes(b"damaged bytes, not a document")
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)
    assert output.read_bytes() == b"damaged bytes, not a document"


@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_hard_link_to_an_authority_document(tmp_path: Path, capsys, force):
    document = _write_json(tmp_path / "other.document", _workspace_document())
    output = tmp_path / "alias.sqlite"
    os.link(document, output)
    before = document.read_bytes()
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)
    assert os.stat(document).st_nlink == 2
    _unchanged(document, before)


def test_export_replaces_a_hard_link_to_a_corrupt_file(tmp_path: Path, capsys):
    document = tmp_path / "other.document"
    document.write_bytes(b"corrupt, not a document")
    output = tmp_path / "alias.sqlite"
    os.link(document, output)
    assert _run(output, force=True) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert document.read_bytes() == b"corrupt, not a document"
    assert os.stat(document).st_nlink == 1


@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_directory_target(tmp_path: Path, capsys, force):
    output = tmp_path / "cache.sqlite"
    output.mkdir()
    text = db_export.EXPORT_NOT_REGULAR if not IS_WINDOWS else db_export.EXPORT_UNREADABLE
    _refusal(capsys, output, force=force, text=text, suffix=True)
    assert output.is_dir()
    assert not list(output.iterdir())


@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_canonical_directory_before_the_name_backstop(
    tmp_path: Path, capsys, force
):
    output = tmp_path / "runevidence.json"
    output.mkdir()
    text = db_export.EXPORT_NOT_REGULAR if not IS_WINDOWS else db_export.EXPORT_UNREADABLE
    _refusal(capsys, output, force=force, text=text, suffix=True)
    assert output.is_dir()


@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_character_device(tmp_path: Path, capsys, force):
    master, slave = os.openpty()
    try:
        output = Path(os.ttyname(slave))
        _refusal(capsys, output, force=force, text=db_export.EXPORT_NOT_REGULAR, suffix=True)
        assert stat.S_ISCHR(os.stat(output).st_mode)
    finally:
        os.close(master)
        os.close(slave)


@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_device_whose_open_is_refused(
    tmp_path: Path, capsys, monkeypatch, force
):
    output = _publish_output(tmp_path, b"device")
    _patch_open(monkeypatch, output, PermissionError(errno.EACCES, "refused"))

    def never(*args, **kwargs):
        raise AssertionError("the open was refused, so nothing else may run")

    monkeypatch.setattr(db_export, "_is_authority_name", never)
    monkeypatch.setattr(db_export, "_classify_authority", never)
    _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)
    assert output.read_bytes() == b"device"


@posix_only
def test_export_refuses_a_fifo_without_hanging(tmp_path: Path):
    output = tmp_path / "pipe"
    os.mkfifo(output)
    script = (
        "import sys\n"
        "from runevidence.cli import main\n"
        "code = main(['db-export', sys.argv[1], '--output', sys.argv[2], '--json'])\n"
        "print('EXIT', code)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script, str(MANIFEST.resolve()), str(output)],
        capture_output=True,
        text=True,
        timeout=30,
        env=dict(os.environ),
    )
    assert "EXIT 2" in result.stdout, result.stderr
    assert db_export.EXPORT_NOT_REGULAR in result.stdout
    assert stat.S_ISFIFO(os.stat(output).st_mode)


@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_unix_socket(tmp_path: Path, short_socket_dir: Path, capsys, force):
    output = short_socket_dir / "cache.socket"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(output))
    try:
        _refusal(capsys, output, force=force, text=db_export.EXPORT_NOT_REGULAR, suffix=True)
    finally:
        listener.close()


@posix_only
@pytest.mark.parametrize("error_number", (errno.ENXIO, errno.EOPNOTSUPP))
def test_export_publishes_a_new_path_after_a_refused_socket_open(
    tmp_path: Path, capsys, monkeypatch, error_number
):
    output = tmp_path / "cache.sqlite"
    _patch_open(monkeypatch, output, OSError(error_number, "refused"))
    assert _run(output, force=False) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")


@posix_only
def test_export_reports_an_entry_that_appears_at_the_recheck_after_a_refused_open(
    tmp_path: Path, capsys, monkeypatch
):
    output = tmp_path / "cache.sqlite"
    _patch_open(monkeypatch, output, OSError(errno.ENXIO, "refused"))
    real = db_export._lstat
    calls: list[int] = []

    def fake(path):
        calls.append(1)
        if len(calls) == 1:
            raise FileNotFoundError(errno.ENOENT, "gone")
        output.write_bytes(b"entered")
        return real(path)

    monkeypatch.setattr(db_export, "_lstat", fake)
    monkeypatch.setattr(db_export, "_link", lambda *args: pytest.fail("link must not run"))
    _refusal(capsys, output, force=False, text=db_export.EXPORT_APPEARED, suffix=False)
    assert output.read_bytes() == b"entered"


@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_reports_a_socket_replaced_by_a_regular_file(
    tmp_path: Path, short_socket_dir: Path, capsys, monkeypatch, force
):
    output = short_socket_dir / "cache.socket"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(output))
    stamp = 1_700_000_000_000_000_000

    def replace_entry():
        output.unlink()
        output.write_bytes(b"replacement")
        os.utime(output, ns=(stamp, stamp))

    _patch_open(monkeypatch, output, OSError(errno.ENXIO, "refused"), before=replace_entry)
    try:
        _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)
    finally:
        listener.close()
    assert output.read_bytes() == b"replacement"
    assert os.stat(output).st_mtime_ns == stamp


@posix_only
@pytest.mark.parametrize("error_number", (errno.EACCES, errno.EIO))
@pytest.mark.parametrize("force", (False, True))
def test_export_reports_a_failed_socket_followup(
    tmp_path: Path, short_socket_dir: Path, capsys, monkeypatch, error_number, force
):
    output = short_socket_dir / "cache.socket"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(output))
    _patch_open(monkeypatch, output, OSError(errno.ENXIO, "refused"))
    _patch_lstat = OSError(error_number, "follow-up failed")
    monkeypatch.setattr(db_export, "_lstat", lambda path: (_ for _ in ()).throw(_patch_lstat))
    try:
        _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)
    finally:
        listener.close()


# ---------------------------------------------------------------------------
# The size cap and the prefix rule
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_an_over_cap_all_whitespace_file(
    tmp_path: Path, capsys, monkeypatch, force
):
    output = tmp_path / "payload.json"
    output.write_bytes(b" " * 200)
    monkeypatch.setattr(db_export, "MAX_AUTHORITY_BYTES", 64)
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)


@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_an_over_cap_object_prefix(
    tmp_path: Path, capsys, monkeypatch, force
):
    output = tmp_path / "payload.json"
    output.write_bytes(b"{" + b" " * 199)
    monkeypatch.setattr(db_export, "MAX_AUTHORITY_BYTES", 64)
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)


@pytest.mark.parametrize("force", (False, True))
def test_export_replaces_an_over_cap_non_object_prefix(
    tmp_path: Path, capsys, monkeypatch, force
):
    output = tmp_path / "payload.json"
    output.write_bytes(b" " * 100 + b"[" + b" " * 99)
    monkeypatch.setattr(db_export, "MAX_AUTHORITY_BYTES", 64)
    if force:
        assert _run(output, force=True) == 0
        capsys.readouterr()
        assert output.read_bytes().startswith(b"SQLite format 3\x00")
    else:
        _refusal(
            capsys,
            output,
            force=False,
            text=f"{output} already exists; use --force to replace it",
            suffix=True,
        )


def test_export_replaces_a_non_canonical_cache_on_re_export(tmp_path: Path, capsys):
    output = tmp_path / "cache.sqlite"
    assert _run(output) == 0
    capsys.readouterr()
    first = output.read_bytes()
    assert first.startswith(b"SQLite format 3\x00")
    assert _run(output) == 2
    lines = capsys.readouterr().out.splitlines()
    assert lines == [f"ERROR: {output} already exists; use --force to replace it", "Nothing was written."]
    assert _run(output, force=True) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")


def test_export_reads_only_the_header_of_a_sqlite_cache(tmp_path: Path, monkeypatch):
    output = tmp_path / "cache.sqlite"
    output.write_bytes(b"SQLite format 3\x00" + b"\x00" * 100)
    real = db_export._read
    calls: list[int] = []

    def spy(fd, count):
        calls.append(count)
        return real(fd, count)

    monkeypatch.setattr(db_export, "_read", spy)
    monkeypatch.setattr(
        db_export,
        "parse_manifest_source",
        lambda *args: pytest.fail("the header decides before any parse"),
    )
    assert _run(output, force=True) == 0
    assert calls == [16]


def test_export_classifies_a_document_read_one_byte_at_a_time(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "payload.json"
    output.write_bytes(MANIFEST_BYTES)
    real = db_export._read

    def one_byte(fd, count):
        return real(fd, 1)

    monkeypatch.setattr(db_export, "_read", one_byte)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)


@pytest.mark.parametrize(
    "error",
    (OSError(errno.EIO, "read failed"), MemoryError()),
)
def test_export_refuses_a_failed_header_read(tmp_path: Path, capsys, monkeypatch, error):
    output = tmp_path / "payload.json"
    output.write_bytes(MANIFEST_BYTES)
    _patch_read_failure(monkeypatch, call=1, error=error)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)


@pytest.mark.parametrize(
    "error",
    (OSError(errno.EIO, "read failed"), MemoryError()),
)
def test_export_refuses_a_failed_prefix_read(tmp_path: Path, capsys, monkeypatch, error):
    output = tmp_path / "payload.json"
    output.write_bytes(b"{" + b" " * 199)
    monkeypatch.setattr(db_export, "MAX_AUTHORITY_BYTES", 64)
    _patch_read_failure(monkeypatch, call=2, error=error)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)


def test_export_refuses_a_memory_error_in_the_read_loop(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "payload.json"
    output.write_bytes(MANIFEST_BYTES)
    _patch_read_failure(monkeypatch, call=2, error=MemoryError())
    _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)


def test_export_refuses_a_memory_error_in_the_reader(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "payload.json"
    output.write_bytes(MANIFEST_BYTES)

    def reader(*args):
        raise MemoryError()

    monkeypatch.setattr(db_export, "parse_manifest_source", reader)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)


def test_export_refuses_a_memory_error_in_the_workspace_decode(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "other.document"
    output.write_bytes(b'{"format": "rungraph-workspace"}')

    def decode(*args, **kwargs):
        raise MemoryError()

    monkeypatch.setattr(db_export, "_no_duplicate_keys", decode)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)


def test_export_refuses_a_direct_recursion_error(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "other.document"
    output.write_bytes(b'{"format": "rungraph-workspace"}')

    def decode(*args, **kwargs):
        raise RecursionError("too deep")

    monkeypatch.setattr(db_export, "_no_duplicate_keys", decode)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)


@pytest.mark.parametrize("link", ("cause", "context"))
def test_export_refuses_a_wrapped_recursion_error(tmp_path: Path, capsys, monkeypatch, link):
    output = tmp_path / "payload.json"
    output.write_bytes(MANIFEST_BYTES)

    def reader(*args):
        if link == "cause":
            try:
                raise RecursionError("too deep")
            except RecursionError as exc:
                raise db_export.ManifestLoadError([]) from exc
        try:
            raise RecursionError("too deep")
        except RecursionError:
            raise db_export.ManifestLoadError([])

    monkeypatch.setattr(db_export, "parse_manifest_source", reader)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)


def test_export_classifies_a_near_limit_document_by_the_real_reader(tmp_path: Path, capsys):
    output = tmp_path / "payload.json"
    payload = b'{"a":' * 20000 + b"1" + b"}" * 20000
    output.write_bytes(payload)
    # A parser that accepts this nesting makes the bytes an invalid non-document,
    # which is replaceable under --force. An actual RecursionError is authority.
    try:
        json.loads(payload)
    except RecursionError:
        _refusal(capsys, output, force=True, text=db_export.EXPORT_AUTHORITY, suffix=True)
    else:
        code = _run(output, force=True)
        capsys.readouterr()
        assert code == 0
        assert output.read_bytes()[:16] == b"SQLite format 3\x00"
        _no_staging(output)


# ---------------------------------------------------------------------------
# Names, types and parent paths
# ---------------------------------------------------------------------------


@not_root
@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_an_unreadable_target(tmp_path: Path, capsys, force):
    output = _publish_output(tmp_path, b"secret")
    output.chmod(0o000)
    try:
        _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)
    finally:
        output.chmod(0o600)
    assert output.read_bytes() == b"secret"


@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_symlink_loop_in_a_parent(tmp_path: Path, capsys, force):
    loop = tmp_path / "loop"
    os.symlink("loop", loop)
    output = loop / "payload.json"
    _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)
    assert os.path.islink(loop)


@pytest.mark.parametrize("force", (False, True))
def test_export_reports_a_parent_that_is_a_file_as_the_write_failure(tmp_path: Path, capsys, force):
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"not a directory")
    output = blocker / "cache.sqlite"
    _refusal(capsys, output, force=force, text=db_export.EXPORT_WRITE_FAILED, suffix=True)
    assert blocker.read_bytes() == b"not a directory"


@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_parent_name_that_is_too_long(tmp_path: Path, capsys, force):
    parent = tmp_path / ("x" * 300)
    output = parent / "cache.sqlite"
    _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)
    with pytest.raises(OSError):
        os.lstat(parent)


@not_root
@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_parent_without_search_permission(tmp_path: Path, capsys, force):
    parent = tmp_path / "closed"
    parent.mkdir()
    parent.chmod(0o000)
    output = parent / "cache.sqlite"
    try:
        _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)
    finally:
        parent.chmod(0o700)
    assert list(parent.iterdir()) == []


@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_case_folded_canonical_name(tmp_path: Path, capsys, force):
    output = tmp_path / "RUNEVIDENCE.JSON"
    output.write_bytes(b"damaged")
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)
    assert output.read_bytes() == b"damaged"


@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_canonical_name_with_a_trailing_dot(tmp_path: Path, capsys, force):
    output = tmp_path / "runevidence.json."
    output.write_bytes(b"damaged")
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)
    assert output.read_bytes() == b"damaged"


@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_sqlite_cache_at_a_canonical_name(tmp_path: Path, capsys, force):
    output = tmp_path / "rungraph.json"
    output.write_bytes(b"SQLite format 3\x00" + b"\x00" * 40)
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)


def test_export_replaces_a_future_schema_manifest_with_an_unknown_field(tmp_path: Path, capsys):
    document = _manifest_document()
    document["schema_version"] = "0.12"
    document["unknown_field"] = True
    output = _write_json(tmp_path / "payload.json", document)
    assert _run(output, force=True) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")


def test_export_replaces_a_future_schema_manifest_without_unknown_fields(tmp_path: Path, capsys):
    document = _manifest_document()
    document["schema_version"] = "0.12"
    output = _write_json(tmp_path / "payload.json", document)
    assert _run(output, force=True) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")


# ---------------------------------------------------------------------------
# Pre-publish recheck
# ---------------------------------------------------------------------------


def test_export_creates_a_missing_parent_without_classifying(tmp_path: Path, monkeypatch):
    output = tmp_path / "missing" / "cache.sqlite"
    monkeypatch.setattr(
        db_export,
        "_classify_authority",
        lambda *args: pytest.fail("a missing path has nothing to classify"),
    )
    assert _run(output) == 0
    assert output.read_bytes().startswith(b"SQLite format 3\x00")


def test_export_reports_an_identity_change_at_the_recheck(tmp_path: Path, capsys, monkeypatch):
    output = _publish_output(tmp_path, b"target-bytes")
    real = db_export._recheck_target

    def recheck(path, identity):
        path.write_bytes(b"edited while exporting")
        real(path, identity)

    monkeypatch.setattr(db_export, "_recheck_target", recheck)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_CHANGED, suffix=False)
    assert output.read_bytes() == b"edited while exporting"


def test_export_reports_a_target_deleted_before_the_recheck(tmp_path: Path, capsys, monkeypatch):
    output = _publish_output(tmp_path, b"target-bytes")
    monkeypatch.setattr(
        db_export,
        "_lstat",
        lambda path: (_ for _ in ()).throw(FileNotFoundError(errno.ENOENT, "gone")),
    )
    _refusal(capsys, output, force=True, text=db_export.EXPORT_CHANGED, suffix=False)
    assert output.read_bytes() == b"target-bytes"


@posix_only
def test_export_refuses_a_target_deleted_before_the_no_force_check(tmp_path: Path, capsys, monkeypatch):
    output = _publish_output(tmp_path, b"target-bytes")
    real = db_export._classify_authority

    def classify(fd, path, info):
        path.unlink()
        return real(fd, path, info)

    monkeypatch.setattr(db_export, "_classify_authority", classify)
    assert _run(output, force=False) == 2
    lines = capsys.readouterr().out.splitlines()
    assert lines == [f"ERROR: {output} already exists; use --force to replace it", "Nothing was written."]
    assert not output.exists()


def test_export_reports_an_entry_that_appears_after_the_recheck(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    real_link = db_export._link
    links: list[int] = []

    def link(staging, target):
        links.append(1)
        real_link(staging, target)

    def appear():
        output.write_bytes(b"appeared")

    monkeypatch.setattr(db_export, "_link", link)
    monkeypatch.setattr(db_export, "_before_publish_new", appear)
    _refusal(capsys, output, force=False, text=db_export.EXPORT_APPEARED, suffix=False)
    assert links == [1]
    assert output.read_bytes() == b"appeared"


def test_export_reports_an_entry_present_at_the_first_recheck(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    real = db_export._lstat

    def fake(path):
        output.write_bytes(b"entered")
        return real(path)

    monkeypatch.setattr(db_export, "_lstat", fake)
    monkeypatch.setattr(db_export, "_link", lambda *args: pytest.fail("link must not run"))
    _refusal(capsys, output, force=False, text=db_export.EXPORT_APPEARED, suffix=False)
    assert output.read_bytes() == b"entered"


def test_export_links_when_the_first_recheck_reports_not_a_directory(
    tmp_path: Path, capsys, monkeypatch
):
    output = tmp_path / "parent" / "cache.sqlite"
    output.parent.mkdir()
    calls = _sequence_lstat(
        monkeypatch, [NotADirectoryError(errno.ENOTDIR, "parent changed")]
    )
    real_link = db_export._link
    links: list[int] = []

    def link(staging, target):
        links.append(1)
        real_link(staging, target)

    monkeypatch.setattr(db_export, "_link", link)
    monkeypatch.setattr(db_export, "_replace", lambda *args: pytest.fail("replace must not run"))
    assert _run(output, force=False) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert links == [1]
    assert len(calls) >= 2


def test_export_never_publishes_a_symlink_to_staging(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"

    def hook():
        staging = output.with_name(f".{output.name}.tmp-{os.getpid()}")
        os.symlink(staging, output)

    monkeypatch.setattr(db_export, "_before_publish_new", hook)
    _refusal(capsys, output, force=False, text=db_export.EXPORT_APPEARED, suffix=False)
    assert os.path.islink(output)


def test_export_reports_a_symlink_that_replaces_a_published_link(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    real_link = db_export._link

    def link(staging, target):
        real_link(staging, target)
        output.unlink()
        os.symlink(staging, output)

    monkeypatch.setattr(db_export, "_link", link)
    _refusal(capsys, output, force=False, text=db_export.EXPORT_UNPROVEN, suffix=False)
    assert os.path.islink(output)


@pytest.mark.parametrize("force", (False, True))
def test_export_reports_a_symlink_that_replaces_an_existing_target(
    tmp_path: Path, capsys, monkeypatch, force
):
    output = _publish_output(tmp_path, b"target-bytes")
    real = db_export._guard_export_target

    def guard(path):
        identity = real(path)
        path.unlink()
        os.symlink(tmp_path / "elsewhere", path)
        return identity

    monkeypatch.setattr(db_export, "_guard_export_target", guard)
    if force:
        _refusal(capsys, output, force=True, text=db_export.EXPORT_CHANGED, suffix=False)
    else:
        _refusal(
            capsys,
            output,
            force=False,
            text=f"{output} already exists; use --force to replace it",
            suffix=True,
        )
    assert os.path.islink(output)


@posix_only
@pytest.mark.parametrize("force", (False, True))
def test_export_refuses_a_symlink_created_between_islink_and_open(
    tmp_path: Path, capsys, monkeypatch, force
):
    document = _write_json(tmp_path / "other.document", _workspace_document())
    before = document.read_bytes()
    output = tmp_path / "cache.sqlite"
    real_islink = os.path.islink
    made: list[int] = []

    def islink(path):
        try:
            same = os.fspath(path) == os.fspath(output)
        except TypeError:
            same = False
        if same and not made:
            made.append(1)
            os.symlink(document, output)
            return False
        return real_islink(path)

    monkeypatch.setattr(os.path, "islink", islink)
    _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)
    assert os.path.islink(output)
    _unchanged(document, before)


# ---------------------------------------------------------------------------
# Windows-only link semantics
# ---------------------------------------------------------------------------


def _patch_link_between_islink_and_open(monkeypatch, output: Path, target: Path) -> None:
    real_islink = os.path.islink
    made: list[int] = []

    def islink(path):
        try:
            same = os.fspath(path) == os.fspath(output)
        except TypeError:
            same = False
        if same and not made:
            made.append(1)
            os.symlink(target, output, target_is_directory=target.is_dir())
            return False
        return real_islink(path)

    monkeypatch.setattr(os.path, "islink", islink)


@windows_only
@pytest.mark.parametrize("force", (False, True))
def test_windows_dangling_link_between_islink_and_open(tmp_path: Path, capsys, monkeypatch, force):
    output = tmp_path / "cache.sqlite"
    _patch_link_between_islink_and_open(monkeypatch, output, tmp_path / "absent.json")
    _refusal(capsys, output, force=force, text=db_export.EXPORT_APPEARED, suffix=False)


@windows_only
@pytest.mark.parametrize("force", (False, True))
def test_windows_link_to_a_directory_between_islink_and_open(
    tmp_path: Path, capsys, monkeypatch, force
):
    directory = tmp_path / "folder"
    directory.mkdir()
    output = tmp_path / "cache.sqlite"
    _patch_link_between_islink_and_open(monkeypatch, output, directory)
    _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)


@windows_only
@pytest.mark.parametrize("force", (False, True))
def test_windows_link_to_an_authority_document_at_a_non_canonical_name(
    tmp_path: Path, capsys, monkeypatch, force
):
    document = _write_json(tmp_path / "other.document", _workspace_document())
    before = document.read_bytes()
    output = tmp_path / "cache.sqlite"
    _patch_link_between_islink_and_open(monkeypatch, output, document)
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)
    _unchanged(document, before)


@windows_only
@pytest.mark.parametrize("force", (False, True))
def test_windows_canonical_link_to_an_ordinary_cache(tmp_path: Path, capsys, monkeypatch, force):
    cache = tmp_path / "elsewhere.sqlite"
    cache.write_bytes(b"SQLite format 3\x00" + b"\x00" * 40)
    output = tmp_path / "runevidence.json"
    _patch_link_between_islink_and_open(monkeypatch, output, cache)
    _refusal(capsys, output, force=force, text=db_export.EXPORT_AUTHORITY, suffix=True)
    assert cache.read_bytes() == b"SQLite format 3\x00" + b"\x00" * 40


@windows_only
def test_windows_link_to_a_non_authority_file_without_force(tmp_path: Path, capsys, monkeypatch):
    target = tmp_path / "target.bin"
    target.write_bytes(b"ordinary")
    output = tmp_path / "cache.sqlite"
    _patch_link_between_islink_and_open(monkeypatch, output, target)
    _refusal(
        capsys,
        output,
        force=False,
        text=f"{output} already exists; use --force to replace it",
        suffix=True,
    )
    assert target.read_bytes() == b"ordinary"


@windows_only
def test_windows_link_to_a_non_authority_file_with_force(tmp_path: Path, capsys, monkeypatch):
    target = tmp_path / "target.bin"
    target.write_bytes(b"ordinary")
    output = tmp_path / "cache.sqlite"
    _patch_link_between_islink_and_open(monkeypatch, output, target)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_CHANGED, suffix=False)


@windows_only
@pytest.mark.parametrize("force", (False, True))
def test_windows_canonical_dangling_link(tmp_path: Path, capsys, monkeypatch, force):
    output = tmp_path / "runevidence.json"
    _patch_link_between_islink_and_open(monkeypatch, output, tmp_path / "absent.json")
    _refusal(capsys, output, force=force, text=db_export.EXPORT_APPEARED, suffix=False)


@windows_only
@pytest.mark.parametrize("force", (False, True))
def test_windows_canonical_link_to_a_directory(tmp_path: Path, capsys, monkeypatch, force):
    directory = tmp_path / "folder"
    directory.mkdir()
    output = tmp_path / "runevidence.json"
    _patch_link_between_islink_and_open(monkeypatch, output, directory)
    _refusal(capsys, output, force=force, text=db_export.EXPORT_UNREADABLE, suffix=True)


# ---------------------------------------------------------------------------
# Publish: the shared match rule
# ---------------------------------------------------------------------------


def test_matches_staging_accepts_zero_identifiers_with_equal_size_and_mtime():
    actual = _stat(device=0, inode=0, size=10, mtime_ns=20)
    assert db_export._matches_staging(actual, (0, 0, 10, 20))


def test_matches_staging_rejects_a_differing_nonzero_inode_with_a_zero_device():
    actual = _stat(device=0, inode=202, size=10, mtime_ns=20)
    assert not db_export._matches_staging(actual, (0, 101, 10, 20))


def test_matches_staging_rejects_a_differing_nonzero_device():
    actual = _stat(device=7, inode=101, size=10, mtime_ns=20)
    assert not db_export._matches_staging(actual, (6, 101, 10, 20))


def test_matches_staging_rejects_a_non_regular_entry():
    actual = _stat(mode=stat.S_IFLNK, device=6, inode=101, size=10, mtime_ns=20)
    assert not db_export._matches_staging(actual, (6, 101, 10, 20))


def test_matches_staging_rejects_a_size_or_mtime_difference():
    assert not db_export._matches_staging(
        _stat(device=0, inode=0, size=11, mtime_ns=20), (0, 0, 10, 20)
    )
    assert not db_export._matches_staging(
        _stat(device=0, inode=0, size=10, mtime_ns=21), (0, 0, 10, 20)
    )


def test_is_authority_name_agrees_with_the_manifest_name_helpers():
    for name in ("runevidence.json", "runevidence.json.bak", "runevidence.json.bak.2", "runevidence.json.bak.10"):
        assert db_export._is_authority_name(name), name
        assert models.is_own_file(name), name
    assert models.backup_generation("runevidence.json") is None
    assert models.backup_generation("runevidence.json.bak") == 1
    assert not db_export._is_authority_name("runevidence.json.bak.0")
    assert not db_export._is_authority_name("runevidence.json.bak.01")


def test_is_authority_name_covers_the_workspace_names():
    for name in ("rungraph.json", "rungraph.json.bak", "rungraph.json.bak.3"):
        assert db_export._is_authority_name(name), name
    assert models._BACKUP_RE.match("rungraph.json.bak") is None
    assert db_export._is_authority_name("RUNGRAPH.JSON.BAK")
    assert not db_export._is_authority_name("rungraph.json.bak.0")


# ---------------------------------------------------------------------------
# Publish: verify an existing-target replace from the disk
# ---------------------------------------------------------------------------


def test_publish_existing_confirms_a_matching_replace(tmp_path: Path):
    staging, identity = _staging_file(tmp_path)
    output = _publish_output(tmp_path)
    db_export._publish_existing(staging, output, identity)
    assert output.read_bytes() == b"cache-bytes"


def test_publish_existing_accepts_a_raise_after_the_rename(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = _publish_output(tmp_path)
    real = db_export._replace

    def replace(staging_path, output_path):
        real(staging_path, output_path)
        raise OSError(errno.EIO, "the rename took effect")

    monkeypatch.setattr(db_export, "_replace", replace)
    db_export._publish_existing(staging, output, identity)
    assert output.read_bytes() == b"cache-bytes"


def test_publish_existing_reports_a_returned_replace_with_an_absent_output(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(db_export, "_replace", lambda *args: None)
    _expect_unproven(db_export._publish_existing, staging, output, identity)


def test_publish_existing_reports_a_returned_replace_with_a_different_inode(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = _publish_output(tmp_path)
    real_mtime = identity[3]

    def replace(staging_path, output_path):
        output_path.write_bytes(b"cache-bytes")
        os.utime(output_path, ns=(real_mtime, real_mtime))

    monkeypatch.setattr(db_export, "_replace", replace)
    _expect_unproven(db_export._publish_existing, staging, output, identity)


def test_publish_existing_reports_a_returned_replace_with_a_symlink(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = _publish_output(tmp_path)

    def replace(staging_path, output_path):
        output_path.unlink()
        os.symlink(staging_path, output_path)

    monkeypatch.setattr(db_export, "_replace", replace)
    _expect_unproven(db_export._publish_existing, staging, output, identity)


def test_publish_existing_reports_a_failed_post_replace_lstat(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = _publish_output(tmp_path)
    monkeypatch.setattr(
        db_export, "_lstat", lambda path: (_ for _ in ()).throw(OSError(errno.EIO, "gone"))
    )
    _expect_unproven(db_export._publish_existing, staging, output, identity)


def test_publish_existing_reports_a_raised_replace_with_an_absent_output(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export, "_replace", lambda *args: (_ for _ in ()).throw(OSError(errno.EIO, "raised"))
    )
    _expect_unproven(db_export._publish_existing, staging, output, identity)


def test_publish_existing_reports_a_raised_replace_with_a_different_output(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = _publish_output(tmp_path)
    monkeypatch.setattr(
        db_export, "_replace", lambda *args: (_ for _ in ()).throw(OSError(errno.EIO, "raised"))
    )
    _expect_unproven(db_export._publish_existing, staging, output, identity)


def test_publish_existing_reports_a_raised_replace_with_a_failed_lstat(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = _publish_output(tmp_path)
    monkeypatch.setattr(
        db_export, "_replace", lambda *args: (_ for _ in ()).throw(OSError(errno.EIO, "raised"))
    )
    monkeypatch.setattr(
        db_export, "_lstat", lambda path: (_ for _ in ()).throw(OSError(errno.EIO, "gone"))
    )
    _expect_unproven(db_export._publish_existing, staging, output, identity)


# ---------------------------------------------------------------------------
# Publish: link a new path and confirm from the disk
# ---------------------------------------------------------------------------


def _new_identity() -> db_export.TargetIdentity:
    return db_export.TargetIdentity(existed=False)


def test_publish_new_links_and_confirms(tmp_path: Path):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    db_export._publish_new(staging, output, identity, _new_identity())
    assert output.read_bytes() == b"cache-bytes"


def test_publish_new_reports_a_returned_link_with_no_entry(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(db_export, "_link", lambda *args: None)
    calls = _sequence_lstat(monkeypatch, [])
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())
    assert len(calls) == 2


def test_publish_new_reports_a_returned_link_with_a_different_inode(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"

    def link(staging_path, output_path):
        output_path.write_bytes(b"cache-bytes")
        os.utime(output_path, ns=(identity[3], identity[3]))

    monkeypatch.setattr(db_export, "_link", link)
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())


def test_publish_new_reports_a_returned_link_with_an_unrelated_entry(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(db_export, "_link", lambda a, b: b.write_bytes(b"other"))
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())


def test_publish_new_reports_a_returned_link_with_a_symlink(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(db_export, "_link", lambda a, b: os.symlink(a, b))
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())


def test_publish_new_reports_a_failed_post_link_lstat(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    calls = _sequence_lstat(monkeypatch, [None, OSError(errno.EIO, "gone")])
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())
    assert len(calls) == 2
    assert output.read_bytes() == b"cache-bytes"


@pytest.mark.parametrize("error_class", (FileExistsError, OSError))
def test_publish_new_confirms_a_link_that_created_then_raised(
    tmp_path: Path, monkeypatch, error_class
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    real_link = db_export._link

    def link(staging_path, output_path):
        real_link(staging_path, output_path)
        number = errno.EEXIST if error_class is FileExistsError else errno.EIO
        raise error_class(number, "raised after creating")

    monkeypatch.setattr(db_export, "_link", link)
    db_export._publish_new(staging, output, identity, _new_identity())
    assert output.read_bytes() == b"cache-bytes"


@pytest.mark.parametrize(
    "error_number",
    (errno.EPERM, errno.EXDEV, errno.EACCES, errno.EMLINK, errno.ENOSYS, errno.EEXIST),
)
def test_publish_new_falls_back_to_replace_for_every_link_error(
    tmp_path: Path, monkeypatch, error_number
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"

    def link(staging_path, output_path):
        raise OSError(error_number, "link refused")

    monkeypatch.setattr(db_export, "_link", link)
    db_export._publish_new(staging, output, identity, _new_identity())
    assert output.read_bytes() == b"cache-bytes"


def test_publish_new_reports_an_eexist_entry_with_a_different_inode(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"

    def link(staging_path, output_path):
        output_path.write_bytes(b"cache-bytes")
        os.utime(output_path, ns=(identity[3], identity[3]))
        raise FileExistsError(errno.EEXIST, "exists")

    monkeypatch.setattr(db_export, "_link", link)
    _expect_appeared(db_export._publish_new, staging, output, identity, _new_identity())


def test_publish_new_reports_an_eexist_entry_that_is_a_symlink(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"

    def link(staging_path, output_path):
        os.symlink(staging_path, output_path)
        raise FileExistsError(errno.EEXIST, "exists")

    monkeypatch.setattr(db_export, "_link", link)
    _expect_appeared(db_export._publish_new, staging, output, identity, _new_identity())


def test_publish_new_reports_a_non_eexist_error_after_losing_the_entry(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    real = db_export._lstat
    calls: list[int] = []

    def link(staging_path, output_path):
        output_path.write_bytes(b"cache-bytes")
        raise OSError(errno.EIO, "raised after creating")

    def lstat(path):
        calls.append(1)
        if len(calls) == 2:
            path.unlink()
            path.write_bytes(b"a third writer was here")
        return real(path)

    monkeypatch.setattr(db_export, "_link", link)
    monkeypatch.setattr(db_export, "_lstat", lstat)
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())


@pytest.mark.parametrize(
    ("error_class", "number", "expected"),
    (
        (OSError, errno.EIO, db_export.EXPORT_UNPROVEN),
        (FileExistsError, errno.EEXIST, db_export.EXPORT_APPEARED),
    ),
)
def test_publish_new_second_recheck_finds_a_different_entry(
    tmp_path: Path, monkeypatch, error_class, number, expected
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(error_class(number, "link refused")),
    )
    monkeypatch.setattr(db_export, "_replace", lambda *args: pytest.fail("replace must not run"))
    calls = _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            FileNotFoundError(errno.ENOENT, "absent"),
            _stat(device=1, inode=999, size=1, mtime_ns=1),
        ],
    )
    with pytest.raises(NoAbsenceClaim) as record:
        db_export._publish_new(staging, output, identity, _new_identity())
    assert str(record.value) == expected
    assert len(calls) == 3


def test_publish_new_falls_back_after_eexist_with_two_absent_checks(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(FileExistsError(errno.EEXIST, "exists")),
    )
    calls = _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            FileNotFoundError(errno.ENOENT, "absent"),
            FileNotFoundError(errno.ENOENT, "absent"),
        ],
    )
    db_export._publish_new(staging, output, identity, _new_identity())
    assert output.read_bytes() == b"cache-bytes"
    assert len(calls) == 4


def test_publish_new_fallback_replace_with_no_match(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(FileExistsError(errno.EEXIST, "exists")),
    )
    monkeypatch.setattr(db_export, "_replace", lambda *args: None)
    _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            FileNotFoundError(errno.ENOENT, "absent"),
            FileNotFoundError(errno.ENOENT, "absent"),
        ],
    )
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())


def test_publish_new_returned_link_with_a_not_a_directory_check(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(db_export, "_replace", lambda *args: pytest.fail("replace must not run"))
    calls = _sequence_lstat(
        monkeypatch, [None, NotADirectoryError(errno.ENOTDIR, "parent changed")]
    )
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())
    assert len(calls) == 2
    assert output.read_bytes() == b"cache-bytes"


def test_publish_new_raised_link_not_a_directory_then_absent_falls_back(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(OSError(errno.EIO, "link refused")),
    )
    _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            NotADirectoryError(errno.ENOTDIR, "parent changed"),
            FileNotFoundError(errno.ENOENT, "absent"),
        ],
    )
    db_export._publish_new(staging, output, identity, _new_identity())
    assert output.read_bytes() == b"cache-bytes"


def test_publish_new_raised_link_not_a_directory_then_no_match(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(OSError(errno.EIO, "link refused")),
    )
    monkeypatch.setattr(db_export, "_replace", lambda *args: None)
    _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            NotADirectoryError(errno.ENOTDIR, "parent changed"),
            FileNotFoundError(errno.ENOENT, "absent"),
        ],
    )
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())


@pytest.mark.parametrize(
    "post_link",
    (NotADirectoryError(errno.ENOTDIR, "parent changed"), FileNotFoundError(errno.ENOENT, "gone")),
)
def test_publish_new_second_recheck_match_after_a_raised_link(
    tmp_path: Path, monkeypatch, post_link
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(OSError(errno.EIO, "link refused")),
    )
    monkeypatch.setattr(db_export, "_replace", lambda *args: pytest.fail("replace must not run"))
    calls = _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            post_link,
            _identity_stat(identity),
        ],
    )
    db_export._publish_new(staging, output, identity, _new_identity())
    assert len(calls) == 3


def test_publish_new_second_recheck_different_entry_after_a_raised_link(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(OSError(errno.EIO, "link refused")),
    )
    monkeypatch.setattr(db_export, "_replace", lambda *args: pytest.fail("replace must not run"))
    calls = _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            NotADirectoryError(errno.ENOTDIR, "parent changed"),
            _stat(device=1, inode=999, size=1, mtime_ns=1),
        ],
    )
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())
    assert len(calls) == 3


@pytest.mark.parametrize(
    ("error_class", "number", "expected"),
    (
        (FileExistsError, errno.EEXIST, db_export.EXPORT_APPEARED),
        (OSError, errno.EIO, db_export.EXPORT_UNPROVEN),
    ),
)
def test_publish_new_eexist_not_a_directory_then_different_entry(
    tmp_path: Path, monkeypatch, error_class, number, expected
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(error_class(number, "link refused")),
    )
    monkeypatch.setattr(db_export, "_replace", lambda *args: pytest.fail("replace must not run"))
    calls = _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            NotADirectoryError(errno.ENOTDIR, "parent changed"),
            _stat(device=1, inode=999, size=1, mtime_ns=1),
        ],
    )
    with pytest.raises(NoAbsenceClaim) as record:
        db_export._publish_new(staging, output, identity, _new_identity())
    assert str(record.value) == expected
    assert len(calls) == 3


def test_publish_new_eexist_not_a_directory_then_match(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(FileExistsError(errno.EEXIST, "exists")),
    )
    monkeypatch.setattr(db_export, "_replace", lambda *args: pytest.fail("replace must not run"))
    calls = _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            NotADirectoryError(errno.ENOTDIR, "parent changed"),
            _identity_stat(identity),
        ],
    )
    db_export._publish_new(staging, output, identity, _new_identity())
    assert len(calls) == 3


def test_publish_new_eexist_not_a_directory_then_absent_falls_back(
    tmp_path: Path, monkeypatch
):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(
        db_export,
        "_link",
        lambda a, b: (_ for _ in ()).throw(FileExistsError(errno.EEXIST, "exists")),
    )
    _sequence_lstat(
        monkeypatch,
        [
            FileNotFoundError(errno.ENOENT, "absent"),
            NotADirectoryError(errno.ENOTDIR, "parent changed"),
            FileNotFoundError(errno.ENOENT, "absent"),
        ],
    )
    db_export._publish_new(staging, output, identity, _new_identity())
    assert output.read_bytes() == b"cache-bytes"


# ---------------------------------------------------------------------------
# Publish: route-level identity rows
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("transform", "expected"),
    (
        (lambda info: _stat(device=0, inode=info.st_ino, size=info.st_size, mtime_ns=info.st_mtime_ns), 0),
        (lambda info: _stat(device=info.st_dev, inode=0, size=info.st_size, mtime_ns=info.st_mtime_ns), 0),
        (lambda info: _stat(device=0, inode=0, size=info.st_size, mtime_ns=info.st_mtime_ns), 0),
        (lambda info: _stat(device=0, inode=0, size=info.st_size + 1, mtime_ns=info.st_mtime_ns), 2),
        (lambda info: _stat(device=0, inode=0, size=info.st_size, mtime_ns=info.st_mtime_ns + 1), 2),
        (lambda info: _stat(device=0, inode=info.st_ino + 1, size=info.st_size, mtime_ns=info.st_mtime_ns), 2),
        (lambda info: _stat(device=info.st_dev + 1, inode=info.st_ino, size=info.st_size, mtime_ns=info.st_mtime_ns), 2),
    ),
)
def test_new_path_identity_match_is_read_from_the_disk(
    tmp_path: Path, capsys, monkeypatch, transform, expected
):
    output = tmp_path / "cache.sqlite"
    _after_first_lstat(monkeypatch, transform)
    if expected == 0:
        assert _run(output, force=False) == 0
        capsys.readouterr()
        assert output.read_bytes().startswith(b"SQLite format 3\x00")
    else:
        _refusal(capsys, output, force=False, text=db_export.EXPORT_UNPROVEN, suffix=False)


def test_existing_path_identity_match_is_read_from_the_disk(tmp_path: Path, capsys, monkeypatch):
    output = _publish_output(tmp_path)
    _after_first_lstat(
        monkeypatch,
        lambda info: _stat(device=0, inode=0, size=info.st_size, mtime_ns=info.st_mtime_ns),
    )
    assert _run(output, force=True) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")


@pytest.mark.parametrize("error_number", (errno.EACCES, errno.EIO, errno.ENOTDIR))
def test_existing_target_recheck_error_is_unproven(
    tmp_path: Path, capsys, monkeypatch, error_number
):
    output = _publish_output(tmp_path)
    monkeypatch.setattr(
        db_export,
        "_lstat",
        lambda path: (_ for _ in ()).throw(OSError(error_number, "recheck failed")),
    )
    monkeypatch.setattr(db_export, "_replace", lambda *args: pytest.fail("replace must not run"))
    _refusal(capsys, output, force=True, text=db_export.EXPORT_UNPROVEN, suffix=False)
    assert output.read_bytes() == b"old-bytes"


# ---------------------------------------------------------------------------
# CLI envelope and suffix rules
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "injection",
    ("recheck", "appeared", "replaced_absent"),
)
def test_rows_8_9_and_12_print_no_suffix_in_json_mode(
    tmp_path: Path, capsys, monkeypatch, injection
):
    output = tmp_path / "cache.sqlite"
    expected = db_export.EXPORT_UNPROVEN
    if injection == "recheck":
        output.write_bytes(b"old")
        monkeypatch.setattr(
            db_export,
            "_lstat",
            lambda path: (_ for _ in ()).throw(OSError(errno.EIO, "recheck failed")),
        )
        argv = ["db-export", str(MANIFEST), "--output", str(output), "--force", "--json"]
    elif injection == "appeared":
        monkeypatch.setattr(db_export, "_before_publish_new", lambda: output.write_bytes(b"x"))
        expected = db_export.EXPORT_APPEARED
        argv = ["db-export", str(MANIFEST), "--output", str(output), "--json"]
    else:
        output.write_bytes(b"old")
        real = db_export._replace
        monkeypatch.setattr(db_export, "_replace", lambda a, b: real(a, b))
        _sequence_lstat(monkeypatch, [None, FileNotFoundError(errno.ENOENT, "gone")])
        argv = ["db-export", str(MANIFEST), "--output", str(output), "--force", "--json"]
    assert main(argv) == 2
    data = json.loads(capsys.readouterr().out)
    assert data == {"ok": False, "exit_code": 2, "error": expected}


def test_row_8_text_mode_prints_no_absence_claim(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    monkeypatch.setattr(db_export, "_before_publish_new", lambda: output.write_bytes(b"x"))
    assert _run(output) == 2
    text = capsys.readouterr().out
    assert db_export.EXPORT_APPEARED in text
    assert "Nothing was written." not in text
    assert "nothing was written" not in text.lower()


def test_row_9_text_mode_prints_exactly_one_absence_statement(tmp_path: Path, capsys, monkeypatch):
    output = _publish_output(tmp_path)
    monkeypatch.setattr(
        db_export,
        "_lstat",
        lambda path: (_ for _ in ()).throw(FileNotFoundError(errno.ENOENT, "gone")),
    )
    assert _run(output, force=True) == 2
    text = capsys.readouterr().out
    assert "nothing was replaced" in text
    assert "Nothing was written." not in text
    assert text.lower().count("nothing was") == 1


@windows_only
@pytest.mark.parametrize("force", (False, True))
def test_windows_canonical_link_to_a_non_regular_target(
    tmp_path: Path, capsys, monkeypatch, force
):
    pytest.skip(
        "a symlink to a Windows device target is not portable; the type row is covered "
        "by the POSIX character-device case"
    )


# ---------------------------------------------------------------------------
# Private staging directory containment
# ---------------------------------------------------------------------------


def _private_dirs(root: Path) -> list[Path]:
    return sorted(p for p in root.glob(".runevidence-stage-*") if p.is_dir())


def _loaded_manifest():
    from runevidence.manifest import load_manifest

    return load_manifest(MANIFEST / "runevidence.json")


def _stage_file(root: Path) -> Path:
    (directory,) = _private_dirs(root)
    return directory / "stage.db"


def test_export_new_path_staging_swap_no_suffix(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    foreign = tmp_path / "foreign.bin"
    foreign.write_bytes(b"foreign")
    real = db_export._recheck_target

    def swap(path, identity):
        staged = _stage_file(tmp_path)
        staged.unlink()
        os.symlink(foreign, staged)
        real(path, identity)

    links: list = []
    monkeypatch.setattr(db_export, "_link", lambda *args: links.append(args))
    monkeypatch.setattr(db_export, "_recheck_target", swap)
    _refusal(capsys, output, force=False, text=db_export.EXPORT_STAGING, suffix=False)
    assert links == []
    assert not output.exists()
    assert foreign.read_bytes() == b"foreign"


def test_export_fallback_staging_swap_no_suffix(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    foreign = tmp_path / "foreign.bin"
    foreign.write_bytes(b"foreign")

    def link(staging, target):
        staged = Path(staging)
        staged.unlink()
        os.symlink(foreign, staged)
        raise FileExistsError(errno.EEXIST, "exists")

    replaces: list = []
    monkeypatch.setattr(db_export, "_link", link)
    monkeypatch.setattr(db_export, "_replace", lambda *args: replaces.append(args))
    _refusal(capsys, output, force=False, text=db_export.EXPORT_STAGING, suffix=False)
    assert replaces == []
    assert not output.exists()
    assert foreign.read_bytes() == b"foreign"


@posix_only
def test_private_dir_preopen_swap_mode(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    real = db_export._stage_mkdtemp
    rmdirs: list = []

    def swap(directory):
        made = Path(real(directory))
        made.rename(made.with_name(made.name + "-kept"))
        made.mkdir(mode=0o755)
        return str(made)

    monkeypatch.setattr(db_export, "_stage_mkdtemp", swap)
    monkeypatch.setattr(db_export, "_stage_rmdir", lambda path: rmdirs.append(path))
    _refusal(capsys, output, force=False, text=db_export.EXPORT_WRITE_FAILED, suffix=True)
    assert rmdirs == []
    assert not output.exists()
    (replacement,) = [p for p in tmp_path.iterdir() if p.is_dir() and not p.name.endswith("-kept")]
    assert stat.S_IMODE(replacement.stat().st_mode) == 0o755
    assert not (replacement / "stage.db").exists()


@posix_only
def test_private_dir_preopen_swap_uid(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    real_mkdtemp = db_export._stage_mkdtemp
    real_fstat = db_export._stage_fstat
    rmdirs: list = []

    def swap(directory):
        made = Path(real_mkdtemp(directory))
        made.rename(made.with_name(made.name + "-kept"))
        made.mkdir(mode=0o700)
        return str(made)

    def fstat(fd):
        info = real_fstat(fd)
        return SimpleNamespace(
            st_mode=info.st_mode,
            st_dev=info.st_dev,
            st_ino=info.st_ino,
            st_uid=info.st_uid + 1,
            st_size=info.st_size,
            st_mtime_ns=info.st_mtime_ns,
        )

    monkeypatch.setattr(db_export, "_stage_mkdtemp", swap)
    monkeypatch.setattr(db_export, "_stage_fstat", fstat)
    monkeypatch.setattr(db_export, "_stage_rmdir", lambda path: rmdirs.append(path))
    _refusal(capsys, output, force=False, text=db_export.EXPORT_WRITE_FAILED, suffix=True)
    assert rmdirs == []
    (replacement,) = [p for p in tmp_path.iterdir() if p.is_dir() and not p.name.endswith("-kept")]
    assert stat.S_IMODE(replacement.stat().st_mode) == 0o700
    assert not (replacement / "stage.db").exists()


@posix_only
def test_private_dir_failed_open_leaves_path(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    real = db_export._stage_open
    rmdirs: list = []

    def refused(target, flags, mode=0o777, *, dir_fd=None):
        if dir_fd is None and ".runevidence-stage-" in str(target) and not flags & os.O_CREAT:
            raise PermissionError(errno.EACCES, "denied")
        return real(target, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(db_export, "_stage_open", refused)
    monkeypatch.setattr(db_export, "_stage_rmdir", lambda path: rmdirs.append(path))
    _refusal(capsys, output, force=False, text=db_export.EXPORT_WRITE_FAILED, suffix=True)
    assert rmdirs == []
    (directory,) = _private_dirs(tmp_path)
    assert list(directory.iterdir()) == []


def test_private_dir_zero_pair_refused(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    rmdirs: list = []

    if os.name == "nt":
        # Windows identifies the directory by its lstat pair, because a
        # directory cannot be opened as a file there.
        real = db_export._stage_lstat

        def lstat(target, *, dir_fd=None):
            info = real(target, dir_fd=dir_fd)
            if Path(target).name.startswith(db_export._STAGE_PREFIX):
                return SimpleNamespace(
                    st_mode=stat.S_IFDIR,
                    st_dev=0,
                    st_ino=0,
                    st_size=0,
                    st_mtime_ns=0,
                )
            return info

        monkeypatch.setattr(db_export, "_stage_lstat", lstat)
    else:
        real = db_export._stage_fstat

        def fstat(fd):
            info = real(fd)
            return SimpleNamespace(
                st_mode=info.st_mode,
                st_dev=0,
                st_ino=0,
                st_uid=info.st_uid,
                st_size=info.st_size,
                st_mtime_ns=info.st_mtime_ns,
            )

        monkeypatch.setattr(db_export, "_stage_fstat", fstat)

    monkeypatch.setattr(db_export, "_stage_rmdir", lambda path: rmdirs.append(path))
    _refusal(capsys, output, force=False, text=db_export.EXPORT_WRITE_FAILED, suffix=True)
    assert rmdirs == []
    (directory,) = _private_dirs(tmp_path)
    assert list(directory.iterdir()) == []
    assert not output.exists()


@pytest.mark.skipif(
    IS_WINDOWS,
    reason=(
        "POSIX-only: Windows identifies the directory by its name alone, so the "
        "descriptor-versus-name compare this row neutralises does not exist"
    ),
)
def test_private_dir_zero_pair_from_both_posix_observations(
    tmp_path: Path, monkeypatch
):
    output = tmp_path / "cache.sqlite"
    real_fstat = db_export._stage_fstat
    real_lstat = db_export._stage_lstat

    # Both observations report the same zero pair, so the descriptor-versus-path
    # compare cannot refuse; only the explicit zero guard can.
    def fstat(fd):
        info = real_fstat(fd)
        return SimpleNamespace(
            st_mode=info.st_mode,
            st_dev=0,
            st_ino=0,
            st_uid=info.st_uid,
            st_size=info.st_size,
            st_mtime_ns=info.st_mtime_ns,
        )

    def lstat(target, *, dir_fd=None):
        info = real_lstat(target, dir_fd=dir_fd)
        return SimpleNamespace(
            st_mode=info.st_mode,
            st_dev=0,
            st_ino=0,
            st_size=info.st_size,
            st_mtime_ns=info.st_mtime_ns,
        )

    monkeypatch.setattr(db_export, "_stage_fstat", fstat)
    monkeypatch.setattr(db_export, "_stage_lstat", lstat)
    with pytest.raises(ValueError) as record:
        db_export._private_stage(output, db_export.EXPORT_WRITE_FAILED)
    assert str(record.value) == db_export.EXPORT_WRITE_FAILED


@posix_only
def test_export_preconnect_swap_leaves_referent(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    foreign = tmp_path / "foreign.bin"
    foreign.write_bytes(b"foreign")
    foreign.chmod(0o644)
    real = db_export._export_preconnect
    connects: list = []

    def swap(stage):
        staged = stage.path / "stage.db"
        staged.unlink()
        os.symlink(foreign, staged)
        real(stage)

    monkeypatch.setattr(db_export, "_export_preconnect", swap)
    monkeypatch.setattr(
        db_export, "_connect_staging", lambda path: connects.append(path)
    )
    _refusal(capsys, output, force=False, text=db_export.EXPORT_STAGING, suffix=False)
    assert connects == []
    assert foreign.read_bytes() == b"foreign"
    assert stat.S_IMODE(foreign.stat().st_mode) == 0o644
    assert not output.exists()


def test_export_preconnect_zero_pair(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    real_fstat = db_export._stage_fstat
    real_lstat = db_export._stage_lstat
    fstats: list = []
    lstats: list = []
    connects: list = []

    def fstat(fd):
        info = real_fstat(fd)
        fstats.append(fd)
        if len(fstats) == 2:
            return SimpleNamespace(
                st_mode=stat.S_IFREG, st_dev=0, st_ino=0, st_size=0, st_mtime_ns=0
            )
        return info

    def lstat(target, *, dir_fd=None):
        info = real_lstat(target, dir_fd=dir_fd)
        lstats.append((target, dir_fd))
        if Path(target).name == "stage.db":
            return SimpleNamespace(
                st_mode=stat.S_IFREG,
                st_dev=0,
                st_ino=0,
                st_size=info.st_size,
                st_mtime_ns=info.st_mtime_ns,
            )
        return info

    monkeypatch.setattr(db_export, "_stage_fstat", fstat)
    monkeypatch.setattr(db_export, "_stage_lstat", lstat)
    monkeypatch.setattr(
        db_export, "_connect_staging", lambda path: connects.append(path)
    )
    _refusal(capsys, output, force=False, text=db_export.EXPORT_STAGING, suffix=False)
    assert connects == []
    assert not output.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()


def _reopen_tracking(monkeypatch, tmp_path: Path):
    real_open = db_export._stage_open
    real_close = db_export._stage_close
    reopened: set[int] = set()
    state = {"opened": False, "closed": False}
    events: list[str] = []

    def open_(target, flags, mode=0o777, *, dir_fd=None):
        fd = real_open(target, flags, mode, dir_fd=dir_fd)
        if flags & os.O_RDWR and not flags & os.O_CREAT:
            reopened.add(fd)
            state["opened"] = True
        return fd

    def close_(fd):
        reopened_now = fd in reopened
        real_close(fd)
        if reopened_now:
            reopened.discard(fd)
            state["closed"] = True
            events.append("close")

    monkeypatch.setattr(db_export, "_stage_open", open_)
    monkeypatch.setattr(db_export, "_stage_close", close_)
    return state, events, reopened


def test_export_post_build_pair_mismatch(tmp_path: Path, monkeypatch):
    output = tmp_path / "cache.sqlite"
    state, events, reopened = _reopen_tracking(monkeypatch, tmp_path)
    real_lstat = db_export._stage_lstat
    real_fsync = db_export._stage_fsync
    after_build = {"done": False}
    full: list = []
    final: list = []
    prepublish: list = []

    def fsync(fd):
        # The reopened descriptor fsync is the last step before the post-build
        # path observation, so it marks the seam without keying on dir_fd.
        after_build["done"] = True
        real_fsync(fd)

    def lstat(target, *, dir_fd=None):
        info = real_lstat(target, dir_fd=dir_fd)
        if after_build["done"] and dir_fd is None and Path(target).name == "stage.db":
            full.append(target)
            if state["closed"]:
                final.append(target)
            return SimpleNamespace(
                st_mode=stat.S_IFREG,
                st_dev=info.st_dev,
                st_ino=info.st_ino + 1,
                st_size=info.st_size,
                st_mtime_ns=info.st_mtime_ns,
            )
        return info

    real_recheck = db_export._recheck_private_staging

    def recheck(private, identity):
        prepublish.append(identity)
        real_recheck(private, identity)

    monkeypatch.setattr(db_export, "_stage_fsync", fsync)
    monkeypatch.setattr(db_export, "_stage_lstat", lstat)
    monkeypatch.setattr(db_export, "_recheck_private_staging", recheck)
    with pytest.raises(NoAbsenceClaim) as record:
        db_export.export_sqlite(_loaded_manifest(), output)
    assert str(record.value) == db_export.EXPORT_STAGING
    assert state["opened"]
    assert state["closed"]
    assert "close" in events
    assert reopened == set()
    assert full
    assert final == []
    assert prepublish == []
    assert not output.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()


def test_export_post_build_descriptor_pair_mismatch(tmp_path: Path, monkeypatch):
    output = tmp_path / "cache.sqlite"
    state, _, reopened = _reopen_tracking(monkeypatch, tmp_path)
    real_fstat = db_export._stage_fstat
    prepublish: list = []

    def fstat(fd):
        info = real_fstat(fd)
        if fd in reopened:
            return SimpleNamespace(
                st_mode=stat.S_IFREG,
                st_dev=info.st_dev,
                st_ino=info.st_ino + 1,
                st_size=info.st_size,
                st_mtime_ns=info.st_mtime_ns,
            )
        return info

    real_recheck = db_export._recheck_private_staging

    def recheck(private, identity):
        prepublish.append(identity)
        real_recheck(private, identity)

    monkeypatch.setattr(db_export, "_stage_fstat", fstat)
    monkeypatch.setattr(db_export, "_recheck_private_staging", recheck)
    with pytest.raises(NoAbsenceClaim) as record:
        db_export.export_sqlite(_loaded_manifest(), output)
    assert str(record.value) == db_export.EXPORT_STAGING
    assert state["closed"]
    assert prepublish == []
    assert not output.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()


def test_export_post_close_swap(tmp_path: Path, monkeypatch):
    output = tmp_path / "cache.sqlite"
    state, _, reopened = _reopen_tracking(monkeypatch, tmp_path)
    tracked_close = db_export._stage_close
    prepublish: list = []

    def close_(fd):
        reopened_now = fd in reopened
        tracked_close(fd)
        if reopened_now:
            (directory,) = _private_dirs(tmp_path)
            staged = directory / "stage.db"
            staged.rename(directory / "stage.db.kept")
            (directory / "stage.db").write_bytes(b"replacement")

    real_recheck = db_export._recheck_private_staging

    def recheck(private, identity):
        prepublish.append(identity)
        real_recheck(private, identity)

    monkeypatch.setattr(db_export, "_stage_close", close_)
    monkeypatch.setattr(db_export, "_recheck_private_staging", recheck)
    with pytest.raises(NoAbsenceClaim) as record:
        db_export.export_sqlite(_loaded_manifest(), output)
    assert str(record.value) == db_export.EXPORT_STAGING
    assert prepublish == []
    assert not output.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").read_bytes() == b"replacement"
    assert (directory / "stage.db.kept").exists()


def test_private_sidecars_removed_at_cleanup(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    shm = tmp_path / f".{output.name}.tmp-{os.getpid()}-shm"
    wal = tmp_path / f".{output.name}.tmp-{os.getpid()}-wal"
    shm.write_bytes(b"shared shm")
    wal.write_bytes(b"shared wal")

    def sidecars(stage):
        (stage.path / "stage.db-wal").write_bytes(b"private wal")
        (stage.path / "stage.db-shm").write_bytes(b"private shm")

    monkeypatch.setattr(db_export, "_before_cleanup", sidecars)
    assert _run(output) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert _private_dirs(tmp_path) == []
    assert shm.read_bytes() == b"shared shm"
    assert wal.read_bytes() == b"shared wal"


def test_cleanup_swap_during_run(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    moved = tmp_path / "moved"
    original: list[Path] = []

    def swap(stage):
        original.append(stage.path)
        stage.path.rename(moved)
        stage.path.mkdir()
        (stage.path / "sentinel").write_bytes(b"kept")
        (stage.path / "payload.json").write_bytes(b"kept payload")

    monkeypatch.setattr(db_export, "_before_cleanup", swap)
    assert _run(output) == 0
    assert "Wrote " in capsys.readouterr().out
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert (moved / "stage.db").exists()
    (replacement,) = original
    assert (replacement / "sentinel").read_bytes() == b"kept"
    assert (replacement / "payload.json").read_bytes() == b"kept payload"


def test_cleanup_error_keeps_outcome(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"

    def unlink(target, *, dir_fd=None):
        raise PermissionError(errno.EACCES, "denied")

    def rmdir(path):
        raise OSError(errno.ENOTEMPTY, "not empty")

    monkeypatch.setattr(db_export, "_stage_unlink", unlink)
    monkeypatch.setattr(db_export, "_stage_rmdir", rmdir)
    assert _run(output) == 0
    assert "Wrote " in capsys.readouterr().out
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()


def test_export_private_dir_create_failure_text(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"

    def refused(directory):
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr(db_export, "_stage_mkdtemp", refused)
    _refusal(capsys, output, force=False, text=db_export.EXPORT_WRITE_FAILED, suffix=True)
    assert not output.exists()
    assert _private_dirs(tmp_path) == []


def test_new_path_post_call_absence_and_divergent_link(tmp_path: Path, monkeypatch):
    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "output.sqlite"
    monkeypatch.setattr(db_export, "_link", lambda *args: None)
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())
    assert not output.exists()

    staging, identity = _staging_file(tmp_path)
    output = tmp_path / "other.sqlite"

    def link(staging_path, output_path):
        output_path.write_bytes(b"cache-bytes")

    monkeypatch.setattr(db_export, "_link", link)
    _expect_unproven(db_export._publish_new, staging, output, identity, _new_identity())


@pytest.mark.parametrize("planted", ("file", "symlink"))
def test_export_ignores_the_old_shared_staging_name(tmp_path: Path, capsys, planted):
    output = tmp_path / "cache.sqlite"
    old = tmp_path / f".{output.name}.tmp-{os.getpid()}"
    referent = tmp_path / "referent"
    referent.write_bytes(b"referent bytes")
    if planted == "file":
        old.write_bytes(b"planted bytes")
        before = old.read_bytes()
    else:
        os.symlink(referent, old)
        before = None
    assert _run(output) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert _private_dirs(tmp_path) == []
    if before is not None:
        assert old.read_bytes() == before
    else:
        assert old.is_symlink()
        assert referent.read_bytes() == b"referent bytes"


def test_export_leaves_shared_sidecars_untouched(tmp_path: Path, capsys):
    output = tmp_path / "cache.sqlite"
    old = tmp_path / f".{output.name}.tmp-{os.getpid()}"
    sidecars = {
        "journal": Path(str(old) + "-journal"),
        "wal": Path(str(old) + "-wal"),
        "shm": Path(str(old) + "-shm"),
    }
    for name, path in sidecars.items():
        path.write_bytes(b"planted " + name.encode())
    assert _run(output) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert _private_dirs(tmp_path) == []
    for name, path in sidecars.items():
        assert path.read_bytes() == b"planted " + name.encode()


def test_private_dir_swapped_before_publish(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    # Rename the proven directory and put a replacement at the proven name, so
    # the descriptor check passes while the name the publish resolves does not.
    real_recheck = db_export._recheck_target
    links: list = []

    def swap(path, identity):
        (directory,) = _private_dirs(tmp_path)
        directory.rename(tmp_path / "moved-stage")
        directory.mkdir()
        directory.joinpath("stage.db").write_bytes(b"replacement stage")
        real_recheck(path, identity)

    monkeypatch.setattr(db_export, "_recheck_target", swap)
    monkeypatch.setattr(db_export, "_link", lambda *args: links.append(args))
    _refusal(capsys, output, force=False, text=db_export.EXPORT_STAGING, suffix=False)
    assert links == []
    assert not output.exists()
    moved = tmp_path / "moved-stage"
    assert (moved / "stage.db").exists()
    (replacement,) = [
        path for path in tmp_path.iterdir()
        if path.is_dir() and path.name.startswith(".runevidence-stage-")
    ]
    assert replacement.joinpath("stage.db").read_bytes() == b"replacement stage"


def test_replace_writes_then_raises_leaves_private_dir(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    output.write_bytes(b"old-bytes")

    def replace(staging, target):
        target.write_bytes(b"other bytes")
        raise OSError(errno.EIO, "input/output error")

    monkeypatch.setattr(db_export, "_replace", replace)
    _refusal(capsys, output, force=True, text=db_export.EXPORT_UNPROVEN, suffix=False)
    assert output.read_bytes() == b"other bytes"
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()


def test_fallback_replace_then_failed_output_lstat_leaves_private_dir(
    tmp_path: Path, capsys, monkeypatch
):
    output = tmp_path / "cache.sqlite"
    real_lstat = db_export._lstat
    replaced = {"done": False}

    def link(staging, target):
        raise FileExistsError(errno.EEXIST, "exists")

    def replace(staging, target):
        # The replace returns normally; the ownership decision must come from
        # the raised link, not from this call.
        replaced["done"] = True

    def lstat(path):
        if replaced["done"] and Path(path) == output:
            raise OSError(errno.EIO, "input/output error")
        return real_lstat(path)

    monkeypatch.setattr(db_export, "_link", link)
    monkeypatch.setattr(db_export, "_replace", replace)
    monkeypatch.setattr(db_export, "_lstat", lstat)
    _refusal(capsys, output, force=False, text=db_export.EXPORT_UNPROVEN, suffix=False)
    assert not output.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()


def test_fallback_replace_returns_a_divergent_entry_leaves_private_dir(
    tmp_path: Path, capsys, monkeypatch
):
    output = tmp_path / "cache.sqlite"
    real_lstat = db_export._lstat
    replaced = {"done": False}

    def link(staging, target):
        raise FileExistsError(errno.EEXIST, "exists")

    def replace(staging, target):
        # The fallback replace returns normally; ownership must still be cleared
        # because the link raised before it.
        target.write_bytes(b"diverged bytes")
        replaced["done"] = True

    def lstat(path):
        info = real_lstat(path)
        if replaced["done"] and Path(path) == output:
            return _stat(
                device=info.st_dev,
                inode=info.st_ino + 1,
                size=info.st_size,
                mtime_ns=info.st_mtime_ns,
            )
        return info

    monkeypatch.setattr(db_export, "_link", link)
    monkeypatch.setattr(db_export, "_replace", replace)
    monkeypatch.setattr(db_export, "_lstat", lstat)
    _refusal(capsys, output, force=False, text=db_export.EXPORT_UNPROVEN, suffix=False)
    assert output.read_bytes() == b"diverged bytes"
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()


def test_new_path_raised_link_with_a_different_entry_leaves_private_dir(
    tmp_path: Path, capsys, monkeypatch
):
    output = tmp_path / "cache.sqlite"

    def link(staging, target):
        target.write_bytes(b"other bytes")
        raise FileExistsError(errno.EEXIST, "exists")

    monkeypatch.setattr(db_export, "_link", link)
    _refusal(capsys, output, force=False, text=db_export.EXPORT_APPEARED, suffix=False)
    assert output.read_bytes() == b"other bytes"
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()


def test_export_directory_swapped_before_preconnect(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    moved = tmp_path / "moved-stage"
    replacement_stage = b"replacement stage"
    real_create = db_export._export_create_stage
    connects: list = []
    publishes: list = []

    def create(stage):
        real_create(stage)
        stage.path.rename(moved)
        stage.path.mkdir()
        (stage.path / "stage.db").write_bytes(replacement_stage)

    def publish(*args):
        publishes.append(args)

    monkeypatch.setattr(db_export, "_export_create_stage", create)
    monkeypatch.setattr(
        db_export, "_connect_staging", lambda path: connects.append(path)
    )
    monkeypatch.setattr(db_export, "_link", publish)
    monkeypatch.setattr(db_export, "_replace", publish)
    _refusal(capsys, output, force=False, text=db_export.EXPORT_STAGING, suffix=False)
    assert connects == []
    assert publishes == []
    assert not output.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").read_bytes() == replacement_stage
    assert (moved / "stage.db").exists()


def test_export_makes_no_mode_call(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "cache.sqlite"
    mode_calls: list = []
    real_chmod = os.chmod
    real_fchmod = getattr(os, "fchmod", None)

    # Windows has no os.fchmod, so the wrapper is installed with raising=False
    # and records the call even where the real call cannot exist.
    def chmod(path, mode, *args, **kwargs):
        mode_calls.append((path, mode))
        return real_chmod(path, mode, *args, **kwargs)

    def fchmod(fd, mode):
        mode_calls.append((fd, mode))
        if real_fchmod is not None:
            return real_fchmod(fd, mode)
        return None

    monkeypatch.setattr(os, "chmod", chmod)
    monkeypatch.setattr(os, "fchmod", fchmod, raising=False)
    assert _run(output) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert _run(output, force=True) == 0
    capsys.readouterr()
    assert output.read_bytes().startswith(b"SQLite format 3\x00")
    assert mode_calls == []
    assert _private_dirs(tmp_path) == []


@pytest.mark.skipif(
    IS_WINDOWS,
    reason=(
        "POSIX-only: on Windows the stage.db name lookup is by path, so a later "
        "identity check refuses after the directory check is removed"
    ),
)
def test_export_preconnect_directory_check_alone(tmp_path: Path):
    output = tmp_path / "cache.sqlite"
    moved = tmp_path / "moved-stage"
    replacement = b"replacement stage"
    stage = db_export._private_stage(output, db_export.EXPORT_WRITE_FAILED)
    try:
        db_export._export_create_stage(stage)
        stage.path.rename(moved)
        stage.path.mkdir()
        (stage.path / "stage.db").write_bytes(replacement)
        # No later observation runs here, so the directory-name proof is the
        # only refusal. The descriptor still proves the moved directory and its
        # stage.db, so removing the name check lets the helper return.
        with pytest.raises(NoAbsenceClaim) as record:
            db_export._export_preconnect(stage)
        assert str(record.value) == db_export.EXPORT_STAGING
        assert stage.owned is False
        assert (moved / "stage.db").exists()
        assert (stage.path / "stage.db").read_bytes() == replacement
    finally:
        db_export._cleanup_stage(stage)


@posix_only
def test_private_entry_swap_before_preconnect_keeps_foreign_mode(
    tmp_path: Path, capsys, monkeypatch
):
    output = tmp_path / "cache.sqlite"
    foreign = tmp_path / "foreign.bin"
    foreign.write_bytes(b"foreign")
    foreign.chmod(0o644)
    real_create = db_export._stage_create_entry
    connects: list = []
    links: list = []
    chmod_calls: list = []
    real_chmod = os.chmod
    real_fchmod = os.fchmod

    def chmod(path, mode, *args, **kwargs):
        chmod_calls.append((path, mode))
        return real_chmod(path, mode, *args, **kwargs)

    def fchmod(fd, mode):
        chmod_calls.append((fd, mode))
        return real_fchmod(fd, mode)

    def create(stage, name, mode):
        fd = real_create(stage, name, mode)
        if name == "stage.db":
            staged = stage.path / "stage.db"
            staged.unlink()
            os.symlink(foreign, staged)
        return fd

    monkeypatch.setattr(db_export, "_stage_create_entry", create)
    monkeypatch.setattr(os, "chmod", chmod)
    monkeypatch.setattr(os, "fchmod", fchmod)
    monkeypatch.setattr(
        db_export, "_connect_staging", lambda path: connects.append(path)
    )
    monkeypatch.setattr(db_export, "_link", lambda *args: links.append(args))
    _refusal(capsys, output, force=False, text=db_export.EXPORT_STAGING, suffix=False)
    assert connects == []
    assert links == []
    assert chmod_calls == []
    assert foreign.read_bytes() == b"foreign"
    assert stat.S_IMODE(foreign.stat().st_mode) == 0o644


def test_export_reopened_descriptor_failure(tmp_path: Path, monkeypatch):
    output = tmp_path / "cache.sqlite"
    state, events, _ = _reopen_tracking(monkeypatch, tmp_path)
    publishes: list = []

    def fail(fd):
        raise OSError(errno.EIO, "fsync failed")

    monkeypatch.setattr(db_export, "_stage_fsync", fail)
    monkeypatch.setattr(db_export, "_link", lambda *args: publishes.append(args))
    with pytest.raises(NoAbsenceClaim) as record:
        db_export.export_sqlite(_loaded_manifest(), output)
    assert str(record.value) == db_export.EXPORT_STAGING
    assert state["opened"]
    assert state["closed"]
    assert "close" in events
    assert publishes == []
    assert not output.exists()
    (directory,) = _private_dirs(tmp_path)
    assert (directory / "stage.db").exists()
