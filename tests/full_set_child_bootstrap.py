"""Test-side child bootstrap for the full-set decomposition suite.

The design is ``docs/full-set-decomposition-rfc.md`` section 6. This module is
a test helper. It never ships in ``src``: a manifest-mutating hook in the
product would be a writer. It does two jobs in a fresh child, before the CLI is
imported:

* install the one ``runevidence.workspace.read_member_manifest`` wrapper that
  records the ordered I/O trace and, on the digest-mismatch arm only, rewrites
  one manifest before its second read;
* wrap the private ``_read_document`` seam so the workspace document read is in
  the trace. A pinned base that predates the seam is covered by a
  ``pathlib.Path.read_bytes`` wrapper filtered to the document path.

Every module that imported ``read_member_manifest`` by name is rebound to the
wrapper, and an AST read of the source tree checks that the rebound set matches
the import sites, so a new import site fails instead of escaping the trace.
"""

from __future__ import annotations

import ast
import json
import os
import pathlib
import sys
from pathlib import Path

TRACE_ENV = "RUNEVIDENCE_FULL_SET_TRACE"
MISMATCH_ENV = "RUNEVIDENCE_FULL_SET_MISMATCH"
DOCUMENT_ENV = "RUNEVIDENCE_FULL_SET_DOCUMENT"

MISMATCH_BYTES = (
    b'{"schema_version":"0.2","project":{"id":"p","name":"P"},'
    b'"runs":[{"id":"r","name":"R"}],'
    b'"results":[{"id":"x","run_id":"r","name":"loss","value":9.0}]}'
)


def _rebind_modules(real_read, wrapper, real_parse, parse_wrapper) -> list[str]:
    """Rebind every import-time binding of the wrapped callables."""
    rebound: list[str] = []
    for name, module in list(sys.modules.items()):
        if not name.startswith("runevidence"):
            continue
        if getattr(module, "read_member_manifest", None) is real_read:
            module.read_member_manifest = wrapper
            rebound.append(name)
        if getattr(module, "parse_manifest_source", None) is real_parse:
            module.parse_manifest_source = parse_wrapper
    return rebound


def _ast_import_sites(package: Path) -> set[str]:
    """Modules whose source imports ``read_member_manifest`` from ``.workspace``."""
    sites: set[str] = set()
    for path in package.glob("*.py"):
        if path.stem == "workspace":
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.module not in (".workspace", "runevidence.workspace"):
                continue
            if any(alias.name == "read_member_manifest" for alias in node.names):
                sites.add(path.stem)
    return sites


def _assert_rebound(rebound: list[str], package: Path) -> None:
    """The rebound module set covers every AST import site that binds at top level."""
    sites = _ast_import_sites(package)
    for stem in sites:
        module = sys.modules.get(f"runevidence.{stem}")
        if module is None:
            continue
        if module.__dict__.get("read_member_manifest") is not None:
            assert f"runevidence.{stem}" in rebound, (
                f"runevidence.{stem} binds read_member_manifest at module scope "
                "but the wrapper was not rebound there"
            )


def install() -> dict:
    """Install the trace and the mismatch hook; return the shared counts dict."""
    import runevidence
    import runevidence.manifest as manifest_module
    import runevidence.workspace as workspace_module

    counts = {
        "read_member_manifest": 0,
        "parse_manifest_source": 0,
        "load_manifest": 0,
        "document_reads": 0,
        "trace": [],
        "package_file": str(Path(runevidence.__file__).resolve()),
        "mismatch_manifest": os.environ.get(MISMATCH_ENV) or "",
    }
    document = os.environ.get(DOCUMENT_ENV) or ""
    mismatch = counts["mismatch_manifest"]
    per_path: dict[str, int] = {}
    mutated = {"done": False}

    real_read = workspace_module.read_member_manifest
    real_parse = manifest_module.parse_manifest_source
    real_load = manifest_module.load_manifest

    def read_member_manifest(root, item):
        path = os.fspath(item.manifest_path)
        counts["read_member_manifest"] += 1
        counts["trace"].append(["read_member_manifest", path])
        if mismatch and path == mismatch:
            per_path[path] = per_path.get(path, 0) + 1
            if per_path[path] == 2 and not mutated["done"]:
                mutated["done"] = True
                Path(path).write_bytes(MISMATCH_BYTES)
        return real_read(root, item)

    def parse_manifest_source(path, source):
        counts["parse_manifest_source"] += 1
        counts["trace"].append(["parse_manifest_source", os.fspath(path)])
        return real_parse(path, source)

    def load_manifest(path):
        counts["load_manifest"] += 1
        counts["trace"].append(["load_manifest", os.fspath(path)])
        return real_load(path)

    workspace_module.read_member_manifest = read_member_manifest
    manifest_module.parse_manifest_source = parse_manifest_source
    manifest_module.load_manifest = load_manifest

    seam = getattr(workspace_module, "_read_document", None)
    if seam is not None:

        def read_document(path):
            counts["document_reads"] += 1
            counts["trace"].append(["_read_document", os.fspath(path)])
            return seam(path)

        workspace_module._read_document = read_document
    else:
        real_read_bytes = pathlib.Path.read_bytes

        def counted_read_bytes(self, *args, **kwargs):
            try:
                same = os.path.basename(os.fspath(self)) == "rungraph.json"
            except TypeError:
                same = False
            if same:
                counts["document_reads"] += 1
                counts["trace"].append(["_read_document", os.fspath(self)])
            return real_read_bytes(self, *args, **kwargs)

        pathlib.Path.read_bytes = counted_read_bytes

    rebound = _rebind_modules(
        real_read, read_member_manifest, real_parse, parse_manifest_source
    )
    # Import the route modules after the wrapper is installed, then rebind again
    # so a top-level ``from .workspace import read_member_manifest`` binds the
    # wrapper rather than the original. A pinned base may predate
    # ``_workspace_index``, so a missing module is skipped rather than fatal.
    import importlib

    for name in (
        "runevidence._workspace_index",
        "runevidence.workspace_consumers",
        "runevidence.workspace_graph",
    ):
        try:
            importlib.import_module(name)
        except ImportError:
            continue

    rebound += _rebind_modules(
        real_read, read_member_manifest, real_parse, parse_manifest_source
    )
    _assert_rebound(rebound, Path(runevidence.__file__).resolve().parent)
    counts["rebound"] = sorted(set(rebound))
    return counts


def finish(counts: dict) -> None:
    """Write the counts and trace as one JSON object."""
    path = os.environ.get(TRACE_ENV)
    if not path:
        return
    Path(path).write_text(
        json.dumps(counts, separators=(",", ":")), encoding="utf-8"
    )
