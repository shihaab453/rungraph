"""The write-side workspace cap: one refusal seam for the five authoring routes.

The loader already refuses a raw document over ``MAX_WORKSPACE_BYTES``. This
module pins the same comparison and the same text on the write side:
``save_workspace``, the ``init`` pre-check (including ``--dry-run``) and the
``apply_patch`` dry-run arm. The refusals keep the delivered envelopes and
exits, and a size refusal happens before any staging file, replacement or
backup.

The read-refusal snapshot in ``test_read_refusal_matches_base_8e47452`` was
captured byte-for-byte from ``8e47452`` at the same absolute path. The error
envelope carries no path, so the pinned bytes are path-independent. The pinned
literal is LF text, so the comparison normalizes a child's Windows text-layer
CRLF through ``_lf``; the subprocess exit code and stderr stay raw.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from runevidence import rungraph_cli, workspace
from runevidence.rungraph_cli import main
from runevidence.workspace import (
    MAX_WORKSPACE_BYTES,
    Discovery,
    DiscoveredMember,
    Workspace,
    WorkspaceError,
    _load_workspace_core,
    _refuse_oversized_document,
    canonical_document,
    save_workspace,
)

CAP = 16 * 1024 * 1024
REFUSAL = f"workspace document is larger than {CAP} bytes"
WRITE_SIDE_ENV = "RUNEVIDENCE_SCALE_WRITE_SIDE_CAP"
WRITE_SIDE_REASON = (
    f"set {WRITE_SIDE_ENV}=1 to run the real on-disk write-side cap rows"
)
write_side = pytest.mark.skipif(
    os.environ.get(WRITE_SIDE_ENV) != "1", reason=WRITE_SIDE_REASON
)
posix_only = pytest.mark.skipif(
    os.name == "nt",
    reason="the folder lock is an fcntl flock (POSIX only); Windows yields no lock",
)
byte_pathnames_only = pytest.mark.skipif(
    os.name != "posix" or sys.platform == "darwin",
    reason=(
        "APFS rejects non-UTF-8 byte pathnames with EILSEQ; Windows cannot "
        "represent one either"
    ),
)

MANIFEST = {
    "schema_version": "0.1",
    "project": {"id": "p", "name": "p"},
    "runs": [{"id": "r"}],
    "artifacts": [
        {"id": "data", "path": "data.csv", "sha256": "0" * 64, "size_bytes": 1}
    ],
    "results": [{"id": "acc", "run_id": "r", "name": "accuracy", "value": 0.9}],
    "evidence": [
        {"id": "claim", "claim": "data is intact", "supports": ["data"], "contradicts": []}
    ],
}


def _workspace_document(path: str = "a", **overrides) -> dict:
    document = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "w",
        "name": "w",
        "members": [{"id": "a", "path": path}],
    }
    document.update(overrides)
    return document


def _sized_workspace(target: int) -> tuple[Workspace, bytes]:
    """A one-member workspace whose canonical encoding is exactly ``target``."""
    document = _workspace_document(description="")
    base = len(canonical_document(Workspace.model_validate(document)))
    padding = target - base
    assert padding >= 0, (base, target)
    document["description"] = "x" * padding
    document = Workspace.model_validate(document)
    data = canonical_document(document)
    assert len(data) == target
    return document, data


def _write_manifest(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "runevidence.json"
    path.write_text(json.dumps(MANIFEST), encoding="utf-8")
    return path


def _base_root(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "root"
    root.mkdir()
    _write_manifest(root / "a")
    assert main(["init", str(root), "--id", "study", "--name", "Study"]) == 0
    return root, hashlib.sha256((root / "rungraph.json").read_bytes()).hexdigest()


def _fake_discover(members: list[DiscoveredMember]):
    def fake(root: Path) -> Discovery:
        return Discovery(root=Path(root), members=members, errors=[])

    return fake


def _over_cap_members(path: str = "a" * 600) -> list[DiscoveredMember]:
    return [DiscoveredMember(path=path, id="m0", stable=True, loads=True)]


def _spy_opens(monkeypatch) -> list[Path]:
    """Record every ``Path.open`` target. The delivered finally unlink cannot
    hide a staging open because the open itself is recorded."""
    opened: list[Path] = []
    original = Path.open

    def spy(self, *args, **kwargs):
        opened.append(Path(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", spy)
    return opened


def _staging(path: Path) -> Path:
    return path.with_name(f".{path.name}.tmp-{os.getpid()}")


def _cap_below(monkeypatch, document: dict) -> int:
    """Patch the cap one byte under the patched document's canonical length."""
    target = Workspace.model_validate(document)
    cap = len(canonical_document(target)) - 1
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)
    return cap


def _envelope(out: str) -> dict:
    data = json.loads(out)
    assert data["format"] == "rungraph-error"
    return data


# --- the model counterexample and the helper text ---------------------------


def test_ten_thousand_member_model_is_over_cap_and_the_helper_refuses():
    path = "d/" * 851 + "d"
    assert len(path) == 1703
    document = _workspace_document(
        members=[{"id": f"m{index:05d}", "path": path} for index in range(10_000)]
    )
    model = Workspace.model_validate(document)
    data = canonical_document(model)

    assert len(data) == 18_130_184
    assert len(data) - MAX_WORKSPACE_BYTES == 1_352_968

    with pytest.raises(WorkspaceError) as refused:
        _refuse_oversized_document(data)
    assert str(refused.value) == REFUSAL


def test_loader_and_writer_refusal_text_is_byte_identical(tmp_path, monkeypatch):
    cap = 300
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)
    over = b"x" * (cap + 1)
    path = tmp_path / "rungraph.json"
    path.write_bytes(over)

    with pytest.raises(WorkspaceError) as loaded:
        _load_workspace_core(path)
    with pytest.raises(WorkspaceError) as written:
        _refuse_oversized_document(over)

    expected = b"workspace document is larger than 300 bytes"
    assert str(loaded.value).encode() == expected
    assert str(written.value).encode() == expected


# --- save_workspace straddle ------------------------------------------------


@pytest.mark.parametrize("delta", [-1, 0, 1], ids=["cap-1", "cap", "cap+1"])
def test_save_workspace_straddle(tmp_path, monkeypatch, delta):
    cap = 300
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)
    model, data = _sized_workspace(cap + delta)
    path = tmp_path / "rungraph.json"
    previous = b"previous authority bytes"
    path.write_bytes(previous)
    opened = _spy_opens(monkeypatch)
    staging = _staging(path)

    if delta == 1:
        with pytest.raises(WorkspaceError) as refused:
            save_workspace(model, path, None)
        assert str(refused.value) == f"workspace document is larger than {cap} bytes"
        assert path.read_bytes() == previous
        assert not staging.exists()
        assert not [target for target in opened if ".tmp-" in target.name]
        # The same refusal precedes the stale comparison for a direct caller.
        with pytest.raises(WorkspaceError) as stale:
            save_workspace(model, path, b"stale")
        assert str(stale.value) == f"workspace document is larger than {cap} bytes"
        assert path.read_bytes() == previous
    else:
        save_workspace(model, path, None)
        assert path.read_bytes() == data
        assert len(data) == cap + delta
        assert not staging.exists()


# --- init order, new path, precedence and dry-run ---------------------------


def test_init_force_refusal_keeps_document_and_backups(tmp_path, monkeypatch, capsys):
    cap = 400
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)
    root = tmp_path / "root"
    root.mkdir()
    existing = canonical_document(Workspace.model_validate(_workspace_document()))
    assert len(existing) <= cap
    (root / "rungraph.json").write_bytes(existing)
    (root / "rungraph.json.bak").write_bytes(b"older backup")

    copied: list[tuple] = []
    original_copy = shutil.copy2

    def copy_spy(*args, **kwargs):
        copied.append(args)
        return original_copy(*args, **kwargs)

    monkeypatch.setattr(rungraph_cli.shutil, "copy2", copy_spy)
    monkeypatch.setattr(rungraph_cli, "discover", _fake_discover(_over_cap_members()))
    opened = _spy_opens(monkeypatch)
    capsys.readouterr()

    assert main(["init", str(root), "--force", "--json"]) == 2
    out = capsys.readouterr().out
    envelope = _envelope(out)
    assert envelope["command"] == "init"
    assert envelope["error"]["code"] == "workspace"
    assert envelope["error"]["message"] == f"workspace document is larger than {cap} bytes"
    assert envelope["exit_code"] == 2

    assert (root / "rungraph.json").read_bytes() == existing
    assert (root / "rungraph.json.bak").read_bytes() == b"older backup"
    assert sorted(path.name for path in root.iterdir()) == [
        "rungraph.json",
        "rungraph.json.bak",
    ]
    assert copied == []
    assert not [target for target in opened if ".tmp-" in target.name]


def test_init_new_path_refusal_creates_nothing(tmp_path, monkeypatch, capsys):
    cap = 400
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setattr(rungraph_cli, "discover", _fake_discover(_over_cap_members()))
    opened = _spy_opens(monkeypatch)
    capsys.readouterr()

    assert main(["init", str(root), "--json"]) == 2
    envelope = _envelope(capsys.readouterr().out)
    assert envelope["command"] == "init"
    assert envelope["error"]["code"] == "workspace"

    assert list(root.iterdir()) == []
    assert not _staging(root / "rungraph.json").exists()
    assert not [target for target in opened if ".tmp-" in target.name]


def test_init_existing_document_without_force_reports_exists_before_size(
    tmp_path, monkeypatch, capsys
):
    cap = 400
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)
    root = tmp_path / "root"
    root.mkdir()
    existing = canonical_document(Workspace.model_validate(_workspace_document()))
    assert len(existing) <= cap
    (root / "rungraph.json").write_bytes(existing)
    monkeypatch.setattr(rungraph_cli, "discover", _fake_discover(_over_cap_members()))
    capsys.readouterr()

    assert main(["init", str(root), "--json"]) == 2
    envelope = _envelope(capsys.readouterr().out)
    assert envelope["command"] == "init"
    assert envelope["error"]["code"] == "exists"
    assert envelope["error"]["message"] == "rungraph.json already exists; use --force"
    assert (root / "rungraph.json").read_bytes() == existing


def test_init_existing_over_cap_document_fails_in_discovery_first(tmp_path, capsys):
    """RFC section 5/6 discovery precedence at the ``cmd_init`` level.

    ``discover`` loads an existing workspace document to read its declared
    members, so an over-cap document fails there before the size helper. A
    plain ``init`` reports the loader text; ``--force`` skips the first
    discovery mapping and reports ``no manifests found``. Neither creates a
    backup or staging file.
    """
    root = tmp_path / "root"
    root.mkdir()
    _write_manifest(root / "a")
    document = b"x" * (CAP + 1)
    (root / "rungraph.json").write_bytes(document)
    before = sorted(path.relative_to(root).as_posix() for path in root.rglob("*"))

    capsys.readouterr()
    assert main(["init", str(root), "--json"]) == 2
    envelope = _envelope(capsys.readouterr().out)
    assert envelope["command"] == "init"
    assert envelope["error"]["code"] == "discovery"
    assert envelope["error"]["message"] == REFUSAL
    assert envelope["exit_code"] == 2
    assert (root / "rungraph.json").read_bytes() == document
    assert not (root / "rungraph.json.bak").exists()
    assert not _staging(root / "rungraph.json").exists()

    capsys.readouterr()
    assert main(["init", str(root), "--force", "--json"]) == 2
    envelope = _envelope(capsys.readouterr().out)
    assert envelope["command"] == "init"
    assert envelope["error"]["code"] == "discovery"
    assert envelope["error"]["message"] == "no manifests found"
    assert envelope["exit_code"] == 2
    assert (root / "rungraph.json").read_bytes() == document
    assert not (root / "rungraph.json.bak").exists()
    assert not _staging(root / "rungraph.json").exists()
    assert sorted(path.relative_to(root).as_posix() for path in root.rglob("*")) == before


@posix_only
def test_init_size_refusal_precedes_busy_under_a_held_lock(tmp_path):
    """RFC section 10 probe 6: the delivered pre-check runs before the lock.

    The parent holds ``workspace_lock(root)``; the child runs the real
    ``cmd_init`` with a faked discovery over an over-cap member. A mutant that
    moves the pre-check after ``workspace_lock`` reports ``BUSY`` instead of the
    size text, so this row kills it.
    """
    root = tmp_path / "root"
    root.mkdir()
    cap = 400
    with workspace.workspace_lock(root):
        result = _init_child(root, member_path="a" * 600, cap=cap)

    assert result.returncode == 2
    out = result.stdout.decode("utf-8")
    envelope = _envelope(out)
    assert envelope["command"] == "init"
    assert envelope["error"]["code"] == "workspace"
    assert envelope["error"]["message"] == f"workspace document is larger than {cap} bytes"
    assert envelope["exit_code"] == 2
    assert "BUSY" not in out
    assert b"BUSY" not in result.stderr


def test_init_dry_run_refuses_an_over_cap_document(tmp_path, monkeypatch, capsys):
    cap = 400
    monkeypatch.setattr(workspace, "MAX_WORKSPACE_BYTES", cap)
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setattr(rungraph_cli, "discover", _fake_discover(_over_cap_members()))
    capsys.readouterr()

    assert main(["init", str(root), "--dry-run", "--json"]) == 2
    out = capsys.readouterr().out
    envelope = _envelope(out)
    assert envelope["command"] == "init"
    assert envelope["error"]["code"] == "workspace"
    assert envelope["error"]["message"] == f"workspace document is larger than {cap} bytes"
    assert "rungraph-init" not in out
    assert "Would write" not in out
    assert not (root / "rungraph.json").exists()


# --- unencodable init documents: delivered dry-run output, real residual ----


def test_init_dry_run_with_an_unencodable_discovered_path_keeps_its_plan(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "root"
    root.mkdir()
    members = [DiscoveredMember(path="bad\udcff", id="m0", stable=True, loads=True)]
    monkeypatch.setattr(rungraph_cli, "discover", _fake_discover(members))
    capsys.readouterr()

    assert main(["init", str(root), "--dry-run", "--json"]) == 0
    out = capsys.readouterr().out
    plan = json.loads(out)
    assert plan["format"] == "rungraph-init"
    assert plan["members"][0]["path"] == "bad\udcff"
    assert plan["written"] is False
    assert "rungraph-error" not in out


def test_init_dry_run_with_an_unencodable_name_keeps_its_plan(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setattr(rungraph_cli, "discover", _fake_discover(_over_cap_members("a")))
    capsys.readouterr()

    assert main(["init", str(root), "--dry-run", "--json", "--name", "bad\udcff"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out)["format"] == "rungraph-init"
    assert "rungraph-error" not in out


def test_force_init_dry_run_with_a_preserved_surrogate_manifest_keeps_its_plan(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "root"
    root.mkdir()
    existing = canonical_document(Workspace.model_validate(_workspace_document()))
    (root / "rungraph.json").write_bytes(existing)
    members = [
        DiscoveredMember(
            path="a",
            id="m0",
            stable=True,
            loads=True,
            manifest="bad\udcff.json",
        )
    ]
    monkeypatch.setattr(rungraph_cli, "discover", _fake_discover(members))
    capsys.readouterr()

    assert main(["init", str(root), "--force", "--dry-run", "--json"]) == 0
    out = capsys.readouterr().out
    plan = json.loads(out)
    assert plan["format"] == "rungraph-init"
    assert plan["members"][0]["manifest"] == "bad\udcff.json"
    assert "rungraph-error" not in out
    assert (root / "rungraph.json").read_bytes() == existing
    assert not (root / "rungraph.json.bak").exists()


def _init_child(
    root: Path,
    *,
    member_path: str = "a",
    manifest: str = "runevidence.json",
    extra: tuple[str, ...] = (),
    cap: int | None = None,
) -> subprocess.CompletedProcess:
    """Run ``cmd_init`` in a fresh child with a faked discovery result."""
    argv = ["init", str(root), "--json", *extra]
    cap_line = (
        f"workspace.MAX_WORKSPACE_BYTES = {cap!r}" if cap is not None else ""
    )
    source = textwrap.dedent(
        f"""
        from pathlib import Path

        from runevidence import rungraph_cli, workspace
        from runevidence.workspace import Discovery, DiscoveredMember

        {cap_line}
        rungraph_cli.discover = lambda root: Discovery(
            Path(root),
            [
                DiscoveredMember(
                    path={member_path!r},
                    id="m0",
                    stable=True,
                    loads=True,
                    manifest={manifest!r},
                )
            ],
            [],
        )
        raise SystemExit(rungraph_cli.main({argv!r}))
        """
    )
    return subprocess.run([sys.executable, "-c", source], capture_output=True)


def test_real_init_with_an_unencodable_discovered_path_exits_one(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    result = _init_child(root, member_path="bad\udcff")

    assert result.returncode == 1
    assert b"UnicodeEncodeError" in result.stderr
    assert b"rungraph-error" not in result.stdout
    assert not (root / "rungraph.json").exists()


def test_real_init_with_an_unencodable_name_exits_one(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    result = _init_child(root, extra=("--name", "bad\udcff"))

    assert result.returncode == 1
    assert b"UnicodeEncodeError" in result.stderr
    assert b"rungraph-error" not in result.stdout
    assert not (root / "rungraph.json").exists()


def test_real_force_init_with_a_preserved_surrogate_manifest_exits_one(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    existing = canonical_document(Workspace.model_validate(_workspace_document()))
    (root / "rungraph.json").write_bytes(existing)
    result = _init_child(
        root,
        manifest="bad\udcff.json",
        extra=("--force",),
    )

    assert result.returncode == 1
    assert b"UnicodeEncodeError" in result.stderr
    assert b"rungraph-error" not in result.stdout
    # The delivered copy runs before the save, so the backup is retained.
    assert (root / "rungraph.json").read_bytes() == existing
    assert (root / "rungraph.json.bak").read_bytes() == existing


@byte_pathnames_only
def test_init_surrogate_directory_basename_keeps_its_dry_run_plan(tmp_path, capsys):
    """RFC section 5 init basename case: the default name is the root name.

    On a POSIX filesystem that accepts raw non-UTF-8 byte pathnames (Linux,
    but not APFS on Darwin) a raw ``0xff`` byte in the directory name arrives
    in the model as a lone surrogate. The JSON dry-run plan escapes it and
    exits ``0``; the real write raises ``UnicodeEncodeError`` in
    ``save_workspace`` and exits ``1`` with no envelope.
    """
    root = tmp_path / ("bad" + "\udcff")
    root.mkdir()
    _write_manifest(root / "a")
    capsys.readouterr()

    assert main(["init", str(root), "--dry-run", "--json"]) == 0
    out = capsys.readouterr().out
    plan = json.loads(out)
    assert plan["format"] == "rungraph-init"
    assert plan["written"] is False
    assert "\udcff" in plan["path"]
    assert "\\udcff" in out
    assert "rungraph-error" not in out
    assert not (root / "rungraph.json").exists()

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "runevidence.rungraph_cli",
            "init",
            os.fsencode(root),
            "--json",
        ],
        capture_output=True,
    )

    assert result.returncode == 1
    assert b"UnicodeEncodeError" in result.stderr
    assert b"rungraph-error" not in result.stdout
    assert not (root / "rungraph.json").exists()


# --- authoring dry-run and write refusals ----------------------------------


def _patch_write(root: Path, patch_file: Path, *extra: str) -> int:
    return main(["patch", str(root), "--file", str(patch_file), *extra])


def test_patch_dry_run_and_write_refuse_over_cap(tmp_path, monkeypatch, capsys):
    root, sha = _base_root(tmp_path)
    current = json.loads((root / "rungraph.json").read_text(encoding="utf-8"))
    post = dict(current)
    post["description"] = "x" * 200
    cap = _cap_below(monkeypatch, post)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "description": "x" * 200}],
    }
    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps(patch), encoding="utf-8")
    before = (root / "rungraph.json").read_bytes()
    capsys.readouterr()

    assert _patch_write(root, patch_file, "--dry-run", "--json") == 2
    out = capsys.readouterr().out
    envelope = _envelope(out)
    assert envelope["command"] == "patch"
    assert envelope["error"]["code"] == "refused"
    assert envelope["error"]["message"] == f"workspace document is larger than {cap} bytes"
    assert "Would apply" not in out
    assert (root / "rungraph.json").read_bytes() == before

    opened = _spy_opens(monkeypatch)
    assert _patch_write(root, patch_file, "--json") == 2
    envelope = _envelope(capsys.readouterr().out)
    assert envelope["command"] == "patch"
    assert envelope["error"]["code"] == "refused"
    assert (root / "rungraph.json").read_bytes() == before
    assert not [target for target in opened if ".tmp-" in target.name]


def test_member_dry_run_refuses_an_over_cap_result(tmp_path, monkeypatch, capsys):
    root, sha = _base_root(tmp_path)
    _write_manifest(root / "c")
    current = json.loads((root / "rungraph.json").read_text(encoding="utf-8"))
    post = dict(current)
    post["members"] = current["members"] + [{"id": "c", "path": "c"}]
    cap = _cap_below(monkeypatch, post)
    before = (root / "rungraph.json").read_bytes()
    capsys.readouterr()

    assert (
        main(
            [
                "member",
                "add",
                str(root),
                "--id",
                "c",
                "--path",
                "c",
                "--expected-sha256",
                sha,
                "--dry-run",
                "--json",
            ]
        )
        == 2
    )
    out = capsys.readouterr().out
    envelope = _envelope(out)
    assert envelope["command"] == "member"
    assert envelope["error"]["code"] == "refused"
    assert envelope["error"]["message"] == f"workspace document is larger than {cap} bytes"
    assert "Would apply" not in out
    assert (root / "rungraph.json").read_bytes() == before


def test_claim_dry_run_refuses_an_over_cap_result(tmp_path, monkeypatch, capsys):
    root, sha = _base_root(tmp_path)
    claim = {"id": "w1", "claim": "x" * 200, "supports": [], "contradicts": []}
    current = json.loads((root / "rungraph.json").read_text(encoding="utf-8"))
    post = dict(current)
    post["claims"] = [claim]
    cap = _cap_below(monkeypatch, post)
    claim_file = tmp_path / "claim.json"
    claim_file.write_text(json.dumps(claim), encoding="utf-8")
    before = (root / "rungraph.json").read_bytes()
    capsys.readouterr()

    assert (
        main(
            [
                "claim",
                "add",
                str(root),
                "--file",
                str(claim_file),
                "--expected-sha256",
                sha,
                "--dry-run",
                "--json",
            ]
        )
        == 2
    )
    out = capsys.readouterr().out
    envelope = _envelope(out)
    assert envelope["command"] == "claim"
    assert envelope["error"]["code"] == "refused"
    assert envelope["error"]["message"] == f"workspace document is larger than {cap} bytes"
    assert "Would apply" not in out
    assert (root / "rungraph.json").read_bytes() == before


def test_relationship_dry_run_refuses_an_over_cap_result(tmp_path, monkeypatch, capsys):
    root, sha = _base_root(tmp_path)
    current = json.loads((root / "rungraph.json").read_text(encoding="utf-8"))
    member_id = current["members"][0]["id"]
    relationship = {
        "id": "r1",
        "type": "derived_from",
        "source": {"member": member_id, "id": "data"},
        "target": {"member": member_id, "id": "data"},
        "note": "x" * 500,
    }
    post = dict(current)
    post["relationships"] = [relationship]
    cap = _cap_below(monkeypatch, post)
    relationship_file = tmp_path / "relationship.json"
    relationship_file.write_text(json.dumps(relationship), encoding="utf-8")
    before = (root / "rungraph.json").read_bytes()
    capsys.readouterr()

    assert (
        main(
            [
                "relationship",
                "add",
                str(root),
                "--file",
                str(relationship_file),
                "--expected-sha256",
                sha,
                "--dry-run",
                "--json",
            ]
        )
        == 2
    )
    out = capsys.readouterr().out
    envelope = _envelope(out)
    assert envelope["command"] == "relationship"
    assert envelope["error"]["code"] == "refused"
    assert envelope["error"]["message"] == f"workspace document is larger than {cap} bytes"
    assert "Would apply" not in out
    assert (root / "rungraph.json").read_bytes() == before


# --- stale precedence and serialization residuals --------------------------


def test_initial_stale_sha_beats_size(tmp_path, monkeypatch, capsys):
    root, _sha = _base_root(tmp_path)
    current = json.loads((root / "rungraph.json").read_text(encoding="utf-8"))
    post = dict(current)
    post["description"] = "x" * 200
    _cap_below(monkeypatch, post)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": "0" * 64,
        "operations": [{"op": "set-workspace", "description": "x" * 200}],
    }
    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps(patch), encoding="utf-8")
    before = (root / "rungraph.json").read_bytes()
    capsys.readouterr()

    assert _patch_write(root, patch_file, "--json") == 2
    envelope = _envelope(capsys.readouterr().out)
    assert envelope["command"] == "patch"
    assert envelope["error"]["code"] == "refused"
    assert envelope["error"]["message"] == "stale workspace document; retry"
    assert (root / "rungraph.json").read_bytes() == before


def test_under_lock_stale_beats_size(tmp_path, monkeypatch, capsys):
    root, sha = _base_root(tmp_path)
    current = json.loads((root / "rungraph.json").read_text(encoding="utf-8"))
    post = dict(current)
    post["description"] = "x" * 200
    _cap_below(monkeypatch, post)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "description": "x" * 200}],
    }
    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps(patch), encoding="utf-8")
    original = workspace._validate_refs

    def rewrite_after_validation(*args, **kwargs):
        original(*args, **kwargs)
        path = root / "rungraph.json"
        path.write_bytes(path.read_bytes() + b" ")

    monkeypatch.setattr(workspace, "_validate_refs", rewrite_after_validation)
    capsys.readouterr()

    assert _patch_write(root, patch_file, "--json") == 2
    envelope = _envelope(capsys.readouterr().out)
    assert envelope["command"] == "patch"
    assert envelope["error"]["code"] == "refused"
    assert envelope["error"]["message"] == "stale workspace document; retry"


def test_patch_dry_run_keeps_the_plan_for_300_deep_metadata(tmp_path, capsys):
    root, sha = _base_root(tmp_path)
    value: object = 1
    for _ in range(300):
        value = [value]
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "metadata": {"deep": value}}],
    }
    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps(patch), encoding="utf-8")
    before = (root / "rungraph.json").read_bytes()
    capsys.readouterr()

    assert _patch_write(root, patch_file, "--dry-run", "--json") == 0
    out = capsys.readouterr().out
    plan = json.loads(out)
    assert plan["format"] == "rungraph-patch"
    assert plan["dry_run"] is True
    assert plan["written"] is False
    assert "rungraph-error" not in out
    assert (root / "rungraph.json").read_bytes() == before


def test_real_patch_with_300_deep_metadata_exits_one(tmp_path):
    root, sha = _base_root(tmp_path)
    value: object = 1
    for _ in range(300):
        value = [value]
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "metadata": {"deep": value}}],
    }
    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps(patch), encoding="utf-8")
    before = (root / "rungraph.json").read_bytes()

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "runevidence.rungraph_cli",
            "patch",
            str(root),
            "--file",
            str(patch_file),
            "--json",
        ],
        capture_output=True,
    )

    assert result.returncode == 1
    assert b"ValueError" in result.stderr
    assert b"rungraph-error" not in result.stdout
    assert (root / "rungraph.json").read_bytes() == before


def test_patch_dry_run_keeps_the_plan_for_a_lone_surrogate(tmp_path, capsys):
    """A lone surrogate in ``set-workspace`` metadata keeps the dry-run plan.

    ``canonical_document`` raises ``UnicodeEncodeError`` in the dry-run arm;
    the delivered catch keeps the success plan and exit ``0``. The real write
    still exits ``1`` with the traceback and no envelope, leaving the previous
    document bytes intact. This row kills removing the ``apply_patch`` dry-run
    catch or narrowing it below ``UnicodeEncodeError``; deleting only that name
    from the tuple is not a behavioral mutant because ``UnicodeEncodeError``
    subclasses ``ValueError``.
    """
    root, sha = _base_root(tmp_path)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "metadata": {"note": "bad\udcff"}}],
    }
    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps(patch), encoding="utf-8")
    before = (root / "rungraph.json").read_bytes()
    capsys.readouterr()

    assert _patch_write(root, patch_file, "--dry-run", "--json") == 0
    out = capsys.readouterr().out
    plan = json.loads(out)
    assert plan["format"] == "rungraph-patch"
    assert plan["dry_run"] is True
    assert plan["written"] is False
    assert "rungraph-error" not in out
    assert (root / "rungraph.json").read_bytes() == before

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "runevidence.rungraph_cli",
            "patch",
            str(root),
            "--file",
            str(patch_file),
            "--json",
        ],
        capture_output=True,
    )

    assert result.returncode == 1
    assert b"UnicodeEncodeError" in result.stderr
    assert b"rungraph-error" not in result.stdout
    assert (root / "rungraph.json").read_bytes() == before


# --- the read refusal matches the pinned snapshot byte-for-byte ------------


def _lf(data: bytes, windows: bool | None = None) -> bytes:
    """Normalize the child's Windows text-layer CRLF for a literal byte check.

    CPython's Windows ``TextIOWrapper`` translates every ``\\n`` the child
    writes to ``\\r\\n``. Only the pinned-literal comparison normalizes;
    any head-vs-base differential between two subprocesses stays raw. Pass
    ``windows`` explicitly to exercise the branch off Windows.
    """
    if windows is None:
        windows = os.name == "nt"
    if windows:
        return data.replace(b"\r\n", b"\n")
    assert b"\r" not in data, "POSIX output must not contain CR"
    return data


def test_the_lf_helper_normalizes_windows_crlf_and_rejects_it_on_posix():
    """The Windows text-layer branch runs in the default Linux suite."""
    crlf = b'{\r\n  "format": "rungraph-error"\r\n}'
    lf = b'{\n  "format": "rungraph-error"\n}'
    assert _lf(crlf, windows=True) == lf
    assert _lf(lf, windows=False) == lf
    with pytest.raises(AssertionError, match="must not contain CR"):
        _lf(crlf, windows=False)
    if os.name == "nt":
        assert _lf(crlf) == lf
    else:
        assert _lf(lf) == lf


READ_REFUSAL = (
    b"{\n"
    b'  "format": "rungraph-error",\n'
    b'  "version": "0.1",\n'
    b'  "command": "%s",\n'
    b'  "error": {\n'
    b'    "code": "workspace",\n'
    b'    "message": "workspace document is larger than 16777216 bytes"\n'
    b"  },\n"
    b'  "exit_code": 2\n'
    b"}\n"
)


@pytest.fixture(scope="module")
def over_cap_root(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("write-side-read-refusal")
    (root / "rungraph.json").write_bytes(b"x" * (CAP + 1))
    return root


@pytest.mark.parametrize(
    ("args", "command"),
    [
        (("validate", "--json"), "validate"),
        (("graph", "--format", "json"), "graph"),
        (("report", "--json"), "report"),
    ],
)
def test_read_refusal_matches_base_8e47452(over_cap_root, args, command):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "runevidence.rungraph_cli",
            *args,
            str(over_cap_root),
        ],
        capture_output=True,
    )

    assert result.returncode == 2
    assert _lf(result.stdout) == READ_REFUSAL % command.encode()
    assert result.stderr == b""


# --- opt-in real on-disk routes --------------------------------------------


@pytest.mark.scale
@write_side
def test_opt_in_real_ten_thousand_member_patch_refusal(tmp_path, capsys):
    """A hand-built 10,000-member document on disk through the real save seam.

    The over-cap result comes from a large ``set-workspace`` description on top
    of 10,000 real member folders, so ``apply_patch`` reads every member and
    reaches the real ``save_workspace`` seam without a 10,000-deep path tree.
    """
    root = tmp_path / "root"
    root.mkdir()
    manifest_text = json.dumps(
        {"schema_version": "0.1", "project": {"id": "p", "name": "p"}}
    )
    members = []
    for index in range(10_000):
        name = f"m{index:05d}"
        folder = root / name
        folder.mkdir()
        (folder / "runevidence.json").write_text(manifest_text, encoding="utf-8")
        members.append({"id": name, "path": name})
    document = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "w",
        "name": "w",
        "members": members,
    }
    data = canonical_document(Workspace.model_validate(document))
    (root / "rungraph.json").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    description = "d" * (CAP - len(data) + 4096)
    patch = {
        "format": "rungraph-patch",
        "version": "0.1",
        "expected_sha256": sha,
        "operations": [{"op": "set-workspace", "description": description}],
    }
    patch_file = tmp_path / "patch.json"
    patch_file.write_text(json.dumps(patch), encoding="utf-8")
    capsys.readouterr()

    assert _patch_write(root, patch_file, "--json") == 2
    envelope = _envelope(capsys.readouterr().out)
    assert envelope["command"] == "patch"
    assert envelope["error"]["code"] == "refused"
    assert envelope["error"]["message"] == REFUSAL
    assert (root / "rungraph.json").read_bytes() == data
    assert not list(root.glob(".rungraph.json.tmp-*"))


@pytest.mark.scale
@write_side
def test_opt_in_faked_discover_ten_thousand_member_init_refusal(
    tmp_path, monkeypatch, capsys
):
    """The 10,000-folder scan cap makes this shape impossible through normal
    discovery, so the init row fakes ``discover`` and drives the real
    ``cmd_init`` and ``save_workspace``. Recorded as an amendment to gate
    condition 8."""
    path = "d/" * 851 + "d"
    members = [
        DiscoveredMember(
            path=path,
            id=f"m{index:05d}",
            stable=True,
            loads=True,
        )
        for index in range(10_000)
    ]
    monkeypatch.setattr(rungraph_cli, "discover", _fake_discover(members))
    root = tmp_path / "root"
    root.mkdir()
    capsys.readouterr()

    assert main(["init", str(root), "--json"]) == 2
    envelope = _envelope(capsys.readouterr().out)
    assert envelope["command"] == "init"
    assert envelope["error"]["code"] == "workspace"
    assert envelope["error"]["message"] == REFUSAL
    assert not (root / "rungraph.json").exists()
    assert not list(root.glob(".rungraph.json.tmp-*"))
