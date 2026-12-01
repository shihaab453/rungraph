"""R (discover declared-manifest load): differential and pinning suite.

The design is ``docs/discover-declared-load-rfc.md``. This module is the
default-suite differential proof of sections 4.6 and 8 and asserts behavior and
I/O counts, not memory.

Two arms:

* the pre-R wrapper arm runs the head CLI in a fresh child process, with a
  wrapper installed over ``_load_workspace_core`` that calls the full
  ``load_workspace`` (the pre-R behavior). Raw stdout, stderr, exit code, the
  written ``rungraph.json`` bytes and the ``.bak`` bytes are compared. The
  wrapper is the loop-removal proof, not a base comparison.
* the base-source arm runs a materialized ``11432aa`` worktree in a fresh
  child process at the same absolute fixture path. It is skipped when
  ``RUNEVIDENCE_DIFF_BASE`` is unset; CI sets it unconditionally and a set but
  invalid path fails rather than skips.

The head CLI itself runs once per scenario for the whole session. Both arms
reuse those captured bytes and rebuild the fixture at that same absolute path
before they spawn their child, so a writing row (``init`` and ``init --force``)
still starts from the same prior state.

Every row carries a ``rungraph.json`` unless it is explicitly a flat or empty
control, because a tree without a document never calls the core.
"""

from __future__ import annotations

import ast
import errno
import gc
import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import time
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

import runevidence
import runevidence.workspace as workspace_module
from runevidence.workspace import (
    LoadedWorkspace,
    WORKSPACE_FILENAME,
    WorkspaceError,
    discover,
    load_workspace,
)

REPO = Path(__file__).resolve().parents[1]
HEAD_SRC = REPO / "src"
TENSORBOARD_SRC = REPO / "packages" / "runevidence-tensorboard" / "src"
BASE_COMMIT = "11432aae12882ccb180493e77601bd75a656127b"
BASE_ENV = "RUNEVIDENCE_DIFF_BASE"

CLEAN = {
    "schema_version": "0.1",
    "project": {"id": "p", "name": "P"},
}
BROKEN_CHECK = {
    "schema_version": "0.1",
    "project": {"id": "p", "name": "P"},
    "runs": [{"id": "r"}],
    "artifacts": [
        {"id": "data", "path": "data.csv", "sha256": "0" * 64, "size_bytes": 1}
    ],
    "results": [{"id": "acc", "run_id": "r", "name": "accuracy", "value": 0.9}],
    "evidence": [
        {
            "id": "claim",
            "claim": "data is intact",
            "supports": ["data"],
            "contradicts": [],
        }
    ],
}


# --- fixture builders ------------------------------------------------------


def _write_manifest(folder: Path, document: dict, name: str = "runevidence.json") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(document), encoding="utf-8")


def _document_bytes(document: dict, *, ensure_ascii: bool = True) -> bytes:
    return json.dumps(
        document, separators=(",", ":"), ensure_ascii=ensure_ascii
    ).encode("utf-8")


def _declared(
    root: Path,
    entries: list[dict],
    *,
    document: bool = True,
    ensure_ascii: bool = True,
    write_manifests: bool = True,
) -> None:
    if write_manifests:
        for entry in entries:
            relative = entry["path"]
            folder = root if relative == "." else root / relative
            _write_manifest(
                folder,
                entry.get("document", CLEAN),
                entry.get("manifest", "runevidence.json"),
            )
    if document:
        declared = [
            {key: entry[key] for key in ("id", "path", "manifest") if key in entry}
            for entry in entries
        ]
        payload = {
            "format": "rungraph-workspace",
            "version": "0.1",
            "id": "study",
            "name": "Study",
            "members": declared,
        }
        (root / WORKSPACE_FILENAME).write_bytes(
            _document_bytes(payload, ensure_ascii=ensure_ascii)
        )


def _linear(count: int = 12, **entry) -> list[dict]:
    return [
        {"id": f"m{index:05d}", "path": f"member-{index:05d}", **entry}
        for index in range(count)
    ]


def build_flat(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for index in range(3):
        _write_manifest(root / f"member-{index:05d}", CLEAN)


def build_declared(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(root, _linear())


def build_declared_ignored(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(
        root,
        [
            {"id": f"m{index:05d}", "path": f"node_modules/project-{index:03d}"}
            for index in range(6)
        ],
    )


def build_declared_root_member(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(root, [{"id": "root", "path": "."}])


def build_empty(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)


def build_declared_members(root: Path) -> None:
    """A fresh tree with valid member manifests but no workspace document."""
    root.mkdir(parents=True, exist_ok=True)
    for index in range(3):
        _write_manifest(root / f"member-{index:05d}", CLEAN)


def build_ignored_missing(root: Path) -> None:
    """A declared member folder exists under an ignored directory.

    The folder is present and its declared manifest is absent, so the loader
    stops at the delivered ``_manifest_path`` refusal rather than at a missing
    folder.
    """
    root.mkdir(parents=True, exist_ok=True)
    _declared(
        root,
        [{"id": "gone", "path": "node_modules/gone"}],
        write_manifests=False,
    )
    (root / "node_modules" / "gone").mkdir(parents=True)


def build_duplicate_manifest(root: Path) -> None:
    """Two folders share one manifest inode, reached by the duplicate pass.

    The workspace document declares only ``a``. ``b`` is scanned, so the
    loader's same-manifest check does not fire first and the duplicate pass
    emits ``duplicate manifest:`` for the pair.
    """
    root.mkdir(parents=True, exist_ok=True)
    _write_manifest(root / "a", CLEAN)
    _write_manifest(root / "b", CLEAN)
    (root / "b" / "runevidence.json").unlink()
    try:
        os.link(root / "a" / "runevidence.json", root / "b" / "runevidence.json")
    except OSError:
        pytest.skip("hardlinks are unavailable on this filesystem")
    _declared(root, [{"id": "a", "path": "a"}], write_manifests=False)


def build_declared_scanned(root: Path) -> None:
    """One declared member plus two scanned manifests (manifest/folder caps)."""
    root.mkdir(parents=True, exist_ok=True)
    _declared(root, [{"id": "declared", "path": "declared"}])
    _write_manifest(root / "scanned-one", CLEAN)
    _write_manifest(root / "scanned-two", CLEAN)


def build_declared_nested(root: Path) -> None:
    """One declared member plus a scanned nested pair (nesting cap)."""
    root.mkdir(parents=True, exist_ok=True)
    _declared(root, [{"id": "declared", "path": "declared"}])
    _write_manifest(root / "nest", CLEAN)
    _write_manifest(root / "nest" / "child", CLEAN)


def build_declared_scanned_nested(root: Path) -> None:
    """A declared tree plus scanned nested members and an earlier load error."""
    root.mkdir(parents=True, exist_ok=True)
    _declared(root, [{"id": "declared", "path": "declared"}])
    bad = root / "aaa-bad"
    bad.mkdir()
    (bad / "runevidence.json").write_bytes(b"{not json")
    _write_manifest(root / "nest", CLEAN)
    _write_manifest(root / "nest" / "child", CLEAN)


def build_windows_case_variant(root: Path) -> None:
    """Two declarations whose only difference is the case of the folder.

    On a case-insensitive filesystem both spellings name one physical folder,
    so the delivered same-folder refusal must fire.
    """
    root.mkdir(parents=True, exist_ok=True)
    folder = root / "probe_a"
    folder.mkdir()
    (folder / "one.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    (folder / "two.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    if not (root / "PROBE_A").is_dir():
        pytest.skip("host filesystem is case-sensitive: PROBE_A is a distinct folder")
    _declared(
        root,
        [
            {"id": "m0", "path": "probe_a", "manifest": "one.json"},
            {"id": "m1", "path": "PROBE_A", "manifest": "two.json"},
        ],
        write_manifests=False,
    )


def build_windows_drive_prefixed(root: Path) -> None:
    """A member declared with a drive-prefixed spelling beside the relative one."""
    root.mkdir(parents=True, exist_ok=True)
    drive = root.resolve().drive
    if len(drive) != 2 or drive[1] != ":":
        pytest.skip("workspace root is not on a two-character drive")
    _write_manifest(root / "probe_a", CLEAN)
    _write_manifest(root / "probe_a" / "y", CLEAN)
    _declared(
        root,
        [
            {"id": "m0", "path": f"{drive}/probe_a"},
            {"id": "m1", "path": "probe_a/y"},
        ],
        write_manifests=False,
    )


def build_windows_junction_alias(root: Path) -> None:
    """A declared member reached through a real Windows directory junction."""
    from conftest import make_dir_link

    root.mkdir(parents=True, exist_ok=True)
    target = root / "node_modules" / "pkg"
    _write_manifest(target, CLEAN)
    if not make_dir_link(root / "alias", target):
        pytest.skip("platform refused a disposable directory junction")
    _declared(root, [{"id": "alias", "path": "alias"}], write_manifests=False)


def build_check_clean(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(root, _linear(count=3))


def build_check_error(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(root, _linear(count=3, document=BROKEN_CHECK))


def build_check_mixed(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(
        root,
        [
            {"id": "m00000", "path": "member-00000", "document": BROKEN_CHECK},
        ],
    )
    bad = root / "zz-bad"
    bad.mkdir()
    (bad / "runevidence.json").write_bytes(b"{not json")


def build_loader_refusal(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    folder = root / "dup"
    folder.mkdir()
    (folder / "one.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    (folder / "two.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    _declared(
        root,
        [
            {"id": "a", "path": "dup", "manifest": "one.json"},
            {"id": "b", "path": "dup", "manifest": "two.json"},
        ],
        document=False,
    )
    payload = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": [
            {"id": "a", "path": "dup", "manifest": "one.json"},
            {"id": "b", "path": "dup", "manifest": "two.json"},
        ],
    }
    (root / WORKSPACE_FILENAME).write_bytes(_document_bytes(payload))


def build_discovery_error_with_members(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(root, [{"id": "m00000", "path": "member-00000"}])
    bad = root / "zz-bad"
    bad.mkdir()
    (bad / "runevidence.json").write_bytes(b"{not json")


def build_declared_cjk(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(
        root,
        [
            {"id": f"m{index:05d}", "path": "\u4e2d" * 15 + f"{index:03d}"}
            for index in range(200)
        ],
        ensure_ascii=False,
    )


def build_declared_apos(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(
        root,
        [
            {"id": f"m{index:05d}", "path": f"a'b-{index:03d}"}
            for index in range(200)
        ],
    )


def build_declared_astral(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _declared(
        root,
        [
            {"id": f"m{index:05d}", "path": "\U0001f600" * 4 + f"-{index:03d}"}
            for index in range(200)
        ],
        ensure_ascii=False,
    )


def build_parity_faults(root: Path) -> None:
    """Declared manifests that reach the removed loop's three caught families."""
    root.mkdir(parents=True, exist_ok=True)
    entries = [
        {"id": "bad-json", "path": "bad-json"},
        {"id": "schema", "path": "schema"},
        {"id": "non-utf8", "path": "non-utf8"},
        {"id": "deep", "path": "deep"},
    ]
    for entry in entries:
        (root / entry["path"]).mkdir()
    (root / "bad-json" / "runevidence.json").write_bytes(b"{not json")
    (root / "schema" / "runevidence.json").write_bytes(
        json.dumps({"schema_version": "0.1", "project": {"id": "!", "name": ""}}).encode()
    )
    (root / "non-utf8" / "runevidence.json").write_bytes(
        b'{"schema_version": "0.1", "project": {"id": "p", "name": "\xff"}}'
    )
    (root / "deep" / "runevidence.json").write_bytes(
        b'{"schema_version": "0.1", "project": {"id": "p", "name": "P"},'
        b'"runs": [], "metadata": ' + b"[" * 5_000 + b"0" + b"]" * 5_000 + b"}"
    )
    payload = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": entries,
    }
    (root / WORKSPACE_FILENAME).write_bytes(_document_bytes(payload))


@dataclass(frozen=True)
class Scenario:
    name: str
    argv: tuple[str, ...]
    build: Callable[[Path], None]
    windows: bool = False


def _s(
    name: str,
    argv: tuple[str, ...],
    build: Callable[[Path], None],
    *,
    windows: bool = False,
) -> Scenario:
    return Scenario(name=name, argv=argv, build=build, windows=windows)


SCENARIOS = (
    # discover text
    _s("discover-text-declared", ("discover", "{root}"), build_declared),
    _s("discover-text-flat", ("discover", "{root}"), build_flat),
    _s("discover-text-ignored", ("discover", "{root}"), build_declared_ignored),
    _s("discover-text-root-member", ("discover", "{root}"), build_declared_root_member),
    _s("discover-text-empty", ("discover", "{root}"), build_empty),
    # discover --json
    _s("discover-json-declared", ("discover", "--json", "{root}"), build_declared),
    _s("discover-json-mixed", ("discover", "--json", "{root}"), build_check_mixed),
    _s("discover-json-ignored-missing", ("discover", "--json", "{root}"), build_ignored_missing),
    _s("discover-json-cjk", ("discover", "--json", "{root}"), build_declared_cjk),
    _s("discover-json-apos", ("discover", "--json", "{root}"), build_declared_apos),
    _s("discover-json-astral", ("discover", "--json", "{root}"), build_declared_astral),
    _s("discover-json-parity-faults", ("discover", "--json", "{root}"), build_parity_faults),
    _s("discover-json-declared-scanned-nested", ("discover", "--json", "{root}"), build_declared_scanned_nested),
    _s("discover-json-duplicate-manifest", ("discover", "--json", "{root}"), build_duplicate_manifest),
    # Windows-only rows (the base-source arm runs them on the Windows leg)
    _s(
        "discover-json-windows-case-variant",
        ("discover", "--json", "{root}"),
        build_windows_case_variant,
        windows=True,
    ),
    _s(
        "discover-json-windows-drive-prefixed",
        ("discover", "--json", "{root}"),
        build_windows_drive_prefixed,
        windows=True,
    ),
    _s(
        "discover-json-windows-junction-alias",
        ("discover", "--json", "{root}"),
        build_windows_junction_alias,
        windows=True,
    ),
    # discover --check
    _s("discover-check-clean", ("discover", "--check", "{root}"), build_check_clean),
    _s("discover-check-error", ("discover", "--check", "{root}"), build_check_error),
    _s("discover-check-refused", ("discover", "--check", "{root}"), build_loader_refusal),
    _s("discover-check-mixed", ("discover", "--check", "{root}"), build_check_mixed),
    # discover --check --json
    _s("discover-check-json-error", ("discover", "--check", "--json", "{root}"), build_check_error),
    _s("discover-check-json-mixed", ("discover", "--check", "--json", "{root}"), build_check_mixed),
    # init
    _s("init-fresh", ("init", "{root}", "--id", "study", "--name", "Study"), build_declared_members),
    _s("init-fresh-json", ("init", "{root}", "--id", "study", "--name", "Study", "--json"), build_declared_members),
    _s("init-existing", ("init", "{root}", "--id", "study", "--name", "Study"), build_declared),
    _s("init-dry-run", ("init", "{root}", "--id", "study", "--name", "Study", "--dry-run"), build_declared_members),
    _s("init-dry-run-json", ("init", "{root}", "--id", "study", "--name", "Study", "--dry-run", "--json"), build_declared_members),
    # init --force
    _s("init-force-prior", ("init", "{root}", "--id", "study", "--name", "Study", "--force"), build_declared),
    _s("init-force-prior-json", ("init", "{root}", "--id", "study", "--name", "Study", "--force", "--json"), build_declared),
    _s("init-force-fresh", ("init", "{root}", "--id", "study", "--name", "Study", "--force"), build_flat),
    _s("init-force-discovery-error", ("init", "{root}", "--id", "study", "--name", "Study", "--force"), build_discovery_error_with_members),
    _s("init-force-loader-refusal", ("init", "{root}", "--id", "study", "--name", "Study", "--force"), build_ignored_missing),
    _s("init-force-empty", ("init", "{root}", "--id", "study", "--name", "Study", "--force"), build_empty),
)


def _scenario(name: str) -> Scenario:
    for item in SCENARIOS:
        if item.name == name:
            return item
    raise AssertionError(f"no scenario named {name!r}")


WRAPPER_CHILD = r"""
import json
import os
import sys
from pathlib import Path

pre_r = sys.argv.pop(1) == "1"

from runevidence import workspace

for name, value in json.loads(os.environ.get("RUNEVIDENCE_TEST_SEAMS", "{}")).items():
    setattr(workspace, name, value)

reads = [0]
_real_read = workspace.read_member_manifest


def _counted_read(*args, **kwargs):
    reads[0] += 1
    return _real_read(*args, **kwargs)


if os.environ.get("RUNEVIDENCE_TEST_READ_OSERROR") == "1":
    def _failing_read(*args, **kwargs):
        reads[0] += 1
        raise OSError("injected read failure")

    workspace.read_member_manifest = _failing_read
else:
    workspace.read_member_manifest = _counted_read

if pre_r:
    _real_core = workspace._load_workspace_core

    def _pre_r_core(target):
        workspace._load_workspace_core = _real_core
        try:
            loaded = workspace.load_workspace(target)
        finally:
            workspace._load_workspace_core = _pre_r_core
        return loaded.root, loaded.path, loaded.document, loaded.members

    workspace._load_workspace_core = _pre_r_core

from runevidence.rungraph_cli import main

_code = main(sys.argv[1:])
_count_path = os.environ.get("RUNEVIDENCE_TEST_COUNT_FILE")
if _count_path:
    Path(_count_path).write_text(
        json.dumps({"read_member_manifest": reads[0]}), encoding="utf-8"
    )
raise SystemExit(_code)
"""


def _environment(source_root: Path) -> dict[str, str]:
    """The child environment for one source tree.

    The source root is prepended, so a ``-m`` run never resolves a different
    installed ``runevidence`` package.
    """
    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")
    parts = [str(source_root / "src"), str(source_root / "packages" / "runevidence-tensorboard" / "src")]
    if existing:
        parts.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(parts)
    return environment


def _invoke(
    source_root: Path,
    arguments: list[str],
    cwd: Path,
    *,
    wrapper: str,
    seams: dict | None = None,
    read_oserror: bool = False,
    count_path: Path | None = None,
) -> subprocess.CompletedProcess:
    environment = _environment(source_root)
    if seams:
        environment["RUNEVIDENCE_TEST_SEAMS"] = json.dumps(seams)
    if read_oserror:
        environment["RUNEVIDENCE_TEST_READ_OSERROR"] = "1"
    if count_path is not None:
        environment["RUNEVIDENCE_TEST_COUNT_FILE"] = str(count_path)
    if wrapper == "plain" and count_path is None:
        command = [sys.executable, "-m", "runevidence.rungraph_cli", *arguments]
    else:
        flag = "1" if wrapper == "pre-r" else "0"
        command = [sys.executable, "-c", WRAPPER_CHILD, flag, *arguments]
    return subprocess.run(
        command,
        cwd=str(cwd),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=300,
        check=False,
    )


def _snapshot(root: Path) -> tuple[bytes | None, tuple[tuple[str, bytes], ...]]:
    document = root / WORKSPACE_FILENAME
    written = document.read_bytes() if document.is_file() else None
    backups = tuple(
        sorted(
            (path.name, path.read_bytes())
            for path in root.glob(WORKSPACE_FILENAME + ".bak*")
            if path.is_file()
        )
    )
    return written, backups


def _one_run(
    scenario: Scenario,
    root: Path,
    cwd: Path,
    source_root: Path,
    *,
    wrapper: str,
    seams: dict | None = None,
    read_oserror: bool = False,
    count_path: Path | None = None,
) -> tuple[subprocess.CompletedProcess, bytes | None, tuple[tuple[str, bytes], ...]]:
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    scenario.build(root)
    arguments = [part.replace("{root}", str(root)) for part in scenario.argv]
    completed = _invoke(
        source_root,
        arguments,
        cwd,
        wrapper=wrapper,
        seams=seams,
        read_oserror=read_oserror,
        count_path=count_path,
    )
    return (completed, *_snapshot(root))


def _read_count(path: Path) -> int:
    return json.loads(path.read_text(encoding="utf-8"))["read_member_manifest"]


def _report(result: tuple) -> str:
    completed, written, backups = result
    return (
        f"exit={completed.returncode}\n"
        f"stdout={completed.stdout!r}\n"
        f"stderr={completed.stderr!r}\n"
        f"written={written!r}\n"
        f"backups={backups!r}"
    )


@pytest.fixture(scope="session")
def head_for(tmp_path_factory):
    """Run the head CLI once per scenario and return its raw bytes and root.

    The pre-R wrapper arm and the base-source arm both compare against this one
    run, so a scenario spawns three children instead of four. Each arm rebuilds
    the fixture at the same absolute path before its child starts, which keeps
    the writing rows independent and the paths in the output identical.
    """
    cache: dict[str, tuple[tuple, Path]] = {}

    def run(scenario: Scenario):
        if scenario.name not in cache:
            directory = tmp_path_factory.mktemp(f"head-{scenario.name}")
            root = directory / "fixture"
            cwd = directory / "outside"
            cwd.mkdir()
            result = _one_run(scenario, root, cwd, REPO, wrapper="plain")
            cache[scenario.name] = (result, root)
        return cache[scenario.name]

    return run


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[item.name for item in SCENARIOS])
def test_pre_r_wrapper_matches_head_bytes(scenario: Scenario, head_for):
    """Removing the ``load_workspace`` member loop changes no outward byte."""
    if scenario.windows and os.name != "nt":
        pytest.skip("Windows-only row; the Windows leg runs it")
    head, root = head_for(scenario)
    cwd = root.parent / "outside"
    wrapped = _one_run(scenario, root, cwd, REPO, wrapper="pre-r")
    assert _report(wrapped) == _report(head)
    assert wrapped[0].returncode == head[0].returncode


def _run_built(
    scenario: Scenario,
    root: Path,
    cwd: Path,
    *,
    source_root: Path = REPO,
    wrapper: str = "plain",
) -> tuple[subprocess.CompletedProcess, bytes | None, tuple[tuple[str, bytes], ...]]:
    arguments = [part.replace("{root}", str(root)) for part in scenario.argv]
    completed = _invoke(source_root, arguments, cwd, wrapper=wrapper)
    return (completed, *_snapshot(root))


def test_init_fresh_writes_a_document(tmp_path: Path):
    """A tree without ``rungraph.json`` takes the fresh write branch."""
    scenario = _s(
        "init-fresh",
        ("init", "{root}", "--id", "study", "--name", "Study"),
        build_declared_members,
    )
    root = tmp_path / "fixture"
    cwd = tmp_path / "outside"
    cwd.mkdir()
    completed, written, backups = _one_run(scenario, root, cwd, REPO, wrapper="plain")
    assert completed.returncode == 0, completed.stderr
    assert b"Wrote" in completed.stdout
    assert written is not None
    document = json.loads(written)
    assert document["id"] == "study"
    assert sorted(member["path"] for member in document["members"]) == [
        "member-00000",
        "member-00001",
        "member-00002",
    ]
    assert backups == ()


def test_init_fresh_json_reports_the_write(tmp_path: Path):
    scenario = _s(
        "init-fresh-json",
        ("init", "{root}", "--id", "study", "--name", "Study", "--json"),
        build_declared_members,
    )
    root = tmp_path / "fixture"
    cwd = tmp_path / "outside"
    cwd.mkdir()
    completed, written, backups = _one_run(scenario, root, cwd, REPO, wrapper="plain")
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["format"] == "rungraph-init"
    assert payload["written"] is True
    assert payload["backup"] is None
    assert written is not None
    assert len(payload["members"]) == 3
    assert backups == ()


def test_init_dry_run_writes_nothing(tmp_path: Path):
    scenario = _s(
        "init-dry-run",
        ("init", "{root}", "--id", "study", "--name", "Study", "--dry-run"),
        build_declared_members,
    )
    root = tmp_path / "fixture"
    cwd = tmp_path / "outside"
    cwd.mkdir()
    completed, written, backups = _one_run(scenario, root, cwd, REPO, wrapper="plain")
    assert completed.returncode == 0, completed.stderr
    assert b"Would write" in completed.stdout
    assert b"with 3 members" in completed.stdout
    assert written is None
    assert backups == ()


def test_init_dry_run_json_writes_nothing(tmp_path: Path):
    scenario = _s(
        "init-dry-run-json",
        (
            "init",
            "{root}",
            "--id",
            "study",
            "--name",
            "Study",
            "--dry-run",
            "--json",
        ),
        build_declared_members,
    )
    root = tmp_path / "fixture"
    cwd = tmp_path / "outside"
    cwd.mkdir()
    completed, written, backups = _one_run(scenario, root, cwd, REPO, wrapper="plain")
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["written"] is False
    assert payload["backup"] is None
    assert written is None
    assert backups == ()


def test_init_existing_refuses_without_writing(tmp_path: Path):
    scenario = _s(
        "init-existing",
        ("init", "{root}", "--id", "study", "--name", "Study"),
        build_declared,
    )
    root = tmp_path / "fixture"
    cwd = tmp_path / "outside"
    cwd.mkdir()
    scenario.build(root)
    before = (root / WORKSPACE_FILENAME).read_bytes()
    completed, written, backups = _run_built(scenario, root, cwd)
    assert completed.returncode == 2
    payload = json.loads(completed.stdout)
    assert payload["error"]["code"] == "exists"
    assert "already exists" in payload["error"]["message"]
    assert written == before
    assert backups == ()


def test_init_force_prior_writes_and_backs_up(tmp_path: Path):
    scenario = _s(
        "init-force-prior",
        ("init", "{root}", "--id", "study", "--name", "Study", "--force", "--json"),
        build_declared,
    )
    root = tmp_path / "fixture"
    cwd = tmp_path / "outside"
    cwd.mkdir()
    scenario.build(root)
    before = (root / WORKSPACE_FILENAME).read_bytes()
    completed, written, backups = _run_built(scenario, root, cwd)
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["written"] is True
    assert payload["backup"] is not None
    assert written is not None
    assert len(backups) == 1
    name, backup_bytes = backups[0]
    assert name == WORKSPACE_FILENAME + ".bak"
    assert backup_bytes == before
    assert written == (root / WORKSPACE_FILENAME).read_bytes()


def test_init_force_prior_json_row(head_for, tmp_path: Path):
    """``init --force --json`` reports the backup and the new bytes.

    The head run is the session-shared one, so this row adds no child. The
    pre-R wrapper arm and the base-source arm compare the same payload and the
    same ``.bak`` bytes through the scenario grid.
    """
    scenario = _scenario("init-force-prior-json")
    result, head_root = head_for(scenario)
    completed, written, backups = result
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["written"] is True
    assert isinstance(payload["backup"], str) and payload["backup"]
    assert len(backups) == 1
    name, backup_bytes = backups[0]
    assert name == WORKSPACE_FILENAME + ".bak"

    prior_root = tmp_path / "prior"
    scenario.build(prior_root)
    prior = (prior_root / WORKSPACE_FILENAME).read_bytes()
    assert backup_bytes == prior

    assert written is not None
    assert written == (head_root / WORKSPACE_FILENAME).read_bytes()
    assert written != prior
    document = json.loads(written)
    assert document["id"] == "study"
    assert sorted(member["path"] for member in document["members"]) == [
        f"member-{index:05d}" for index in range(12)
    ]


def test_pre_r_wrapper_really_runs_the_member_loop(tmp_path: Path, monkeypatch):
    """The wrapper arm is not vacuous: the wrapper calls the full loader."""
    import runevidence.workspace as module

    root = tmp_path / "fixture"
    build_declared(root)
    calls = []
    real = module._load_workspace_core

    def core(target):
        calls.append(target)
        return real(target)

    monkeypatch.setattr(module, "_load_workspace_core", core)
    loaded = load_workspace(root)
    assert len(calls) == 1
    assert loaded.members
    assert all(item.manifest is not None for item in loaded.members.values())


def _base_root() -> Path:
    value = os.environ.get(BASE_ENV)
    if not value:
        pytest.skip(f"{BASE_ENV} is unset; the base-source arm runs in CI")
    root = Path(value)
    assert root.is_dir(), f"{BASE_ENV}={value!r} is not a directory"
    return root


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[item.name for item in SCENARIOS])
def test_base_source_matches_head_bytes(scenario: Scenario, head_for):
    """The whole output is byte-identical to the pinned ``11432aa`` tree."""
    if scenario.windows and os.name != "nt":
        pytest.skip("Windows-only row; the Windows leg runs it")
    base = _base_root().resolve()
    resolved = subprocess.run(
        ["git", "-C", str(base), "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert resolved.returncode == 0, resolved.stderr
    assert resolved.stdout.strip() == BASE_COMMIT
    head_src = HEAD_SRC.resolve()
    base_src = (base / "src").resolve()
    assert head_src != base_src

    head, root = head_for(scenario)
    cwd = root.parent / "outside"
    reference = _one_run(scenario, root, cwd, base, wrapper="plain")
    assert _report(reference) == _report(head)


# --- refusal rows ----------------------------------------------------------


def _workspace_document(members: list[dict], **extra) -> bytes:
    payload = {
        "format": "rungraph-workspace",
        "version": "0.1",
        "id": "study",
        "name": "Study",
        "members": members,
    }
    payload.update(extra)
    return _document_bytes(payload)


def test_bad_json_refusal(tmp_path: Path):
    (tmp_path / WORKSPACE_FILENAME).write_bytes(b"{not json")
    result = discover(tmp_path)
    assert result.exit_code == 2
    assert len(result.errors) == 1
    assert result.errors[0].startswith("workspace document is not valid JSON: ")


def test_over_cap_document_is_refused_before_json(tmp_path: Path):
    path = tmp_path / WORKSPACE_FILENAME
    path.write_bytes(b"{" + b"x" * (16 * 1024 * 1024))
    result = discover(tmp_path)
    assert result.errors == ["workspace document is larger than 16777216 bytes"]
    assert result.exit_code == 2


@pytest.mark.parametrize(
    ("payload", "text"),
    [
        (
            _workspace_document(
                [{"id": "a", "path": "a"}], unexpected=True
            ),
            "invalid workspace document:",
        ),
        (
            b'{"format":"rungraph-workspace","version":"0.1","id":"s",'
            b'"name":"S","members":[{"id":"a","path":"a"}],"members":[]}',
            "duplicate JSON key 'members'",
        ),
        (
            b'{"format":"rungraph-workspace","version":"0.1","id":"s",'
            b'"name":"S","members":[{"id":"a","path":"a"}],'
            b'"metadata":{"x":NaN}}',
            "non-finite JSON number 'NaN' is not allowed",
        ),
    ],
    ids=["unknown-field", "duplicate-key", "non-finite"],
)
def test_invalid_document_refusals(tmp_path: Path, payload: bytes, text: str):
    (tmp_path / WORKSPACE_FILENAME).write_bytes(payload)
    result = discover(tmp_path)
    assert result.exit_code == 2
    assert len(result.errors) == 1
    assert result.errors[0].startswith(text)


def test_a_directory_named_rungraph_json_is_a_read_failure(tmp_path: Path):
    (tmp_path / WORKSPACE_FILENAME).mkdir()
    result = discover(tmp_path)
    assert result.exit_code == 2
    assert len(result.errors) == 1
    path = tmp_path / WORKSPACE_FILENAME
    prefix = f"cannot read {path}: "
    assert result.errors[0].startswith(prefix)
    suffix = result.errors[0][len(prefix):]
    expected = os.strerror(errno.EISDIR if os.name != "nt" else errno.EACCES)
    assert suffix == expected


def _declared_document(tmp_path: Path, members: list[dict]) -> None:
    (tmp_path / WORKSPACE_FILENAME).write_bytes(_workspace_document(members))


def test_missing_member_folder(tmp_path: Path):
    _declared_document(tmp_path, [{"id": "a", "path": "a"}])
    result = discover(tmp_path)
    assert result.errors == ["member 'a': folder 'a' does not exist"]
    assert result.exit_code == 2


def test_missing_declared_manifest(tmp_path: Path):
    folder = tmp_path / "a"
    folder.mkdir()
    _declared_document(tmp_path, [{"id": "a", "path": "a"}])
    result = discover(tmp_path)
    assert result.errors == [
        "member 'a': manifest 'runevidence.json' does not exist"
    ]
    assert result.exit_code == 2


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink refusal semantics")
def test_symlinked_member_component_is_refused(tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    _write_manifest(outside, CLEAN)
    (tmp_path / "a").symlink_to(outside, target_is_directory=True)
    _declared_document(tmp_path, [{"id": "a", "path": "a"}])
    result = discover(tmp_path)
    assert result.errors == [
        "member 'a': folder 'a' contains a symbolic link"
    ]
    assert result.exit_code == 2


def test_same_manifest_inode(tmp_path: Path):
    folder = tmp_path / "a"
    folder.mkdir()
    manifest = json.dumps(CLEAN).encode()
    (folder / "one.json").write_bytes(manifest)
    try:
        os.link(folder / "one.json", folder / "two.json")
    except OSError:
        pytest.skip("hardlinks are unavailable on this filesystem")
    _declared_document(
        tmp_path,
        [
            {"id": "a", "path": "a", "manifest": "one.json"},
            {"id": "b", "path": "a", "manifest": "two.json"},
        ],
    )
    result = discover(tmp_path)
    assert result.errors == [
        "members 'a' and 'b' resolve to the same manifest"
    ]


def test_same_folder(tmp_path: Path):
    folder = tmp_path / "a"
    folder.mkdir()
    (folder / "one.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    (folder / "two.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    _declared_document(
        tmp_path,
        [
            {"id": "a", "path": "a", "manifest": "one.json"},
            {"id": "b", "path": "a", "manifest": "two.json"},
        ],
    )
    result = discover(tmp_path)
    assert result.errors == ["members 'a' and 'b' resolve to the same folder"]


def test_nested_member(tmp_path: Path):
    for relative in ("a", "a/b"):
        folder = tmp_path / relative
        folder.mkdir(parents=True)
        (folder / "runevidence.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    _declared_document(
        tmp_path,
        [{"id": "a", "path": "a"}, {"id": "b", "path": "a/b"}],
    )
    result = discover(tmp_path)
    assert result.errors == ["member 'b' is nested inside member 'a'"]


def test_precedence_byte_cap_before_parse(tmp_path: Path):
    (tmp_path / WORKSPACE_FILENAME).write_bytes(b"{" + b"x" * (16 * 1024 * 1024))
    result = discover(tmp_path)
    assert result.errors == ["workspace document is larger than 16777216 bytes"]
    assert "not valid JSON" not in result.errors[0]


def test_precedence_folder_before_manifest(tmp_path: Path):
    _declared_document(tmp_path, [{"id": "a", "path": "a"}])
    result = discover(tmp_path)
    assert "folder 'a' does not exist" in result.errors[0]
    assert "manifest" not in result.errors[0]


def test_precedence_same_inode_before_same_folder(tmp_path: Path):
    folder = tmp_path / "a"
    folder.mkdir()
    (folder / "one.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    try:
        os.link(folder / "one.json", folder / "two.json")
    except OSError:
        pytest.skip("hardlinks are unavailable on this filesystem")
    _declared_document(
        tmp_path,
        [
            {"id": "a", "path": "a", "manifest": "one.json"},
            {"id": "b", "path": "a", "manifest": "two.json"},
        ],
    )
    result = discover(tmp_path)
    assert result.errors == ["members 'a' and 'b' resolve to the same manifest"]
    assert "same folder" not in result.errors[0]


def test_precedence_first_declared_nesting_before_the_outer_scan(tmp_path: Path):
    for relative in ("a", "a/b", "a/b/c"):
        folder = tmp_path / relative
        folder.mkdir(parents=True)
        (folder / "runevidence.json").write_text(json.dumps(CLEAN), encoding="utf-8")
    _declared_document(
        tmp_path,
        [
            {"id": "a", "path": "a"},
            {"id": "b", "path": "a/b"},
            {"id": "c", "path": "a/b/c"},
        ],
    )
    result = discover(tmp_path)
    assert result.errors == ["member 'b' is nested inside member 'a'"]


def _seamed_comparison(
    tmp_path: Path,
    name: str,
    build: Callable[[Path], None],
    seams: dict,
) -> tuple[tuple, int, int]:
    """Run the head and the pre-R wrapper with the same reduced cap.

    Returns the head run, the head read count and the wrapper read count. The
    head read count must be zero because ``discover`` no longer reads member
    manifests; the wrapper count must be positive because the full
    ``load_workspace`` loop ran.
    """
    scenario = _s(name, ("discover", "{root}"), build)
    root = tmp_path / "fixture"
    cwd = tmp_path / "outside"
    cwd.mkdir()
    head_count = tmp_path / f"{name}-head-count.json"
    wrapped_count = tmp_path / f"{name}-wrapped-count.json"
    head = _one_run(
        scenario,
        root,
        cwd,
        REPO,
        wrapper="plain",
        seams=seams,
        count_path=head_count,
    )
    wrapped = _one_run(
        scenario,
        root,
        cwd,
        REPO,
        wrapper="pre-r",
        seams=seams,
        count_path=wrapped_count,
    )
    assert _report(wrapped) == _report(head)
    return head, _read_count(head_count), _read_count(wrapped_count)


def test_small_seam_manifest_cap_refusal(tmp_path: Path):
    head, plain_reads, wrapped_reads = _seamed_comparison(
        tmp_path,
        "seam-manifest-cap",
        build_declared_scanned,
        {"MAX_DISCOVERY_MANIFESTS": 2},
    )
    assert head[0].returncode == 2
    assert b"more than 2 manifests found" in head[0].stdout
    assert plain_reads == 0
    assert wrapped_reads == 1


def test_small_seam_folder_cap_refusal(tmp_path: Path):
    head, plain_reads, wrapped_reads = _seamed_comparison(
        tmp_path,
        "seam-folder-cap",
        build_declared_scanned,
        {"MAX_DISCOVERY_FOLDERS": 2},
    )
    assert head[0].returncode == 2
    assert b"more than 2 folders were scanned" in head[0].stdout
    assert plain_reads == 0
    assert wrapped_reads == 1


def test_small_seam_nesting_refusal(tmp_path: Path):
    head, plain_reads, wrapped_reads = _seamed_comparison(
        tmp_path,
        "seam-nesting",
        build_declared_nested,
        {"NESTING_BUDGET_MB": 0.0},
    )
    assert head[0].returncode == 2
    assert workspace_module.NESTING_REFUSAL.encode() in head[0].stdout
    assert len(workspace_module.NESTING_REFUSAL.encode("ascii")) == 51
    assert plain_reads == 0
    assert wrapped_reads == 1


def test_small_seam_construction_refusal(tmp_path: Path):
    head, plain_reads, wrapped_reads = _seamed_comparison(
        tmp_path,
        "seam-construction",
        build_declared,
        {"CONSTRUCTION_LIMIT_BYTES": 0},
    )
    assert head[0].returncode == 2
    assert workspace_module.CONSTRUCTION_REFUSAL.encode() in head[0].stdout
    assert len(workspace_module.CONSTRUCTION_REFUSAL.encode("ascii")) == 52
    assert plain_reads == 0
    assert wrapped_reads == 12


def test_exception_parity_inputs_do_not_reach_discover(tmp_path: Path):
    """The four small parse families stay inside the removed loop."""
    root = tmp_path / "fixture"
    build_parity_faults(root)
    result = discover(root)
    assert result.exit_code == 2
    assert len(result.errors) == 4, result.errors
    assert [error.split(":", 1)[0] for error in result.errors] == [
        "bad-json",
        "deep",
        "non-utf8",
        "schema",
    ]
    loaded = load_workspace(root)
    assert all(item.error for item in loaded.members.values())


def test_a_protected_read_over_cap_is_invisible_to_discover(
    tmp_path: Path, monkeypatch
):
    """The over-cap family uses a small cap seam, not a 50 MiB fixture."""
    from runevidence.checks import files as check_files

    root = tmp_path / "fixture"
    _write_manifest(
        root,
        {
            "schema_version": "0.1",
            "project": {"id": "p", "name": "P" * 64},
        },
    )
    _declared_document(root, [{"id": "a", "path": "."}])
    baseline = discover(root)
    assert baseline.exit_code == 0
    monkeypatch.setattr(check_files, "MAX_FILE_BYTES", 10)
    assert discover(root) == baseline
    loaded = load_workspace(root)
    assert "too large" in loaded.members["a"].error


def test_members_over_cap_declaration_only(tmp_path: Path):
    """10,001 declarations, no folder and no manifest on disk, with a deadline."""
    members = [
        {"id": f"m{index:05d}", "path": f"m{index:05d}"} for index in range(10_001)
    ]
    (tmp_path / WORKSPACE_FILENAME).write_bytes(_workspace_document(members))
    deadline = time.monotonic() + 120
    result = discover(tmp_path)
    elapsed = time.monotonic() - (deadline - 120)
    assert elapsed < 120
    assert result.exit_code == 2
    assert len(result.errors) == 1
    assert result.errors[0].startswith("invalid workspace document: ")
    assert "at most 10000 members are allowed" in result.errors[0]
    assert result.members == []


# --- route payload assertions ---------------------------------------------


def _cli_bytes(arguments: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return _invoke(REPO, arguments, cwd, wrapper="plain")


def test_check_json_exit_one_wins_over_discovery_exit_two(tmp_path: Path):
    root = tmp_path / "fixture"
    build_check_mixed(root)
    cwd = tmp_path / "outside"
    cwd.mkdir()
    completed = _cli_bytes(["discover", "--check", "--json", str(root)], cwd)
    assert completed.returncode == 1
    payload = json.loads(completed.stdout)
    assert payload["format"] == "rungraph-discover"
    assert payload["exit_code"] == 1
    assert payload["errors"], payload
    assert any(item["check"] and item["check"]["errors"] for item in payload["members"])


def test_init_force_after_a_loader_refusal_writes_nothing(tmp_path: Path):
    root = tmp_path / "fixture"
    build_ignored_missing(root)
    before = (root / WORKSPACE_FILENAME).read_bytes()
    cwd = tmp_path / "outside"
    cwd.mkdir()
    completed = _cli_bytes(
        ["init", str(root), "--id", "study", "--name", "Study", "--force"], cwd
    )
    assert completed.returncode == 2
    payload = json.loads(completed.stdout)
    assert payload["error"]["code"] == "discovery"
    assert payload["error"]["message"] == "no manifests found"
    assert (root / WORKSPACE_FILENAME).read_bytes() == before
    assert not list(root.glob(WORKSPACE_FILENAME + ".bak*"))


def test_split_ignored_folder_row(tmp_path: Path):
    """Declared under an ignored folder: present loads, absent refuses."""
    present = tmp_path / "present"
    build_declared_ignored(present)
    cwd = tmp_path / "outside"
    cwd.mkdir()
    completed = _cli_bytes(["discover", "--json", str(present)], cwd)
    assert completed.returncode == 0
    payload = json.loads(completed.stdout)
    assert {item["path"] for item in payload["members"]} == {
        f"node_modules/project-{index:03d}" for index in range(6)
    }

    absent = tmp_path / "absent"
    build_ignored_missing(absent)
    before = (absent / WORKSPACE_FILENAME).read_bytes()
    refused = _cli_bytes(["discover", "--json", str(absent)], cwd)
    assert refused.returncode == 2
    payload = json.loads(refused.stdout)
    assert payload["errors"] == [
        "member 'gone': manifest 'runevidence.json' does not exist"
    ]
    assert (absent / WORKSPACE_FILENAME).read_bytes() == before
    assert not list(absent.glob(WORKSPACE_FILENAME + ".bak*"))


def test_duplicate_manifest_row_reports_the_first_error(tmp_path: Path):
    """The duplicate pass emits its pair at the head of the error list.

    The scenario grid runs this same fixture through the pre-R wrapper arm and
    the ``11432aa`` base-source arm and compares raw bytes, so the text,
    position and exit code are identical on all three builds.
    """
    root = tmp_path / "fixture"
    build_duplicate_manifest(root)
    result = discover(root)
    assert result.exit_code == 2
    assert result.errors == ["duplicate manifest: 'a' and 'b'"]


def test_declared_plus_scanned_p_gt_zero_keeps_the_earlier_error_first(
    tmp_path: Path,
):
    """An earlier scan error stays ahead of the nested block on a P > 0 tree."""
    root = tmp_path / "fixture"
    build_declared_scanned_nested(root)
    result = discover(root)
    assert result.exit_code == 2
    assert result.errors == [
        "aaa-bad: Could not read manifest as UTF-8 JSON: "
        "Expecting property name enclosed in double quotes: line 1 column 2 "
        "(char 1)",
        "nested manifest: 'nest/child' is inside 'nest'",
    ]
    assert [member.path for member in result.members] == [
        "aaa-bad",
        "declared",
        "nest",
        "nest/child",
    ]


# --- I/O pins --------------------------------------------------------------
def _counting(monkeypatch, name: str) -> list:
    calls = []
    real = getattr(workspace_module, name)

    def counted(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(workspace_module, name, counted)
    return calls


def test_zero_load_workspace_calls_in_discover(tmp_path: Path, monkeypatch):
    root = tmp_path / "fixture"
    build_declared(root)
    refused = tmp_path / "refused"
    build_loader_refusal(refused)

    def forbidden(target):
        raise AssertionError("discover called load_workspace")

    monkeypatch.setattr(workspace_module, "load_workspace", forbidden)
    assert discover(root).exit_code == 0
    assert discover(refused).exit_code == 2


def test_one_protected_attempt_per_declaration_and_zero_in_discover(
    tmp_path: Path, monkeypatch
):
    root = tmp_path / "fixture"
    build_declared(root)
    attempts = _counting(monkeypatch, "read_member_manifest")
    result = discover(root)
    assert result.exit_code == 0
    assert attempts == []

    loads = _counting(monkeypatch, "load_manifest")
    loaded = load_workspace(root)
    attempts_after = len(attempts)
    assert attempts_after == len(loaded.members) == 12
    assert all(item.manifest is not None for item in loaded.members.values())
    assert loads == []


def test_load_manifest_count_in_discover_equals_declarations(
    tmp_path: Path, monkeypatch
):
    root = tmp_path / "fixture"
    build_declared(root)
    loads = _counting(monkeypatch, "load_manifest")
    result = discover(root)
    assert result.exit_code == 0
    assert len(result.members) == 12
    assert len(loads) == 12


def test_read_member_manifest_oserror_is_invisible_to_discover(tmp_path: Path):
    """The removed loop's caught OSError changes no outward byte.

    The fault runs through the pre-R wrapper arm, so the full
    ``load_workspace`` loop really reads the member manifest and catches the
    injected failure. The head run takes the fault too and must stay identical,
    because ``discover`` no longer calls that read.
    """
    scenario = _s(
        "read-oserror",
        ("discover", "--json", "{root}"),
        build_declared,
    )
    root = tmp_path / "fixture"
    cwd = tmp_path / "outside"
    cwd.mkdir()
    baseline_count = tmp_path / "baseline-count.json"
    head_count = tmp_path / "head-count.json"
    wrapped_count = tmp_path / "wrapped-count.json"
    baseline = _one_run(
        scenario, root, cwd, REPO, wrapper="plain", count_path=baseline_count
    )
    head = _one_run(
        scenario,
        root,
        cwd,
        REPO,
        wrapper="plain",
        read_oserror=True,
        count_path=head_count,
    )
    wrapped = _one_run(
        scenario,
        root,
        cwd,
        REPO,
        wrapper="pre-r",
        read_oserror=True,
        count_path=wrapped_count,
    )
    assert _report(head) == _report(baseline)
    assert _report(wrapped) == _report(head)
    assert _read_count(baseline_count) == 0
    assert _read_count(head_count) == 0
    assert _read_count(wrapped_count) == 12
    assert json.loads(head[0].stdout)["errors"] == []


# --- API and AST pins ------------------------------------------------------


def _module_function(name: str) -> ast.FunctionDef:
    tree = ast.parse(Path(workspace_module.__file__).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} is not a module-level function")


def test_the_core_is_immediately_above_load_workspace():
    tree = ast.parse(Path(workspace_module.__file__).read_text(encoding="utf-8"))
    names = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    assert "_load_workspace_core" in names
    assert names.index("_load_workspace_core") + 1 == names.index("load_workspace")


def test_the_core_is_private_and_not_re_exported():
    assert hasattr(workspace_module, "_load_workspace_core")
    assert workspace_module._load_workspace_core.__name__.startswith("_")
    assert not hasattr(runevidence, "_load_workspace_core")
    for relative in ("README.md", "docs/rungraph-workspace.md"):
        text = (REPO / relative).read_text(encoding="utf-8")
        assert "_load_workspace_core" not in text
        assert "manifests=False" not in text


def test_the_discover_call_is_an_indexed_subscript():
    function = _module_function("discover")
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(function):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    calls = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_load_workspace_core"
    ]
    assert len(calls) == 1, "discover must call the core exactly once"
    call = calls[0]
    parent = parents.get(call)
    assert isinstance(parent, ast.Subscript), "the core call must be indexed"
    assert isinstance(parent.slice, ast.Constant) and parent.slice.value == 2
    grandparent = parents.get(parent)
    assert isinstance(grandparent, ast.Assign), (
        "only the subscript (the document) may be assigned"
    )
    assert len(grandparent.targets) == 1
    assert isinstance(grandparent.targets[0], ast.Name)
    # A tuple target of any length, even all underscores, keeps the mapping
    # alive for the rest of discover.
    assert not isinstance(grandparent.targets[0], ast.Tuple)


def test_discover_does_not_duplicate_the_core_body():
    source = inspect.getsource(workspace_module.discover)
    tree = ast.parse(source)
    forbidden_calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == "load_workspace":
            forbidden_calls.append("load_workspace")
        if isinstance(func, ast.Name) and func.id in {"loads", "model_validate"}:
            forbidden_calls.append(func.id)
        if isinstance(func, ast.Attribute) and func.attr in {
            "read_bytes",
            "loads",
            "model_validate",
        }:
            forbidden_calls.append(func.attr)
    assert forbidden_calls == []


def test_load_workspace_signature_and_shape(tmp_path: Path):
    signature = inspect.signature(load_workspace)
    assert list(signature.parameters) == ["target"]
    target = signature.parameters["target"]
    assert target.default is inspect.Parameter.empty
    assert target.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD, (
        "target must stay positional-or-keyword, not positional-only"
    )
    assert signature.return_annotation == "LoadedWorkspace"
    fields = [item.name for item in LoadedWorkspace.__dataclass_fields__.values()]
    assert fields == ["root", "path", "document", "members"]
    assert (
        LoadedWorkspace.__dataclass_fields__["members"].default_factory is dict
    )

    root = tmp_path / "fixture"
    build_declared(root)
    loaded = load_workspace(root)
    assert loaded.members
    for item in loaded.members.values():
        assert item.manifest is not None
        assert item.manifest_digest, item.member.id
        expected = hashlib.sha256(item.manifest_path.read_bytes()).hexdigest()
        assert item.manifest_digest == expected, item.member.id


def test_the_members_mapping_is_released_at_the_folder_scan(tmp_path: Path, monkeypatch):
    """The runtime release pin behind the AST pin."""
    root = tmp_path / "fixture"
    build_declared(root)
    references: list[weakref.ReferenceType] = []
    real_resolve = workspace_module._resolve_members
    real_scan = workspace_module._iter_manifest_folders
    state = {"sampled": False, "all_dead": None}

    def capture(target, document):
        loaded = real_resolve(target, document)
        references.extend(weakref.ref(item) for item in loaded.values())
        assert len(references) == len(loaded)
        return loaded

    def probe(target):
        gc.collect()
        state["sampled"] = True
        state["all_dead"] = [reference() is None for reference in references]
        return real_scan(target)

    monkeypatch.setattr(workspace_module, "_resolve_members", capture)
    monkeypatch.setattr(workspace_module, "_iter_manifest_folders", probe)
    result = discover(root)
    assert result.exit_code == 0
    assert state["sampled"] is True
    assert len(references) == 12
    assert all(state["all_dead"]), state["all_dead"]


# --- Windows-only rows -----------------------------------------------------


@pytest.mark.skipif(os.name != "nt", reason="Windows case-insensitive declarations")
def test_windows_case_variant_declared_pair_is_refused(tmp_path: Path):
    root = tmp_path / "fixture"
    build_windows_case_variant(root)
    result = discover(root)
    assert result.exit_code == 2
    assert result.errors == ["members 'm0' and 'm1' resolve to the same folder"]


@pytest.mark.skipif(os.name != "nt", reason="Windows drive-prefixed spelling only")
def test_windows_drive_prefixed_member_loads_with_the_relative_one(tmp_path: Path):
    root = tmp_path / "fixture"
    build_windows_drive_prefixed(root)
    loaded = load_workspace(root)
    assert set(loaded.members) == {"m0", "m1"}
    assert all(member.error is None for member in loaded.members.values())
    assert all(member.manifest is not None for member in loaded.members.values())


@pytest.mark.skipif(os.name != "nt", reason="Windows junction alias only")
def test_windows_junction_alias_member_loads(tmp_path: Path):
    root = tmp_path / "fixture"
    build_windows_junction_alias(root)
    result = discover(root)
    assert result.exit_code == 0, result.errors
    assert [member.path for member in result.members] == ["alias"]
