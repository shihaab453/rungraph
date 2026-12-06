"""Row 13's named check: a symlinked count page stays a link after a refresh.

The atomic counts refresh resolves each page before it stages and renames, so
the write lands on the link's target and the link itself is never swapped for a
regular file. This module loads the tool and the existing fixture helpers by
path, so the check stands alone and can be named by the qualification record.

The split-parent fixture makes the scale page a symlink on POSIX and a regular
file elsewhere, so this node runs only on POSIX; the reference collection is
POSIX and the qualification record states that.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REFRESH_COUNTS = ROOT / "scripts" / "refresh_counts.py"
DOCS_CONTRACT = ROOT / "tests" / "test_docs_contract.py"

POSIX_ONLY = pytest.mark.skipif(
    os.name != "posix", reason="the symlinked count page is POSIX only"
)


def _load(name: str, path: Path):
    """Load a module by path, registering it so its dataclasses resolve."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@POSIX_ONLY
def test_symlinked_page_stays_a_link_and_no_temporary_leaks(tmp_path, monkeypatch):
    module = _load("refresh_counts_atomic", REFRESH_COUNTS)
    contract = _load("docs_contract_atomic", DOCS_CONTRACT)
    pages = contract._write_split_parent_fixture(tmp_path)
    monkeypatch.setattr(module, "COUNT_PAGES", pages)

    counts = contract._fixture_counts(module)
    record = contract._fixture_record(module)
    assert record.passed + record.skipped == counts.selected

    link = tmp_path / pages[1]
    target = link.resolve()
    link_text = os.readlink(link)
    assert link.is_symlink()
    assert target.is_file()

    result = module.refresh(tmp_path, counts, record)

    assert result == 0
    assert link.is_symlink(), "the refresh replaced the link instead of its target"
    assert os.readlink(link) == link_text
    block = module.render_full_set_block(counts)
    assert block in target.read_text(encoding="utf-8")
    assert sorted(tmp_path.rglob("*.tmp")) == []
