"""The discover nesting preflight: trie, construction guard and exact count.

The rows follow ``docs/discover-preflight-budget-rfc.md`` (v13). The model
constants, the two fixed refusal texts and the size model are imported from
``runevidence.workspace`` so a test can never drift from the production
numbers.

The Windows rows are Linux simulations through ``PureWindowsPath`` and the
production key function called with the Windows flag. They are not Windows host
results, and no row here claims a Windows or CI run.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import random
import sys
import weakref
from array import array
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace

import pytest

import runevidence.workspace as workspace_module
from runevidence.workspace import (
    ARRAY_OBJECT_BYTES,
    BUCKET_LIST_OVERHEAD_BYTES,
    BUCKET_LIST_SLOT_BYTES,
    CONSTRUCTION_LIMIT_BYTES,
    CONSTRUCTION_REFUSAL,
    ERROR_SLOT_BYTES,
    KEY_SLOT_BYTES,
    MEMBER_FIXED_BYTES,
    MEMBER_JSON_TOKEN_BYTES,
    MEMBER_SLOT_BYTES,
    NESTED_FRAMING_BYTES,
    NESTING_BUDGET_MB,
    NESTING_REFUSAL,
    PAIR_INDEX_BYTES,
    PROCESS_FLOOR_MB,
    STRING_HEADER_ASCII,
    STRING_HEADER_WIDE,
    TRIE_ANCHOR_BYTES,
    TRIE_EDGE_BYTES,
    TRIE_NODE_BYTES,
    DiscoveredMember,
    _PathIndex,
    _array_capacity,
    _component_key,
    _discover_payload_length,
    _init_envelope_length,
    _internal,
    _json_escape_length,
    _json_string_length,
    _pair_buckets,
    _preflight,
    _string_width,
    discover,
)
from discover_errors import discover_earlier_errors
from runevidence.rungraph_cli import main

MANIFEST = '{"schema_version": "0.1", "project": {"id": "p", "name": "p"}}'
CJK = "\u4e2d"


def make_manifest(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "runevidence.json").write_text(MANIFEST, encoding="utf-8")


def build_index(paths, relatives, *, windows: bool = False, limit: int | None = None,
                monkeypatch=None):
    """Build the production trie from synthetic resolved paths."""
    index = _PathIndex(windows=windows)
    path_type = PureWindowsPath if windows else PurePosixPath
    for order, (path, relative) in enumerate(zip(paths, relatives)):
        assert index.insert(path_type(path), relative, order)
        if limit is not None and index.g_bytes > limit:
            break
    return index


def member_of(relative: str, order: int) -> DiscoveredMember:
    return DiscoveredMember(
        path=relative,
        id="prov-root" if relative == "." else f"prov-{order}",
        stable=False,
        loads=True,
        schema_version="0.1",
    )


def flat_index(count: int = 10_000):
    index = _PathIndex(windows=False)
    assert index.insert(PurePosixPath("/"), ".", 0)
    for order in range(1, count):
        name = f"k{order:05d}"
        assert index.insert(PurePosixPath("/" + name), name, order)
    return index


def fan_index():
    """The RFC fan: root, 62 chain keys of 3 characters, 9,937 leaves of 32."""
    index = _PathIndex(windows=False)
    prefix = ["p%d" % number for number in range(5)]
    base = "/" + "/".join(prefix)
    # The five workspace-prefix components live above the root key.
    assert index.insert(PurePosixPath(base), ".", 0)
    chain = [f"c{number:02d}" for number in range(62)]
    for depth in range(1, 63):
        relative = "/".join(chain[:depth])
        assert index.insert(PurePosixPath(base + "/" + relative), relative, depth)
    for leaf in range(9_937):
        name = f"l{leaf:031d}"
        relative = "/".join(chain + [name])
        assert index.insert(PurePosixPath(base + "/" + relative), relative, 63 + leaf)
    return index


# --- the size model --------------------------------------------------------


def test_internal_uses_the_documented_header_and_width():
    assert _internal("/") == 50
    assert _internal("D:") == 51
    assert _internal("D:\\") == 52
    assert _internal("") == 49
    assert _internal("a" * 100) == STRING_HEADER_ASCII + 100
    assert _internal("\u00e9") == STRING_HEADER_WIDE + 2
    assert _internal("\U0001f600") == STRING_HEADER_WIDE + 4
    assert _string_width("") == 1
    assert _string_width("a") == 1
    assert _string_width("\u4e2d") == 2
    assert _string_width("\U0001f600") == 4


def test_json_lengths_match_the_encoder():
    for text in ["", "a", '"', "\\", "\n", "\u0001", "\u007f", "\u00e9", CJK, "\U0001f600", "a\"b\\c"]:
        assert _json_string_length(text) == len(json.dumps(text))
    assert _json_escape_length("\u00e9") == 6
    assert _json_escape_length("\U0001f600") == 12
    assert _json_escape_length('"') == 2
    assert _json_escape_length("\\") == 2
    assert _json_escape_length("\n") == 2
    # DEL is outside printable ASCII: ensure_ascii=True emits six bytes.
    assert _json_escape_length("\u007f") == 6
    assert _json_string_length("\u007f") == 8


def test_del_escape_is_six_bytes_in_the_member_payload():
    """DEL is not printable ASCII, so the JSON model must charge \\u007f."""
    assert _json_string_length("\u007f") == len(json.dumps("\u007f")) == 8
    path = "\u007f" * 250
    members = [
        DiscoveredMember(
            path=path,
            id="prov-del",
            stable=False,
            loads=True,
            schema_version="0.1",
        )
    ]
    payload = {
        "format": "rungraph-discover",
        "version": "0.1",
        "root": "/r",
        "members": [
            {
                "path": path,
                "id": "prov-del",
                "stable": False,
                "loads": True,
                "schema_version": "0.1",
                "duplicate": False,
                "error": None,
                "check": None,
            }
        ],
        "errors": [],
        "exit_code": 0,
    }
    rendered = len(json.dumps(payload, indent=2, sort_keys=False))
    assert _discover_payload_length("/r", members, [], 0, 0) == rendered


def test_del_escape_drives_the_nesting_refusal():
    """The old one-byte DEL charge accepted; the six-byte charge refuses.

    This is a synthetic payload fixture: the member paths carry the DEL text
    and the trie holds the three short keys, which isolates the JSON member
    term from the repr-based text and init terms.
    """
    del_component = "\u007f" * 250
    long_path = "/".join([del_component] * 15)
    index = build_index(["/r", "/r/x", "/r/x/y"], [".", "x", "x/y"], windows=False)
    members = [member_of(".", 0), member_of("x", 1), member_of("x/y", 2)]
    # One path string is shared by every alias member record; the model scans
    # it per member, which is the point of the row.
    for alias in range(5_896):
        members.append(
            DiscoveredMember(
                path=long_path,
                id=f"prov-alias-{alias}",
                stable=False,
                loads=True,
                schema_version="0.1",
            )
        )
    preflight = _preflight(index, members, [], "/r")
    assert preflight.p == 3
    assert preflight.predicted_mb > NESTING_BUDGET_MB


def test_discover_payload_length_matches_the_rendered_payload(tmp_path: Path):
    make_manifest(tmp_path)
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "a" / "b")
    make_manifest(tmp_path / CJK)
    result = discover(tmp_path)
    payload = {
        "format": "rungraph-discover",
        "version": "0.1",
        "root": str(result.root),
        "members": [
            {
                "path": item.path,
                "id": item.id,
                "stable": item.stable,
                "loads": item.loads,
                "schema_version": item.schema_version,
                "duplicate": item.duplicate,
                "error": item.error,
                "check": None,
            }
            for item in result.members
        ],
        "errors": result.errors,
        "exit_code": result.exit_code,
    }
    assert _discover_payload_length(
        str(result.root),
        result.members,
        [],
        len(result.errors),
        sum(_json_string_length(error) for error in result.errors),
    ) == len(json.dumps(payload, indent=2, sort_keys=False))


def test_init_envelope_length_matches_the_rendered_envelope():
    for message in [NESTING_REFUSAL, CONSTRUCTION_REFUSAL, "a; b; c", CJK * 3]:
        payload = {
            "format": "rungraph-error",
            "version": "0.1",
            "command": "init",
            "error": {"code": "discovery", "message": message},
            "exit_code": 2,
        }
        assert _init_envelope_length(_json_string_length(message)) == len(
            json.dumps(payload, indent=2, sort_keys=False)
        )


# --- the component trie ----------------------------------------------------


# The Windows rows below are PureWindowsPath simulations on Linux, not Windows
# host results.


def test_flat_trie_counts_one_ancestor_per_key():
    index = flat_index(10_000)
    preflight = _preflight(index, [], [], "/")
    assert preflight.n == 10_000
    assert preflight.p == 9_999
    for slot in range(1, preflight.n):
        assert list(index._ancestor_slots(slot)) == [0]
    assert preflight.c == 9_999


def test_deep_fan_counts_the_corrected_pairs():
    index = fan_index()
    preflight = _preflight(index, [], [], "/r")
    assert preflight.n == 10_000
    assert preflight.c == 10_004
    assert preflight.p == 627_984
    assert preflight.chars / (1024 * 1024) == pytest.approx(260.24, abs=0.01)


def test_parent_index_is_below_the_child_index():
    index = flat_index(200)
    for number, node in enumerate(index.nodes):
        assert node.parent < number


def test_collapse_keeps_the_first_slot_and_the_last_folder():
    index = _PathIndex(windows=False)
    assert index.insert(PurePosixPath("/"), ".", 0)
    assert index.insert(PurePosixPath("/x"), "x", 1)
    assert index.insert(PurePosixPath("/y"), "y", 2)
    assert index.insert(PurePosixPath("/x"), "x-later", 3)
    assert index.paths == [".", "x-later", "y"]
    assert index.folders == [0, 3, 2]
    preflight = _preflight(index, [], [], "/")
    assert preflight.n == 3
    assert preflight.p == 2


def test_windows_component_key_is_str_lower():
    assert _component_key("\u0130", True) == "\u0130".lower()
    assert _component_key("\u0130", False) == "\u0130"
    assert _component_key("Strasse", True) == "strasse"
    # The delivered PureWindowsPath comparison agrees with str.lower here.
    assert PureWindowsPath("\u0130") == PureWindowsPath("\u0130".lower())


def test_windows_strasse_differential():
    paths = [r"C:\\", r"C:\Strasse", "C:\\Stra\u00dfe", r"C:\Strasse\child", "C:\\Stra\u00dfe\\child"]
    relatives = [".", "Strasse", "Stra\u00dfe", "Strasse/child", "Stra\u00dfe/child"]
    with_root = _preflight(build_index(paths, relatives, windows=True), [], [], "C:\\")
    assert (with_root.n, with_root.p) == (5, 6)
    without_root = _preflight(
        build_index(paths[1:], relatives[1:], windows=True), [], [], "C:\\"
    )
    assert (without_root.n, without_root.p) == (4, 2)
    # The casefold contrast: folding ß to ss merges the two spellings.
    folded = [r"C:\\", r"C:\strasse", r"C:\strasse", r"C:\strasse\child", r"C:\strasse\child"]
    folded_root = _preflight(build_index(folded, relatives, windows=True), [], [], "C:\\")
    assert (folded_root.n, folded_root.p) == (3, 3)
    folded_plain = _preflight(
        build_index(folded[1:], relatives[1:], windows=True), [], [], "C:\\"
    )
    assert (folded_plain.n, folded_plain.p) == (2, 1)


def test_windows_key_is_lower_not_casefold(monkeypatch):
    """A mutation to casefold must break the delivered differential."""
    assert _component_key("Stra\u00dfe", True) == "stra\u00dfe"
    assert _component_key("Strasse", True) != _component_key("Stra\u00dfe", True)

    paths = [r"C:\\", r"C:\Strasse", "C:\\Stra\u00dfe", r"C:\Strasse\child", "C:\\Stra\u00dfe\\child"]
    relatives = [".", "Strasse", "Stra\u00dfe", "Strasse/child", "Stra\u00dfe/child"]
    monkeypatch.setattr(
        workspace_module,
        "_component_key",
        lambda part, windows: part.casefold() if windows else part,
    )
    mutated = _preflight(build_index(paths, relatives, windows=True), [], [], "C:\\")
    assert (mutated.n, mutated.p) == (3, 3)


def test_windows_i_dot_differential():
    dotted = "ai\u0307"
    capital = "a\u0130"
    junction_paths = [r"C:\\", "C:\\" + dotted, "C:\\" + capital, "C:\\" + capital]
    junction_relatives = [".", dotted, capital, "b"]
    junction = _preflight(
        build_index(junction_paths, junction_relatives, windows=True), [], [], "C:\\"
    )
    assert (junction.n, junction.p) == (2, 1)
    sibling_paths = [r"C:\\", "C:\\" + capital, "C:\\ai"]
    sibling_relatives = [".", capital, "ai"]
    siblings = _preflight(
        build_index(sibling_paths, sibling_relatives, windows=True), [], [], "C:\\"
    )
    assert (siblings.n, siblings.p) == (3, 2)


def test_posix_and_macos_keys_are_exact():
    index = build_index(["/r", "/r/a", "/r/A"], [".", "a", "A"], windows=False)
    preflight = _preflight(index, [], [], "/r")
    assert preflight.n == 3
    assert preflight.p == 2
    # macOS resolve() does not canonicalize case, so the casefold branch stays
    # off there. On Windows the delivered helper is True, so this row is a
    # platform branch rather than an unconditional assertion.
    if os.name != "nt":
        assert workspace_module._is_case_insensitive() is False


def test_multi_root_reads_the_two_anchor_tokens():
    paths = [r"C:\work", r"D:\\", r"D:\child"]
    relatives = ["work", ".", "child"]
    index = build_index(paths, relatives, windows=True)
    preflight = _preflight(index, [], [], "C:\\work")
    assert (preflight.v, preflight.c, preflight.n, preflight.p) == (2, 2, 3, 1)
    assert preflight.trie_bytes == 1_005 + 209
    # Without the C: anchor the tree is single-volume and folds.
    folded = build_index(paths[1:], relatives[1:], windows=True)
    folded_preflight = _preflight(folded, [], [], "D:\\")
    assert (folded_preflight.v, folded_preflight.c, folded_preflight.n, folded_preflight.p) == (
        0,
        1,
        2,
        1,
    )


def test_single_volume_root_can_be_a_key():
    index = build_index([r"D:\\", r"D:\a"], [".", "a"], windows=True)
    preflight = _preflight(index, [], [], "D:\\")
    assert (preflight.v, preflight.c, preflight.n, preflight.p) == (0, 1, 2, 1)
    assert index.trie_bytes == 73 + 51 + TRIE_ANCHOR_BYTES + _internal("a")


# --- the construction guard ------------------------------------------------


def test_component_write_bounds_are_ceilings_not_fixed_charges():
    def component_write(component: str) -> int:
        index = build_index([r"C:\\"], ["."], windows=True)
        before = index.trie_bytes
        assert index.insert(PureWindowsPath("C:/" + component), "x", 1)
        return index.trie_bytes - before

    assert component_write("\u0130" * 255) == 1_329
    assert component_write("\U0001f600" + "a" * 253) == 1_325
    assert component_write("\U0001f600" * 127 + "a") == 821
    assert component_write("\u0130" * 253 + "\U0001f600") == 2_337


def test_cached_path_bounds():
    assert _internal("\U0001f600" + "\u4e2d" * 32_765) == 131_140
    assert _internal("\U0001f600" * 16_383 + "\u4e2d") == 65_612
    assert _internal("\u4e2d" * 32_767) == 65_610
    assert _internal("\U0001f600" + "a" * 4_092) == 16_448
    assert _internal("\U0001f600" + "a" * 3_981 + "/" * 15) == 16_064
    assert _internal("\udc80" * 4_096) == 8_268
    assert _internal("\udc80" * 4_094) == 8_264
    assert _internal("\U0001f600" + "a" * 1_279 + "/" * 7) == 5_224


def test_cached_path_is_charged_at_insert():
    index = build_index(["/r"], ["."], windows=False)
    before = index.cache_bytes
    long_path = "\U0001f600" + "\u4e2d" * 32_765
    assert index.insert(PurePosixPath("/r/a"), long_path, 1)
    assert index.cache_bytes - before == KEY_SLOT_BYTES + 131_140


def test_windows_anchor_is_charged_at_the_stored_lowered_token():
    """The trie stores ``anchor.lower()``, so the charge follows that token."""
    token = "\\\\\u0130\\share"
    lowered = token.lower()
    assert len(lowered) == len(token) + 1
    assert _internal(lowered) == _internal(token) + 2
    index = _PathIndex(windows=True)
    assert index.insert(PureWindowsPath(token + "\\child"), "child", 0)
    assert index._anchor == lowered
    assert index.trie_bytes == (
        TRIE_NODE_BYTES
        + _internal(lowered)
        + TRIE_ANCHOR_BYTES
        + _internal("child")
    )


def test_multi_volume_anchor_is_charged_at_the_lowered_token():
    """A second anchor charge must follow the stored ``lower()`` token.

    This is a PureWindowsPath simulation on Linux, not a Windows host result.
    If the anchor reverts to the pre-lower spelling the trie is 2 B short, so
    the exact total below fails.
    """
    first = _PathIndex(windows=True)
    assert first.insert(PureWindowsPath("C:/work"), "work", 0)
    token = "\\\\\u0130\\share"
    lowered = token.lower()
    assert _internal(lowered) == _internal(token) + 2
    assert first.insert(PureWindowsPath(token + "\\child"), "child", 1)
    assert first.v == 2
    assert first._anchors == {"c:": 0, lowered: 2}
    # Root 124 B, "work" component 286 B, promotion 233 B, the lowered anchor
    # 233 B plus 96 B, and the "child" component 233 B plus 54 B.
    assert first.trie_bytes == (
        TRIE_NODE_BYTES
        + _internal("c:")
        + TRIE_ANCHOR_BYTES
        + _internal("work")
        + TRIE_ANCHOR_BYTES
        + TRIE_ANCHOR_BYTES
        + _internal(lowered)
        + TRIE_ANCHOR_BYTES
        + _internal("child")
    )
    assert first.trie_bytes == 1_259


def test_a_refused_anchor_write_is_not_retained(monkeypatch):
    monkeypatch.setattr(workspace_module, "CONSTRUCTION_LIMIT_BYTES", 100)
    index = _PathIndex(windows=True)
    assert index.insert(PureWindowsPath("C:/a"), "a", 0) is False
    assert index._anchor is None
    assert index._anchors == {}
    assert index.nodes == []
    assert index.trie_bytes == 0
    assert index.n == 0


def test_a_crossed_component_write_is_discarded(monkeypatch):
    """A component write that crosses the cap leaves no node or edge behind."""
    # Root: 73 B node + 50 B "/" string = 123 B trie; the root key's 8 B slot
    # and 50 B path take G to 181 B. One child component costs 233 B plus its
    # 50 B string, so 405 B refuses the component itself.
    monkeypatch.setattr(workspace_module, "CONSTRUCTION_LIMIT_BYTES", 405)
    index = _PathIndex(windows=False)
    assert index.insert(PurePosixPath("/"), ".", 0)
    assert index.g_bytes == 181
    assert index.trie_bytes == 123
    assert len(index.nodes) == 1
    assert index.nodes[0].children == {}
    assert index.insert(PurePosixPath("/a"), "a", 1) is False
    assert len(index.nodes) == 1
    assert index.nodes[0].children == {}
    assert index.trie_bytes == 123
    assert index._components == 0
    assert index.n == 1
    assert index.paths == ["."]


def test_a_crossed_write_is_discarded(monkeypatch):
    monkeypatch.setattr(workspace_module, "CONSTRUCTION_LIMIT_BYTES", 500)
    index = _PathIndex(windows=False)
    assert index.insert(PurePosixPath("/"), ".", 0)
    assert index.g_bytes == 181
    slots = index.n
    paths = list(index.paths)
    assert index.insert(PurePosixPath("/a"), "a", 1) is False
    # The component write fits and is retained; the key's slot and cached path
    # are one write and are both discarded together.
    assert index.g_bytes == 464
    assert index.n == slots
    assert index.paths == paths
    assert index.nodes[index.slots[0]].slot == 0


def test_the_472_byte_probe_does_not_retain_the_refused_key(monkeypatch):
    """The reported 472 B cap must not leave a path behind at 522 B retained."""
    monkeypatch.setattr(workspace_module, "CONSTRUCTION_LIMIT_BYTES", 472)
    index = _PathIndex(windows=False)
    assert index.insert(PurePosixPath("/"), ".", 0)
    assert index.g_bytes == 181
    assert index.insert(PurePosixPath("/a"), "a", 1) is False
    # The component write takes G to 464 B. The 8 B slot plus the 50 B path
    # would take it to 522 B, over the cap, so neither is retained.
    assert index.g_bytes == 464
    assert index.g_bytes + KEY_SLOT_BYTES + _internal("a") == 522
    assert index.n == 1
    assert index.paths == ["."]
    assert index.folders == [0]


def test_construction_crossing_is_the_cached_path():
    index = _PathIndex(windows=False)
    first_components = []
    for chain in range(1_002):
        first = f"k{chain:011d}"
        tail = ["a"] + ["bb"] * 498 if chain < 592 else ["bb"] * 499
        components = [first] + tail
        first_components.append(components)
        relative = "/".join(components)
        assert index.insert(PurePosixPath("/" + relative), relative, chain)
    assert index.g_bytes == 143_862_091
    final = ["z" * 12] + ["ccc"] * 7 + ["dd"] * 492
    final_relative = "/".join(final)
    assert len(final_relative) == 1_516
    assert index.insert(PurePosixPath("/" + final_relative), final_relative, 1_002) is False
    assert index.trie_bytes == 142_435_568
    # The final components are retained, but the key's slot and cached path
    # are one write: 8 B plus the 1,565 B path crosses 144,004,437 B, so
    # neither is retained and the survivor list still has 1,002 keys.
    assert index.cache_bytes == 1_568_540
    assert index.g_bytes == 144_004_108
    assert index.g_bytes <= CONSTRUCTION_LIMIT_BYTES
    assert index.g_bytes + KEY_SLOT_BYTES + 1_565 == 144_005_681
    assert index.n == 1_002
    assert final_relative not in index.paths
    assert index.nodes[index.slots[-1]].slot == index.n - 1
    # The final components created nodes but no key slot on the last one.
    assert index.nodes[-1].slot == -1
    # A guard that charges only the component writes sees the component base.
    assert index.trie_bytes + KEY_SLOT_BYTES * 1_002 + 1_560_524 <= CONSTRUCTION_LIMIT_BYTES
    assert len(CONSTRUCTION_REFUSAL) == 52


def test_v7_replay_is_fourteen_thousand_bytes_under():
    index = _PathIndex(windows=False)
    counts = [8_197 // 1_002 + (1 if number < 8_197 % 1_002 else 0) for number in range(1_002)]
    for chain, ones in enumerate(counts):
        components = [f"k{chain:011d}"] + ["a"] * ones + ["bb"] * (499 - ones)
        relative = "/".join(components)
        assert index.insert(PurePosixPath("/" + relative), relative, chain)
    final = ["z" * 12] + ["ccc"] * 7 + ["dd"] * 492
    relative = "/".join(final)
    assert index.insert(PurePosixPath("/" + relative), relative, 1_002)
    # The v7 reference predates the 50 B single-volume root-string charge.
    assert index.g_bytes - _internal("/") == 143_990_421
    assert CONSTRUCTION_LIMIT_BYTES - (index.g_bytes - _internal("/")) == 14_016


def test_a_small_trie_passes_the_construction_cap():
    index = flat_index(220)
    preflight = _preflight(index, [], [], "/")
    assert index.g_bytes < 1024 * 1024
    assert preflight.p == 219


# --- the count and the two decisions --------------------------------------


def test_accept_and_refuse_boundary_pair():
    """A synthetic boundary pair, not the RFC's measured 859-character row.

    The 84-CJK chain and leaf shape is an in-process approximation of the
    boundary fixture; it reproduces the accept/refuse split, not the RFC
    predictions of 198.10 / 200.42 MiB. The RFC's own measurements are 167.65 /
    177.48 MiB for boundary-700 and 170.06 / 179.28 MiB for boundary-710; the
    710 row is uncapped in that record.
    """
    def build(leaves: int):
        index = _PathIndex(windows=False)
        chain = [CJK * 84 for _ in range(9)]
        members = []
        assert index.insert(PurePosixPath("/r"), ".", 0)
        members.append(member_of(".", 0))
        for depth in range(1, 10):
            relative = "/".join(chain[:depth])
            assert index.insert(PurePosixPath("/r/" + relative), relative, depth)
            members.append(member_of(relative, depth))
        for leaf in range(leaves):
            relative = "/".join(chain + [f"{CJK * 84}{leaf:03d}"])
            assert index.insert(PurePosixPath("/r/" + relative), relative, 10 + leaf)
            members.append(member_of(relative, 10 + leaf))
        return index, members

    accepted_index, accepted_members = build(700)
    accepted = _preflight(accepted_index, accepted_members, [], "/r")
    assert accepted.p == 7_045
    assert accepted.predicted_mb == pytest.approx(198.83, abs=0.01)
    assert accepted.predicted_mb <= 200.0
    refused_index, refused_members = build(710)
    refused = _preflight(refused_index, refused_members, [], "/r")
    assert refused.p == 7_145
    assert refused.predicted_mb == pytest.approx(201.16, abs=0.01)
    assert refused.predicted_mb > 200.0
    # The post-refusal projection keeps the count-phase term and replaces the
    # nested block with the 51-byte string, so the refused surface is 48.41 MiB.
    assert refused.predicted_ref_mb == pytest.approx(48.41, abs=0.01)
    assert refused.predicted_ref_mb <= 200.0


def test_p0_invalid_rows_stay_unenforced():
    """A synthetic P=0 row: it is not the measured 220 invalid-manifest shape."""
    index = _PathIndex(windows=False)
    members = []
    errors = []
    for number in range(220):
        name = f"m{number:03d}"
        assert index.insert(PurePosixPath("/r/" + name), name, number)
        item = member_of(name, number)
        item.schema_version = None
        item.loads = False
        item.error = "x" * 4_000
        members.append(item)
        errors.append(f"{name}: {item.error}")
    preflight = _preflight(index, members, errors, "/r")
    assert preflight.p == 0
    assert preflight.predicted_mb > PROCESS_FLOOR_MB
    # A P=0 tree is never refused by the nesting cap and passes construction.
    assert index.g_bytes < 1024 * 1024


def test_p0_load_error_payload_is_unenforced(tmp_path: Path, monkeypatch):
    # No manifest at the workspace root, so the tree has no nested pair.
    for number in range(3):
        make_manifest(tmp_path / f"m{number}")
    monkeypatch.setattr(workspace_module, "NESTING_BUDGET_MB", 0.0)
    result = discover(tmp_path)
    assert NESTING_REFUSAL not in result.errors
    assert all("nested manifest" not in error for error in result.errors)


def test_earlier_error_filter_keeps_a_member_error_with_the_nested_prefix():
    """A real load error named "nested manifest" is not dropped as nested text.

    The helper is test support for the scale vectors, but its unit test runs in
    the default suite rather than behind the ``scale`` marker.
    """
    member = SimpleNamespace(path="nested manifest", error="boom")
    member_error = "nested manifest: boom"
    real_nested = "nested manifest: 'a' is inside '.'"
    duplicate = "duplicate manifest: 'a' and 'b'"
    root_error = "/r is not a folder"
    earlier = discover_earlier_errors(
        [member_error, real_nested, duplicate, root_error, NESTING_REFUSAL],
        [member],
    )
    assert earlier == [member_error, duplicate, root_error]


def test_refusal_follows_the_duplicate_pass(tmp_path: Path, monkeypatch):
    pytest.importorskip("os")
    if not hasattr(os, "link"):
        pytest.skip("hardlinks unavailable")
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "b")
    os.unlink(tmp_path / "b" / "runevidence.json")
    os.link(tmp_path / "a" / "runevidence.json", tmp_path / "b" / "runevidence.json")
    make_manifest(tmp_path / "a" / "child")
    monkeypatch.setattr(workspace_module, "NESTING_BUDGET_MB", 0.0)
    result = discover(tmp_path)
    assert result.errors[0].startswith("duplicate manifest:")
    assert result.errors[-1] == NESTING_REFUSAL
    assert len(result.errors) == 2
    assert [item.path for item in result.members] == ["a", "a/child", "b"]
    assert result.exit_code == 2


def test_accepted_emission_matches_the_delivered_loop(tmp_path: Path):
    make_manifest(tmp_path)
    for name in ["a", "a/b", "a/b/c", "d", "d/e"]:
        make_manifest(tmp_path / name)
    result = discover(tmp_path)
    assert result.errors == delivered_nested_errors(tmp_path)
    assert result.exit_code == 2


def delivered_nested_errors(root: Path) -> list[str]:
    """The delivered O(n^2) nested loop, kept as the reference for one test."""
    folders = workspace_module._iter_manifest_folders(root)
    resolved = {folder.resolve(): folder for folder in folders}
    errors = []
    for outer in resolved:
        for inner in resolved:
            if inner != outer and outer in inner.parents:
                errors.append(
                    f"nested manifest: {resolved[inner].relative_to(root).as_posix()!r} "
                    f"is inside {resolved[outer].relative_to(root).as_posix()!r}"
                )
    return errors


def test_twenty_five_random_trees_match_the_delivered_loop(tmp_path: Path):
    rng = random.Random(20261201)
    for trial in range(25):
        root = tmp_path / f"tree{trial}"
        root.mkdir()
        depth = rng.randint(1, 4)
        paths = ["."]
        for _ in range(rng.randint(0, 8)):
            parts = [rng.choice("abcd") for _ in range(rng.randint(1, depth))]
            paths.append("/".join(parts))
        for relative in set(paths):
            make_manifest(root if relative == "." else root / relative)
        expected = delivered_nested_errors(root)
        result = discover(root)
        assert result.errors == expected, (trial, result.errors, expected)


def test_seam_calls_are_zero_n_and_twice_n(tmp_path: Path, monkeypatch):
    calls = {"count": 0}
    original = _PathIndex._ancestor_slots

    def counted(self, slot):
        calls["count"] += 1
        return original(self, slot)

    monkeypatch.setattr(_PathIndex, "_ancestor_slots", counted)
    make_manifest(tmp_path)
    for name in ["a", "a/b", "c"]:
        make_manifest(tmp_path / name)

    result = discover(tmp_path)
    assert result.exit_code == 2
    expected_n = 4
    assert calls["count"] == 2 * expected_n

    calls["count"] = 0
    monkeypatch.setattr(workspace_module, "NESTING_BUDGET_MB", 0.0)
    discover(tmp_path)
    assert calls["count"] == expected_n

    calls["count"] = 0
    monkeypatch.setattr(workspace_module, "CONSTRUCTION_LIMIT_BYTES", 200)
    result = discover(tmp_path)
    assert result.errors == [CONSTRUCTION_REFUSAL]
    assert calls["count"] == 0


def test_the_nesting_phase_never_walks_parents(tmp_path: Path, monkeypatch):
    make_manifest(tmp_path)
    for name in ["a", "a/b"]:
        make_manifest(tmp_path / name)

    original = Path.parents
    active = {"on": False}

    def guarded(self):
        if active["on"]:
            raise AssertionError("Path.parents is not part of the nesting phase")
        return original.__get__(self, type(self))

    original_seam = _PathIndex._ancestor_slots

    def seam(self, slot):
        active["on"] = True
        try:
            yield from original_seam(self, slot)
        finally:
            active["on"] = False

    monkeypatch.setattr(Path, "parents", property(guarded))
    monkeypatch.setattr(_PathIndex, "_ancestor_slots", seam)
    result = discover(tmp_path)
    assert any("nested manifest" in error for error in result.errors)

    source = Path(workspace_module.__file__).read_text(encoding="utf-8")
    start = source.index("def _preflight(")
    end = source.index("def _iter_manifest_folders(")
    assert ".parents" not in source[start:end]


def test_count_metadata_is_released_before_the_pair_index():
    source = Path(workspace_module.__file__).read_text(encoding="utf-8")
    start = source.index("def _preflight(")
    end = source.index("def _nested_messages(")
    section = source[start:end]
    assert section.index("del metadata") < section.index("pair_index =")
    # The exact bucket charge is summed from ``hits`` before that list is
    # released; the release stays before the emission pass allocates buckets.
    assert section.index("pair_index = _bucket_index_bytes(hits)") < section.index(
        "del hits"
    )


def _pair_index_storage(buckets: list[array]) -> int:
    return sum(sys.getsizeof(bucket) for bucket in buckets) + sys.getsizeof(buckets)


def _chain_index(length: int, chains: int) -> _PathIndex:
    """A tree of independent key chains, each ``length`` keys deep."""
    index = _PathIndex(windows=False)
    order = 0
    for chain in range(chains):
        components = [f"c{chain:05d}"] + [
            f"k{depth:02d}" for depth in range(1, length)
        ]
        for depth in range(length):
            relative = "/".join(components[: depth + 1])
            assert index.insert(PurePosixPath("/" + relative), relative, order)
            order += 1
    return index


def test_array_capacity_matches_cpython_growth():
    """The charge follows the real ``array('i')`` capacity, not 4 P."""
    actual = array("i")
    for count in range(1, 20_001):
        actual.append(0)
        expected = (sys.getsizeof(actual) - ARRAY_OBJECT_BYTES) // PAIR_INDEX_BYTES
        assert _array_capacity(count) == expected
    assert [_array_capacity(count) for count in range(11)] == [
        0,
        4,
        4,
        4,
        4,
        8,
        8,
        8,
        8,
        16,
        16,
    ]
    assert _array_capacity(19_999) == 21_006


def test_pair_buckets_use_exact_packed_array_storage():
    """A 19,999-entry bucket and its 20,000-slot list are charged exactly."""
    index = flat_index(20_000)
    buckets = _pair_buckets(index)
    preflight = _preflight(index, [], [], "/")
    assert preflight.p == 19_999
    assert preflight.n == 20_000
    assert len(buckets) == 20_000
    assert all(isinstance(bucket, array) for bucket in buckets)
    assert buckets[0].itemsize == PAIR_INDEX_BYTES
    assert len(buckets[0]) == 19_999
    # The exact array object plus its append-grown data block.
    assert sys.getsizeof(buckets[0]) == (
        ARRAY_OBJECT_BYTES + PAIR_INDEX_BYTES * _array_capacity(19_999)
    )
    # The pre-sized outer list is part of the index, at its exact 56 + 8n.
    assert sys.getsizeof(buckets) == (
        BUCKET_LIST_OVERHEAD_BYTES + BUCKET_LIST_SLOT_BYTES * 20_000
    )
    storage = _pair_index_storage(buckets)
    assert storage == preflight.pair_index_bytes == 1_844_080
    # The old list-of-lists shape is far above the charge this test guards.
    assert sys.getsizeof([0] * 19_999) > sys.getsizeof(buckets[0])


def test_pair_index_bounds_five_thousand_small_buckets():
    """5,000 one-entry buckets over 10,000 keys are charged exactly.

    The pre-sized list plus the real 4-slot capacity of a one-entry array
    retains 960,056 B: 880,000 B of array objects and data blocks plus an
    80,056 B outer list. The old flat 96 B term charged 981,200 B here, so it
    overcharged this shape while undercharging the short-bucket chains below.
    """
    index = _PathIndex(windows=False)
    order = 0
    for number in range(5_000):
        parent = f"p{number:04d}"
        child = f"{parent}/c"
        assert index.insert(PurePosixPath("/" + parent), parent, order)
        order += 1
        assert index.insert(PurePosixPath("/" + child), child, order)
        order += 1
    preflight = _preflight(index, [], [], "/")
    assert (preflight.n, preflight.p) == (10_000, 5_000)
    storage = _pair_index_storage(_pair_buckets(index))
    assert storage == preflight.pair_index_bytes == 960_056


@pytest.mark.parametrize(
    "length, chains, expected_n, expected_p, expected_bytes",
    [
        (22, 454, 9_988, 104_874, 1_425_616),
        (22, 909, 19_998, 209_979, 2_854_316),
        (25, 400, 10_000, 120_000, 1_481_656),
        # 11 nested directories with manifests: a single 10-entry bucket down
        # to an empty one, so the 1,200 B of arrays plus the 144 B list is the
        # whole index. The old flat charge was 1,289.20 B.
        (11, 1, 11, 55, 1_344),
    ],
)
def test_short_bucket_chains_are_charged_exactly(
    length, chains, expected_n, expected_p, expected_bytes
):
    index = _chain_index(length, chains)
    preflight = _preflight(index, [], [], "/")
    assert (preflight.n, preflight.p) == (expected_n, expected_p)
    buckets = _pair_buckets(index)
    storage = _pair_index_storage(buckets)
    assert storage == expected_bytes
    assert storage == preflight.pair_index_bytes
    # The old 4 P overalloc plus flat 96 B per outer undercharged every
    # short-bucket chain shape.
    assert storage > 1.06 * PAIR_INDEX_BYTES * preflight.p + 96 * preflight.n


def test_hits_are_not_kept_after_the_count_pass():
    index = flat_index(100)
    preflight = _preflight(index, [], [], "/")
    assert not hasattr(preflight, "hits")


def test_last_manifest_is_released_before_the_duplicate_pass(tmp_path: Path, monkeypatch):
    make_manifest(tmp_path)
    make_manifest(tmp_path / "a")
    references = []
    real_load = workspace_module.load_manifest
    loads = {"count": 0}
    expected = 2

    def tracked(path):
        loaded = real_load(path)
        references.append(weakref.ref(loaded))
        loads["count"] += 1
        return loaded

    real_lstat = os.lstat
    seen = {"checked": False}

    def probing_lstat(path, *args, **kwargs):
        if (
            not seen["checked"]
            and loads["count"] >= expected
            and os.fspath(path).endswith("runevidence.json")
        ):
            seen["checked"] = True
            assert references, "no load was tracked"
            assert references[-1]() is None, "the last LoadedManifest is still alive"
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(workspace_module, "load_manifest", tracked)
    monkeypatch.setattr(os, "lstat", probing_lstat)
    result = discover(tmp_path)
    assert seen["checked"], "the duplicate pass never ran"
    assert result.exit_code == 2
    assert len(result.errors) == 1


def test_alias_members_are_charged_at_m():
    """710 keys with 10,000 folder records: the alias shape refuses at m."""
    index = _PathIndex(windows=False)
    chain = [CJK * 84 for _ in range(9)]
    members = []
    assert index.insert(PurePosixPath("/r"), ".", 0)
    members.append(member_of(".", 0))
    for depth in range(1, 10):
        relative = "/".join(chain[:depth])
        assert index.insert(PurePosixPath("/r/" + relative), relative, depth)
        members.append(member_of(relative, depth))
    for leaf in range(700):
        relative = "/".join(chain + [f"{CJK * 84}{leaf:03d}"])
        assert index.insert(PurePosixPath("/r/" + relative), relative, 10 + leaf)
        members.append(member_of(relative, 10 + leaf))
    # 9,290 scanned junction aliases resolve to the same 710 keys.
    for alias in range(9_290):
        name = f"alias{alias:059d}"
        members.append(
            DiscoveredMember(
                path=name, id="prov-" + "x" * 64, stable=False, loads=True,
                schema_version="0.1",
            )
        )
    # The duplicate pass emits one error per same-inode repeat.
    duplicate = (
        "duplicate manifest: " + repr("a" * 64) + " and " + repr("b" * 64)
    )
    last = "duplicate manifest: " + repr("a" * 64) + " and " + repr(CJK * 856 + "xyz")
    assert len(duplicate) == 157
    assert len(last) == 952
    errors = [duplicate] * 9_289 + [last]
    preflight = _preflight(index, members, errors, "/r")
    assert preflight.n == 710
    assert preflight.m == 10_000
    assert preflight.member_bytes >= (MEMBER_SLOT_BYTES + MEMBER_FIXED_BYTES) * 10_000
    assert preflight.error_bytes >= ERROR_SLOT_BYTES * 9_290
    # 8m, 512m and 896m are charged at m, keys at n.
    assert preflight.json_bytes > preflight.member_bytes + MEMBER_JSON_TOKEN_BYTES * 10_000
    retained = (
        preflight.trie_bytes
        + preflight.cache_bytes
        + preflight.member_bytes
        + preflight.error_bytes
    )
    assert 29.0 <= retained / (1024 * 1024) <= 32.0
    assert preflight.predicted_mb > 200.0
    # The local synthetic alias and error text predicts 220.33 MiB. The RFC
    # alias construction is 219.4 (219.40 on the rounded 153.50 inputs); the
    # 0.93 MiB gap is fixture text, not a model difference.
    assert preflight.predicted_mb == pytest.approx(220.33, abs=0.05)


def test_flat_accept_matches_the_delivered_members_and_errors(tmp_path: Path):
    make_manifest(tmp_path)
    for number in range(60):
        make_manifest(tmp_path / f"m{number:02d}")
    result = discover(tmp_path)
    assert result.errors == delivered_nested_errors(tmp_path)
    assert [item.path for item in result.members] == ["."] + [
        f"m{number:02d}" for number in range(60)
    ]
    assert result.exit_code == 2


def test_check_refusal_exit_parity(tmp_path: Path, monkeypatch):
    check_manifest = {
        "schema_version": "0.1",
        "project": {"id": "p", "name": "p"},
        "runs": [{"id": "r"}],
        "artifacts": [
            {"id": "data", "path": "data.csv", "sha256": "0" * 64, "size_bytes": 1}
        ],
        "results": [{"id": "acc", "run_id": "r", "name": "accuracy", "value": 0.9}],
        "evidence": [
            {"id": "claim", "claim": "d", "supports": ["data"], "contradicts": []}
        ],
    }
    make_manifest(tmp_path)
    (tmp_path / "runevidence.json").write_text(json.dumps(check_manifest))
    make_manifest(tmp_path / "a")
    (tmp_path / "a" / "runevidence.json").write_text(json.dumps(check_manifest))
    monkeypatch.setattr(workspace_module, "NESTING_BUDGET_MB", 0.0)
    code, output = run_cli(["discover", "--check", "--json", str(tmp_path)])
    assert code == 1
    payload = json.loads(output)
    assert payload["errors"] == [NESTING_REFUSAL]
    assert payload["exit_code"] == 1
    code, output = run_cli(["discover", "--json", str(tmp_path)])
    assert code == 2


# --- the CLI surfaces ------------------------------------------------------


def run_cli(argv):
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        code = main(argv)
    return code, stream.getvalue()


def test_accepted_json_is_byte_identical_to_the_delivered_payload(tmp_path: Path):
    make_manifest(tmp_path)
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "a" / "b")
    code, output = run_cli(["discover", "--json", str(tmp_path)])
    assert code == 2
    payload = json.loads(output)
    assert payload["errors"] == delivered_nested_errors(tmp_path)
    assert [member["path"] for member in payload["members"]] == [".", "a", "a/b"]


def test_refused_json_has_one_error_and_exit_two(tmp_path: Path, monkeypatch):
    make_manifest(tmp_path)
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "a" / "b")
    monkeypatch.setattr(workspace_module, "NESTING_BUDGET_MB", 0.0)
    code, output = run_cli(["discover", "--json", str(tmp_path)])
    assert code == 2
    payload = json.loads(output)
    assert payload["errors"] == [NESTING_REFUSAL]
    assert payload["exit_code"] == 2


def test_refused_init_envelope_and_force(tmp_path: Path, monkeypatch):
    make_manifest(tmp_path)
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "a" / "b")
    monkeypatch.setattr(workspace_module, "NESTING_BUDGET_MB", 0.0)
    code, output = run_cli(["init", str(tmp_path)])
    assert code == 2
    payload = json.loads(output)
    assert payload["format"] == "rungraph-error"
    assert payload["command"] == "init"
    assert payload["error"]["code"] == "discovery"
    assert payload["error"]["message"] == NESTING_REFUSAL
    assert not (tmp_path / workspace_module.WORKSPACE_FILENAME).exists()

    code, _ = run_cli(["init", str(tmp_path), "--force"])
    assert code == 0
    written = json.loads((tmp_path / workspace_module.WORKSPACE_FILENAME).read_text())
    assert [member["path"] for member in written["members"]] == [".", "a", "a/b"]


def test_refused_init_join_with_an_earlier_error(tmp_path: Path, monkeypatch):
    if not hasattr(os, "link"):
        pytest.skip("hardlinks unavailable")
    make_manifest(tmp_path / "a")
    make_manifest(tmp_path / "b")
    os.unlink(tmp_path / "b" / "runevidence.json")
    os.link(tmp_path / "a" / "runevidence.json", tmp_path / "b" / "runevidence.json")
    make_manifest(tmp_path / "a" / "child")
    monkeypatch.setattr(workspace_module, "NESTING_BUDGET_MB", 0.0)
    code, output = run_cli(["init", str(tmp_path)])
    assert code == 2
    message = json.loads(output)["error"]["message"]
    assert message.startswith("duplicate manifest:")
    assert message.endswith("; " + NESTING_REFUSAL)


def test_construction_refusal_is_fifty_two_bytes(tmp_path: Path, monkeypatch):
    make_manifest(tmp_path)
    make_manifest(tmp_path / "a")
    monkeypatch.setattr(workspace_module, "CONSTRUCTION_LIMIT_BYTES", 100)
    result = discover(tmp_path)
    assert result.errors == [CONSTRUCTION_REFUSAL]
    assert len(CONSTRUCTION_REFUSAL) == 52
    assert len(NESTING_REFUSAL) == 51
    assert NESTED_FRAMING_BYTES == 28
    assert KEY_SLOT_BYTES == 8
    assert ERROR_SLOT_BYTES == 9
    assert TRIE_NODE_BYTES == 73
    assert TRIE_EDGE_BYTES == 160
    assert TRIE_ANCHOR_BYTES == 233
    assert PROCESS_FLOOR_MB == 35.2
    assert NESTING_BUDGET_MB == 200.0
