# SQLite surface reconciliation: bounded `db-import` authority and isolation invariant

Status: DESIGN PROPOSAL, v3. Nothing is implemented by this document. It is based on source review of `main` at `acc58df7396797ad04dcfb49fd2b1951b8b5eb72`. No route, test or writer was executed for this review. The S3P3P7 persistence safety hold remains in force.

## 0. Changes in this version

v3 fixes four comparison and ordering defects in v2, found in review:

1. Equality is defined on the validated pydantic models after the import's own normalization is applied to both sides (section 4.2). Canonical JSON both missed a real change (`1e400` versus `null`) and rejected a faithful cache (sorted versus insertion-order parameter keys). The normal form and both counterexamples carry positive and negative vectors (sections 4.2 and 9).
2. The backup readback must equal the `before` bytes that the final re-read permits replacing, not merely match the path. A backup captured before a concurrent change can otherwise retain bytes that are not the bytes replaced (section 5).
3. Every comparison and serialization exception, including a lone surrogate that validates and then fails to encode, maps to a fixed value-free text that both wrappers print without echoing exception text (sections 5.1 and 6).
4. The error table drops the duplicated stale-hash wording, and section 9 no longer suggests a `-k` selection that imports private modules at collection.

v2 kept v1's bounded scope and the hold and corrected five material points: withdrawing the restore framing (the hash is a stale/accidental-target check, never a forgery defense); adding the `db-export` self-overwrite and SQLite URI hazards; fixing destination observation, backup and exclusive publish; closing malformed metadata and row handling; and extending the isolation invariant to both CLIs. It also withdrew three v1 claims: the structural no-`scratch` check does run, `sqlite` stays in `PRIVATE_ROUTE_MARKERS`, and a cache-side digest cannot prove faithfulness. v3 also extends the export guard to member manifests, uses the strict loader for destination bytes, and corrects the db-check and carve-out wording.

## 1. Problem and scope

The authority documents say JSON or the workspace document is the sole authority and that SQLite is a derived, disposable cache. The shipped CLI is broader than that statement. Four `runevidence` routes and three `rungraph` routes expose SQLite, and `db-import --force` can replace an existing JSON manifest or workspace document without checking that the cache came from the bytes it replaces.

The concrete gaps are visible in source:

- `db_import.import_sqlite` refuses an existing output without `--force` (`src/runevidence/db_import.py:48-49`), but with `--force` it reads the cache, builds a document, backs up the destination and replaces it (`src/runevidence/db_import.py:137-145`). It never reads or compares `meta.manifest_sha256`, which `db_export.export_sqlite` writes at export time (`src/runevidence/db_export.py:49-58`).
- `workspace_db.import_workspace` has the same shape: an existence check only (`src/runevidence/workspace_db.py:166-167`), then backup and replace (`src/runevidence/workspace_db.py:218-224`). It never compares `meta.workspace_sha256`, which `workspace_db.export_workspace` writes (`src/runevidence/workspace_db.py:36,63-66`).
- The text `"sqlite" not in text.lower()` in `tests/test_experimental_staged_reader.py:414-415` is false because `src/runevidence/cli.py` imports and exposes the four routes (`src/runevidence/cli.py:86-87,577-642,4141-4165`). That one assertion is masked because the test requests the `scratch` fixture (`tests/test_experimental_staged_reader.py:403`), and the R5 gate skips `scratch` tests in selected modules when the Windows evidence root is absent (`tests/conftest.py:39-58`). The separate route-set checks already run: `tests/test_experimental_staged_reader.py:451-504` and `tests/test_experimental_versioned_manifest.py:332-363`.

In scope: the inventory and its hazards, the bounded `db-import` rule (provenance, content equality, ordered final check, fixed texts), the export output-path refusal for the document and member manifests, the SQLite URI encoding, value-free metadata and row handling in both CLIs, the corrected isolation invariant, the documentation addendum and README edits, and the verification matrix. Out of scope: every other behavior change, including cache schema, export format and any content digest or signature.

## 2. Inventory of the public SQLite surface

All rows are source review at `acc58df`. "Modifies JSON or workspace document" means the route replaces the authoritative document, not a cache. No route supplies a common transaction across JSON and SQLite. Footnote 1 qualifies the two export rows.

| Public route and anchors | Reads | Writes | Modifies JSON or workspace document | Current guard |
| --- | --- | --- | --- | --- |
| `runevidence db-export` (`src/runevidence/cli.py:4141-4146`, handler `577-595`, `src/runevidence/db_export.py:36-147`) | The manifest through `_load_or_report` (`src/runevidence/cli.py:125-156,579`); its source bytes for the digest (`src/runevidence/db_export.py:49`) | A SQLite cache at `--output` | Footnote 1: normally no; `--output` can alias the input and is replaced with no backup | Destination exists and `--force` is absent: `ValueError` (`src/runevidence/db_export.py:38-39`). Sibling staging, fsync, `os.replace` (`src/runevidence/db_export.py:41-45,126-128`). No writer lock. Exit 2 on error. |
| `runevidence db-check` (`src/runevidence/cli.py:4148-4152`, handler `598-614`, `src/runevidence/db_export.py:150-268`) | The manifest and the cache, read-only (`src/runevidence/db_export.py:157`) | Nothing | No | Cache must be a file (`src/runevidence/db_export.py:153-155`); SQLite opened with `mode=ro` through an unescaped URI; exit 0 on match, 1 on drift, 2 on missing or unreadable. A missing `meta` table raises after the open. |
| `runevidence db-query` (`src/runevidence/cli.py:4154-4158`, handler `617-620`, `src/runevidence/db_export.py:271-301`) | The cache, read-only (`src/runevidence/db_export.py:283`) | Nothing | No | First token must be `SELECT` or `WITH` (`src/runevidence/db_export.py:273-277`); file check (`279-281`); row limit; exit 0 or 2. SQLite error text is currently interpolated (`290-292`) through an unescaped URI. |
| `runevidence db-import` (`src/runevidence/cli.py:4160-4165`, handler `623-642`, `src/runevidence/db_import.py:44-163`) | The cache, read-only (`src/runevidence/db_import.py:50`) | A JSON manifest at `--output` (`src/runevidence/db_import.py:137-145`) | Yes, it replaces an existing manifest | Cache must be a file (`46-47`); output exists and `--force` is absent: `ValueError` (`48-49`); `_writer_lock` around the call (`src/runevidence/cli.py:625`); meta format and `schema_version` (`src/runevidence/db_import.py:52-56`); backup, staging, fsync, replace (`139-145`). **No source-hash comparison and no content comparison.** Exit 2. |
| `rungraph db-export` (`src/runevidence/rungraph_cli.py:795-800`, handler `538-548`, `src/runevidence/workspace_db.py:24-87`) | The workspace document through `load_workspace` (`src/runevidence/rungraph_cli.py:540`); every resolved member manifest it attempts to read (`src/runevidence/workspace.py:387-448`); the workspace bytes for the digest (`src/runevidence/workspace_db.py:36`) | A SQLite cache at `--output` | Footnote 1: normally no; `--output` can alias the document or a member manifest and is replaced with no backup | Destination exists and `--force` is absent: `ValueError` (`src/runevidence/workspace_db.py:26-27`). Sibling staging, fsync, `os.replace` (`29-33,70-72`). No workspace lock. Exit 2 through `_error` (`src/runevidence/rungraph_cli.py:49-59`). Does not catch `sqlite3.Error`. The input-path guard covers the workspace document and `loaded.members[*].manifest_path`. |
| `rungraph db-check` (`src/runevidence/rungraph_cli.py:802-806`, handler `551-561`, `src/runevidence/workspace_db.py:90-136`) | The workspace document and the cache, read-only (`src/runevidence/workspace_db.py:95`) | Nothing | No | Cache must be a file (`92-93`); `mode=ro` through an unescaped URI; exit 0 on match, 1 on drift, 2 on missing or unreadable. A missing `meta` table raises after the open. |
| `rungraph db-import` (`src/runevidence/rungraph_cli.py:808-813`, handler `564-577`, `src/runevidence/workspace_db.py:162-234`) | The cache, read-only (`src/runevidence/workspace_db.py:168`) | A workspace document at `--output` (`src/runevidence/workspace_db.py:217-224`) | Yes, it replaces an existing workspace document | Cache must be a file (`164-165`); output exists and `--force` is absent: `ValueError` (`166-167`); `workspace_lock(output.parent)` (`src/runevidence/rungraph_cli.py:566`); meta format (`src/runevidence/workspace_db.py:170-172`); backup, staging, fsync, replace (`218-224`). **No source-hash comparison and no content comparison.** Exit 2. |

Footnote 1: `--output` that resolves to the loaded manifest, the workspace document, or a loaded member manifest is replaced by the cache with no backup, so the two export rows cannot read an unqualified "No". The fix is in scope and is specified in section 2.1.

Backing-module anchors:

| Module | Role | Source identity at `acc58df` |
| --- | --- | --- |
| `src/runevidence/db_export.py` | Manifest export, check and query | SHA-256 `6c1f5f8bda4bcc1872d82dffb6960e0d62877e7cfb21066999d83067803914c8` |
| `src/runevidence/db_import.py` | Manifest cache to JSON writer | SHA-256 `205ab373d5fdd621e9a400f1eb1e67240c15d7e786a2a857890ab09200597cef` |
| `src/runevidence/workspace_db.py` | Workspace export, check and import | SHA-256 `64a09814a73555a1d2e5196cf59a6375c26982b7d3691ff688bafee4a6a84932` |
| `src/runevidence/cli.py` | Four `runevidence` route handlers | LF SHA-256 `c306edbda5bf08acf252d7ea5eb9d35d851b1d998761157300943a0c689a53c8` |
| `src/runevidence/rungraph_cli.py` | Three `rungraph` route handlers | SHA-256 `c66a9a3b67b9e4579b216ae63b628d536a1beeefa0d0bde0b213523115ba10e3` |

The `cli.py` digest is the current pin in `tests/test_experimental_cli_parser_contract.py:230-234`.

### 2.1 Write and URI hazards

1. **Export over its own input.** `export_sqlite` and `export_workspace` write `--output` with `os.replace` and no backup (`src/runevidence/db_export.py:128`, `src/runevidence/workspace_db.py:72`). With `--force`, `--output` naming the loaded manifest or workspace document destroys the authoritative bytes and leaves SQLite in their place. `rungraph` is broader: `load_workspace` reads every member manifest (`src/runevidence/workspace.py:387-448`), so `--output` naming a member manifest destroys an input the workspace was built from. Fix, in the modules so both CLIs inherit it: if `output.resolve()` equals the loaded document's `path.resolve()`, or, for `rungraph`, any `item.manifest_path.resolve()` in `loaded.members.values()`, raise the fixed refusal in section 6 before the exists check, staging or replace. The check runs regardless of `--force`. Both export handlers' inputs are covered; no input path is left out.
2. **URI reinterpretation.** `sqlite3.connect(f"file:{database}?mode=ro", uri=True)` interpolates the path unescaped at five sites: `src/runevidence/db_export.py:157` (check), `:283` (query), `src/runevidence/workspace_db.py:95` (check), `:168` (import), `src/runevidence/db_import.py:50` (import). A `#` in a filename starts a fragment, so the path is truncated and `?mode=ro` is swallowed: SQLite opens the shorter path without the read-only parameter, sometimes for writing. A `?` truncates the path and turns the remainder into query parameters, which either selects a different path or fails on an unknown parameter. Fix at all five sites: `sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)`. `as_uri()` percent-encodes `#`, `?`, `%`, spaces and non-ASCII; `absolute()` does not resolve symlinks, so this closes URI reinterpretation only, not aliasing. The private module already uses `path.as_uri()` (`src/runevidence/_experimental_versioned_manifest.py:171`); that file is unchanged.

Both fixes are narrowly about not reading or writing the wrong file. Neither changes a schema, a row, a route or a flag.

The private SQLite modules are not public routes and are not counted in the table. `_experimental_versioned_manifest` and `_experimental_staged_reader` own a separate synthetic stage, and no route in the table calls them. Source review also finds no route in the table that calls another route's handler, and no common transaction shared by JSON and SQLite.

The current route set is 40 `runevidence` routes (`tests/test_experimental_cli_parser_contract.py:240-245`) and 18 `rungraph` routes (`src/runevidence/rungraph_cli.py:751-917`). The seven SQLite routes are a subset of those sets.

Facts and inference are separated here:

- Facts: the route registrations, handlers, reads, writes, guards, exit codes, hash rows, backup and staging code, and test assertions cited above. The call graph is also a fact: `src/runevidence/cli.py:86-87` imports two manifest-cache modules (`db_export`, `db_import`) and `src/runevidence/rungraph_cli.py:37` imports `workspace_db`. `cmd_validate` (`src/runevidence/cli.py:288-306`) does not call any of them.
- Inference: that these caches are disposable, which comes from the module docstrings (`src/runevidence/db_export.py:1-6`, `src/runevidence/workspace_db.py:1`) and the authority RFC, not from a runtime proof. The absence of a dynamic import or a plugin that reads SQLite is not proven by source review. The `.bak` file is not a tested restore protocol merely because it contains the prior bytes.

## 3. Classification

| Route | Class | May establish authority? | May write an authoritative document? |
| --- | --- | --- | --- |
| `runevidence db-export` | Derived read-only cache builder | No | No, except the aliasing hazard fixed in section 2.1 |
| `runevidence db-check` | Derived read-only comparator | No. A pass reports cache agreement, not manifest validity or authority. | No |
| `runevidence db-query` | Derived read-only query | No. It never reads JSON. | No |
| `runevidence db-import` | SQLite-to-JSON writer | No. An existing destination is replaced only when the cache proves its bytes and its content. | Yes, bounded by this design; an existing destination can only be re-canonicalized |
| `rungraph db-export` | Derived read-only cache builder | No | No, except the aliasing hazard for the document and every member manifest, fixed in section 2.1 |
| `rungraph db-check` | Derived read-only comparator | No | No |
| `rungraph db-import` | SQLite-to-workspace-document writer | No. Same rule. | Yes, bounded by this design |

The derived routes are not authority inputs. `validate` must not read a cache to establish that JSON is valid, and a `db-check` pass must not be treated as establishing authority; neither happens today. `db-check` compares the cache to the manifest or workspace document, so a cache that happens to match a corrupt document is still not evidence that the document is correct. `db-import` is the only SQLite-to-authority writer; the two `db-import` routes are the same class with different document kinds, and no third writer is admitted.

## 4. Bounded `db-import` authority

The rule is:

1. A new destination path is permitted as today. There is nothing to compare, so no provenance or content check applies. The cache is a restore source only in the sense that it is untrusted input; the written document is authored from it, then becomes ordinary JSON subject to the normal loader and checks.
2. An existing destination is replaced only when two checks pass: the destination bytes are the document the cache was exported from (the recorded source hash equals the SHA-256 of those bytes), and the document rebuilt from the cache is content-equal to that destination (section 4.2).
3. `--force` alone no longer authorizes replacement. It only permits the replacement path to be considered. Both checks still apply.
4. A cache that cannot prove its recorded hash is refused for an existing destination and remains usable only for a new path.

### 4.1 What the recorded hash does and does not prove

The recorded value is a claim stored inside the cache. The importer hashes the destination bytes and compares them with the stored claim; it does not and cannot check that the claim is true. The hash is satisfied by a cache whose `meta` matches the destination even when its rows were edited, which is why the hash alone cannot police content and why section 4.2 adds the content comparison. What the check prevents: a cache exported from document A replacing document B, a stale cache displacing a document that has since changed, and an accidental overwrite of an existing path. What it does not prevent: a person who can write the cache authoring content by the same route as a person who can write the manifest. Setting the recorded hash to the destination hash, or editing rows while leaving `meta` and the destination untouched, defeats the hash alone. It is a stale/accidental-target check, never a forgery defense. `db-import` remains a bounded authoring path; no pass result may be described as restoring faithful bytes.

### 4.2 Semantic equality on validated models

For an existing destination, the importer rebuilds the document from the cache and strictly loads the destination (steps 8 and 9), applies the import's own normalization to both sides, and compares the resulting pydantic models with `==`. The rebuilt document must be content-equal to the destination, and the destination must be the document the cache was exported from. It never compares serialized JSON, and neither `dump_manifest` nor `canonical_document` is a comparator. Both remain writers only.

The rule:

1. `cache_doc = import_normalize(validate(cache_document))` and `destination_doc = import_normalize(strict_load(before))`. `strict_load` is the same strict decode path as the public loader, not a bare `json.loads`: UTF-8 decode, duplicate keys, the NaN and non-finite policy, the workspace size limit, and for manifests `parse_float` finite enforcement, then `validate_manifest` or `Workspace.model_validate`.
2. `import_normalize` is one function applied unchanged to both arguments, and it is exactly the normalization the import already performs when it rebuilds:
   - Workspace: sort `members` by `id` and `claims` by `id`, because the rebuild selects both `order by id`. Apply the documented empty-field rules: `role`, `source` and `note` are written only when truthy, so an empty string and an omitted field both compare as `None`; `metadata` defaults to `{}`. The rebuild adds explicit `ORDER BY rowid` to the ref and relationship queries, so export order is preserved deterministically on both sides.
   - Manifest: no list reordering and no key reordering. The export and rebuild preserve row order, with explicit `ORDER BY rowid` on the relationships query as on the other tables, and `params`, `conditions`, `metadata` and the other embedded dicts keep their parsed key order. `_drop_none` is field-presence normalization, already expressed by validation defaults, so it needs no separate step.
3. Equality is `cache_doc == destination_doc` on the validated models. Pydantic compares field values recursively: dict comparison ignores key order, list comparison respects order after step 2, and `float("inf")` is unequal to `None`.
4. The comparison is symmetric by construction. One normalization runs on both sides, so `equal(a, b)` and `equal(b, a)` agree. No side is serialized and no bytes are compared.

The normal form is the exporter's, not the writer's. For manifests the comparator uses the validated models, which makes parameter, conditions and metadata insertion order irrelevant. A sorted-key dump built from the `artifact_to_dict` structure would be an equivalent alternative, but the text from `dump_manifest` is not, because `dump_raw` preserves insertion order. For workspaces it uses the normalized models with members and claims sorted by `id` and the empty-field rules applied on both sides, so an unsorted input document and a sorted reload compare equal. An unmodified export of `examples/generic-experiment`, `examples/hydra-sweep` or `examples/wandb-summary` must compare equal and import; a changed row or field must compare unequal. Infinity and null stay distinct because `inf` and `None` are distinct model values.

Why canonical JSON fails in both directions, as vectors:

| Vector | Canonical JSON result | Model equality result |
| --- | --- | --- |
| (a) Workspace `metadata: {"budget": 1e400}` on the destination; the cache row is edited to `{"budget": null}`. Python parses `1e400` to `inf`; pydantic's JSON dump uses `ser_json_inf_nan="null"`, so `canonical_document` writes `null` and both sides are byte-identical. | Passes a real content change | `inf != None`: refuses |
| (b) Manifest `params` are stored by `_json(..., sort_keys=True)`, so the cache text has sorted keys; `dump_manifest` and `dump_raw` call `json.dumps` without `sort_keys`, so key order follows insertion. A destination with the same pairs in another order is faithful. | Rejects a byte-identical faithful cache on key order alone | Dict equality ignores order: accepts |

Consequences:

- Edited cache rows can no longer replace authority. Any model difference fails and refuses, so the "edit rows, keep `meta`, keep the destination" path is closed on an existing destination.
- A forced replace can only rewrite the same validated content in canonical form. Whitespace, key order or formatting can change, and only toward the writer's canonical form.
- Import's own normalization is covered because both sides pass through the same function: workspace member and claim order, the empty-field rules, and manifest field-presence defaults all normalize identically.
- A field the cache does not round-trip becomes a model difference and is refused, not silently lost. The new-path import remains the way to author from a cache. The writer itself is checked too: the serialized output is strict-loaded again and must reproduce `cache_doc`, so a faithful `inf` value that the canonical writer would emit as `null` refuses instead of being published as a different document.
- The comparison itself cannot raise on non-finite values or lone surrogates, because it compares model values and never encodes. Serialization for the output is guarded separately; any exception from normalization, comparison or serialization is mapped to the fixed text in section 6, never to a raw codec or type error.

### 4.3 Integrity check: what exists and what cannot

A cheap content digest is possible: write a digest of the canonical row serialization at export time, recompute it from the serialized rows at import, and compare before writing. It detects accidental corruption, truncation, partial copies and casual edits that leave the digest stale. It cannot prove faithfulness: the digest sits in the same unauthenticated file and an editor recomputes it, and SQLite adds no page checksums by default. A keyed digest (HMAC or signature over the rows plus the source hash) is the only origin proof, and this project has no key material, trust root or rotation story; adding one is a new authority mechanism outside this bounded slice and the hold. No check stored in the cache can distinguish authored content from restored content, which is why no such check is proposed as a proof and none is adopted here. For an existing destination the content comparison already catches the failure a stale digest would indicate; for a new path nothing would help.

No migration, cutover, dual-write, public activation of private `_experimental_*` modules or new writer is authorized by this rule.

## 5. Comparison and write sequence

The two importers share this order. `existed = output.exists()` is captured once at entry, before the cache is opened, and gates the no-force refusal, the provenance check, the backup and the replace. A destination that vanishes later is still treated as an existing target: its re-read raises the fixed missing text, never a new-path write with exit 0.

1. Cache is a file (existing check, `src/runevidence/db_import.py:46-47`).
2. `existed` is true and `--force` is absent: the existing refusal text, unchanged.
3. Open the cache read-only through the encoded URI (section 2.1).
4. Read `meta` inside one guarded block. A missing `meta` table, an invalid UTF-8 value or any driver error is the fixed unreadable text (section 6). The version predicate never runs inside `dict(...)`.
5. Classify `meta.format` against both known export constants (section 5.1).
6. Version check: manifest `meta.schema_version` in 0.1 to 0.11; workspace `meta.version` equal to `0.1`. This runs for new and existing destinations alike and precedes the provenance check.
7. Build the document from rows inside one guarded block. Every decode and `json.loads` failure is the fixed unreadable text.
8. Validate the document. A validation failure is the fixed invalid-content text.
9. If `existed`: read the destination bytes and keep them as `before` (OSError is the fixed missing text), require the recorded hash against `before` (unverifiable or mismatch text), then strictly load `before` with the same decode rules as `load_manifest`/`load_workspace` (invalid-destination text), and compare the normalized models (content text). Normalization and comparison run inside one guard; any exception is the fixed comparison-or-serialization text. Refuse before staging if any check fails.
10. Serialize the rebuilt document inside the same guard, then strict-load those bytes and require the resulting model to equal `cache_doc`; a mismatch is the content text, so a lossy dump such as `inf` to `null` cannot be published. Any exception, including `UnicodeEncodeError` from an escaped lone surrogate, is the fixed comparison-or-serialization text, never a raw codec error. Write the complete bytes to a sibling staging file and fsync it. Any OSError is the fixed write text.
11. If `existed`: create the backup from the current destination. Read the backup back and require byte equality with `before`; a read failure is the fixed backup text, any difference is the fixed backup-mismatch text. Then read the destination again immediately before the replace and require byte equality with `before`; a read failure is the fixed missing text, any difference is the fixed changed text. Both checks compare against the same `before` bytes, so the `.bak` and the bytes the replace overwrites have the same content, not merely the same path.
12. Publish. Existing destination: `os.replace(staging, output)`. New path: `os.link(staging, output)`, which fails atomically if the name appeared; `FileExistsError` is the fixed appeared text and any other OSError the fixed write text. A staging path is never blindly replaced onto a new destination.
13. `finally`: unlink staging. On any refusal after the backup is created, also unlink the backup created by this attempt, because no replacement happened and an orphan `.bak` would claim otherwise. This covers a backup-readback failure, a backup mismatch and a final re-read refusal. On success the backup stays.

The backup readback closes a concrete interleaving that a path-only check misses: read A, another writer saves B, back up B, the other writer restores A, and the final check sees A. The replace then writes A while B is retained as the backup. Requiring the backup readback to equal `before` refuses at the backup step and removes B.

What is left racy, and is not claimed:

- The destination can change between step 11's final re-read and step 12. Another writer can win that window, so equality of the `.bak` and the replaced bytes is guaranteed only inside the step 9 to step 12 guard, not at the instant of `os.replace`.
- A destination that did not exist at entry can appear during step 10; the exclusive publish in step 12 refuses it, which closes that race on filesystems that support hard links.
- Symlinks and aliases are not resolved. The bytes read may belong to a different file than the named path that step 12 replaces. The step 9 or step 11 read of a replaced destination is not a containment check.
- There is no atomic compare-and-swap for an existing destination, no directory fsync, no crash-durability guarantee, and no proven ACL, owner or mode preservation. `os.replace` changes the inode. `workspace_lock` is a no-op on Windows (`src/runevidence/workspace.py:626-627`) and `_writer_lock` is POSIX-only (`src/runevidence/cli.py:221-273`).

The `.bak` behavior is kept, with limits:

- It is a byte copy of `before`, read back and verified equal to the bytes the final re-read permits replacing. The `.bak` and the replaced bytes therefore have the same content, not merely the same path; it is still not a database backup and not an automatic restore source.
- It uses exclusive creation and a `.bak`, `.bak.2`, ... generation suffix, so it refuses to overwrite an existing backup, and it is written only when `existed`; a new-path import produces no backup.
- If the process stops after the backup and before the replace, a `.bak` can exist for an unchanged destination. If it stops after the replace, the prior bytes exist in the backup but directory durability and restoration are unproven. It does not preserve ACLs, owners, alternate streams or hardlink identity.

### 5.1 Kind, version and error mapping

Each importer knows its own format constant and the other one: manifest `runevidence-db-export-v1` (`src/runevidence/db_export.py:19`), workspace `rungraph-sqlite-export-v1` (`src/runevidence/workspace_db.py:14`). Each importer compares against both constants, imported from the modules that define them, so the known set is explicit rather than guessed. `meta.format` equal to the own value continues; equal to the other known value is the fixed wrong-kind text; anything else, including a missing row, is the fixed neither-kind text.

Precedence is fixed: format classification, then schema/version, then provenance, then content. A cache that is both the wrong kind and stale reports the wrong-kind text; a cache with both an unsupported schema and a stale hash reports the unsupported text.

The step 9 to step 11 mapping is exact and value-free: `OSError` from either destination read is the destination-missing text; the backup readback differing from `before` is the backup-mismatch text; the final re-read differing from `before` is the destination-changed text; the model mismatch and the serialization round-trip mismatch are the content text. Any exception raised while normalizing, comparing or serializing the rebuilt document is the fixed comparison-or-serialization text. Each importer raises a dedicated `DocumentComparisonError(ValueError)` carrying only that fixed text, chained with `from None`. Both wrapper handlers catch that class before their generic tuple and print the fixed constant, never `str(exc)`. No raw `OSError`, `UnicodeEncodeError`, `sqlite3.Error`, row value or path escapes from any row in section 6; the path-bearing no-force and lock errors carved out there keep their existing text.

## 6. Error contract

Every import, export and wrapper condition below exits 2, the existing invalid-input code. For the manifest importer, the message is the `error` value in the JSON envelope and the text after `ERROR: ` in text mode. For `rungraph`, it is `error.message` in the `rungraph-error` JSON envelope with code `workspace` (`src/runevidence/rungraph_cli.py:49-59`). No path, hash, schema value, row value, type name or exception text is interpolated in these rows. Existing wrappers still add their fixed framing: the manifest text route adds `Nothing was written.`.

| Condition | Manifest importer text | Workspace importer text |
| --- | --- | --- |
| Cache metadata or rows unreadable (missing table, invalid UTF-8, decode or JSON failure, driver error) | `db-import: cache could not be read.` | `db-import: cache could not be read.` |
| Rebuilt document fails validation | `db-import: cache content is not a valid manifest.` | `db-import: cache content is not a valid workspace document.` |
| `meta.format` is the other known kind | `db-import: cache is a workspace export, not a manifest export.` | `db-import: cache is a manifest export, not a workspace export.` |
| `meta.format` is neither known kind, or missing | `db-import: cache is neither a manifest export nor a workspace export.` | `db-import: cache is neither a manifest export nor a workspace export.` |
| Unsupported cache schema or version | `db-import: cache schema version is not supported.` | `db-import: cache version is not supported.` |
| Cache has no recorded hash, or the recorded hash is malformed (missing, empty, non-hex, wrong length) | `db-import: cache has no verifiable source hash; refusing to replace an existing destination.` | `db-import: cache has no verifiable workspace hash; refusing to replace an existing workspace document.` |
| Destination missing or unreadable at step 9 or the final step 11 re-read | `db-import: destination is missing or unreadable.` | `db-import: destination is missing or unreadable.` |
| Recorded hash differs from the destination bytes (stale cache) | `db-import: cache does not match the destination.` | `db-import: cache does not match the destination.` |
| Destination bytes fail the strict loader or validation (duplicate keys, non-finite policy, schema) | `db-import: destination is not a valid manifest.` | `db-import: destination is not a valid workspace document.` |
| Cache content differs from the destination document | `db-import: cache content does not match the destination document.` | `db-import: cache content does not match the destination document.` |
| Normalization, comparison or serialization raised (including an escaped lone surrogate that validates then fails to encode) | `db-import: document comparison or serialization failed.` | `db-import: document comparison or serialization failed.` |
| Destination changed between the backup readback and the final re-read | `db-import: destination changed before replacement; nothing was replaced.` | `db-import: destination changed before replacement; nothing was replaced.` |
| Destination appeared during a new-path import | `db-import: destination appeared after the import started; nothing was written.` | `db-import: destination appeared after the import started; nothing was written.` |
| Backup creation or readback failed | `db-import: could not create or verify the backup; nothing was replaced.` | `db-import: could not create or verify the backup; nothing was replaced.` |
| Backup readback differs from `before` | `db-import: backup does not match the destination bytes; nothing was replaced.` | `db-import: backup does not match the destination bytes; nothing was replaced.` |
| Staging write, publish or replace failed | `db-import: could not write the destination.` | `db-import: could not write the destination.` |

Export and wrapper conditions, same exit code:

| Condition | Fixed text |
| --- | --- |
| `runevidence db-export` output resolves to the loaded manifest | `db-export: refusing to write the cache over the input manifest.` |
| `rungraph db-export` output resolves to the loaded workspace document | `db-export: refusing to write the cache over the input workspace document.` |
| `rungraph db-export` output resolves to a loaded member manifest | `db-export: refusing to write the cache over an input member manifest.` |
| `sqlite3.Error` from either export handler (`runevidence` catches it today, `rungraph` does not) | `db-export: the cache could not be written.` |
| `sqlite3.Error` or `OSError` backstop in either import handler | `db-import: cache could not be read.` |
| `KeyError` backstop in either import handler | `db-import: cache is missing required data.` |

A stale hash has exactly one row. A well-formed recorded hash that differs from `before` is the mismatch text; the unverifiable row is reserved for an absent or malformed value. The two conditions no longer overlap. Both import handlers gain `except DocumentComparisonError:` before their generic tuple and print `db-import: document comparison or serialization failed.` verbatim. They do not call `str(exc)` on that path and do not include the exception type, codec position or offending codepoint. This matters because `UnicodeEncodeError` subclasses `ValueError`: without the explicit handler it would fall through to the generic branch that currently echoes the exception text.

`db-check` changes in the modules, not the routes: the `meta` query is wrapped, and a missing or undecodable `meta` is reported as a `meta` mismatch with exit 1 instead of raising (`src/runevidence/db_export.py:171-176`, `src/runevidence/workspace_db.py:101-103`). A later `sqlite3.Error` or `OSError` in either check function returns, not raises, the module envelope `{"format": "runevidence-db-check-v1" or "rungraph-db-check-v1", "ok": false, "error": "database-unreadable", "exit_code": 2}`. The manifest handler prints that JSON unchanged or `ERROR: database-unreadable`; the `rungraph` handler passes the marker through `_error("db-check", "workspace", "database-unreadable")`, which emits the standard `rungraph-error` envelope and exits 2. `db-query` stops interpolating SQLite text (`src/runevidence/db_export.py:290-292`) and returns the fixed marker `database-unreadable`, already used for an unopenable cache; SQL diagnostic wording is the cost, because a SQLite error can embed a decoded row value.

The path-bearing no-force refusals are explicit carve-outs: both importers (`src/runevidence/db_import.py:48-49`, `src/runevidence/workspace_db.py:166-167`) and both exporters (`src/runevidence/db_export.py:38-39`, `src/runevidence/workspace_db.py:26-27`) keep their existing text with the output path. The writer-lock errors also keep their current handling: `_busy_failure`, `_lock_unavailable_failure` (`src/runevidence/cli.py:221-273`) and the workspace `BUSY` error (`src/runevidence/rungraph_cli.py:566`). Structural SQLite failures outside these rows are unchanged. The schema, version and wrong-kind checks apply to new and existing destinations alike; the workspace `version` check is new.

## 7. Corrected R7 isolation invariant

The invariant is structural and lexical together:

1. The `runevidence` public route set is exactly the reviewed tuple `ROUTES` in `tests/test_experimental_cli_parser_contract.py:240-245`; the new test imports that tuple rather than adding a second literal. It inserts the repository root (`Path(__file__).resolve().parents[1]`) at the front of `sys.path` and imports `tests.test_experimental_cli_parser_contract`; `tests` has no `__init__.py` and works as a namespace package. The `rungraph` set is exactly the 18 reviewed names, which have no existing tuple and gain one: `discover init validate graph report db-export db-check db-import runs impact compare matrix stats leaderboard patch member claim relationship` (`src/runevidence/rungraph_cli.py:751-917`).
2. No route name starts with `_`.
3. No route name contains `experimental`, `sqlite`, `stage`, `shadow` or `witness`. No public route name contains `sqlite`; the seven shipped routes are `db-*`, so the marker is true and stays in all three copies: `tests/test_experimental_versioned_manifest.py:361-363`, `tests/test_experimental_staged_reader.py:495-504`, `tests/test_experimental_cli_parser_contract.py:272`. v1's proposal to remove it is withdrawn.
4. Neither public CLI imports a private, experimental or staging module. `src/runevidence/cli.py:86-87` imports the public `db_export` and `db_import`; `src/runevidence/rungraph_cli.py:37` imports the public `workspace_db`. Those are allowed, and the AST rule exempts `__future__`, a language module that both CLIs import.
5. The private modules remain unreferenced outside their approved private consumer (`tests/test_experimental_staged_reader.py:465-483`).

What is actually missing today, corrected from v1:

- The route-set checks already run without `scratch` and pass: `tests/test_experimental_staged_reader.py:451-504` and `tests/test_experimental_versioned_manifest.py:332-363`. v1's "the corrected assertion does not run" is wrong for the structural part.
- The only masked assertion is the file-text check at `tests/test_experimental_staged_reader.py:414-415`, inside `test_public_cli_stays_json_only_and_refuses_stage_paths`, which requests `scratch`. The `"sqlite" not in text.lower()` half is false because the public SQLite routes exist; the `"_experimental" not in text` half is true and stays. Delete only the false half, keep `text = ...` and the stage-path refusals, and rename the test to `test_public_cli_refuses_stage_paths_and_has_no_experimental_text`. "json only" is no longer honest, and the name matches the assertion that remains.
- The genuinely new work is a fixture-free test module, `tests/test_public_surface_boundary.py`, with no `scratch`, no filesystem fixture and no module-level `pytestmark`, and not added to `R5_EVIDENCE_MODULES` (`tests/conftest.py:39-46`). It asserts the `rungraph` tuple, the marker rule for both parsers, and the private-import invariant for both CLI sources.

The source inspection is deliberately two-layered and never imports a private module:

- Read `src/runevidence/cli.py` and `src/runevidence/rungraph_cli.py` as text and assert `_experimental` is absent. This catches an `importlib.import_module("...")` string that an AST import check would miss.
- `ast.parse` both files and apply the rule to module names, not to imported symbols. `Import` checks each `alias.name`. `ImportFrom` checks `node.module` when it is not `None`; when it is `None`, as in `from . import __version__`, it checks each alias name and exempts `__version__`, which is a package attribute, not a module. Every checked name must be `__future__` or must not start with `_`, and none may name a staged reader, stage or facade. The `__future__` exemption is required because both CLIs import it; a bare underscore-prefix test would reject both files. This catches structured imports the text scan could miss through aliasing.

Existing pins move:

- Editing `tests/test_experimental_staged_reader.py` changes `READER_HASH` (`tests/test_experimental_cli_parser_contract.py:238`). Add the old digest to `HISTORICAL_READER_HASHES` and set the new one. `PRIVATE_ROUTE_MARKERS` (`:272`) is unchanged.
- Changing the `sqlite3.Error` handling in `src/runevidence/cli.py` changes `CLI_HASH` (`tests/test_experimental_cli_parser_contract.py:230-234`). Recompute the LF/CRLF pair and move the current pair to `HISTORICAL_40_ROUTE_CLI_HASH`. `rungraph_cli.py` has no byte pin.

## 8. Documentation addendum

Append one dated section to `docs/sqlite-authority-boundary-and-cutover-rfc.md`. Do not edit its status line (`:3`), its existing tables, its non-atomic boundaries (`:33-37`) or its evidence-preservation clauses. The file begins with a UTF-8 byte-order mark (`ef bb bf`); append with `open("a", encoding="utf-8", newline="\n")` or in binary so the mark stays at offset 0, and verify with `head -c 3`. The addendum must state:

- The seven public routes and the classification from section 3, with the source anchors.
- That JSON or the workspace document remains the sole authority, and that the derived routes are not authority inputs.
- The bounded `db-import` rule: the destination must match the document the cache was exported from, and the document rebuilt from the cache must be content-equal to that destination; the recorded hash is a stale/accidental-target check, never a forgery defense and never a restore proof.
- The export output-path refusal, including every member manifest a workspace load resolves, and the URI encoding, as protections against writing or reading the wrong file.
- That the S3P3P7 persistence safety hold remains in force, that no evidence-preservation clause is superseded, and that this addendum is not a replacement hold.
- That no migration, cutover, dual-write, public activation of private modules or new writer is authorized.

Two public documents describe `--force` in a way that becomes wrong and change with the implementation:

- `README.md:387` and `README.md:434`: state that a replaced destination must match the document the cache was exported from and that the document rebuilt from the cache must be content-equal to it, otherwise the import refuses with the fixed text and writes nothing; keep the `.bak` sentence, including that it is verified equal to the replaced bytes. `docs/rungraph-workspace.md:128-134`: the `db-export` and `db-import` bullets say `--force` replaces an existing file; add the refusal condition, the export input-path refusal for the workspace document and every member manifest, and the backup content rule.

No other documentation file needs to change for this reconciliation. The addendum is append-only, matching the existing dated notes at `docs/sqlite-authority-boundary-and-cutover-rfc.md:85-100`.

## 9. Verification plan

The tests are source-level and functional. They do not execute the private staged reader, the private stage, the facade or any `_experimental_*` module.

| Case | Setup | Expected |
| --- | --- | --- |
| New-path manifest import | Export an example manifest to a cache; choose an absent target | Exit 0; target exists; no `.bak`; result counts match; the write is an authored document, not a restore |
| Matching-hash manifest overwrite | Copy the exported source manifest bytes to the target; run `db-import --force` | Exit 0; target is the canonical import; `.bak` equals the copied bytes |
| Byte-identical example round trip | Export each of `examples/generic-experiment`, `examples/hydra-sweep` and `examples/wandb-summary` to a cache; copy its source manifest bytes to the target; run `--force` | Exit 0 for each; target content unchanged; `.bak` equals the copy |
| Unsorted workspace round trip | Reorder `members` and `claims` in a valid workspace document, save it, export and run `--force` | Exit 0; the sorted reload compares equal; target is canonical |
| Edited-row refusal | Copy the source manifest to the target; edit a row in the cache and set `meta.manifest_sha256` to the target hash; run `--force` | Exit 2; exact content text; target bytes unchanged; no new `.bak` |
| Infinity versus null | Workspace target metadata `{"budget": 1e400}`; edit the cache row to `{"budget": null}`; set `meta.workspace_sha256` to the target hash; run `--force` | Exit 2; exact content text; target bytes unchanged. Canonical JSON would pass; model equality refuses |
| Faithful non-finite refusal | Leave the `1e400` cache row unchanged and the hash matching; run `--force` | Exit 2; exact content text; the writer would emit `null`, so the serialization round trip refuses |
| Parameter key order | Export a manifest whose run `params` keys are not in sorted order; copy the exported source bytes to the target; run `--force` | Exit 0; key order alone is not a refusal; target content equals the source model |
| Stale-hash refusal | Export; change a byte in the target; run `--force` | Exit 2; exact mismatch text; target bytes unchanged; no new `.bak` |
| Unverifiable hash | Export; delete or malform `meta.manifest_sha256`; run `--force` | Exit 2; exact unverifiable text; target bytes unchanged |
| Lone surrogate | Put the same escaped lone surrogate (`\ud800`) in a metadata value of both the target and a cache row, with the recorded hash matching; run `--force` | Exit 2; exact comparison-or-serialization text; no traceback; no `UnicodeEncodeError` text or codepoint in either wrapper |
| Unsupported schema on a new path | Export; set `meta.schema_version` to an unsupported value; import to an absent target | Exit 2; exact unsupported text; no output written |
| Malformed metadata or rows | Export; write invalid UTF-8 into a `meta` value, or invalid UTF-8 or bad JSON into a row; import | Exit 2; exact unreadable text; no traceback; no row value or path in the output |
| Missing `meta` table | Drop `meta`; run `db-import`, then `db-check` | Import exit 2 with the unreadable text; check exit 1 with a `meta` drift entry and no traceback |
| Destination missing at the re-read | Unit call with a destination that disappears after the entry observation | Unit raises `ValueError` with the exact missing text; a separate CLI test asserts exit 2 |
| Destination changed during backup | Inject a write after the backup readback and before the final re-read | Exit 2; exact changed text; target unchanged; staging and this attempt's `.bak` removed |
| Backup content mismatch | Inject a write before the backup is created, then restore the original bytes before the final re-read | Exit 2; exact backup-mismatch text; target unchanged; the mismatched `.bak` removed |
| Backup readback failure | Make the backup unreadable or truncated | Exit 2; exact backup text; target unchanged; the `.bak` removed; no orphan staging |
| Strict destination parse | Put a duplicate key, an `Infinity`/`NaN` token, or a manifest `1e400` in the target; run `--force` | Exit 2; exact invalid-destination text; the loader's strict rules are not bypassed by a plain parse |
| New-path appearance | Create the target after the entry observation | Exit 2; exact appeared text; the appearing bytes are not replaced |
| Export over its input | `runevidence db-export examples/generic-experiment --output <its manifest> --force`; `rungraph db-export <workspace> --output <the workspace document>`; then `--output <one member manifest>` | Exit 2; exact refusal text (`input manifest`, `input workspace document`, `input member manifest`); every input byte unchanged |
| URI metacharacters | Copy a cache to `a#b.sqlite` and `a?b.sqlite`; run `db-check`, `db-query`, `db-import` | Same results as the plain name; a decoy file `a` is not opened or created |
| `db-query` decode failure | Cache whose selected row is invalid UTF-8 | Exit 2; `error` is `database-unreadable`; no row value or SQLite text |
| Corrected isolation | Run `tests/test_public_surface_boundary.py` on Linux without the R5 variables | Collected, not skipped, passing; exact route sets; no private import |

Unit tests call `import_sqlite` and `import_workspace` directly so the guard is exercised without the CLI; the missing-destination row asserts `ValueError` with the exact text at that level, and exit 2 only at the CLI. CLI tests call `runevidence.cli.main` and `runevidence.rungraph_cli.main` with `tmp_path` and assert the exact JSON `error` value and exit code. Text-mode assertions compare the whole fixed line, not a substring, to catch accidental interpolation.

Existing tests that must change:

- `tests/test_db_import.py:66-79` (`test_db_import_force_keeps_the_replaced_output_bytes`) assumes the first import's canonical bytes equal the exported source, which is not guaranteed, so a second `--force` may no longer match the source hash; rebuild the target as a byte-identical copy of the exported source before the forced import and add the stale-refusal case separately. `tests/test_db_import.py:45-63` (`test_db_import_reports_missing_meta_without_a_traceback`) deletes `schema_version` and asserts the literal name; assert the new fixed unsupported text instead.
- `tests/test_workspace_db.py:71-80` (`test_workspace_db_import_force_keeps_the_replaced_output_bytes`). The same canonical-output caveat applies. Force over a byte-identical copy of the workspace document, or expect refusal and add a separate matching case.
- `tests/test_experimental_staged_reader.py:403-416`. Delete only the `"sqlite" not in text.lower()` half of the assertion at `:415`; keep `text = ...`, the `_experimental` half and the stage-path refusals; rename the test to `test_public_cli_refuses_stage_paths_and_has_no_experimental_text`. This changes `READER_HASH`.
- `tests/test_experimental_cli_parser_contract.py:238` and `:230-234`. Refresh `READER_HASH` and `CLI_HASH`; keep `PRIVATE_ROUTE_MARKERS` as it is.

Tests expected to pass unchanged:

- `tests/test_db_export.py`, `tests/test_db_check.py` and `tests/test_db_query.py` do not replace a manifest; the URI change is transparent to plain names. `tests/test_workspace_db.py:49-57` and `:60-68` use a fresh target or a corrupt cache and are unaffected.
- `tests/test_db_roundtrip_examples.py:30-40` imports to a new path. `tests/test_db_roundtrip_examples.py:43-56` overwrites the copied workspace document whose bytes are the export source, so it is already a matching-hash, matching-content case. `tests/test_docs_contract.py` only requires that public routes and flags remain named in the README and workspace guide; the edits keep both.

Suggested commands, once the implementation and its pin refresh exist:

```text
pytest -q tests/test_db_import.py tests/test_workspace_db.py tests/test_db_roundtrip_examples.py
pytest -q tests/test_db_export.py tests/test_db_check.py tests/test_db_query.py
pytest -q tests/test_public_surface_boundary.py
pytest -q tests/test_experimental_cli_parser_contract.py
```

The isolation test must be collected without `R5_EVIDENCE_ROOT` and `LOCALAPPDATA`. A skip is a failure for this gate. The invariant is checked by the standalone fixture-free module, never by selecting a test inside `tests/test_experimental_staged_reader.py`: `-k` filters only after collection, and collection imports the private module. No such selection is used here.

## 10. Risks and non-goals

Risks and limits:

- Cache-only control. A person who can write the cache can author content through a new-path import, and can defeat the hash on an existing destination by copying the destination hash. The content comparison is what stops edited rows from changing an existing destination; it cannot stop a new-path write, which is authoring by definition. The guard does not establish authority, validity or faithful restoration of any document.
- TOCTOU between step 11's final re-read and the step 12 replace for an existing destination. The window is not closed.
- A new-path import on a filesystem without hard links is refused by the exclusive publish rather than falling back to a blind replace.
- Symlink and alias retargeting. The compared bytes and the replaced path may diverge. URI encoding closes reinterpretation, not aliasing.
- Backup restoration is manual and unproven. The `.bak` is not directory-durable and does not preserve ACLs, owners, alternate streams or hardlinks.
- Workspace members and artifacts are outside the hash and outside the content comparison. A workspace document can be byte- and content-identical while a member manifest or an artifact has changed.
- Windows behavior. `workspace_lock` is a no-op there and `_writer_lock` is POSIX-only, so the guard does not add serialization on Windows. `os.link`, `os.replace` durability and ACL behavior are unproven.
- Performance. An existing destination is read three times while replacing: once for `before` in step 9, once to create the backup, and once for the final re-read. The backup is read back a fourth time. This is linear in the destination size.

Non-goals:

- No migration, cutover, dual-write, shadow promotion or authority switch.
- No public activation of `_experimental_staged_reader`, `_experimental_versioned_manifest`, `_experimental_staged_validation` or any private stage or facade, and no change to those private modules or the P7 hold.
- No new route, flag, writer, restore command, automatic reconciliation, content digest or signature.
- No change to the cache schema, export format, meta rows, `db-export` output shape, or the manifest or workspace format.
- No change to `validate`, `inspect`, adapters, artifacts, or the manifest or workspace loader.
- No claim of atomic compare-and-swap for an existing destination, crash durability, directory durability, hostile concurrency safety, ACL preservation or Windows parity.
- No replacement hold and no weakening of any evidence-preservation clause.
- No change to error text outside section 6.

## 11. Admission

Decision requested on exactly two changes:

1. **Bounded db surface.** Accept, as one admission, the rule that a new path is authored from the cache and an existing destination is replaced only when the destination matches the document the cache was exported from and the rebuilt document is content-equal to that destination; the ordered sequence in section 5; the fixed, value-free texts in section 6 (including the schema, version and wrong-kind refusals that now also apply to new-path imports, the new workspace version check, and the export output-path and URI fixes); and the documentation addendum and README/workspace-guide edits in section 8. The alternatives are to reject it, or to accept it with a named narrower scope such as the manifest importer only. Nothing here adopts "only the provenance guard".
2. **Corrected isolation invariant.** Accept the structural invariant in section 7: the existing no-`scratch` route checks stay, the `sqlite` route marker and the `_experimental` source assertion stay, the new fixture-free test asserts the `rungraph` tuple and the two-CLI private-import invariant by text and AST inspection without importing private modules, and the `READER_HASH` and `CLI_HASH` pins are refreshed with the old values kept as historical. The alternative is to defer the isolation correction while keeping the one false assertion quarantined by the skip.

No other behavior change is requested. Acceptance of item 1 does not authorize a cutover, a migration, a dual-write, a public private-module route or a new writer. Acceptance of item 2 does not change production bytes. The P7 hold remains in force either way.
