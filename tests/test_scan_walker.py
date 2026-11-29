"""Bounded scan walker: delivered parity, entry counting, and the scan read."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

import runevidence.checks.files as file_checks
from conftest import make_dir_link


MANIFEST = "runevidence.json"

# The unreadable-directory case needs POSIX permission bits and a non-root
# account: root reads a 0o000 directory, and Windows ignores the mode. The
# getattr guard keeps os.geteuid off platforms that do not define it.
POSIX_NONROOT = (
    getattr(os, "geteuid", None) is not None
    and os.name == "posix"
    and os.geteuid() != 0
)


def _make_file_link(link: Path, target: Path) -> None:
    """Create a file link, skipping the test when the platform refuses one."""
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("this platform cannot create a file link")


# Recorded before the walker was split. Every path and its position is pinned:
# the sorted per-directory listing, files before subdirectories, an in-root
# directory alias followed and an outside one pruned.
RECORDED_ITER_FILES = [
    "runevidence.json",
    "zebra.txt",
    "alias/safe.txt",
    "alpha/one.txt",
    "alpha/two.txt",
    "beta/b.txt",
    "real/safe.txt",
]


def _build_fixture(root: Path) -> None:
    """The delivered-walker fixture from the RFC verification plan, section 9.4."""
    root.mkdir(parents=True)
    (root / "real").mkdir()
    (root / "real" / "safe.txt").write_bytes(b"safe\n")
    (root / "alpha").mkdir()
    (root / "alpha" / "one.txt").write_bytes(b"1\n")
    (root / "alpha" / "two.txt").write_bytes(b"2\n")
    (root / "beta").mkdir()
    (root / "beta" / "b.txt").write_bytes(b"b\n")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_bytes(b"cfg\n")
    (root / "zebra.txt").write_bytes(b"z\n")
    (root / MANIFEST).write_bytes(b"{}\n")

    outside = root.parent / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"secret\n")

    if not make_dir_link(root / "alias", root / "real"):
        pytest.skip("this platform cannot create a directory link")
    if not make_dir_link(root / "outside_link", outside):
        pytest.skip("this platform cannot create a directory link")
    # A dangling link is never a regular file.
    _make_file_link(root / "broken", root / "missing.txt")
    if hasattr(os, "mkfifo"):
        try:
            os.mkfifo(root / "pipe")
        except OSError:
            # The host may refuse FIFOs; the recorded list does not change.
            pass


def _restat(stat: os.stat_result, *, ino: int | None = None, size: int | None = None):
    values = list(stat)
    if ino is not None:
        values[1] = ino
    if size is not None:
        values[6] = size
    return os.stat_result(values)


def _scan(root: Path, *, cap: int, **kwargs):
    return file_checks._read_scan_parts(
        root, ("f.bin",), cap=cap, total_cap=1 << 20, read_so_far=0, **kwargs
    )


# --- iter_files: delivered behaviour, pinned ---------------------------------


def test_iter_files_recording_is_unchanged(tmp_path: Path):
    root = tmp_path / "root"
    _build_fixture(root)

    assert list(file_checks.iter_files(root)) == RECORDED_ITER_FILES


def test_iter_files_limit_messages_are_unchanged(tmp_path: Path, monkeypatch):
    root = tmp_path / "root"
    _build_fixture(root)

    with monkeypatch.context() as patch:
        patch.setattr(file_checks, "MAX_SCAN_DEPTH", 0)
        with pytest.raises(file_checks.ScanLimitError) as raised:
            list(file_checks.iter_files(root))
        assert str(raised.value) == "folder depth exceeds 0"

    with monkeypatch.context() as patch:
        patch.setattr(file_checks, "MAX_SCAN_DIRECTORIES", 1)
        with pytest.raises(file_checks.ScanLimitError) as raised:
            list(file_checks.iter_files(root))
        assert str(raised.value) == "more than 1 folders were scanned"

    with monkeypatch.context() as patch:
        patch.setattr(file_checks, "MAX_SCAN_FILES", 1)
        with pytest.raises(file_checks.ScanLimitError) as raised:
            list(file_checks.iter_files(root))
        assert str(raised.value) == "more than 1 files were scanned"


# --- iter_scan_files: same files, every entry counted ------------------------


def test_iter_scan_files_visits_the_same_regular_files(tmp_path: Path):
    root = tmp_path / "root"
    _build_fixture(root)

    scanned = list(file_checks.iter_scan_files(root, max_entries=1_000))

    assert sorted(scanned) == sorted(RECORDED_ITER_FILES)


def test_iter_scan_files_yields_scandir_order(tmp_path: Path):
    root = tmp_path / "flat"
    root.mkdir()
    for name in ("zeta.txt", "alpha.txt", "middle.txt", "beta.txt", "omega.txt"):
        (root / name).write_bytes(b"x")

    # scandir order is filesystem-dependent, so record it rather than assume
    # creation order.
    expected = [
        entry.name for entry in os.scandir(root) if entry.is_file(follow_symlinks=True)
    ]
    assert list(file_checks.iter_scan_files(root, max_entries=100)) == expected


def test_iter_scan_files_uses_scandir_order_not_a_sort(tmp_path: Path, monkeypatch):
    root = tmp_path / "flat"
    root.mkdir()
    for name in ("a.txt", "b.txt", "c.txt"):
        (root / name).write_bytes(b"x")

    real_scandir = os.scandir

    def descending(path):
        yield from sorted(real_scandir(path), key=lambda entry: entry.name, reverse=True)

    monkeypatch.setattr(file_checks.os, "scandir", descending)

    assert list(file_checks.iter_scan_files(root, max_entries=10)) == [
        "c.txt",
        "b.txt",
        "a.txt",
    ]


def test_iter_scan_files_counts_regular_files(tmp_path: Path):
    root = tmp_path / "files"
    root.mkdir()
    for name in ("a.txt", "b.txt"):
        (root / name).write_bytes(b"x")

    assert len(list(file_checks.iter_scan_files(root, max_entries=2))) == 2
    with pytest.raises(file_checks.ScanLimitError) as raised:
        list(file_checks.iter_scan_files(root, max_entries=1))
    assert str(raised.value) == "more than 1 entries were scanned"


def test_iter_scan_files_counts_directories(tmp_path: Path):
    root = tmp_path / "dirs"
    (root / "one").mkdir(parents=True)
    (root / "two").mkdir()

    with pytest.raises(file_checks.ScanLimitError, match="entries"):
        list(file_checks.iter_scan_files(root, max_entries=1))


def test_iter_scan_files_counts_dangling_links(tmp_path: Path):
    root = tmp_path / "links"
    root.mkdir()
    for name in ("one", "two"):
        _make_file_link(root / name, root / "missing")

    with pytest.raises(file_checks.ScanLimitError) as raised:
        list(file_checks.iter_scan_files(root, max_entries=1))
    assert str(raised.value) == "more than 1 entries were scanned"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX-only: os.mkfifo")
def test_iter_scan_files_counts_fifos(tmp_path: Path):
    root = tmp_path / "fifos"
    root.mkdir()
    try:
        os.mkfifo(root / "one")
        os.mkfifo(root / "two")
    except OSError:
        pytest.skip("this host cannot create a FIFO")

    with pytest.raises(file_checks.ScanLimitError, match="entries"):
        list(file_checks.iter_scan_files(root, max_entries=1))


def test_iter_scan_files_counts_ignored_directories(tmp_path: Path):
    root = tmp_path / "ignored"
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "config").write_bytes(b"cfg\n")

    with pytest.raises(file_checks.ScanLimitError, match="entries"):
        list(file_checks.iter_scan_files(root, max_entries=0))


def test_iter_scan_files_counts_containment_rejects(tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"secret\n")
    root = tmp_path / "root"
    root.mkdir()
    if not make_dir_link(root / "escape", outside):
        pytest.skip("this platform cannot create a directory link")

    with pytest.raises(file_checks.ScanLimitError, match="entries"):
        list(file_checks.iter_scan_files(root, max_entries=0))


def test_iter_scan_files_never_lists_a_whole_directory(tmp_path: Path, monkeypatch):
    root = tmp_path / "many"
    root.mkdir()
    for index in range(300):
        _make_file_link(root / f"link-{index:03d}", root / "missing")

    consumed = {"entries": 0}
    real_scandir = os.scandir

    def counting(path):
        for entry in real_scandir(path):
            consumed["entries"] += 1
            yield entry

    monkeypatch.setattr(file_checks.os, "scandir", counting)
    cap = 25
    with pytest.raises(file_checks.ScanLimitError) as raised:
        list(file_checks.iter_scan_files(root, max_entries=cap))

    assert str(raised.value) == f"more than {cap} entries were scanned"
    # A sorted, materialised listing would have consumed all 300 entries.
    assert consumed["entries"] <= cap + 1


@pytest.mark.skipif(
    not POSIX_NONROOT, reason="requires POSIX permissions and a non-root account"
)
def test_iter_scan_files_skips_an_unreadable_directory(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"a")
    (root / "b.txt").write_bytes(b"b")
    blocked = root / "blocked"
    blocked.mkdir()
    (blocked / "hidden.txt").write_bytes(b"hidden")
    os.chmod(blocked, 0)
    try:
        # The blocked entry counts, but nothing inside it does: three entries.
        assert sorted(
            file_checks.iter_scan_files(root, max_entries=3)
        ) == ["a.txt", "b.txt"]
        with pytest.raises(file_checks.ScanLimitError, match="entries"):
            list(file_checks.iter_scan_files(root, max_entries=2))
    finally:
        os.chmod(blocked, 0o700)


# --- _read_scan_parts: the state table ---------------------------------------


def test_read_scan_parts_parses_a_file_exactly_at_the_cap(tmp_path: Path):
    (tmp_path / "f.bin").write_bytes(b"abcde")

    state, data, size = _scan(tmp_path, cap=5)

    assert state == "ok"
    assert isinstance(data, bytes)
    assert data == b"abcde"
    assert size == 5


def test_read_scan_parts_one_byte_over_the_cap_reads_nothing(
    tmp_path: Path, monkeypatch
):
    (tmp_path / "f.bin").write_bytes(b"abcdef")

    def no_read(fd, count):
        raise AssertionError("metadata over-cap must not read")

    monkeypatch.setattr(file_checks.os, "read", no_read)

    assert _scan(tmp_path, cap=5) == ("over-cap", None, 0)


def test_read_scan_parts_metadata_over_total_reads_nothing(
    tmp_path: Path, monkeypatch
):
    (tmp_path / "f.bin").write_bytes(b"0123456789")

    def no_read(fd, count):
        raise AssertionError("metadata over-total must not read")

    monkeypatch.setattr(file_checks.os, "read", no_read)

    assert file_checks._read_scan_parts(
        tmp_path, ("f.bin",), cap=64, total_cap=5, read_so_far=0
    ) == ("over-total", None, 0)


def test_read_scan_parts_mid_read_over_total_returns_bytes_read(
    tmp_path: Path, monkeypatch
):
    (tmp_path / "f.bin").write_bytes(b"01234567")
    real_fstat = os.fstat

    def short_fstat(fd):
        return _restat(real_fstat(fd), size=2)

    monkeypatch.setattr(file_checks.os, "fstat", short_fstat)
    monkeypatch.setattr(file_checks, "_READ_CHUNK", 2)

    assert file_checks._read_scan_parts(
        tmp_path, ("f.bin",), cap=100, total_cap=5, read_so_far=0
    ) == ("over-total", None, 6)


def test_read_scan_parts_a_shrunk_file_is_changed(tmp_path: Path, monkeypatch):
    (tmp_path / "f.bin").write_bytes(b"x")
    real_fstat = os.fstat

    def short_fstat(fd):
        return _restat(real_fstat(fd), size=5)

    monkeypatch.setattr(file_checks.os, "fstat", short_fstat)

    assert file_checks._read_scan_parts(
        tmp_path, ("f.bin",), cap=64, total_cap=64, read_so_far=0
    ) == ("changed", None, 1)


def test_read_scan_parts_growth_past_the_cap_is_over_cap(tmp_path: Path, monkeypatch):
    (tmp_path / "f.bin").write_bytes(b"01234567")
    real_fstat = os.fstat

    def short_fstat(fd):
        return _restat(real_fstat(fd), size=2)

    monkeypatch.setattr(file_checks.os, "fstat", short_fstat)

    # The read asks for cap + 1 - total, so it stops at five bytes, not a chunk.
    assert _scan(tmp_path, cap=4) == ("over-cap", None, 5)


def test_read_scan_parts_growth_within_the_size_is_changed(
    tmp_path: Path, monkeypatch
):
    (tmp_path / "f.bin").write_bytes(b"01234567")
    real_fstat = os.fstat

    def short_fstat(fd):
        return _restat(real_fstat(fd), size=6)

    monkeypatch.setattr(file_checks.os, "fstat", short_fstat)

    assert _scan(tmp_path, cap=64) == ("changed", None, 8)


def test_read_scan_parts_a_non_regular_target_is_changed(tmp_path: Path):
    (tmp_path / "sub").mkdir()

    assert file_checks._read_scan_parts(
        tmp_path, ("sub",), cap=64, total_cap=64, read_so_far=0
    ) == ("changed", None, 0)


def test_read_scan_parts_an_identity_mismatch_is_changed(
    tmp_path: Path, monkeypatch
):
    (tmp_path / "f.bin").write_bytes(b"x")
    real_fstat = os.fstat

    def replaced_fstat(fd):
        real = real_fstat(fd)
        return _restat(real, ino=real.st_ino + 1)

    def no_read(fd, count):
        raise AssertionError("an identity mismatch must not read")

    monkeypatch.setattr(file_checks.os, "fstat", replaced_fstat)
    monkeypatch.setattr(file_checks.os, "read", no_read)

    assert _scan(tmp_path, cap=64) == ("changed", None, 0)


def test_read_scan_parts_a_replaced_inode_after_the_read_is_changed(
    tmp_path: Path, monkeypatch
):
    if not file_checks._DIR_FD:
        pytest.skip(
            "dir_fd is unavailable on this host, so _post_read_stat returns None "
            "and the post-read identity check does not run"
        )
    (tmp_path / "f.bin").write_bytes(b"abcd")
    real_post = file_checks._post_read_stat

    def replaced_post(opened):
        real = real_post(opened)
        return _restat(real, ino=real.st_ino + 1)

    monkeypatch.setattr(file_checks, "_post_read_stat", replaced_post)

    assert _scan(tmp_path, cap=64) == ("changed", None, 4)


def test_read_scan_parts_a_missing_leaf_after_the_read_is_changed(
    tmp_path: Path, monkeypatch
):
    (tmp_path / "f.bin").write_bytes(b"abcd")

    def missing(opened):
        raise OSError(errno.ENOENT, "gone")

    monkeypatch.setattr(file_checks, "_post_read_stat", missing)

    assert _scan(tmp_path, cap=64) == ("changed", None, 4)


def test_read_scan_parts_another_post_read_error_is_unreadable(
    tmp_path: Path, monkeypatch
):
    (tmp_path / "f.bin").write_bytes(b"abcd")

    def failing(opened):
        raise OSError(errno.EIO, "io")

    monkeypatch.setattr(file_checks, "_post_read_stat", failing)

    assert _scan(tmp_path, cap=64) == ("unreadable", None, 4)


def test_read_scan_parts_a_read_error_is_unreadable(tmp_path: Path, monkeypatch):
    (tmp_path / "f.bin").write_bytes(b"abcd")

    def failing(fd, count):
        raise OSError(errno.EIO, "io")

    monkeypatch.setattr(file_checks.os, "read", failing)

    assert _scan(tmp_path, cap=64) == ("unreadable", None, 0)


def test_read_scan_parts_path_fallback_parses_a_clean_file(
    tmp_path: Path, monkeypatch
):
    (tmp_path / "f.bin").write_bytes(b"abcd")
    monkeypatch.setattr(file_checks, "_DIR_FD", False)

    state, data, size = _scan(tmp_path, cap=64)

    assert (state, data, size) == ("ok", b"abcd", 4)


def test_read_scan_parts_refuses_no_parts_and_a_missing_file(tmp_path: Path):
    assert file_checks._read_scan_parts(
        tmp_path, None, cap=64, total_cap=64, read_so_far=0
    ) == ("refused-path", None, 0)

    assert _scan(tmp_path, cap=64) == ("missing", None, 0)
