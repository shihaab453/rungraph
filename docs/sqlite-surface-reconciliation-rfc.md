# SQLite surface reconciliation: bounded `db-import` authority and isolation invariant

Status: DESIGN PROPOSAL, v1. Nothing is implemented by this document. It is based on source review of `main` at `acc58df7396797ad04dcfb49fd2b1951b8b5eb72`. No route, test or writer was executed for this review. The S3P3P7 persistence safety hold remains in force.

## 0. Changes in this version

v1 is the first reconciliation of the shipped public SQLite surface with the SQLite authority documents. It records seven public routes and their backing modules, classifies five of them as derived read-only caches, bounds the two `db-import` writers, corrects the R7 isolation assertion, and requests two decisions.

The bounded change is deliberately small. Creating a new destination from a cache keeps today's behavior. Replacing an existing manifest or workspace document requires the cache's recorded source hash to equal the current destination bytes. A cache that cannot prove that provenance is a restore source for a new path only. No migration, cutover, dual-write, public activation of private `_experimental_*` modules, new writer, new route or new flag is proposed.

## 1. Problem and scope

The authority documents say JSON or the workspace document is the sole authority and that SQLite is a derived, disposable cache. The shipped CLI is broader than that statement. Four `runevidence` routes and three `rungraph` routes expose SQLite, and `db-import --force` can replace an existing JSON manifest or workspace document without checking that the cache came from the bytes it replaces.

The concrete gap is visible in source:

- `db_import.import_sqlite` refuses an existing output without `--force` (`src/runevidence/db_import.py:48-49`), but with `--force` it reads the cache, builds a document, backs up the destination and replaces it (`src/runevidence/db_import.py:137-145`). It never reads or compares `meta.manifest_sha256`, which `db_export.export_sqlite` writes at export time (`src/runevidence/db_export.py:49-58`).
- `workspace_db.import_workspace` has the same shape: an existence check only (`src/runevidence/workspace_db.py:166-167`), then backup and replace (`src/runevidence/workspace_db.py:218-224`). It never compares `meta.workspace_sha256`, which `workspace_db.export_workspace` writes (`src/runevidence/workspace_db.py:36,63-66`).
- The text `"sqlite" not in text.lower()` in `tests/test_experimental_staged_reader.py:414-415` is false because `src/runevidence/cli.py` imports and exposes the four routes (`src/runevidence/cli.py:37,86-87,577-642,4141-4165`). It is masked because that test requests the `scratch` fixture (`tests/test_experimental_staged_reader.py:403`), and the R5 gate skips `scratch` tests in selected modules when the Windows evidence root is absent (`tests/conftest.py:39-58`).

In scope: the inventory, the classification, the two `db-import` guards, fixed refusal texts, the corrected isolation invariant, the documentation addendum, and the verification matrix. Out of scope: every other behavior change.

## 2. Inventory of the public SQLite surface

All rows are source review at `acc58df`. "Modifies JSON or workspace document" means the route replaces the authoritative document, not a cache. No route supplies a common transaction across JSON and SQLite.

| Public route and anchors | Reads | Writes | Modifies JSON or workspace document | Current guard |
| --- | --- | --- | --- | --- |
| `runevidence db-export` (`src/runevidence/cli.py:4141-4146`, handler `577-595`, `src/runevidence/db_export.py:36-147`) | The manifest through `_load_or_report` (`src/runevidence/cli.py:125-172,579`); its source bytes for the digest (`src/runevidence/db_export.py:49`) | A SQLite cache at `--output` | No | Destination exists and `--force` is absent: `ValueError` (`src/runevidence/db_export.py:38-39`). Sibling staging, fsync, `os.replace` (`src/runevidence/db_export.py:41-45,126-128`). No writer lock. Exit 2 on error. |
| `runevidence db-check` (`src/runevidence/cli.py:4148-4152`, handler `598-614`, `src/runevidence/db_export.py:150-268`) | The manifest and the cache, read-only (`src/runevidence/db_export.py:157`) | Nothing | No | Cache must be a file (`src/runevidence/db_export.py:153-155`); SQLite opened with `mode=ro`; exit 0 on match, 1 on drift, 2 on missing or unreadable. |
| `runevidence db-query` (`src/runevidence/cli.py:4154-4158`, handler `617-620`, `src/runevidence/db_export.py:271-301`) | The cache, read-only (`src/runevidence/db_export.py:283`) | Nothing | No | First token must be `SELECT` or `WITH` (`src/runevidence/db_export.py:273-277`); file check (`279-281`); row limit; exit 0 or 2. SQLite error text is currently interpolated (`290-292`). |
| `runevidence db-import` (`src/runevidence/cli.py:4160-4165`, handler `623-642`, `src/runevidence/db_import.py:44-163`) | The cache, read-only (`src/runevidence/db_import.py:50`) | A JSON manifest at `--output` (`src/runevidence/db_import.py:137-145`) | Yes, it replaces an existing manifest | Cache must be a file (`46-47`); output exists and `--force` is absent: `ValueError` (`48-49`); `_writer_lock` around the call (`src/runevidence/cli.py:625`); meta format and `schema_version` (`src/runevidence/db_import.py:52-56`); backup, staging, fsync, replace (`139-145`). **No source-hash comparison.** Exit 2. |
| `rungraph db-export` (`src/runevidence/rungraph_cli.py:795-800`, handler `538-548`, `src/runevidence/workspace_db.py:24-87`) | The workspace document through `load_workspace` (`src/runevidence/rungraph_cli.py:540`); its bytes for the digest (`src/runevidence/workspace_db.py:36`) | A SQLite cache at `--output` | No | Destination exists and `--force` is absent: `ValueError` (`src/runevidence/workspace_db.py:26-27`). Sibling staging, fsync, `os.replace` (`29-33,70-72`). No workspace lock. Exit 2 through `_error` (`src/runevidence/rungraph_cli.py:49-58`). |
| `rungraph db-check` (`src/runevidence/rungraph_cli.py:802-806`, handler `551-561`, `src/runevidence/workspace_db.py:90-136`) | The workspace document and the cache, read-only (`src/runevidence/workspace_db.py:95`) | Nothing | No | Cache must be a file (`92-93`); `mode=ro`; exit 0 on match, 1 on drift, 2 on missing or unreadable. |
| `rungraph db-import` (`src/runevidence/rungraph_cli.py:808-813`, handler `564-577`, `src/runevidence/workspace_db.py:162-234`) | The cache, read-only (`src/runevidence/workspace_db.py:168`) | A workspace document at `--output` (`src/runevidence/workspace_db.py:217-224`) | Yes, it replaces an existing workspace document | Cache must be a file (`164-165`); output exists and `--force` is absent: `ValueError` (`166-167`); `workspace_lock(output.parent)` (`src/runevidence/rungraph_cli.py:566`); meta format (`src/runevidence/workspace_db.py:170-172`); backup, staging, fsync, replace (`218-224`). **No source-hash comparison.** Exit 2. |

Backing-module anchors:

| Module | Role | Source identity at `acc58df` |
| --- | --- | --- |
| `src/runevidence/db_export.py` | Manifest export, check and query | SHA-256 `6c1f5f8bda4bcc1872d82dffb6960e0d62877e7cfb21066999d83067803914c8` |
| `src/runevidence/db_import.py` | Manifest cache to JSON writer | SHA-256 `205ab373d5fdd621e9a400f1eb1e67240c15d7e786a2a857890ab09200597cef` |
| `src/runevidence/workspace_db.py` | Workspace export, check and import | SHA-256 `64a09814a73555a1d2e5196cf59a6375c26982b7d3691ff688bafee4a6a84932` |
| `src/runevidence/cli.py` | Four `runevidence` route handlers | LF SHA-256 `c306edbda5bf08acf252d7ea5eb9d35d851b1d998761157300943a0c689a53c8` |
| `src/runevidence/rungraph_cli.py` | Three `rungraph` route handlers | SHA-256 `c66a9a3b67b9e4579b216ae63b628d536a1beeefa0d0bde0b213523115ba10e3` |

The `cli.py` digest is the current pin in `tests/test_experimental_cli_parser_contract.py:230-233`.

The private SQLite modules are not public routes and are not counted in the table. `_experimental_versioned_manifest` and `_experimental_staged_reader` own a separate synthetic stage, and no route in the table calls them. Source review also finds no route in the table that calls another route's handler, and no common transaction shared by JSON and SQLite. The only shared code is the manifest or workspace loader and the SQLite connection local to each backing module.

The current route set is 40 `runevidence` routes (`tests/test_experimental_cli_parser_contract.py:240-245`) and 18 `rungraph` routes (`src/runevidence/rungraph_cli.py:751-917`). The seven SQLite routes are a subset of those sets. The parser pins already assert the exact `runevidence` set; the corrected isolation test adds the same exactness for `rungraph`.

Facts and inference are separated here:

- Facts: the route registrations, handlers, reads, writes, guards, exit codes, hash rows, backup and staging code, and test assertions cited above. The call graph is also a fact: only `src/runevidence/cli.py:86-87` imports the manifest cache module and only `src/runevidence/rungraph_cli.py:37` imports `workspace_db`. `cmd_validate` (`src/runevidence/cli.py:288-306`) does not call any of them.
- Inference: that these caches are disposable, which comes from the module docstrings (`src/runevidence/db_export.py:1-6`, `src/runevidence/workspace_db.py:1`) and the authority RFC, not from a runtime proof. The absence of a dynamic import or a plugin that reads SQLite is not proven by source review. The `.bak` file is not a tested restore protocol merely because it contains the prior bytes.

## 3. Classification

| Route | Class | May establish authority? | May write an authoritative document? |
| --- | --- | --- | --- |
| `runevidence db-export` | Derived read-only cache builder | No | No |
| `runevidence db-check` | Derived read-only comparator | No. A pass reports cache agreement, not manifest validity or authority. | No |
| `runevidence db-query` | Derived read-only query | No. It never reads JSON. | No |
| `runevidence db-import` | SQLite-to-JSON writer | No. It may replace a destination only when the cache proves the destination's bytes. | Yes, bounded by this design |
| `rungraph db-export` | Derived read-only cache builder | No | No |
| `rungraph db-check` | Derived read-only comparator | No | No |
| `rungraph db-import` | SQLite-to-workspace-document writer | No. Same proof rule. | Yes, bounded by this design |

The derived routes are not authority inputs. `validate` must not read a cache to establish that JSON is valid, and a `db-check` pass must not be treated as establishing authority; neither happens today. `db-check` compares the cache to the manifest or workspace document, so a cache that happens to match a corrupt document is still not evidence that the document is correct. A `db-query` result is a view of a cache, not a fact about the authoritative document.

`db-import` is the only SQLite-to-authority writer. The two `db-import` routes are the same class with different document kinds. No third writer is admitted.

## 4. Bounded `db-import` authority

The rule is:

1. A new destination path is permitted as today. There is nothing to compare, so no provenance check applies. The cache is a restore source, not an authority. The written document is ordinary JSON and is subject to the normal loader and checks afterwards.
2. An existing destination is replaced only when the cache's recorded source hash equals the SHA-256 of the destination bytes. The recorded value is `meta.manifest_sha256` for the manifest importer and `meta.workspace_sha256` for the workspace importer.
3. `--force` alone no longer authorizes replacement. It only permits the replacement path to be considered. The hash proof still applies.
4. A cache that cannot prove provenance is refused for an existing destination and remains usable only for a new path.

A reformatted or edited destination is therefore refused even when its parsed content is equivalent, because its bytes changed. The operator can import to a new path and compare the two documents. That refusal is the intended behavior, not a content-equality check.

This is a consistency check, not authentication. A person who can edit both the cache metadata and the destination can make the hashes agree. The guard prevents an accidental or stale cache from silently becoming the JSON authority; it does not prevent a deliberate forgery by a party who already controls both files.

No migration, cutover, dual-write, public activation of private `_experimental_*` modules or new writer is authorized by this rule.

## 5. Comparison and write sequence

The comparison is exact:

- Manifest importer: `sha256(destination_bytes).hexdigest()` must equal the lowercase 64-hex value in `meta.manifest_sha256`.
- Workspace importer: `sha256(destination_bytes).hexdigest()` must equal the lowercase 64-hex value in `meta.workspace_sha256`.
- The recorded value must be a string of exactly 64 lowercase hexadecimal characters. A missing, uppercase, truncated, non-string or otherwise malformed value is unverifiable, not an invitation to normalize.
- The comparison is byte identity of the whole destination file, not a normalized JSON comparison and not a comparison of parsed fields. Reformatting the destination changes its bytes and therefore its hash.

The guard has one shape in both importers:

```text
def verified_destination(meta, destination, key):
    recorded = meta.get(key)
    if not is_lower_hex_64(recorded):
        raise ValueError(UNVERIFIABLE)
    try:
        before = destination.read_bytes()
    except OSError:
        raise ValueError(DESTINATION_MISSING)
    if sha256(before).hexdigest() != recorded:
        raise ValueError(MISMATCH)
    return before
```

`is_lower_hex_64` is a local predicate over the string. It accepts no uppercase, whitespace or non-string value. `UNVERIFIABLE`, `DESTINATION_MISSING` and `MISMATCH` are the fixed texts from section 6.

Timing, using the existing staging pattern:

1. Open the cache read-only and read `meta`.
2. If the destination exists and `--force` is present, read the destination bytes once and compare the digest. Refuse before building the document if the proof fails.
3. Build and validate the document, then write the complete output to a sibling staging file and fsync it.
4. Read the destination again and require byte equality with the bytes from step 2. Refuse if it changed. This is the expected-bytes step that `manifest.save_raw` uses (`src/runevidence/manifest.py:544-568`).
5. Write the `.bak` from the verified bytes from step 2, using the existing exclusive generation naming, fsync and readback (`src/runevidence/db_import.py:21-41`, `src/runevidence/workspace_db.py:139-159`).
6. `os.replace(staging, output)`.
7. Clean up the staging file in `finally`, as today.

What is left racy, and is not claimed:

- The destination can change between step 4 and step 6. Another writer can win that window.
- A destination created after the entry check can be replaced on a new-path import without any provenance check. The guard covers only a destination observed at entry.
- Symlinks and aliases are not resolved. The bytes read may belong to a different file than the named path that `os.replace` replaces.
- There is no atomic compare-and-swap, no directory fsync, no crash-durability guarantee, and no proven ACL, owner or mode preservation. `os.replace` changes the inode. `workspace_lock` is a no-op on Windows (`src/runevidence/workspace.py:626-627`) and `_writer_lock` is POSIX-only (`src/runevidence/cli.py:221-273`).
- The cache metadata itself is not authenticated. A forged cache can pass if the forger also controls the destination.

The `.bak` behavior is kept, with limits:

- It is a byte copy of the destination as verified before replacement, not a database backup and not an automatic restore source.
- It uses exclusive creation and a `.bak`, `.bak.2`, ... generation suffix, so it refuses to overwrite an existing backup.
- It is written only when the destination existed. A new-path import produces no backup.
- If the process stops after the backup and before the replace, a `.bak` can exist for an unchanged destination. If it stops after the replace, the prior bytes exist in the backup but directory durability and restoration are unproven.
- It does not preserve ACLs, owners, alternate streams or hardlink identity.

The guard belongs in `import_sqlite` and `import_workspace`, not in the CLI handlers. This keeps the existing `ValueError` catch paths and the pinned `cli.py` bytes unchanged.

## 6. Error contract

All five conditions below exit 2, which is the existing invalid-input code. For the manifest importer, the message is the `error` value in the JSON envelope and the text after `ERROR: ` in text mode. For `rungraph`, the message is `error.message` in the existing `rungraph-error` JSON envelope with code `workspace` (`src/runevidence/rungraph_cli.py:49-58`). No path, hash, schema value, type name or exception text is interpolated. Existing wrappers still add their fixed framing: the manifest text route adds `Nothing was written.`.

| Condition | Manifest importer text | Workspace importer text |
| --- | --- | --- |
| Stale or forged cache: no usable recorded hash | `db-import: cache has no verifiable source hash; refusing to replace an existing destination.` | `db-import: cache has no verifiable workspace hash; refusing to replace an existing workspace document.` |
| Missing or unreadable destination at the guard | `db-import: destination is missing or unreadable.` | `db-import: destination is missing or unreadable.` |
| Recorded hash differs from the destination bytes | `db-import: cache does not match the destination.` | `db-import: cache does not match the destination.` |
| Unsupported cache schema or version | `db-import: cache schema version is not supported.` | `db-import: cache version is not supported.` |
| Wrong cache kind for this route | `db-import: cache is a workspace export, not a manifest export.` | `db-import: cache is a manifest export, not a workspace export.` |

The workspace column is the workspace variant of each condition. The existing no-force refusal (`src/runevidence/db_import.py:48-49`, `src/runevidence/workspace_db.py:166-167`) and structural SQLite failures keep their current text and are not part of this table. `db-check` and `db-query` error text is unchanged, including the SQLite error interpolation at `src/runevidence/db_export.py:290-292`.

For the manifest importer, `schema_version` must be one of the supported values `0.1` through `0.11` before validation. For the workspace importer, `meta.version` must be `0.1`. A missing row, a malformed row or an unknown value all produce the unsupported text above, not a `KeyError` or a Pydantic message. This schema check applies to new and existing destinations alike; it is not part of the provenance rule.

## 7. Corrected R7 isolation invariant

The current failing assertion mixes two different claims in one file-text test:

- A structural claim: the public CLI must not expose private, experimental or staging routes.
- A lexical claim: the word `sqlite` must not appear in `cli.py`.

The lexical claim is false and was never the right invariant. The shipped public SQLite routes are intentional. The corrected invariant is structural:

1. The `runevidence` public route set is exactly the reviewed tuple in `tests/test_experimental_cli_parser_contract.py:240-245`, and the `rungraph` public route set is exactly an explicit tuple added to the test.
2. No route name starts with `_`.
3. No route name contains `experimental`, `stage`, `shadow` or `witness`. The word `sqlite` is not a forbidden route marker, because the reviewed public routes are the SQLite surface.
4. `src/runevidence/cli.py` imports no module whose name starts with `_experimental` and no private staged reader, stage or facade module. The public `db_export`, `db_import` and `workspace_db` modules are allowed.
5. The private modules remain unreferenced outside their approved private consumer, as the existing reader test already checks (`tests/test_experimental_staged_reader.py:465-483`).

The corrected assertion must actually run. Today the false lexical assertion sits in `test_public_cli_stays_json_only_and_refuses_stage_paths` (`tests/test_experimental_staged_reader.py:403-416`), which requests `scratch` and is therefore skipped on a host without `R5_EVIDENCE_ROOT` and `LOCALAPPDATA`. The fix is placement, not a new module-level skip. Name the new test `test_public_surface_excludes_private_routes`:

- Move the structural assertion into a test with no `scratch` parameter and no filesystem fixture. It can stay in the same module or move to a new test-only module.
- Do not add the new module to `R5_EVIDENCE_MODULES` (`tests/conftest.py:39-46`) and do not add a module-level `pytestmark`.
- Keep the fixture-scoped skip predicate (`tests/conftest.py:50-58`) as it is. A test without `scratch` is collected and runs on Linux. If the assertion is left inside a `scratch` test, the gate continues to mask it and the invariant is not satisfied.

This is a test-only change and must be separately gated from the production guard. The reader test is byte-pinned by `READER_HASH` (`tests/test_experimental_cli_parser_contract.py:238`), so editing it requires a reviewed pin refresh: move the old digest to `HISTORICAL_READER_HASHES` and set the new digest. The same applies to `PRIVATE_ROUTE_MARKERS` (`tests/test_experimental_cli_parser_contract.py:272`), which should stop listing `sqlite` as a private marker for the same reason. The exact reviewed route tuple, not a lexical marker, is the control.

## 8. Documentation addendum

Append one dated section to `docs/sqlite-authority-boundary-and-cutover-rfc.md`. Do not edit its status line (`docs/sqlite-authority-boundary-and-cutover-rfc.md:3`), its existing tables, its non-atomic boundaries (`docs/sqlite-authority-boundary-and-cutover-rfc.md:33-37`) or its evidence-preservation clauses. The addendum must state:

- The seven public routes and the classification from section 3 of this document, with the source anchors.
- That JSON or the workspace document remains the sole authority, and that the derived routes are not authority inputs.
- The bounded `db-import` rule, the comparison target and the fact that it is a consistency check, not authentication.
- That the S3P3P7 persistence safety hold remains in force, that no evidence-preservation clause is superseded, and that this addendum is not a replacement hold.
- That no migration, cutover, dual-write, public activation of private modules or new writer is authorized.

No other documentation file needs to change for this reconciliation. The addendum is append-only, matching the existing dated notes at `docs/sqlite-authority-boundary-and-cutover-rfc.md:85-100`.

## 9. Verification plan

The tests are source-level and functional. They do not execute the private staged reader, the private stage, the facade or any `_experimental_*` module.

| Case | Setup | Expected |
| --- | --- | --- |
| New-path manifest import | Export an example manifest to a cache; choose an absent target | Exit 0; target exists; no `.bak`; result counts match |
| Matching-hash manifest overwrite | Copy the exported source manifest bytes to the target; run `db-import --force` | Exit 0; target is the canonical import; `.bak` equals the copied bytes |
| Stale-hash refusal | Export; change a byte in the target; run `--force` | Exit 2; exact mismatch text; target bytes unchanged; no new `.bak` |
| Forged-hash refusal | Export; delete or malform `meta.manifest_sha256`; run `--force` | Exit 2; exact unverifiable text; target bytes unchanged |
| Unsupported schema | Export; set `meta.schema_version` to an unsupported value | Exit 2; exact unsupported text; no output written |
| Missing destination | Unit call with a destination that disappears between the entry check and the guard read | Exit 2; exact missing text; no output written |
| Workspace matching overwrite | Copy `examples/workspace-study/rungraph.json`; export from the copy; import `--force` over the same path | Exit 0; `.bak` equals the copied bytes |
| Workspace stale refusal | Same, then edit the workspace document before `--force` | Exit 2; exact mismatch text; document unchanged |
| Workspace missing hash | Delete `meta.workspace_sha256` | Exit 2; exact workspace unverifiable text |
| Wrong cache kind | Manifest cache into `rungraph db-import`, and workspace cache into `runevidence db-import` | Exit 2; exact wrong-kind text for each |
| Corrected isolation | Run the new no-`scratch` test on Linux without the R5 variables | Collected, not skipped, and passing; exact route sets; no private imports |

Unit tests call `import_sqlite` and `import_workspace` directly so the guard is exercised without the CLI. CLI tests call `runevidence.cli.main` and `runevidence.rungraph_cli.main` with `tmp_path` and assert the exact JSON `error` value and exit code. Text-mode assertions compare the whole fixed line, not a substring, to catch accidental interpolation.

Existing tests that must change:

- `tests/test_db_import.py:66-79` (`test_db_import_force_keeps_the_replaced_output_bytes`). The first import writes canonical bytes, so a second `--force` over that target no longer matches the source hash. Rebuild the target as a byte-identical copy of the exported source before the forced import, and add the stale-refusal case separately.
- `tests/test_db_import.py:45-63` (`test_db_import_reports_missing_meta_without_a_traceback`). It deletes `schema_version` and asserts the literal `schema_version` appears. Assert the new fixed unsupported text instead.
- `tests/test_workspace_db.py:71-80` (`test_workspace_db_import_force_keeps_the_replaced_output_bytes`). The same canonical-output mismatch applies. Force over a byte-identical copy of the workspace document, or expect refusal and add a separate matching case.
- `tests/test_experimental_staged_reader.py:403-416`. Remove the lexical `sqlite` assertion and keep the stage-path refusals. This changes `READER_HASH`.
- `tests/test_experimental_staged_reader.py:451-504`. Keep the exact route-set assertion, drop `sqlite` from the forbidden route-name markers, and add the private-import check. This also changes `READER_HASH`.
- `tests/test_experimental_cli_parser_contract.py:238` and `272`. Refresh `READER_HASH` and remove `sqlite` from `PRIVATE_ROUTE_MARKERS`.

Tests expected to pass unchanged:

- `tests/test_db_export.py`, `tests/test_db_check.py` and `tests/test_db_query.py` do not replace a manifest.
- `tests/test_workspace_db.py:49-57` and `:60-68` use a new target or a corrupt cache and are unaffected.
- `tests/test_db_roundtrip_examples.py:30-40` imports to a new path. `tests/test_db_roundtrip_examples.py:43-56` overwrites the copied workspace document whose bytes are the export source, so it is already a matching-hash case.
- `tests/test_docs_contract.py` only requires that public routes and flags remain named in the README and workspace guide; the addendum does not remove either.

Suggested commands, once the implementation and its pin refresh exist:

```text
pytest -q tests/test_db_import.py tests/test_workspace_db.py tests/test_db_roundtrip_examples.py
pytest -q tests/test_experimental_staged_reader.py -k "public_surface_excludes_private_routes or reader_is_private"
pytest -q tests/test_experimental_cli_parser_contract.py
```

The isolation test must be collected without `R5_EVIDENCE_ROOT` and `LOCALAPPDATA`. A skip is a failure for this gate.

## 10. Risks and non-goals

Risks and limits:

- Cache forgery by a party who can also edit the destination. The guard proves agreement, not origin.
- TOCTOU between the final byte comparison and `os.replace`. The window is not closed.
- A destination created after the entry check can still be replaced on a new-path import without provenance.
- Symlink and alias retargeting. The compared bytes and the replaced path may diverge.
- Backup restoration is manual and unproven. The `.bak` is not directory-durable and does not preserve ACLs, owners, alternate streams or hardlinks.
- Workspace members and artifacts are outside the hash. A workspace document can be byte-identical while a member manifest or an artifact has changed.
- Windows behavior. `workspace_lock` is a no-op there and `_writer_lock` is POSIX-only, so the guard does not add serialization on Windows. `os.replace` durability and ACL behavior are unproven.
- Performance. The destination is read twice and hashed. This is linear in the destination size.
- The guard does not validate the cache's rows beyond the existing import validation and the supported schema check.

Non-goals:

- No migration, cutover, dual-write, shadow promotion or authority switch.
- No public activation of `_experimental_staged_reader`, `_experimental_versioned_manifest`, `_experimental_staged_validation` or any private stage or facade.
- No new route, flag, writer, restore command or automatic reconciliation.
- No change to `db-export`, `db-check`, `db-query`, `validate`, `inspect`, adapters, artifacts or the manifest or workspace format.
- No change to the private staged reader, stage or facade, and no change to the P7 hold.
- No claim of atomic compare-and-swap, crash durability, directory durability, hostile concurrency safety, ACL preservation or Windows parity.
- No replacement hold and no weakening of any evidence-preservation clause.
- No change to error text outside the five conditions in section 6.

## 11. Admission

Decision requested on exactly two changes:

1. **Bounded `db-import` guard.** Accept the rule that a new path is permitted and an existing destination is replaced only when the cache's recorded source hash equals the SHA-256 of the destination bytes, with the comparison, staging, backup limits and fixed texts in sections 5 and 6. The alternatives are to reject the guard, or to accept it with a named narrower scope such as the manifest importer only.
2. **Corrected isolation invariant.** Accept the structural invariant in section 7, the no-`scratch` placement so it actually runs, and the separate test-only gate with the `READER_HASH` refresh. The alternative is to defer the isolation correction while keeping the false lexical assertion quarantined by the skip, which leaves the invariant unverified.

No other behavior change is requested. Acceptance of item 1 does not authorize a cutover, a migration, a dual-write, a public private-module route or a new writer. Acceptance of item 2 does not change production bytes. The P7 hold remains in force either way.
