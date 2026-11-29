"""Structural boundary of the public CLI surface.

Every check here is source-level and fixture-free: this module is collected
without the R5 evidence variables and must pass on a plain Linux host. It never
imports a private or experimental module.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "tests" / "test_experimental_cli_parser_contract.py"
CONTRACT_MODULE = "_public_surface_route_contract"
FORBIDDEN_SEGMENTS = (
    "experimental",
    "stage",
    "staged",
    "staging",
    "facade",
    "shadow",
    "witness",
)
RUNGRAPH_ROUTES = (
    "discover",
    "init",
    "validate",
    "graph",
    "report",
    "db-export",
    "db-check",
    "db-import",
    "runs",
    "impact",
    "compare",
    "matrix",
    "stats",
    "leaderboard",
    "patch",
    "member",
    "claim",
    "relationship",
)


def _load_contract():
    assert CONTRACT_MODULE not in sys.modules
    assert "tests.test_experimental_cli_parser_contract" not in sys.modules
    before = tuple(sys.path)
    spec = importlib.util.spec_from_file_location(CONTRACT_MODULE, CONTRACT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert tuple(sys.path) == before
    assert module.__name__ == CONTRACT_MODULE
    return module


def _route_names(parser) -> list[str]:
    for action in parser._actions:
        if hasattr(action, "choices") and isinstance(action.choices, dict):
            return list(action.choices)
    raise AssertionError("parser has no route choices")


def _imported_modules(source: str) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                names.append(node.module)
            else:
                names.extend(
                    alias.name for alias in node.names if alias.name != "__version__"
                )
    return names


def _violations(source: str) -> list[str]:
    bad: list[str] = []
    for name in _imported_modules(source):
        if name == "__future__":
            continue
        for segment in name.split("."):
            lowered = segment.lower()
            if segment.startswith("_") or any(word in lowered for word in FORBIDDEN_SEGMENTS):
                bad.append(name)
                break
    return bad


def test_public_route_sets_match_the_reviewed_surface():
    from runevidence import cli, rungraph_cli

    contract = _load_contract()
    assert tuple(contract.ROUTES) == tuple(_route_names(cli.build_parser()))
    assert tuple(RUNGRAPH_ROUTES) == tuple(_route_names(rungraph_cli.build_parser()))
    assert len(set(contract.ROUTES)) == len(contract.ROUTES)
    assert len(set(RUNGRAPH_ROUTES)) == len(RUNGRAPH_ROUTES)


def test_no_public_route_is_private_or_staged():
    from runevidence import cli, rungraph_cli

    contract = _load_contract()
    markers = tuple(contract.PRIVATE_ROUTE_MARKERS)
    assert markers == ("experimental", "sqlite", "stage", "shadow", "witness")
    for routes in (_route_names(cli.build_parser()), _route_names(rungraph_cli.build_parser())):
        assert not [
            route
            for route in routes
            if route.startswith("_") or any(marker in route.lower() for marker in markers)
        ]


def test_public_cli_sources_import_no_private_module():
    for relative in ("src/runevidence/cli.py", "src/runevidence/rungraph_cli.py"):
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "_experimental" not in source
        assert _violations(source) == []
