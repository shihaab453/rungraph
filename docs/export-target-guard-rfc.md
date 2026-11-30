# Export target guard: refuse to replace an existing authority document

Status: DESIGN PROPOSAL, v1. Nothing is implemented by this document. It is based on source review of `main` at `65da4f353b0375bd6430f46430867198e9683175` (`65da4f3`). No route, test or writer was executed for this review. The **S3P3P7 PERSISTENCE SAFETY HOLD remains in force** and is not changed by this design.

## 0. Changes in this version

v1 is the first version. It adds one pre-staging refusal to both export routes:

1. An export may still create a new output path, but it refuses to replace an existing file that is, or cannot be ruled out as, an authority document (sections 2 and 3).
2. The detection rule is a strict load of the existing output under a fixed 128 MiB cap, with a canonical-name backstop and a fail-closed over-cap branch (section 3).
3. The refusal runs after the existing symlink, input and member-manifest guards and before the generic existing-file refusal, so every delivered text and its order is preserved (section 4).
4. One fixed, value-free text per route, exit 2, no interpolation (section 5).
5. The two export help strings, the export handler docstrings, the two README command rows and the workspace guide bullet are updated (section 6).
6. The test plan covers an unrelated manifest, an unrelated workspace document, the loaded input, a new path, an existing cache, a symlink, a member manifest and the documented check-to-replace race (section 7).
7. No SQLite authority, writer, format, schema, lock, backup or hold change is proposed (section 11).

## 1. Problem and scope

The delivered authority decision is that JSON manifests and workspace documents are canonical and that SQLite is a derived, disposable shadow (`docs/sqlite-authority-boundary-and-cutover-rfc.md:1-5`). The export routes do not enforce that boundary on their output path.

A concrete hazard exists today:

```text
runevidence db-export A --output B/runevidence.json --force
rungraph db-export A --output B/rungraph.json --force
```

`A` is a valid input. `B` is an unrelated authority document. The command replaces `B` with SQLite cache bytes, prints success and exits 0. There is no backup, no writer lock and no content comparison on this path.

The cause is visible in source. The manifest export refuses a symlink (`src/runevidence/db_export.py:52-53`), the loaded input (`:54-55`), and an existing output without `--force` (`:56-57`), then stages and replaces by path (`:58-63`, `:144-146`). The workspace export refuses a symlink, the loaded workspace document and every loaded member manifest (`src/runevidence/workspace_db.py:82-89`), then stages and replaces (`:92-98`, `:139-141`). An unrelated authority document at `--output` is none of the refused inputs, so `--force` authorizes its destruction.

The delivered SQLite surface guard does not cover this case. It refuses the export over the loaded input and its known member manifests, which are inputs of the running command; it says nothing about a document that the command never loaded. The gap is therefore not a missed input path but a missing output classification.

In scope: both export routes, one shared classifier, one refusal text per route, the ordering and precedence, the documentation listed in section 6, and the tests in section 7. Out of scope: every other command, the cache schema, the export format, the manifest and workspace formats, and all writer behavior outside these two export functions.

Facts and inference are separated throughout. Route registrations, code paths, texts, bounds and test names are facts read from source. Claims about which files are "authority" are policy, stated as a definition in section 2, not a runtime proof.

## 2. Authority documents and the current write sequence

### 2.1 Definition used by this design

An **authority document** is a document that the project's own strict reader accepts as one of its two canonical document kinds:

- A **manifest document**: bytes that decode through the same strict path as `parse_manifest_source` (`src/runevidence/manifest.py:406-452`) and validate through `validate_manifest` (`:321-371`) as a `Manifest`. This covers schema versions 0.1 through 0.11. Its canonical name is `runevidence.json` (`src/runevidence/models.py:95`). `init --force` copies prior authority bytes to `runevidence.json.bak`, `.bak.2`, `.bak.3` and so on, and never deletes them automatically (`src/runevidence/models.py:96-115`). Those backups are authority documents by content even though their names are not canonical.
- A **workspace document**: bytes that decode through the same strict path as `load_workspace` (`src/runevidence/workspace.py:421-437`) and validate as a `Workspace`. Its canonical name is `rungraph.json` (`src/runevidence/workspace.py:26`).

The strict path matters and is not a bare `json.loads`. For a manifest it rejects duplicate object keys and the three non-finite JSON constants (`src/runevidence/manifest.py:412-419`). For a workspace it applies its own duplicate-key and constant rules (`src/runevidence/workspace.py:430-437`). A file that fails these rules is not a loadable authority document under this project's readers, which is the boundary this design adopts.

Two consequences are deliberate. First, the class is content based, not name based, so a renamed manifest is still protected, which is the hazard in its most likely accidental form: a copy, an archive, or another experiment's file. Second, a canonical name is still protected when the content is damaged: a truncated or hand-edited `runevidence.json` may fail the strict load, but replacing it destroys the only remaining bytes, which is why section 3 adds a name backstop for exactly this case.

An existing SQLite cache is not an authority document. Every cache this project writes begins with the SQLite header, and no manifest or workspace writer emits that header. An arbitrary JSON file, a README, a CSV or a binary is not an authority document either.

### 2.2 Current sequence in both routes

| Step | Manifest route | Workspace route |
| --- | --- | --- |
| 1 | symlink refusal (`src/runevidence/db_export.py:52-53`) | symlink, document and member refusals (`src/runevidence/workspace_db.py:82-89`) |
| 2 | loaded-input refusal (`src/runevidence/db_export.py:54-55`) | same, inside step 1 |
| 3 | existing file without `--force` (`src/runevidence/db_export.py:56-57`) | existing file without `--force` (`src/runevidence/workspace_db.py:95-96`) |
| 4 | parent `mkdir`, sibling staging (`src/runevidence/db_export.py:58-63`) | parent `mkdir`, sibling staging (`src/runevidence/workspace_db.py:97-102`) |
| 5 | fsync then `os.replace` (`src/runevidence/db_export.py:144-146`) | fsync then `os.replace` (`src/runevidence/workspace_db.py:139-141`) |

There is no directory fsync, no backup and no lock on either route (source review; the general persistence limits are covered by the unchanged hold, not by this design). `os.replace` is atomic for the directory entry, so a successful call never leaves a half-written file. It is not a content check: it replaces whatever entry is at the path at that instant.

## 3. Detection rule

### 3.1 Options considered

| Option | What it reads | Catches | Misses | Cost | Main risk |
| --- | --- | --- | --- | --- | --- |
| A. Strict load under a size cap | Up to 128 MiB of the existing output, parsed and validated with the real loaders | Any loadable manifest or workspace at any name | A loadable document above the cap, unless the over-cap branch fails closed; a corrupt document at a non-canonical name | One read and one or two validations, only when the output already exists | False positives on authority-shaped fixtures or test data; bounded memory amplification |
| B. Canonical basename plus parse | The basename, then the same load for non-canonical names | Canonical names even when corrupt, plus renamed valid documents if the parse is kept | A corrupt renamed document | Name check is free; parse cost remains | Needs both clauses to be useful; the name clause alone misses renames |
| C. Cheap signature only | A prefix, for example the presence of `"schema_version"` or `"members"` | Obvious cases at near-zero cost | Any document whose shape differs in key order, whitespace or field set; many false positives | Lowest | Not a reliable classifier; a signature is not validation |

**Recommendation: option A**, with a narrow name backstop from option B and the SQLite-header and JSON-prefix tests from option C used only as impossibility checks: no JSON authority document starts with the SQLite header, and an over-cap file cannot be validated at all. The prefix tests are never a substitute for validation of a file under the cap. This keeps the classification tied to the same readers that define authority, while the backstop covers the corrupt canonical file that option A alone would miss.

### 3.2 The rule

Let `E` be the resolved `--output` argument. The shared classifier is one private function in `src/runevidence/db_export.py`, called by both export functions; `src/runevidence/workspace_db.py` already imports from that module (`:18`). It runs only after the route's existing input and symlink guards:

1. If `os.path.lexists(E)` is false, there is nothing to classify. A new path is unaffected (section 4).
2. If `E` is not a regular file, it is not classified here. A directory or other special file fails at staging or `os.replace` under the existing write-error text, as today.
3. If the basename of `E` is `runevidence.json`, a valid `runevidence.json.bak` generation, or `rungraph.json`, classify `E` as an authority document without reading it. The generation test uses `backup_generation` (`src/runevidence/models.py:103-108`), not a new pattern.
4. Otherwise read at most `MAX_AUTHORITY_BYTES + 1` bytes from `E` in one open, and close the handle before the call returns. `MAX_AUTHORITY_BYTES` is 128 MiB (section 3.3). An `OSError` during this read propagates to the handler's existing write-error mapping; no replacement happens.
5. If the read is over the cap, inspect the first byte after ASCII whitespace. If it is `{` (0x7B), classify `E` as an authority document, because a JSON object is the only top-level shape either kind can have and the guard cannot rule it out. Otherwise classify it as non-authority.
6. If the read is at or under the cap and starts with the 16-byte SQLite header `b"SQLite format 3\x00"`, classify it as non-authority. This is a cache, including every cache this project writes, at any size.
7. Decode the bytes as UTF-8 and run the manifest strict decode plus `validate_manifest` (`src/runevidence/manifest.py:412-421`). On success, classify it as an authority document.
8. Otherwise, within the same bytes, run the workspace strict decode plus `Workspace.model_validate` (`src/runevidence/workspace.py:430-437`). On success, classify it as an authority document.
9. Otherwise classify it as non-authority. `ManifestLoadError`, `WorkspaceError`, `ValidationError`, `ValueError` and `RecursionError` are the only failures treated as "not a loadable document", because those are the classes the loaders themselves map to invalid input. Any other exception propagates to the route's existing failure handling.

The workspace validation in step 8 deliberately ignores the reader's 16 MiB admission limit (`src/runevidence/workspace.py:29,428-429`). That limit is an admission rule, not a property of the document: `save_workspace` writes a canonical document with no size check (`src/runevidence/workspace.py:646-661`), so a workspace document larger than 16 MiB can exist and is still authority bytes. The 128 MiB cap is the only bound the classifier applies.

The two parse attempts share one read. The manifest attempt runs first because it is the reported hazard; the workspace attempt runs only if the manifest attempt fails, so a valid manifest is parsed once and a workspace is decoded once and validated once. Inference: the two schemas cannot both validate the same object, because both models forbid extra fields and require different fields; the design does not rely on that inference for correctness, since either success refuses.

### 3.3 The cap

`MAX_AUTHORITY_BYTES = 128 * 1024 * 1024` equals the delivered TensorBoard per-file read cap (`src/runevidence/checks/files.py:314`), so it introduces no new size vocabulary. It is far above the authority documents this repository writes in its examples and tests, and it bounds the guard's read and the memory used by JSON decode and validation.

The cap is not a correctness boundary for the guarded class. A manifest has no reader size bound: `parse_manifest_source` reads whatever bytes it is given (`src/runevidence/manifest.py:406-452`), and the repository contemplates a measured 500,000-result vector (`docs/fingerprint-0-2-v2-rfc.md:267`). Inference: the serialized form of such a document can exceed 128 MiB, and step 5 refuses it rather than replacing it. The cap only decides how much the guard reads before it stops trying to prove non-authority; it never converts an unread authority candidate into a replacement. The accepted cost is that a non-authority file above 128 MiB whose first non-whitespace byte is `{` is refused too (section 3.4).

### 3.4 False positives and false negatives

False positives, meaning a refused file that is not an authority document:

- A valid manifest-shaped or workspace-shaped fixture, test vector or archived copy. Refusal is the correct conservative outcome: the guard cannot distinguish a copy from the original by content, and no bytes are lost.
- A cache or other non-authority file named `runevidence.json`, a backup generation or `rungraph.json`. Refusal, exit 2, no write; the user renames it or chooses a new path.
- A non-authority file above 128 MiB that starts with `{`. Refusal, exit 2, no write.

Every false positive is a refusal with the fixed text and no staging file. None of them can destroy data.

False negatives, meaning an authority document that can still be replaced:

- A corrupt or truncated manifest at a non-canonical basename. It fails the strict load, so the classifier returns non-authority, and `--force` replaces it. The canonical-name backstop covers `runevidence.json` and its backups, not a renamed copy.
- An authority document created or swapped into `E` after the classification read. This is the race in section 7 and the residual in section 4.3.
- A hard-link alias to an authority document created after the check. `os.replace` swaps the alias directory entry; the authority inode and its original name survive, so no authority bytes are lost, but the alias name is replaced. This matches the delivered hard-link analysis on the input guard and is not closed here.

## 4. Order and precedence

### 4.1 Insertion point

The new call is inserted between the existing input guards and the existing existence check in each function:

- Manifest route: after `src/runevidence/db_export.py:54-55`, before `:56-57`. The function becomes: symlink, input, **authority**, exists-without-force, staging, replace.
- Workspace route: after `_refuse_export_target(...)` at `src/runevidence/workspace_db.py:94`, before `os.path.lexists` at `:95`. The function becomes: symlink, document, member, **authority**, exists-without-force, staging, replace.

The check must run before `output.parent.mkdir` (`src/runevidence/db_export.py:58`, `src/runevidence/workspace_db.py:97`) and before the staging file is created (`:59`, `:98`). On refusal, no parent directory is created for a missing parent, no staging file exists, and no byte at `E` is touched. This is the no-partial-overwrite rule for both `--force` and the non-force path.

### 4.2 Precedence

1. **Symlink wins.** A symlink at the final component is refused by the existing text before classification, because the guard reads through paths and must not follow a link. Unchanged.
2. **Loaded input wins.** The loaded input is always authority-shaped by definition, so the authority check would also fire on it. The input guard runs first so the delivered texts (`over the input manifest`, `over the input workspace document`, `over an input member manifest`) are unchanged. This is the required precedence when the output is both the loaded input and an authority document.
3. **Authority wins over the generic existing-file refusal.** With no `--force`, an existing authority document now prints the authority text instead of `<path> already exists; use --force to replace it`. The generic text still applies to every existing non-authority file. This is intentional: `--force` cannot authorize the replacement, so the generic hint would be misleading.
4. **A new path wins over everything.** `lexists` is false, the classifier is not called, and the export proceeds as today, including parent creation.
5. **An existing non-authority file is unchanged.** With `--force` it is replaced; without `--force` it gets the generic refusal. Cache files therefore remain replaceable exactly as today.

### 4.3 The check-to-replace window, stated as a residual

The classification reads `E` at one instant and the export replaces `E` at a later instant, after staging. If another process creates or replaces `E` with an authority document in that window, the authority bytes are replaced and the export reports success. The final staging replace cannot be made atomic with the classification here:

- POSIX `rename` and Windows `os.replace` replace a path with no content predicate and no compare-and-swap on the old entry.
- `RENAME_NOREPLACE` (Linux) prevents replacing any existing file, which is the non-force behavior, not an authority-aware replacement.
- Binding the check to the inode and replacing only that inode is not expressible with the current publish call.

A second classification immediately before `os.replace` would narrow the window from the staging duration to a few instructions, but it would not close it and it would double the read and validation cost. This design keeps one check before staging, as admitted, and records the residual. General atomicity and durability remain governed by the unchanged persistence hold; this design does not claim atomicity, crash safety or a lock.

## 5. Refusal text and exit behavior

One constant is added in `src/runevidence/db_export.py` and imported by `src/runevidence/workspace_db.py`, which already imports `FORMAT` from that module (`src/runevidence/workspace_db.py:18`):

```text
EXPORT_AUTHORITY = "db-export: refusing to replace an existing authority document."
```

The text is fixed, value-free and identical on both routes. It interpolates no path, basename, hash, size, document kind or content, so it cannot leak or echo attacker-controlled bytes. The word "authority" is already public vocabulary in the README command table and the workspace guide.

Both export functions raise `ValueError(EXPORT_AUTHORITY)`. The existing handlers already map that class to exit 2:

- `runevidence`: `cmd_db_export` catches `ValueError` and calls `_db_export_failure` (`src/runevidence/cli.py:596-603,612-617`), which prints `ERROR: <text>` and `Nothing was written.` in text mode, or `{"ok": false, "exit_code": 2, "error": <text>}` with `--json`, and returns `EXIT_INVALID`, which is 2 (`src/runevidence/checks/__init__.py:48`).
- `rungraph`: `cmd_db_export` catches `ValueError` and calls `_error("db-export", "workspace", <text>)` (`src/runevidence/rungraph_cli.py:552-567,63-73`), which prints the existing `rungraph-error` envelope with `exit_code: 2` in both text and `--json` modes.

Refusal precedence and texts, with unchanged texts marked:

| Condition | Text | Status |
| --- | --- | --- |
| Output is a symlink | `db-export: refusing to write the cache to a symlink.` | unchanged |
| Output is the loaded manifest | `db-export: refusing to write the cache over the input manifest.` | unchanged |
| Output is the loaded workspace document | `db-export: refusing to write the cache over the input workspace document.` | unchanged |
| Output is a loaded member manifest | `db-export: refusing to write the cache over an input member manifest.` | unchanged |
| Output exists as an authority document, and is not an input | `db-export: refusing to replace an existing authority document.` | new |
| Output exists as a non-authority file without `--force` | `<path> already exists; use --force to replace it` | unchanged |
| Cache cannot be written | `db-export: the cache could not be written.` | unchanged |

No existing refusal text, order or exit code changes. No new flag is added.

## 6. Documentation

Facts: the two routes are registered with these help strings and handlers.

- `src/runevidence/cli.py:4197-4203`: parser help `export a validated manifest to a derived SQLite cache` and `--force` help `replace an existing output file`. Add the authority refusal to the route help and narrow the `--force` help to "replace an existing non-authority file".
- `src/runevidence/cli.py:591-592`: the `cmd_db_export` docstring gains one sentence naming the new refusal and the exit code.
- `src/runevidence/rungraph_cli.py:831-836`: parser help `export a workspace to a derived SQLite cache` and the same `--force` narrowing. The handler at `:552` has no docstring; add a one-line docstring for parity.
- `README.md:384` and `README.md:437`: both `db-export` rows state that a new path is created, that an existing authority document is refused, that only a non-authority file is replaceable, and that `JSON remains the authority`.
- `docs/rungraph-workspace.md:128-133`: the `db-export` bullet names the new refusal, keeps the delivered input and symlink refusals, and states that `--force` replaces only a non-authority file.

No other documentation changes. The export format, the manifest format and the workspace format are unchanged, so the README manifest format section and the schema pages are not edited. The docs-contract test and its page list are unchanged unless the new wording introduces a required link, which it does not.

The `cli.py` help edit changes its bytes, so the implementation must refresh `CLI_HASH` (`tests/test_experimental_cli_parser_contract.py:233-237`) as a new LF/CRLF pair and preserve the current pair as a historical constant. `rungraph_cli.py` is not covered by that pin (source review).

## 7. Tests

All new tests live in the existing focused files. Every refusal test asserts the exact text, the exit code, the unchanged bytes at `E`, and the absence of a staging file.

| Case | Route | Expectation |
| --- | --- | --- |
| Unrelated existing manifest at `--output` | `runevidence`, with and without `--force` | Exit 2; new text; manifest bytes unchanged; no `.<name>.tmp-*` left |
| Unrelated existing workspace document at `--output` | `runevidence` | Exit 2; new text; document bytes unchanged |
| Unrelated existing manifest at `--output` | `rungraph` | Exit 2; new text; bytes unchanged |
| Unrelated existing workspace document at `--output` | `rungraph` | Exit 2; new text; bytes unchanged |
| Loaded input | both | Existing tests keep passing with their existing texts: `tests/test_db_export.py:44-57`, `tests/test_workspace_db.py:439-459` |
| Loaded member manifest | `rungraph` | Existing test keeps passing: `tests/test_workspace_db.py:439-459` |
| Symlink at the output entry | both | Existing parametrized tests keep passing: `tests/test_db_export.py:76-89`, `tests/test_workspace_db.py:482-497` |
| New path, missing parent | both | Exit 0; parent created; classifier not called (patch the classifier to raise and assert success) |
| Existing non-authority cache | both | First export creates the cache, second export with `--force` succeeds; arbitrary non-JSON bytes with `--force` succeed; `{"hello": 1}` with `--force` succeeds |
| Corrupt canonical name | both | A truncated `runevidence.json` or `rungraph.json` is refused by the name backstop even though it does not load |
| Over-cap JSON-looking file | both | Refused; the cap constant is monkeypatched small so the test does not allocate 128 MiB |
| Over-cap SQLite-header file | both | Replaceable; proves the cache path is not capped |
| Check-to-replace race | `runevidence` (and the shared helper covers `rungraph`) | See below |

The race test is deterministic: monkeypatch the module's `os.replace` with a wrapper that writes a valid manifest to the output path after the classification has run, then calls the real `os.replace`. The test asserts exit 0 and that the output is SQLite, which is the documented residual in section 4.3. Its name and comment must say it pins the residual, not a guarantee. A second test patches the classifier itself to return non-authority for an authority file; it proves the caller uses the helper's verdict and that the verdict is the only gate.

Exact-text assertions use the constant, plus one literal string assertion per route so a rename of the constant cannot silently change the public text.

## 8. Behavior matrix

| Existing output `E` | `--force` absent | `--force` present |
| --- | --- | --- |
| New path | created | created |
| Loadable manifest, any name | new refusal | new refusal |
| Loadable workspace document, any name | new refusal | new refusal |
| Canonical authority name, damaged content | new refusal | new refusal |
| Non-JSON or non-loading JSON under the cap | generic existing refusal | replaced |
| SQLite cache, any size | generic existing refusal | replaced |
| Over-cap JSON-looking file | new refusal | new refusal |
| Over-cap non-JSON file | generic existing refusal | replaced |
| Symlink | symlink refusal | symlink refusal |
| Loaded input or member manifest | existing input refusal | existing input refusal |
| Directory or special file | fails at staging or replace with the write text | same |

The matrix is the complete admitted behavior. Cases not listed fall back to the existing write-error handling.

## 9. Verification plan

1. Focused tests: `tests/test_db_export.py` and `tests/test_workspace_db.py`, run with the repository's capped command form.
2. Full suite on Python 3.12: `PYTHONPATH=src:packages/runevidence-tensorboard/src .venv/bin/python -m pytest -q`.
3. Full suite on Python 3.10 with pydantic 2.6 in the recorded minimum-deps environment, because the classifier uses only the standard library and the existing loaders.
4. Mutation probes, each of which must fail a named test: remove the authority call; move it before the input guard; move it after the existence check; allow the SQLite header through after a manifest parse; flip the over-cap branch to allow; remove the name backstop; change the text.
5. CLI pin refresh: recompute the LF/CRLF pair for `src/runevidence/cli.py` and confirm the route tuple and order are unchanged.
6. Docs contract test after the README and workspace guide edits.
7. Packaging is not re-run because no package metadata or runtime dependency changes; the classifier uses modules the CLI already imports.

## 10. Decisions requested

1. Admit the authority-target refusal on both `db-export` routes as specified, with exit 2 and the single fixed text.
2. Adopt the detection rule in section 3.2: strict load under the 128 MiB cap, the canonical-name backstop, and the fail-closed over-cap JSON branch.
3. Accept the stated false positives and false negatives, including the corrupt non-canonical document and the check-to-replace race.
4. Confirm the documentation scope in section 6 and that the unchanged hold and all delivered refusals remain as they are.

No implementation may start until this decision is recorded.

## 11. Non-goals

- No change to SQLite authority, the S3P3P7 hold, the cutover decision, the shadow policy or any persistence gate.
- No change to `db-import`, the import provenance guard, the backup protocol or the writer lock.
- No change to the cache schema, the export format, meta rows, the manifest format or the workspace format.
- No new backup of the replaced output, no directory fsync, no lock and no claim of atomic check-and-replace.
- No change to the text or relative order of any refusal delivered by the SQLite surface slice; the new refusal is inserted after them.
- No protection for parent-directory symlinks, hard-link aliases created after the check, or writers other than these two export functions.
- No new CLI flag, no new exit code, and no change to the generic existing-file refusal for non-authority files.
- No change to a new output path, which continues to be created as today.
