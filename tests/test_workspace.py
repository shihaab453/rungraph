"""Workspace document, members and read-only discovery."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from runevidence.workspace import (
    WORKSPACE_FILENAME,
    Discovery,
    WorkspaceError,
    discover,
    load_workspace,
)

MANIFEST = '{"schema_version": "0.1", "project": {"id": "p", "name": "p"}}'


def make_manifest(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "runevidence.json").write_text(MANIFEST, encoding="utf-8")


def write_workspace(root: Path, **overrides) -> Path:
    doc = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": [{"id": "a", "path": "a"}],
    }
    doc.update(overrides)
    path = root / WORKSPACE_FILENAME
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_a_minimal_workspace_loads(tmp_path: Path):
    make_manifest(tmp_path / "a")
    write_workspace(tmp_path)
    loaded = load_workspace(tmp_path)
    assert loaded.document.id == "study"
    assert loaded.members["a"].manifest is not None
    assert loaded.members["a"].error is None


def test_unknown_fields_are_refused(tmp_path: Path):
    make_manifest(tmp_path / "a")
    write_workspace(tmp_path, unexpected=True)
    with pytest.raises(WorkspaceError, match="invalid workspace"):
        load_workspace(tmp_path)


def test_duplicate_json_keys_are_refused(tmp_path: Path):
    make_manifest(tmp_path / "a")
    (tmp_path / WORKSPACE_FILENAME).write_text(
        '{"format":"rungraph-workspace","version":"0.1","id":"s","name":"S",'
        '"members":[{"id":"a","path":"a"}],"members":[]}',
        encoding="utf-8",
    )
    with pytest.raises(WorkspaceError, match="duplicate JSON key"):
        load_workspace(tmp_path)


def test_non_finite_numbers_are_refused(tmp_path: Path):
    make_manifest(tmp_path / "a")
    (tmp_path / WORKSPACE_FILENAME).write_text(
        '{"format":"rungraph-workspace","version":"0.1","id":"s","name":"S",'
        '"members":[{"id":"a","path":"a"}],"metadata":{"x":NaN}}',
        encoding="utf-8",
    )
    with pytest.raises(WorkspaceError, match="non-finite"):
        load_workspace(tmp_path)


def test_a_ref_has_exactly_one_form():
    from runevidence.workspace import Ref

    assert Ref(member="a", id="r1").text() == "a#r1"
    assert Ref(claim="c1").text() == "claim:c1"
    with pytest.raises(Exception):
        Ref()
    with pytest.raises(Exception):
        Ref(member="a", id="r1", claim="c1")


def test_duplicate_member_ids_are_refused(tmp_path: Path):
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "b")
    write_workspace(
        tmp_path,
        members=[{"id": "a", "path": "a"}, {"id": "a", "path": "b"}],
    )
    with pytest.raises(WorkspaceError, match="member IDs must be unique"):
        load_workspace(tmp_path)


def test_duplicate_manifest_by_path_is_refused(tmp_path: Path):
    make_manifest(tmp_path / "a")
    write_workspace(
        tmp_path,
        members=[{"id": "a", "path": "a"}, {"id": "b", "path": "a"}],
    )
    with pytest.raises(WorkspaceError, match="same"):
        load_workspace(tmp_path)


@pytest.mark.skipif(not hasattr(os, "link"), reason="hardlinks unavailable")
def test_duplicate_manifest_by_hardlink_is_refused(tmp_path: Path):
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "b")
    os.unlink(tmp_path / "b" / "runevidence.json")
    os.link(tmp_path / "a" / "runevidence.json", tmp_path / "b" / "runevidence.json")
    write_workspace(
        tmp_path,
        members=[{"id": "a", "path": "a"}, {"id": "b", "path": "b"}],
    )
    with pytest.raises(WorkspaceError, match="same manifest"):
        load_workspace(tmp_path)


def test_a_nested_member_is_refused(tmp_path: Path):
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "a" / "b")
    write_workspace(
        tmp_path,
        members=[{"id": "a", "path": "a"}, {"id": "b", "path": "a/b"}],
    )
    with pytest.raises(WorkspaceError, match="nested"):
        load_workspace(tmp_path)


def test_the_earliest_declared_outer_wins(tmp_path: Path):
    for name in ("w", "x", "y", "y/z", "x/z"):
        make_manifest(tmp_path / name)
    write_workspace(
        tmp_path,
        members=[
            {"id": "m0", "path": "w"},
            {"id": "m1", "path": "x"},
            {"id": "m2", "path": "y"},
            {"id": "m3", "path": "y/z"},
            {"id": "m4", "path": "x/z"},
        ],
    )
    with pytest.raises(WorkspaceError, match="member 'm4' is nested inside member 'm1'"):
        load_workspace(tmp_path)


def test_a_member_nested_in_two_members_names_the_earlier_outer(tmp_path: Path):
    for name in ("a/b/c", "a/b", "a"):
        make_manifest(tmp_path / name)
    write_workspace(
        tmp_path,
        members=[
            {"id": "m0", "path": "a/b/c"},
            {"id": "m1", "path": "a/b"},
            {"id": "m2", "path": "a"},
        ],
    )
    with pytest.raises(WorkspaceError, match="member 'm0' is nested inside member 'm1'"):
        load_workspace(tmp_path)


def test_the_immediate_parent_declared_last_still_names_the_earlier_outer(tmp_path: Path):
    for name in ("a/b/c", "a", "a/b"):
        make_manifest(tmp_path / name)
    write_workspace(
        tmp_path,
        members=[
            {"id": "m0", "path": "a/b/c"},
            {"id": "m1", "path": "a"},
            {"id": "m2", "path": "a/b"},
        ],
    )
    with pytest.raises(WorkspaceError, match="member 'm0' is nested inside member 'm1'"):
        load_workspace(tmp_path)


def test_the_scan_does_not_stop_at_the_nearest_ancestor(tmp_path: Path):
    for name in ("z", "a", "a/b/c", "a/b"):
        make_manifest(tmp_path / name)
    write_workspace(
        tmp_path,
        members=[
            {"id": "m0", "path": "z"},
            {"id": "m1", "path": "a"},
            {"id": "m2", "path": "a/b/c"},
            {"id": "m3", "path": "a/b"},
        ],
    )
    with pytest.raises(WorkspaceError, match="member 'm2' is nested inside member 'm1'"):
        load_workspace(tmp_path)


def test_the_earliest_inner_wins_for_a_shared_outer(tmp_path: Path):
    for name in ("a/c", "a/b", "a"):
        make_manifest(tmp_path / name)
    write_workspace(
        tmp_path,
        members=[
            {"id": "m0", "path": "a/c"},
            {"id": "m1", "path": "a/b"},
            {"id": "m2", "path": "a"},
        ],
    )
    with pytest.raises(WorkspaceError, match="member 'm0' is nested inside member 'm2'"):
        load_workspace(tmp_path)


def test_a_root_member_contains_a_later_member(tmp_path: Path):
    make_manifest(tmp_path)
    make_manifest(tmp_path / "x")
    write_workspace(
        tmp_path,
        members=[{"id": "m0", "path": "."}, {"id": "m1", "path": "x"}],
    )
    with pytest.raises(WorkspaceError, match="member 'm1' is nested inside member 'm0'"):
        load_workspace(tmp_path)


def test_a_root_member_declared_last_is_nested_in_the_earlier_member(tmp_path: Path):
    make_manifest(tmp_path)
    make_manifest(tmp_path / "x")
    write_workspace(
        tmp_path,
        members=[{"id": "m0", "path": "x"}, {"id": "m1", "path": "."}],
    )
    with pytest.raises(WorkspaceError, match="member 'm0' is nested inside member 'm1'"):
        load_workspace(tmp_path)


def test_a_lone_root_member_loads(tmp_path: Path):
    make_manifest(tmp_path)
    write_workspace(tmp_path, members=[{"id": "m0", "path": "."}])
    loaded = load_workspace(tmp_path)
    assert loaded.members["m0"].manifest is not None


def test_two_manifests_at_one_folder_are_refused_with_the_folder_text(tmp_path: Path):
    make_manifest(tmp_path / "a")
    (tmp_path / "a" / "one.json").write_text(MANIFEST, encoding="utf-8")
    (tmp_path / "a" / "two.json").write_text(MANIFEST, encoding="utf-8")
    write_workspace(
        tmp_path,
        members=[
            {"id": "m0", "path": "a", "manifest": "one.json"},
            {"id": "m1", "path": "a", "manifest": "two.json"},
        ],
    )
    with pytest.raises(WorkspaceError, match="members 'm0' and 'm1' resolve to the same folder"):
        load_workspace(tmp_path)


def test_a_trailing_slash_does_not_evade_the_scan(tmp_path: Path):
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "a" / "b")
    write_workspace(
        tmp_path,
        members=[{"id": "m0", "path": "a/"}, {"id": "m1", "path": "a/b"}],
    )
    with pytest.raises(WorkspaceError, match="member 'm1' is nested inside member 'm0'"):
        load_workspace(tmp_path)


def test_the_nesting_scan_resolves_each_member_once(tmp_path: Path, monkeypatch):
    from runevidence.workspace import Workspace, _resolve_members

    root = tmp_path / "root"
    root.mkdir()
    for index in range(40):
        make_manifest(root / f"m{index}")

    def document(count: int) -> Workspace:
        return Workspace.model_validate(
            {
                "format": "rungraph-workspace",
                "version": "0.1",
                "id": "flat",
                "name": "Flat",
                "members": [
                    {"id": f"m{index}", "path": f"m{index}"} for index in range(count)
                ],
            }
        )

    original = Path.resolve
    calls = {"count": 0}

    def counted(self, *args, **kwargs):
        calls["count"] += 1
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", counted)

    def count(members: int) -> int:
        calls["count"] = 0
        _resolve_members(root, document(members))
        return calls["count"]

    ten = count(10)
    twenty = count(20)
    forty = count(40)
    assert ten == 40
    assert ten < 100
    assert forty <= 2 * twenty + 4
    assert twenty < 20 * 20


def test_a_case_only_alias_is_refused_when_the_alias_check_is_active(
    tmp_path: Path, monkeypatch
):
    import runevidence.workspace as workspace_module

    make_manifest(tmp_path / "a")
    alias = tmp_path / "A"
    try:
        alias.mkdir()
    except FileExistsError:
        pytest.skip("host filesystem is case-insensitive: a and A share one folder")
    if os.path.samefile(tmp_path / "a", alias):
        pytest.skip("host filesystem is case-insensitive: a and A share one folder")
    (tmp_path / "a" / "one.json").write_text(MANIFEST, encoding="utf-8")
    (alias / "two.json").write_text(MANIFEST, encoding="utf-8")
    write_workspace(
        tmp_path,
        members=[
            {"id": "m0", "path": "a", "manifest": "one.json"},
            {"id": "m1", "path": "A", "manifest": "two.json"},
        ],
    )
    monkeypatch.setattr(workspace_module, "_is_case_insensitive", lambda: True)
    with pytest.raises(WorkspaceError, match="members 'm0' and 'm1' resolve to the same folder"):
        load_workspace(tmp_path)


@pytest.mark.skipif(os.name != "nt", reason="Windows drive-prefixed spelling only")
def test_a_windows_drive_prefixed_member_loads_with_the_relative_one(tmp_path: Path):
    drive = tmp_path.drive
    if len(drive) != 2 or drive[1] != ":":
        pytest.skip("workspace root is not on a two-character drive")
    make_manifest(tmp_path / "probe_a")
    make_manifest(tmp_path / "probe_a" / "y")
    write_workspace(
        tmp_path,
        members=[
            {"id": "m0", "path": f"{drive}/probe_a"},
            {"id": "m1", "path": "probe_a/y"},
        ],
    )
    loaded = load_workspace(tmp_path)
    assert set(loaded.members) == {"m0", "m1"}
    assert all(member.error is None for member in loaded.members.values())


@pytest.mark.skip(
    reason=(
        "the İ/i equality collision is impossible: 'İ'.lower() is not 'i' and "
        "lower-equality implies casefold-equality"
    )
)
def test_a_windows_casefold_collision_fixture_is_impossible():
    raise AssertionError("unreachable: the fixture cannot be built on any platform")


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink semantics")
def test_a_symlinked_manifest_is_refused(tmp_path: Path):
    make_manifest(tmp_path / "a")
    real = tmp_path / "a" / "real.json"
    real.write_text(MANIFEST, encoding="utf-8")
    (tmp_path / "a" / "runevidence.json").unlink()
    (tmp_path / "a" / "runevidence.json").symlink_to(real)
    write_workspace(tmp_path)
    with pytest.raises(WorkspaceError, match="symlink"):
        load_workspace(tmp_path)


def test_discovery_refuses_an_empty_root(tmp_path: Path):
    result = discover(tmp_path)
    assert result.errors and result.exit_code == 2


def test_discovery_assigns_sorted_provisional_ids(tmp_path: Path):
    make_manifest(tmp_path / "b")
    make_manifest(tmp_path / "a")
    result = discover(tmp_path)
    assert [m.id for m in result.members] == ["prov-a", "prov-b"]
    assert all(not m.stable for m in result.members)


def test_discovery_uses_stable_ids_from_the_document(tmp_path: Path):
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "b")
    write_workspace(
        tmp_path,
        members=[{"id": "alpha", "path": "a"}, {"id": "beta", "path": "b"}],
    )
    result = discover(tmp_path)
    assert {m.path: m.id for m in result.members} == {"a": "alpha", "b": "beta"}
    assert all(m.stable for m in result.members)


def test_discovery_keeps_a_declared_member_under_an_ignored_folder(tmp_path: Path):
    make_manifest(tmp_path / "build" / "exp")
    write_workspace(tmp_path, members=[{"id": "exp", "path": "build/exp"}])
    result = discover(tmp_path)
    assert [m.id for m in result.members] == ["exp"]


def test_discovery_reports_a_nested_manifest(tmp_path: Path):
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "a" / "b")
    result = discover(tmp_path)
    assert any("nested manifest" in error for error in result.errors)
    assert result.exit_code == 2


@pytest.mark.skipif(not hasattr(os, "link"), reason="hardlinks unavailable")
def test_discovery_reports_a_duplicate_manifest(tmp_path: Path):
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "b")
    os.unlink(tmp_path / "b" / "runevidence.json")
    os.link(tmp_path / "a" / "runevidence.json", tmp_path / "b" / "runevidence.json")
    result = discover(tmp_path)
    assert any("duplicate manifest" in error for error in result.errors)
    assert result.exit_code == 2


def test_a_member_at_the_workspace_root_is_allowed(tmp_path: Path):
    make_manifest(tmp_path)
    write_workspace(tmp_path, members=[{"id": "root", "path": "."}])
    loaded = load_workspace(tmp_path)
    assert loaded.members["root"].manifest is not None


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink semantics")
def test_a_member_folder_outside_the_workspace_is_refused(tmp_path: Path):
    outside = tmp_path / "outside"
    make_manifest(outside)
    root = tmp_path / "root"
    root.mkdir()
    (root / "a").symlink_to(outside, target_is_directory=True)
    write_workspace(root)
    with pytest.raises(WorkspaceError, match="outside the workspace"):
        load_workspace(root)


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink semantics")
def test_a_member_folder_with_a_symlinked_parent_is_refused(tmp_path: Path):
    root = tmp_path / "root"
    real = root / "real"
    make_manifest(real / "a")
    (root / "link").symlink_to(real, target_is_directory=True)
    write_workspace(root, members=[{"id": "a", "path": "link/a"}])
    with pytest.raises(WorkspaceError, match="symbolic link"):
        load_workspace(root)


def test_the_declared_manifest_filename_is_the_authority(tmp_path: Path):
    make_manifest(tmp_path / "a")
    custom = {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "p"},
        "runs": [{"id": "r"}],
        "results": [{"id": "m", "run_id": "r", "name": "score", "value": 99}],
    }
    (tmp_path / "a" / "custom.json").write_text(json.dumps(custom), encoding="utf-8")
    write_workspace(
        tmp_path, members=[{"id": "a", "path": "a", "manifest": "custom.json"}]
    )
    loaded = load_workspace(tmp_path)
    assert loaded.members["a"].error is None
    assert loaded.members["a"].manifest.results[0].value == 99


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink semantics")
def test_a_member_folder_swapped_after_the_check_is_unreadable(
    tmp_path: Path, monkeypatch
):
    import shutil

    import runevidence.workspace as workspace_module

    make_manifest(tmp_path / "a")
    write_workspace(tmp_path)
    outside = tmp_path / "outside"
    make_manifest(outside)
    real = workspace_module._member_folder

    def swap(root: Path, member) -> Path:
        folder = real(root, member)
        if member.id == "a":
            shutil.rmtree(folder)
            folder.symlink_to(outside, target_is_directory=True)
        return folder

    monkeypatch.setattr(workspace_module, "_member_folder", swap)
    loaded = load_workspace(tmp_path)

    assert loaded.members["a"].manifest is None
    assert loaded.members["a"].error
    assert "symbolic link" in loaded.members["a"].error or "safely" in loaded.members["a"].error


def test_discovery_refuses_too_many_folders(tmp_path: Path, monkeypatch):
    import runevidence.workspace as workspace_module

    monkeypatch.setattr(workspace_module, "MAX_DISCOVERY_FOLDERS", 2)
    make_manifest(tmp_path / "a")
    for name in ("b", "c"):
        (tmp_path / name).mkdir()
    result = discover(tmp_path)
    assert result.exit_code == 2
    assert any("folders" in error for error in result.errors)


def test_member_cap_is_rendered_from_the_tightened_limit(tmp_path: Path, monkeypatch):
    import runevidence.workspace as workspace_module

    monkeypatch.setattr(workspace_module, "MAX_MEMBERS", 2)
    for name in ("a", "b", "c"):
        make_manifest(tmp_path / name)
    two = [{"id": "a", "path": "a"}, {"id": "b", "path": "b"}]
    write_workspace(tmp_path, members=two)
    loaded = load_workspace(tmp_path)
    assert set(loaded.members) == {"a", "b"}

    three = two + [{"id": "c", "path": "c"}]
    write_workspace(tmp_path, members=three)
    with pytest.raises(WorkspaceError, match="at most 2 members are allowed"):
        load_workspace(tmp_path)
