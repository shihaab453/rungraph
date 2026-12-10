"""Pins the tree each native filesystem gate selects.

Both autouse native gates must gate a test on the tree that test scans. A test
that requests ``scan_root`` builds its tree there; a fixture-less native test
keeps its tree on ``tmp_path``. Gating every native node on ``scan_root`` would
create a directory the fixture-less node never uses, and would skip a supported
scan when the scan root's filesystem is unsupported. This host's scan root and
basetemp are both ext4, so the cross-filesystem skip cannot be produced here;
the selection is pinned directly, and one real native node per gated module
pins the wiring in ``request.fixturenames``.
"""

from conftest import native_gate_tree


class _Request:
    """Minimal request stand-in that records every fixture it is asked for."""

    def __init__(self, fixturenames):
        self.fixturenames = list(fixturenames)
        self.pulled = []

    def getfixturevalue(self, name):
        self.pulled.append(name)
        return name


def test_a_fixtureless_native_node_gates_on_tmp_path_only():
    request = _Request(["tmp_path", "monkeypatch"])
    assert native_gate_tree(request) == "tmp_path"
    # scan_root is never pulled, so the gate cannot create it.
    assert request.pulled == ["tmp_path"]


def test_a_converted_native_node_gates_on_scan_root():
    request = _Request(["scan_root"])
    assert native_gate_tree(request) == "scan_root"
    assert request.pulled == ["scan_root"]
