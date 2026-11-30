"""The public ``rescan`` route, end to end.

Every case runs the real CLI over generated TensorBoard event files: the
preflight refusals and their fixed texts, discovery and classification, the
core merge, the write path and its backup, locks, dry runs and the JSON
document.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import stat
from pathlib import Path

import pytest

from runevidence import cli
from runevidence.cli import build_parser, main
from runevidence.manifest import dump_raw, load_manifest
from runevidence.models import MANIFEST_FILENAME
from runevidence.rescan import CLASS_KEYS, RescanReport

import tensorboard_builder as tb

pytest.importorskip(
    "runevidence_tensorboard.adapter",
    reason="install packages/runevidence-tensorboard to run these tests",
)

pytestmark = pytest.mark.skipif(
    os.name != "posix", reason="event-file fixtures and locks are POSIX"
)

EVENT_VERSION = b"brain.Event:2"


# --- fixtures -------------------------------------------------------------


def events(*pairs: tuple[bytes, float, int], extra: bytes = b"") -> bytes:
    payloads = [tb.event(file_version=EVENT_VERSION)]
    for tag, value, step in pairs:
        payloads.append(tb.scalar_event(tag, value, step=step))
    return tb.records(*payloads) + extra


def folder(tmp_path: Path, name: str = "lab") -> Path:
    root = tmp_path / name
    root.mkdir()
    return root


def write(root: Path, rel: str, data: bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def initialized(tmp_path: Path, name: str = "lab") -> Path:
    root = folder(tmp_path, name)
    write(root, "logs/events.out.tfevents.1", events((b"loss", 1.0, 1)))
    code, out = run_init(root, "--adapter", "tensorboard")
    assert code == 0, out
    return root


def manifest(root: Path) -> Path:
    return root / MANIFEST_FILENAME


def document(root: Path) -> dict:
    return json.loads(manifest(root).read_text(encoding="utf-8"))


def save(root: Path, doc: dict) -> None:
    manifest(root).write_bytes(dump_raw(doc).encode("utf-8"))


def run(root: Path, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["rescan", str(root), *args])
    return code, out.getvalue()


def run_init(root: Path, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["init", str(root), *args])
    return code, out.getvalue()


def backups(root: Path) -> list[str]:
    return sorted(
        path.name for path in root.iterdir() if ".bak" in path.name
    )


def result_by_tag(doc: dict, tag: str) -> dict:
    for result in doc.get("results", ()):
        locator = result.get("locator")
        if isinstance(locator, dict) and locator.get("tag") == tag:
            return result
    raise AssertionError(f"no result for {tag!r}")


def add_claim(doc: dict, claim_id: str, target: str) -> None:
    doc.setdefault("evidence", []).append(
        {"id": claim_id, "claim": "rests on a recorded result", "supports": [target]}
    )


# --- route ----------------------------------------------------------------


def test_route_is_registered_last_with_the_rfc_surface():
    parser = build_parser()
    sub = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    assert list(sub.choices)[-1] == "rescan"
    route = sub.choices["rescan"]
    options = {
        option for action in route._actions for option in action.option_strings
    }
    assert options == {
        "-h", "--help", "--adapter", "--tags",
        "--include-strings", "--include-histograms", "--include-images",
        "--include-audio", "--include-tensors", "--include-tf2-media",
        "--include-tf2-histograms", "--accept-values", "--prune-stale",
        "--accept-digest", "--dry-run", "--json",
    }
    ns = parser.parse_args(["rescan", "x", "--dry-run"])
    assert ns.func is cli.cmd_rescan
    assert ns.adapter is None and ns.dry_run is True and ns.json is False


# --- success --------------------------------------------------------------


def test_a_new_event_file_appends_its_artifact_and_results(tmp_path):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))

    code, out = run(root)

    assert code == 0, out
    assert "Rescanned" in out and "with tensorboard (schema 0.5)" in out
    assert "2 added" in out
    assert "+ tb-art-" in out and "logs/events.out.tfevents.2" in out
    assert "+ tb-res-" in out and "acc @ 1" in out
    assert "Wrote" in out and "Next: runevidence validate" in out
    doc = document(root)
    assert len(doc["artifacts"]) == 2
    assert len(doc["results"]) == 2
    assert main(["validate", str(root)]) == 0


def test_a_second_rescan_is_a_byte_identical_no_op(tmp_path):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))
    assert run(root)[0] == 0
    before = manifest(root).read_bytes()

    code, out = run(root)

    assert code == 0, out
    assert "Nothing to merge: 0 added" in out
    assert "The manifest is unchanged and no backup was made" in out
    assert manifest(root).read_bytes() == before


def test_growth_updates_the_digest_and_validates(tmp_path):
    root = initialized(tmp_path)
    write(
        root,
        "logs/events.out.tfevents.1",
        events((b"loss", 1.0, 1), (b"loss", 0.5, 2)),
    )

    code, out = run(root)

    assert code == 0, out
    assert "1 added" in out
    assert "loss @ 2" in out
    doc = document(root)
    artifact = doc["artifacts"][0]
    assert artifact["sha256"] == __import__("hashlib").sha256(
        (root / "logs/events.out.tfevents.1").read_bytes()
    ).hexdigest()
    assert main(["validate", str(root)]) == 0


def test_dry_run_takes_no_lock_and_writes_nothing(tmp_path):
    from runevidence import directory_publication as dp

    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))
    before = manifest(root).read_bytes()

    with dp.builtin_writer_admission_lock(root):
        code, out = run(root, "--dry-run")

    assert code == 0, out
    assert "2 added" in out
    assert "Dry run: nothing was written." in out
    assert "Wrote" not in out
    assert manifest(root).read_bytes() == before
    assert backups(root) == []


def test_dry_run_json_reports_without_writing(tmp_path):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))

    code, out = run(root, "--dry-run", "--json")

    assert code == 0
    data = json.loads(out)
    assert data["format"] == "runevidence-rescan-v1"
    assert data["dry_run"] is True and data["wrote"] is False
    assert data["backup"] is None
    assert data["counts"]["added"] == len(data["added"]) == 2


# --- admission and manifest refusals --------------------------------------


def test_busy_lock_is_the_delivered_text_and_writes_nothing(tmp_path):
    from runevidence import directory_publication as dp

    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))
    before = manifest(root).read_bytes()

    with dp.builtin_writer_admission_lock(root):
        code, out = run(root)

    assert (code, out) == (2, cli.BUSY_TEXT + "\n")
    assert manifest(root).read_bytes() == before


def test_missing_manifest_text(tmp_path):
    root = folder(tmp_path)
    code, out = run(root)
    assert (code, out) == (
        2, "ERROR: no manifest was found to rescan; nothing was written\n"
    )
    assert not manifest(root).exists()


def test_size_limit_is_refused_before_load(tmp_path):
    root = initialized(tmp_path)
    with open(manifest(root), "r+b") as handle:
        handle.truncate(cli.RESCAN_MAX_MANIFEST_BYTES + 1)

    code, out = run(root)

    assert (code, out) == (
        2, "ERROR: the manifest exceeds the size limit; nothing was written\n"
    )


def test_unreadable_manifest_text(tmp_path):
    root = initialized(tmp_path)
    manifest(root).write_bytes(b"{not json\n")

    code, out = run(root)

    assert (code, out) == (
        2, "ERROR: the manifest could not be loaded; nothing was written\n"
    )


def test_unknown_explicit_adapter_text(tmp_path):
    root = initialized(tmp_path)
    code, out = run(root, "--adapter", "nope")
    assert (code, out) == (
        2, "ERROR: the adapter is not installed; nothing was written\n"
    )


def test_non_mergeable_adapter_text(tmp_path):
    root = initialized(tmp_path)
    code, out = run(root, "--adapter", "generic")
    assert (code, out) == (
        2,
        "ERROR: the adapter has no result-merge capability; nothing was written\n",
    )


def test_the_capability_gate_is_an_and(tmp_path, monkeypatch):
    from runevidence import adapters as adapters_module
    from runevidence.adapters import Adapter

    class FlagOnly(Adapter):
        name = "flag-only"
        supports_rescan_merge = True

        def discover(self, root):
            raise AssertionError("discovery ran for a non-mergeable adapter")

        def extract(self, root, discovery, *, project_id, project_name):
            raise AssertionError("extraction ran for a non-mergeable adapter")

    class MethodOnly(Adapter):
        name = "method-only"
        supports_rescan_merge = False

        def schema_for_flags(self, **flags):
            return "0.5"

        def discover(self, root):
            raise AssertionError("discovery ran for a non-mergeable adapter")

        def extract(self, root, discovery, *, project_id, project_name):
            raise AssertionError("extraction ran for a non-mergeable adapter")

    root = initialized(tmp_path)
    registry = {"flag-only": FlagOnly, "method-only": MethodOnly}
    monkeypatch.setattr(adapters_module, "available_adapters", lambda: registry)

    for name in registry:
        code, out = run(root, "--adapter", name)
        assert (code, out) == (
            2,
            "ERROR: the adapter has no result-merge capability; nothing was written\n",
        )


def test_inference_refuses_a_manifest_without_a_tensorboard_locator(tmp_path):
    root = folder(tmp_path)
    write(root, "notes.txt", b"notes\n")
    assert run_init(root, "--adapter", "generic")[0] == 0

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: cannot infer a merge-capable adapter for this manifest; "
        "nothing was written\n",
    )


def test_schema_mismatch_refuses_before_discovery(tmp_path, monkeypatch):
    root = initialized(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("discovery ran for a schema mismatch")

    monkeypatch.setattr(
        "runevidence_tensorboard.adapter.TensorboardAdapter.discover", forbidden
    )

    code, out = run(root, "--include-images")

    assert (code, out) == (
        2,
        "ERROR: the manifest and adapter schemas for these flags differ; "
        "nothing was written\n",
    )


def test_a_directory_artifact_is_an_unsupported_surface(tmp_path):
    root = initialized(tmp_path)
    doc = document(root)
    doc["artifacts"][0]["artifact_type"] = "directory"
    doc["artifacts"][0]["sha256"] = None
    doc["artifacts"][0]["size_bytes"] = None
    doc["artifacts"][0]["digest_format"] = "runevidence-directory-v1"
    save(root, doc)

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: the manifest records an artifact this version cannot merge; "
        "nothing was written\n",
    )


def test_a_volatile_artifact_is_an_unsupported_surface(tmp_path):
    root = initialized(tmp_path)
    doc = document(root)
    artifact = doc["artifacts"][0]
    artifact["volatile"] = True
    artifact["sha256"] = None
    artifact["size_bytes"] = None
    save(root, doc)

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: the manifest records an artifact this version cannot merge; "
        "nothing was written\n",
    )


def test_an_own_file_artifact_is_an_unsupported_surface(tmp_path):
    root = folder(tmp_path, "evidence")
    write(root, "logs/events.out.tfevents.1", events((b"loss", 1.0, 1)))
    assert run_init(root, "--adapter", "tensorboard")[0] == 0
    doc = document(root)
    doc["artifacts"].append(
        {
            "id": "own",
            "path": "runevidence.json",
            "sha256": "a" * 64,
            "size_bytes": 0,
        }
    )
    save(root, doc)

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: the manifest records an artifact this version cannot merge; "
        "nothing was written\n",
    )


@pytest.mark.parametrize(
    "path",
    ["/abs/events", "C:\\logs\\events", "./logs/events", "a//b", "a/", "a/../b", "a\\b"],
)
def test_a_noncanonical_recorded_path_is_refused(tmp_path, path):
    root = initialized(tmp_path)
    doc = document(root)
    doc["artifacts"][0]["path"] = path
    save(root, doc)

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: an artifact path is not a canonical relative path; "
        "nothing was written\n",
    )


def test_invalid_tags_refuses_before_discovery(tmp_path, monkeypatch):
    root = initialized(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("discovery ran for an invalid pattern")

    monkeypatch.setattr(
        "runevidence_tensorboard.adapter.TensorboardAdapter.discover", forbidden
    )

    code, out = run(root, "--tags", "")

    assert (code, out) == (
        2, "ERROR: invalid --tags pattern; nothing was written\n"
    )


def test_already_capped_manifest_text(tmp_path, monkeypatch):
    root = initialized(tmp_path)
    monkeypatch.setattr(cli, "_tensorboard_cap", lambda manifest: (True, frozenset()))

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: the manifest already exceeds the result or tag limit; "
        "nothing was written\n",
    )


def test_discovery_failure_maps_to_extract_failed(tmp_path, monkeypatch):
    root = initialized(tmp_path)

    def broken(*args, **kwargs):
        raise OSError("boom")

    monkeypatch.setattr(
        "runevidence_tensorboard.adapter.TensorboardAdapter.discover", broken
    )

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: the adapter could not produce the requested results; "
        "nothing was written\n",
    )


# --- merge classes --------------------------------------------------------


def test_changed_value_refuses_then_accepts(tmp_path):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.1", events((b"loss", 2.0, 1)))
    before = manifest(root).read_bytes()

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: a recorded value no longer matches the folder; nothing was "
        "written; use --accept-values to accept the observed values\n",
    )
    assert manifest(root).read_bytes() == before
    assert backups(root) == []

    code, out = run(root, "--accept-values")

    assert code == 0, out
    assert "! tb-res-" in out and "recorded 1.0, observed 2.0 (accepted)" in out
    assert result_by_tag(document(root), "loss")["value"] == 2.0
    assert main(["validate", str(root)]) == 0


def test_accept_values_prints_the_claim_reminder(tmp_path):
    root = initialized(tmp_path)
    doc = document(root)
    add_claim(doc, "final-loss", result_by_tag(doc, "loss")["id"])
    save(root, doc)
    write(root, "logs/events.out.tfevents.1", events((b"loss", 2.0, 1)))

    code, out = run(root, "--accept-values")

    assert code == 0, out
    assert (
        "Re-read these claims; they rest on what changed: final-loss\n" in out
    )


def test_renamed_file_reports_the_recovery_route(tmp_path):
    root = initialized(tmp_path)
    (root / "logs/events.out.tfevents.1").rename(
        root / "logs/events.out.tfevents.1.renamed"
    )

    code, out = run(root)

    assert code == 0, out
    assert "1 not found" in out
    assert "Next: if a file was renamed" in out
    assert "evidence edit" in out
    assert "artifact remove --with-results" in out


def test_deleted_file_reports_the_recovery_route(tmp_path):
    root = initialized(tmp_path)
    (root / "logs/events.out.tfevents.1").unlink()

    code, out = run(root)

    assert code == 0, out
    assert "1 not found" in out
    assert "If it was deleted, remove the old artifact the same way" in out


def test_recovery_route_is_text_only(tmp_path):
    root = initialized(tmp_path)
    (root / "logs/events.out.tfevents.1").rename(
        root / "logs/events.out.tfevents.1.renamed"
    )

    code, out = run(root, "--json")

    assert code == 0
    data = json.loads(out)
    assert set(data) == {
        "format", "version", "ok", "exit_code", "dry_run", "manifest",
        "adapter", "schema_version", "wrote", "backup", "counts", "added",
        "unchanged", "changed_conflict", "changed_digest_conflict",
        "changed_type_conflict", "pruned", "stale", "refused_cited",
        "out_of_scope", "orphaned", "not_found", "authored_preserved",
        "skipped", "metrics", "claims_at_risk", "notes",
    }


def test_changed_digest_refuses_then_accepts(tmp_path):
    root = initialized(tmp_path)
    doc = document(root)
    doc["results"].append(
        {
            "id": "acc",
            "run_id": doc["runs"][0]["id"],
            "name": "acc @ 1",
            "value": 0.9,
            "artifact_id": doc["artifacts"][0]["id"],
            "locator": {
                "kind": "tensorboard",
                "tag": "acc",
                "step": 1,
                "occurrence": 0,
            },
        }
    )
    save(root, doc)
    write(
        root,
        "logs/events.out.tfevents.1",
        events((b"loss", 1.0, 1), (b"acc", 0.9, 1), (b"loss", 0.5, 2)),
    )

    code, out = run(root, "--tags", "loss")

    assert (code, out) == (
        2,
        "ERROR: an artifact changed and one of its results was not compared; "
        "nothing was written\n",
    )

    code, out = run(root, "--tags", "loss", "--accept-digest")

    assert code == 0, out
    assert "digest accepted" in out
    assert "1 result was not compared" in out
    doc = document(root)
    digest = doc["artifacts"][0]["sha256"]
    assert digest == __import__("hashlib").sha256(
        (root / "logs/events.out.tfevents.1").read_bytes()
    ).hexdigest()


def test_stale_result_is_kept_and_reported(tmp_path):
    root = initialized(tmp_path)
    write(
        root,
        "logs/events.out.tfevents.1",
        events((b"loss", 1.0, 1), (b"acc", 0.9, 2)),
    )
    assert run(root)[0] == 0
    # Remove the acc observation but keep the loss one.
    write(root, "logs/events.out.tfevents.1", events((b"loss", 1.0, 1)))

    code, out = run(root)

    assert code == 0, out
    assert "1 stale (0 pruned, 0 cited)" in out
    assert "no longer observed" in out
    assert main(["validate", str(root)]) == 1


def test_cited_stale_refuses_prune_and_uncited_prunes(tmp_path):
    root = initialized(tmp_path)
    write(
        root,
        "logs/events.out.tfevents.1",
        events((b"loss", 1.0, 1), (b"acc", 0.9, 2)),
    )
    assert run(root)[0] == 0
    doc = document(root)
    stale_id = result_by_tag(doc, "acc")["id"]
    add_claim(doc, "claim-baseline", stale_id)
    save(root, doc)
    write(root, "logs/events.out.tfevents.1", events((b"loss", 1.0, 1)))

    code, out = run(root, "--prune-stale")

    assert (code, out) == (
        2,
        "ERROR: a result that is no longer observed is cited; nothing was written\n",
    )

    code, out = run(root)

    assert code == 0, out
    assert "1 cited" in out and "cited by claim-baseline" in out

    doc = document(root)
    doc["evidence"] = []
    save(root, doc)
    code, out = run(root, "--prune-stale")
    assert code == 0, out
    assert "1 pruned" in out
    assert all(r["id"] != stale_id for r in document(root)["results"])


def test_removed_event_file_is_not_found_and_orphans_its_results(tmp_path):
    root = initialized(tmp_path)
    (root / "logs/events.out.tfevents.1").unlink()

    code, out = run(root)

    assert code == 0, out
    assert "1 orphaned" in out and "1 not found" in out
    assert "artifact no longer in the folder (kept)" in out
    assert "no longer in the folder (kept)" in out


def test_narrow_tags_keep_other_results_out_of_scope(tmp_path):
    root = initialized(tmp_path)
    write(
        root,
        "logs/events.out.tfevents.1",
        events((b"loss", 1.0, 1), (b"acc", 0.9, 1)),
    )
    assert run(root)[0] == 0

    code, out = run(root, "--tags", "loss")

    assert code == 0, out
    assert "1 out of scope" in out
    assert "tag not selected (preserved)" in out


def test_an_unrecorded_symlink_is_skipped(tmp_path):
    root = initialized(tmp_path)
    try:
        os.symlink(
            root / "logs/events.out.tfevents.1", root / "logs/linked-events"
        )
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symbolic links unavailable: {exc.__class__.__name__}")

    code, out = run(root)

    assert code == 0, out
    assert "1 skipped" in out
    assert "logs/linked-events: not a regular file (skipped)" in out
    assert len(document(root)["artifacts"]) == 1


def test_an_excluded_recorded_path_is_authored_preserved(tmp_path):
    root = initialized(tmp_path)
    (root / ".git").mkdir()
    write(root, ".git/notes.txt", b"notes\n")
    doc = document(root)
    doc["artifacts"].append(
        {
            "id": "excluded",
            "path": ".git/notes.txt",
            "sha256": __import__("hashlib").sha256(b"notes\n").hexdigest(),
            "size_bytes": 6,
        }
    )
    save(root, doc)

    code, out = run(root)

    assert code == 0, out
    assert "1 authored-preserved" in out
    assert "path excluded from discovery (preserved)" in out


def test_type_conflict_after_preflight_is_an_error_even_on_a_dry_run(
    tmp_path, monkeypatch
):
    root = initialized(tmp_path)
    target = root / "logs/events.out.tfevents.1"
    real_discover = None

    from runevidence_tensorboard.adapter import TensorboardAdapter

    real_discover = TensorboardAdapter.discover

    def swap(self, scan_root):
        discovery = real_discover(self, scan_root)
        target.unlink()
        target.mkdir()
        return discovery

    monkeypatch.setattr(TensorboardAdapter, "discover", swap)

    code, out = run(root, "--dry-run", "--json")

    assert code == 2
    data = json.loads(out)
    assert data["ok"] is False
    assert data["code"] == "RESCAN_TYPE_CONFLICT"
    assert data["counts"]["changed_type_conflict"] == 1
    assert data["wrote"] is False


# --- identities -----------------------------------------------------------


def test_slug_allocation_matches_init_order(tmp_path):
    root = folder(tmp_path)
    write(root, "logs/events.out.tfevents.1", events((b"loss", 1.0, 1)))
    write(root, "notes.txt", b"notes\n")
    assert run_init(root, "--adapter", "tensorboard")[0] == 0
    write(root, "logs notes.txt", b"a\n")
    write(root, "logs-notes.txt", b"b\n")
    write(root, "logs/notes.txt", b"c\n")

    code, out = run(root)

    assert code == 0, out
    ids = {artifact["path"]: artifact["id"] for artifact in document(root)["artifacts"]}
    assert ids["logs notes.txt"] == "logs-notes.txt"
    assert ids["logs-notes.txt"] == "logs-notes.txt-2"
    assert ids["logs/notes.txt"] == "logs-notes.txt-3"
    assert ids["notes.txt"] == "notes.txt"


def test_a_new_fixed_id_that_names_an_existing_entry_is_a_collision(tmp_path):
    root = folder(tmp_path, "one")
    write(root, "logs/events.out.tfevents.1", events((b"loss", 1.0, 1)))
    assert run_init(root, "--adapter", "tensorboard")[0] == 0

    twin = folder(tmp_path, "two")
    (twin / "logs").mkdir()
    (twin / "logs/events.out.tfevents.1").write_bytes(
        (root / "logs/events.out.tfevents.1").read_bytes()
    )
    write(twin, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))
    assert run_init(twin, "--adapter", "tensorboard")[0] == 0
    new_id = result_by_tag(document(twin), "acc")["id"]

    doc = document(root)
    doc["results"].append(
        {
            "id": new_id,
            "run_id": doc["runs"][0]["id"],
            "name": "custom @ 99",
            "value": 1.0,
            "artifact_id": doc["artifacts"][0]["id"],
            "locator": {
                "kind": "tensorboard",
                "tag": "custom",
                "step": 99,
                "occurrence": 0,
            },
        }
    )
    save(root, doc)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: a newly observed entry would reuse an existing id; "
        "nothing was written\n",
    )


def test_duplicate_recorded_paths_refuse(tmp_path):
    root = initialized(tmp_path)
    doc = document(root)
    doc["artifacts"].append(dict(doc["artifacts"][0], id="copy"))
    save(root, doc)

    code, out = run(root)

    assert (code, out) == (
        2, "ERROR: two artifacts record the same path; nothing was written\n"
    )


# --- documents, caps and execution ---------------------------------------


def test_json_counts_and_arrays_agree(tmp_path):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))

    code, out = run(root, "--json")

    assert code == 0
    data = json.loads(out)
    classes = (
        "added", "unchanged", "changed_conflict", "changed_digest_conflict",
        "changed_type_conflict", "stale", "out_of_scope", "orphaned",
        "authored_preserved", "not_found", "skipped",
    )
    for name in classes:
        assert data["counts"][name] == len(data[name])
    for name in classes:
        if name == "skipped":
            continue
        for entry in data[name]:
            assert entry["kind"] in ("run", "artifact", "result")
            assert entry["id"]
    assert data["counts"]["skipped"] == len(data["skipped"])
    assert data["ok"] is True and data["wrote"] is True
    assert data["backup"] and data["backup"].startswith(MANIFEST_FILENAME + ".bak")


def test_non_finite_values_are_json_safe():
    report = RescanReport(counts={key: 0 for key in CLASS_KEYS})
    report.accepted_values.append(
        {"kind": "result", "id": "r", "recorded": float("nan"), "observed": float("inf")}
    )
    data = report.to_json()
    assert data["metrics"]["accepted_values"][0]["recorded"] == "NaN"
    assert data["metrics"]["accepted_values"][0]["observed"] == "Infinity"
    json.dumps(data, allow_nan=False)


def test_merged_cap_is_refused_after_the_plan(tmp_path, monkeypatch):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))
    calls = {"count": 0}
    real_cap = cli._tensorboard_cap

    def capped_twice(manifest):
        calls["count"] += 1
        if calls["count"] == 1:
            return False, frozenset()
        return True, frozenset()

    monkeypatch.setattr(cli, "_tensorboard_cap", capped_twice)

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: the merged manifest would exceed the result or tag limit; "
        "nothing was written\n",
    )
    assert calls["count"] >= 2
    assert backups(root) == []


def test_staged_size_is_refused_before_the_backup(tmp_path, monkeypatch):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))
    monkeypatch.setattr(cli, "RESCAN_MAX_STAGED_BYTES", 10)

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: the merged manifest text would exceed the size limit; "
        "nothing was written\n",
    )
    assert backups(root) == []


def test_stale_bytes_refuse_without_a_backup(tmp_path, monkeypatch):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))
    real_load = cli.load_manifest

    def mutate(path):
        loaded = real_load(path)
        Path(path).write_bytes(loaded.source_bytes + b" ")
        return loaded

    monkeypatch.setattr(cli, "load_manifest", mutate)

    code, out = run(root)

    assert code == 2
    assert cli.STALE_BYTES_TEXT in out
    assert "Nothing was written." in out
    assert backups(root) == []


def test_stale_bytes_after_the_backup_leave_the_backup(tmp_path, monkeypatch):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))
    before = manifest(root).read_bytes()
    real_backup = cli._write_backup_generation

    def mutate_after_backup(out, data):
        backup = real_backup(out, data)
        out.write_bytes(data + b" ")
        return backup

    monkeypatch.setattr(cli, "_write_backup_generation", mutate_after_backup)

    code, out = run(root, "--json")

    assert code == 2
    data = json.loads(out)
    assert data["code"] is None
    assert data["backup"] == MANIFEST_FILENAME + ".bak"
    assert data["error"] == cli.STALE_BYTES_TEXT
    assert manifest(root).read_bytes() == before + b" "


def test_write_failure_is_the_two_line_form(tmp_path, monkeypatch):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))

    def broken(src, dst):
        raise PermissionError("locked")

    monkeypatch.setattr(os, "replace", broken)

    code, out = run(root)

    assert code == 2
    assert "ERROR: could not write" in out
    assert "was not replaced. Its previous contents are also saved in" in out
    assert backups(root) == [MANIFEST_FILENAME + ".bak"]


def test_backup_failure_text_and_no_write(tmp_path, monkeypatch):
    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))
    before = manifest(root).read_bytes()

    def broken(out, data):
        raise OSError("disk full")

    monkeypatch.setattr(cli, "_write_backup_generation", broken)

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: could not back up the existing manifest; nothing was written\n",
    )
    assert manifest(root).read_bytes() == before


def test_duplicate_observation_keys_refuse(tmp_path):
    root = initialized(tmp_path)
    doc = document(root)
    doc["results"].append(dict(doc["results"][0], id="copy"))
    save(root, doc)

    code, out = run(root)

    assert (code, out) == (
        2, "ERROR: two results record the same observation; nothing was written\n"
    )


def test_scan_limit_maps_to_its_own_code(tmp_path, monkeypatch):
    root = initialized(tmp_path)

    def capped(*args, **kwargs):
        raise cli.ScanLimitError("too many files")

    monkeypatch.setattr(
        "runevidence_tensorboard.adapter.TensorboardAdapter.discover", capped
    )

    code, out = run(root)

    assert (code, out) == (
        2, "ERROR: the folder exceeds the scan limit; nothing was written\n"
    )


def test_an_invalid_merged_document_refuses(tmp_path, monkeypatch):
    from pydantic import ValidationError

    root = initialized(tmp_path)
    write(root, "logs/events.out.tfevents.2", events((b"acc", 0.9, 1)))

    def invalid(*args, **kwargs):
        raise ValidationError.from_exception_data("Manifest", [])

    monkeypatch.setattr(cli, "validate_manifest", invalid)

    code, out = run(root)

    assert (code, out) == (
        2, "ERROR: the merged manifest is not valid; nothing was written\n"
    )


def test_json_refusal_document_carries_code_and_error(tmp_path):
    root = folder(tmp_path)
    code, out = run(root, "--json")
    assert code == 2
    data = json.loads(out)
    assert data["ok"] is False and data["wrote"] is False
    assert data["exit_code"] == 2
    assert data["code"] == "RESCAN_MISSING_MANIFEST"
    assert data["error"] == "no manifest was found to rescan; nothing was written"
    assert data["backup"] is None
    assert data["counts"]["added"] == 0


def test_a_discovered_noncanonical_name_refuses_before_extraction(
    tmp_path, monkeypatch
):
    root = initialized(tmp_path)
    write(root, "logs/notes\\v1.txt", b"x\n")

    def forbidden(*args, **kwargs):
        raise AssertionError("extraction ran for a non-canonical discovered name")

    monkeypatch.setattr(
        "runevidence_tensorboard.adapter.TensorboardAdapter.extract", forbidden
    )

    code, out = run(root)

    assert (code, out) == (
        2,
        "ERROR: an artifact path is not a canonical relative path; "
        "nothing was written\n",
    )
