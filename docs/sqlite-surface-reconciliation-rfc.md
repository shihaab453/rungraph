# SQLite surface reconciliation: bounded `db-import` authority and isolation invariant

Status: DESIGN PROPOSAL, v2. Nothing is implemented by this document. It is based on source review of `main` at `acc58df7396797ad04dcfb49fd2b1951b8b5eb72`. No route, test or writer was executed for this review. The S3P3P7 persistence safety hold remains in force.

## 0. Changes in this version

v2 keeps v1's bounded scope and the hold, and corrects five material points plus the later additions:

1. Withdraws the restore framing. The recorded hash is a stale/accidental-target check, never a forgery defense, and controlling the cache alone defeats it. What stops edited rows on an existing destination is the semantic comparison added in section 4.2, not the hash.
2. Adds two missing hazards and their fixes: `db-export --force` can overwrite the document it loaded, and unescaped paths in SQLite URIs can open a different file, sometimes writable (section 2.1).
3. Observes the destination once at entry, backs up and re-reads before replacing an existing destination, publishes a new path exclusively, and states every failure and cleanup (section 5).
4. Closes the malformed-metadata path: fixed, value-free handling for every metadata and row-decode failure, and no SQLite text, row value or path in either CLI wrapper (section 6).
5. Extends the isolation invariant to both `cli.py` and `rungraph_cli.py`, checked without importing private modules, and keeps the route-name markers, including `sqlite` (section 7).

v2 withdraws three v1 claims: that the structural no-`scratch` check does not run (it does, at `tests/test_experimental_staged_reader.py:451-504`), that `sqlite` must leave `PRIVATE_ROUTE_MARKERS`, and that a cache-side digest can prove faithfulness. It also corrects the loader and wrapper anchors, the missing-destination test row, and adds the README and workspace-guide edits to section 8.

## 1. Problem and scope

The authority documents say JSON or the workspace document is the sole authority and that SQLite is a derived, disposable cache. The shipped CLI is broader than that statement. Four `runevidence` routes and three `rungraph` routes expose SQLite, and `db-import --force` can replace an existing JSON manifest or workspace document without checking that the cache came from the bytes it replaces.

The concrete gaps are visible in source:

- `db_import.import_sqlite` refuses an existing output without `--force` (`src/runevidence/db_import.py:48-49`), but with `--force` it reads the cache, builds a document, backs up the destination and replaces it (`src/runevidence/db_import.py:137-145`). It never reads or compares `meta.manifest_sha256`, which `db_export.export_sqlite` writes at export time (`src/runevidence/db_export.py:49-58`).
- `workspace_db.import_workspace` has the same shape: an existence check only (`src/runevidence/workspace_db.py:166-167`), then backup and replace (`src/runevidence/workspace_db.py:218-224`). It never compares `meta.workspace_sha256`, which `workspace_db.export_workspace` writes (`src/runevidence/workspace_db.py:36,63-66`).
- The text `"sqlite" not in text.lower()` in `tests/test_experimental_staged_reader.py:414-415` is false because `src/runevidence/cli.py` imports and exposes the four routes (`src/runevidence/cli.py:86-87,577-642,4141-4165`). That one assertion is masked because the test requests the `scratch` fixture (`tests/test_experimental_staged_reader.py:403`), and the R5 gate skips `scratch` tests in selected modules when the Windows evidence root is absent (`tests/conftest.py:39-58`). The separate route-set checks already run: `tests/test_experimental_staged_reader.py:451-504` and `tests/test_experimental_versioned_manifest.py:332-363`.

In scope: the inventory and its hazards, the bounded `db-import` rule (provenance, semantic equality, ordered final check, fixed texts), the export output-path refusal, the SQLite URI encoding, value-free metadata and row handling in both CLIs, the corrected isolation invariant, the documentation addendum and README edits, and the verification matrix. Out of scope: every other behavior change, including cache schema, export format and any content digest or signature.

## 2. Inventory of the public SQLite surface

All rows are source review at `acc58df`. "Modifies JSON or workspace document" means the route replaces the authoritative document, not a cache. No route supplies a common transaction across JSON and SQLite. Footnote 1 qualifies the two export rows.

| Public route and anchors | Reads | Writes | Modifies JSON or workspace document | Current guard |
| --- | --- | --- | --- | --- |
| `runevidence db-export` (`src/runevidence/cli.py:4141-4146`, handler `577-595`, `src/runevidence/db_export.py:36-147`) | The manifest through `_load_or_report` (`src/runevidence/cli.py:125-156,579`); its source bytes for the digest (`src/runevidence/db_export.py:49`) | A SQLite cache at `--output` | Footnote 1: normally no; `--output` can alias the input and is replaced with no backup | Destination exists and `--force` is absent: `ValueError` (`src/runevidence/db_export.py:38-39`). Sibling staging, fsync, `os.replace` (`src/runevidence/db_export.py:41-45,126-128`). No writer lock. Exit 2 on error. |
| `runevidence db-check` (`src/runevidence/cli.py:4148-4152`, handler `598-614`, `src/runevidence/db_export.py:150-268`) | The manifest and the cache, read-only (`src/runevidence/db_export.py:157`) | Nothing | No | Cache must be a file (`src/runevidence/db_export.py:153-155`); SQLite opened with `mode=ro` through an unescaped URI; exit 0 on match, 1 on drift, 2 on missing or unreadable. A missing `meta` table raises after the open. |
| `runevidence db-query` (`src/runevidence/cli.py:4154-4158`, handler `617-620`, `src/runevidence/db_export.py:271-301`) | The cache, read-only (`src/runevidence/db_export.py:283`) | Nothing | No | First token must be `SELECT` or `WITH` (`src/runevidence/db_export.py:273-277`); file check (`279-281`); row limit; exit 0 or 2. SQLite error text is currently interpolated (`290-292`) through an unescaped URI. |
| `runevidence db-import` (`src/runevidence/cli.py:4160-4165`, handler `623-642`, `src/runevidence/db_import.py:44-163`) | The cache, read-only (`src/runevidence/db_import.py:50`) | A JSON manifest at `--output` (`src/runevidence/db_import.py:137-145`) | Yes, it replaces an existing manifest | Cache must be a file (`46-47`); output exists and `--force` is absent: `ValueError` (`48-49`); `_writer_lock` around the call (`src/runevidence/cli.py:625`); meta format and `schema_version` (`src/runevidence/db_import.py:52-56`); backup, staging, fsync, replace (`139-145`). **No source-hash comparison and no content comparison.** Exit 2. |
| `rungraph db-export` (`src/runevidence/rungraph_cli.py:795-800`, handler `538-548`, `src/runevidence/workspace_db.py:24-87`) | The workspace document through `load_workspace` (`src/runevidence/rungraph_cli.py:540`); its bytes for the digest (`src/runevidence/workspace_db.py:36`) | A SQLite cache at `--output` | Footnote 1: normally no; `--output` can alias the document and is replaced with no backup | Destination exists and `--force` is absent: `ValueError` (`src/runevidence/workspace_db.py:26-27`). Sibling staging, fsync, `os.replace` (`29-33,70-72`). No workspace lock. Exit 2 through `_error` (`src/runevidence/rungraph_cli.py:49-59`). Does not catch `sqlite3.Error`. |
| `rungraph db-check` (`src/runevidence/rungraph_cli.py:802-806`, handler `551-561`, `src/runevidence/workspace_db.py:90-136`) | The workspace document and the cache, read-only (`src/runevidence/workspace_db.py:95`) | Nothing | No | Cache must be a file (`92-93`); `mode=ro` through an unescaped URI; exit 0 on match, 1 on drift, 2 on missing or unreadable. A missing `meta` table raises after the open. |
| `rungraph db-import` (`src/runevidence/rungraph_cli.py:808-813`, handler `564-577`, `src/runevidence/workspace_db.py:162-234`) | The cache, read-only (`src/runevidence/workspace_db.py:168`) | A workspace document at `--output` (`src/runevidence/workspace_db.py:217-224`) | Yes, it replaces an existing workspace document | Cache must be a file (`164-165`); output exists and `--force` is absent: `ValueError` (`166-167`); `workspace_lock(output.parent)` (`src/runevidence/rungraph_cli.py:566`); meta format (`src/runevidence/workspace_db.py:170-172`); backup, staging, fsync, replace (`218-224`). **No source-hash comparison and no content comparison.** Exit 2. |

Footnote 1: `--output` that resolves to the loaded manifest or workspace document is replaced by the cache with no backup, so the two export rows cannot read an unqualified "No". The fix is in scope and is specified in section 2.1.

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

1. **Export over its own input.** `export_sqlite` and `export_workspace` write `--output` with `os.replace` and no backup (`src/runevidence/db_export.py:128`, `src/runevidence/workspace_db.py:72`). With `--force`, `--output` naming the loaded manifest or workspace document destroys the authoritative bytes and leaves SQLite in their place. Fix, in the module so both CLIs inherit it: if `output.resolve()` equals the loaded document's `path.resolve()`, raise the fixed refusal in section 6 before the exists check, staging or replace. The check runs regardless of `--force`. "Any input document" is the one path each export loaded; member manifests are not read by the workspace export.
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
| `rungraph db-export` | Derived read-only cache builder | No | No, except the same aliasing hazard |
| `rungraph db-check` | Derived read-only comparator | No | No |
| `rungraph db-import` | SQLite-to-workspace-document writer | No. Same rule. | Yes, bounded by this design |

The derived routes are not authority inputs. `validate` must not read a cache to establish that JSON is valid, and a `db-check` pass must not be treated as establishing authority; neither happens today. `db-check` compares the cache to the manifest or workspace document, so a cache that happens to match a corrupt document is still not evidence that the document is correct.

`db-import` is the only SQLite-to-authority writer. The two `db-import` routes are the same class with different document kinds. No third writer is admitted.

## 4. Bounded `db-import` authority

The rule is:

1. A new destination path is permitted as today. There is nothing to compare, so no provenance or content check applies. The cache is a restore source only in the sense that it is untrusted input; the written document is authored from it, then becomes ordinary JSON subject to the normal loader and checks.
2. An existing destination is replaced only when two checks pass: the cache's recorded source hash equals the SHA-256 of the destination bytes, and the document rebuilt from the cache is semantically equal to the validated destination (section 4.2).
3. `--force` alone no longer authorizes replacement. It only permits the replacement path to be considered. Both checks still apply.
4. A cache that cannot prove its recorded hash is refused for an existing destination and remains usable only for a new path.

### 4.1 What the recorded hash does and does not prove

The recorded value is a claim stored inside the cache. The importer hashes the destination bytes and compares them with the stored claim; it does not and cannot check that the claim is true. The hash is satisfied by a cache whose `meta` matches the destination even when its rows were edited, which is why the hash alone cannot police content and why section 4.2 adds the content comparison.

What the check prevents: a cache exported from document A replacing document B, a stale cache displacing a document that has since changed, and an accidental overwrite of an existing path. What it does not prevent: a person who can write the cache authoring content by the same route as a person who can write the manifest. Setting the recorded hash to the destination hash, or editing rows while leaving `meta` and the destination untouched, defeats the hash alone. It is a stale/accidental-target check, never a forgery defense. `db-import` remains a bounded authoring path; no pass result may be described as restoring faithful bytes.

### 4.2 Semantic equality

For an existing destination, the importer also rebuilds the document from the cache, validates it, and compares its canonical serialization with the canonical serialization of the validated destination bytes. Manifest: `dump_manifest(...)` on both sides (`src/runevidence/manifest.py:494`). Workspace: `canonical_document(...)` on both sides (`src/runevidence/workspace.py:615`).

Consequences:

- Edited cache rows can no longer replace authority at all. Any content difference fails the comparison and refuses, so the "edit rows, keep `meta`, keep the destination" path is closed on an existing destination.
- A forced replace can only re-canonicalize a byte-identical document. The content is already the destination's content; only whitespace, key order or formatting can change, and only toward the canonical form.
- Import's own normalization is covered because both sides pass through the same canonical dump: `_drop_none` (`src/runevidence/db_import.py:17-18`), row ordering, and empty-versus-omitted nullable fields all normalize identically.
- A field the cache does not round-trip turns a forced replace into a refusal, not silent loss. The new-path import remains the way to author from a cache.

### 4.3 Integrity check: what exists and what cannot

A cheap content digest is possible: write a digest of the canonical row serialization at export time, recompute it from the serialized rows at import, and compare before writing. It detects accidental corruption, truncation, partial copies and casual edits that leave the digest stale. It cannot prove faithfulness: the digest sits in the same unauthenticated file and an editor recomputes it, and SQLite adds no page checksums by default. A keyed digest (HMAC or signature over the rows plus the source hash) is the only origin proof, and this project has no key material, trust root or rotation story; adding one is a new authority mechanism outside this bounded slice and the hold. No check stored in the cache can distinguish authored content from restored content, which is why no such check is proposed as a proof and none is adopted here. For an existing destination the semantic comparison already catches the failure a stale digest would indicate; for a new path nothing would help.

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
9. If `existed`: read the destination bytes (OSError is the fixed missing text), require the recorded hash (unverifiable or mismatch text), validate the destination (invalid-destination text), and compare canonical serializations (content text). Refuse before staging if any check fails.
10. Write the complete output to a sibling staging file and fsync it. Any OSError is the fixed write text.
11. If `existed`: create the backup from the current destination and read it back (failure is the fixed backup text), then read the destination again immediately before the replace and require byte equality with step 9's bytes. A read failure is the fixed missing text; any difference is the fixed changed text.
12. Publish. Existing destination: `os.replace(staging, output)`. New path: `os.link(staging, output)`, which fails atomically if the name appeared; `FileExistsError` is the fixed appeared text and any other OSError the fixed write text. A staging path is never blindly replaced onto a new destination.
13. `finally`: unlink staging. On any refusal after step 11, also unlink the backup created by this attempt, because no replacement happened and an orphan `.bak` would claim otherwise. On success the backup stays.

What is left racy, and is not claimed:

- The destination can change between step 11's re-read and step 12. Another writer can win that window.
- A destination that did not exist at entry can appear during step 10; the exclusive publish in step 12 refuses it, which closes that race on filesystems that support hard links.
- Symlinks and aliases are not resolved. The bytes read may belong to a different file than the named path that step 12 replaces. The step 9 or step 11 read of a replaced destination is not a containment check.
- There is no atomic compare-and-swap for an existing destination, no directory fsync, no crash-durability guarantee, and no proven ACL, owner or mode preservation. `os.replace` changes the inode. `workspace_lock` is a no-op on Windows (`src/runevidence/workspace.py:626-627`) and `_writer_lock` is POSIX-only (`src/runevidence/cli.py:221-273`).

The `.bak` behavior is kept, with limits:

- It is a byte copy of the destination as verified before replacement, not a database backup and not an automatic restore source.
- It uses exclusive creation and a `.bak`, `.bak.2`, ... generation suffix, so it refuses to overwrite an existing backup.
- It is written only when `existed`. A new-path import produces no backup.
- If the process stops after the backup and before the replace, a `.bak` can exist for an unchanged destination. If it stops after the replace, the prior bytes exist in the backup but directory durability and restoration are unproven.
- It does not preserve ACLs, owners, alternate streams or hardlink identity.

### 5.1 Kind, version and error mapping

Each importer knows its own format constant and the other one: manifest `runevidence-db-export-v1` (`src/runevidence/db_export.py:19`), workspace `rungraph-sqlite-export-v1` (`src/runevidence/workspace_db.py:14`). Each importer compares against both constants, imported from the modules that define them, so the known set is explicit rather than guessed. `meta.format` equal to the own value continues; equal to the other known value is the fixed wrong-kind text; anything else, including a missing row, is the fixed neither-kind text.

Precedence is fixed: format classification, then schema/version, then provenance, then content. A cache that is both the wrong kind and stale reports the wrong-kind text; a cache with both an unsupported schema and a stale hash reports the unsupported text.

Step 11 error mapping is exact and value-free: `OSError` from the re-read is the destination-missing text; byte inequality with step 9 is the destination-changed text; the semantic mismatch in step 9 is its own content text. No raw `OSError`, `sqlite3.Error`, row value or path escapes to a CLI wrapper.

## 6. Error contract

Every import, export and wrapper condition below exits 2, the existing invalid-input code. For the manifest importer, the message is the `error` value in the JSON envelope and the text after `ERROR: ` in text mode. For `rungraph`, it is `error.message` in the `rungraph-error` JSON envelope with code `workspace` (`src/runevidence/rungraph_cli.py:49-59`). No path, hash, schema value, row value, type name or exception text is interpolated in these rows. Existing wrappers still add their fixed framing: the manifest text route adds `Nothing was written.`.

| Condition | Manifest importer text | Workspace importer text |
| --- | --- | --- |
| Cache metadata or rows unreadable (missing table, invalid UTF-8, decode or JSON failure, driver error) | `db-import: cache could not be read.` | `db-import: cache could not be read.` |
| Rebuilt document fails validation | `db-import: cache content is not a valid manifest.` | `db-import: cache content is not a valid workspace document.` |
| `meta.format` is the other known kind | `db-import: cache is a workspace export, not a manifest export.` | `db-import: cache is a manifest export, not a workspace export.` |
| `meta.format` is neither known kind, or missing | `db-import: cache is neither a manifest export nor a workspace export.` | `db-import: cache is neither a manifest export nor a workspace export.` |
| Unsupported cache schema or version | `db-import: cache schema version is not supported.` | `db-import: cache version is not supported.` |
| Cache has no usable recorded hash (stale, missing or malformed) | `db-import: cache has no verifiable source hash; refusing to replace an existing destination.` | `db-import: cache has no verifiable workspace hash; refusing to replace an existing workspace document.` |
| Destination missing or unreadable at step 9 or the step 11 re-read | `db-import: destination is missing or unreadable.` | `db-import: destination is missing or unreadable.` |
| Recorded hash differs from the destination bytes | `db-import: cache does not match the destination.` | `db-import: cache does not match the destination.` |
| Destination bytes are not a valid document | `db-import: destination is not a valid manifest.` | `db-import: destination is not a valid workspace document.` |
| Cache content differs from the destination document | `db-import: cache content does not match the destination document.` | `db-import: cache content does not match the destination document.` |
| Destination changed between the backup and the re-read | `db-import: destination changed before replacement; nothing was replaced.` | `db-import: destination changed before replacement; nothing was replaced.` |
| Destination appeared during a new-path import | `db-import: destination appeared after the import started; nothing was written.` | `db-import: destination appeared after the import started; nothing was written.` |
| Backup creation or readback failed | `db-import: could not create or verify the backup; nothing was replaced.` | `db-import: could not create or verify the backup; nothing was replaced.` |
| Staging write, publish or replace failed | `db-import: could not write the destination.` | `db-import: could not write the destination.` |

Export and wrapper conditions, same exit code:

| Condition | Fixed text |
| --- | --- |
| `runevidence db-export` output resolves to the loaded manifest | `db-export: refusing to write the cache over the input manifest.` |
| `rungraph db-export` output resolves to the loaded workspace document | `db-export: refusing to write the cache over the input workspace document.` |
| `sqlite3.Error` from either export handler (`runevidence` catches it today, `rungraph` does not) | `db-export: the cache could not be written.` |
| `sqlite3.Error` or `OSError` backstop in either import handler | `db-import: cache could not be read.` |
| `KeyError` backstop in either import handler | `db-import: cache is missing required data.` |

`db-check` changes in the modules, not the routes: the `meta` query is wrapped, and a missing or undecodable `meta` is reported as a `meta` mismatch with exit 1 instead of raising (`src/runevidence/db_export.py:171-176`, `src/runevidence/workspace_db.py:101-103`). Both check handlers also gain a fixed, value-free 2 backstop for `sqlite3.Error` and `OSError`. `db-query` stops interpolating SQLite text (`src/runevidence/db_export.py:290-292`) and returns the fixed marker `database-unreadable`, already used for an unopenable cache; SQL diagnostic wording is the cost, because a SQLite error can embed a decoded row value.

The no-force refusal with its path (`src/runevidence/db_import.py:48-49`, `src/runevidence/workspace_db.py:166-167`) and structural SQLite failures outside these rows keep their current handling and are not part of this table. The schema, version and wrong-kind checks apply to new and existing destinations alike; the workspace `version` check is new.

## 7. Corrected R7 isolation invariant

The invariant is structural and lexical together:

1. The `runevidence` public route set is exactly the reviewed tuple `ROUTES` in `tests/test_experimental_cli_parser_contract.py:240-245`; the new test imports that tuple from the module rather than adding a second literal. The `rungraph` set is exactly the 18 reviewed names, which have no existing tuple and gain one: `discover init validate graph report db-export db-check db-import runs impact compare matrix stats leaderboard patch member claim relationship` (`src/runevidence/rungraph_cli.py:751-917`).
2. No route name starts with `_`.
3. No route name contains `experimental`, `sqlite`, `stage`, `shadow` or `witness`. No public route name contains `sqlite`; the seven shipped routes are `db-*`, so the marker is true and stays in all three copies: `tests/test_experimental_versioned_manifest.py:361-363`, `tests/test_experimental_staged_reader.py:495-504`, `tests/test_experimental_cli_parser_contract.py:272`. v1's proposal to remove it is withdrawn.
4. Neither public CLI imports a private, experimental or staging module. `src/runevidence/cli.py:86-87` imports the public `db_export` and `db_import`; `src/runevidence/rungraph_cli.py:37` imports the public `workspace_db`. Those are allowed.
5. The private modules remain unreferenced outside their approved private consumer (`tests/test_experimental_staged_reader.py:465-483`).

What is actually missing today, corrected from v1:

- The route-set checks already run without `scratch` and pass: `tests/test_experimental_staged_reader.py:451-504` and `tests/test_experimental_versioned_manifest.py:332-363`. v1's "the corrected assertion does not run" is wrong for the structural part.
- The only masked assertion is the file-text check at `tests/test_experimental_staged_reader.py:414-415`, inside `test_public_cli_stays_json_only_and_refuses_stage_paths`, which requests `scratch`. It conflates the source text with route names and is false. Remove the assertion at `:415` and the now-unused `text = ...` line at `:414`; keep the stage-path refusals. Rename the test to `test_cli_refuses_stage_paths_and_has_no_private_imports`, because "json only" is no longer honest now that the public SQLite routes exist.
- The genuinely new work is a fixture-free test module, `tests/test_public_surface_boundary.py`, with no `scratch`, no filesystem fixture and no module-level `pytestmark`, and not added to `R5_EVIDENCE_MODULES` (`tests/conftest.py:39-46`). It asserts the `rungraph` tuple, the marker rule for both parsers, and the private-import invariant for both CLI sources.

The source inspection is deliberately two-layered and never imports a private module:

- Read `src/runevidence/cli.py` and `src/runevidence/rungraph_cli.py` as text and assert `_experimental` is absent. This catches an `importlib.import_module("...")` string that an AST import check would miss.
- `ast.parse` both files and assert no imported module name starts with `_` and none names a staged reader, stage or facade. This catches structured imports the text scan could miss through aliasing.

Existing pins move:

- Editing `tests/test_experimental_staged_reader.py` changes `READER_HASH` (`tests/test_experimental_cli_parser_contract.py:238`). Add the old digest to `HISTORICAL_READER_HASHES` and set the new one. `PRIVATE_ROUTE_MARKERS` (`:272`) is unchanged.
- Changing the `sqlite3.Error` handling in `src/runevidence/cli.py` changes `CLI_HASH` (`tests/test_experimental_cli_parser_contract.py:230-234`). Recompute the LF/CRLF pair and move the current pair to `HISTORICAL_40_ROUTE_CLI_HASH`. `rungraph_cli.py` has no byte pin.

## 8. Documentation addendum

Append one dated section to `docs/sqlite-authority-boundary-and-cutover-rfc.md`. Do not edit its status line (`:3`), its existing tables, its non-atomic boundaries (`:33-37`) or its evidence-preservation clauses. The file begins with a UTF-8 byte-order mark (`ef bb bf`); append with `open("a", encoding="utf-8", newline="\n")` or in binary so the mark stays at offset 0, and verify with `head -c 3`. The addendum must state:

- The seven public routes and the classification from section 3, with the source anchors.
- That JSON or the workspace document remains the sole authority, and that the derived routes are not authority inputs.
- The bounded `db-import` rule, including semantic equality, and that the recorded hash is a stale/accidental-target check, never a forgery defense and never a restore proof.
- The export output-path refusal and the URI encoding, as protections against writing or reading the wrong file.
- That the S3P3P7 persistence safety hold remains in force, that no evidence-preservation clause is superseded, and that this addendum is not a replacement hold.
- That no migration, cutover, dual-write, public activation of private modules or new writer is authorized.

Two public documents describe `--force` in a way that becomes wrong and change with the implementation:

- `README.md:387` and `README.md:434`: state that a replaced output must be byte-identical to the exported document and content-equal to the cache, otherwise the import refuses with the fixed text and writes nothing. Keep the `.bak` sentence.
- `docs/rungraph-workspace.md:128-134`: the `db-export` and `db-import` bullets say `--force` replaces an existing file. Add the refusal condition and the export input-path refusal.

No other documentation file needs to change for this reconciliation. The addendum is append-only, matching the existing dated notes at `docs/sqlite-authority-boundary-and-cutover-rfc.md:85-100`.

## 9. Verification plan

The tests are source-level and functional. They do not execute the private staged reader, the private stage, the facade or any `_experimental_*` module.

| Case | Setup | Expected |
| --- | --- | --- |
| New-path manifest import | Export an example manifest to a cache; choose an absent target | Exit 0; target exists; no `.bak`; result counts match; the write is an authored document, not a restore |
| Matching-hash manifest overwrite | Copy the exported source manifest bytes to the target; run `db-import --force` | Exit 0; target is the canonical import; `.bak` equals the copied bytes |
| Edited-row refusal | Copy the source manifest to the target; edit a row in the cache and set `meta.manifest_sha256` to the target hash; run `--force` | Exit 2; exact content text; target bytes unchanged; no new `.bak` |
| Stale-hash refusal | Export; change a byte in the target; run `--force` | Exit 2; exact mismatch text; target bytes unchanged; no new `.bak` |
| Unverifiable hash | Export; delete or malform `meta.manifest_sha256`; run `--force` | Exit 2; exact unverifiable text; target bytes unchanged |
| Unsupported schema on a new path | Export; set `meta.schema_version` to an unsupported value; import to an absent target | Exit 2; exact unsupported text; no output written |
| Malformed metadata | Export; write invalid UTF-8 into a `meta` value; import | Exit 2; exact unreadable text; no traceback; no row value or path in the output |
| Malformed rows | Export; write invalid UTF-8 or bad JSON into a row; import | Exit 2; exact unreadable text; no traceback |
| Missing `meta` table | Drop `meta`; run `db-import`, then `db-check` | Import exit 2 with the unreadable text; check exit 1 with a `meta` drift entry and no traceback |
| Destination missing at the re-read | Unit call with a destination that disappears after the entry observation | Unit raises `ValueError` with the exact missing text; a separate CLI test asserts exit 2 |
| Destination changed during backup | Inject a write between backup readback and the final re-read | Exit 2; exact changed text; target unchanged; staging and this attempt's `.bak` removed |
| Backup readback failure | Make the backup unreadable or truncated | Exit 2; exact backup text; target unchanged; no orphan staging |
| New-path appearance | Create the target after the entry observation | Exit 2; exact appeared text; the appearing bytes are not replaced |
| Export over its input | `runevidence db-export examples/generic-experiment --output <its manifest> --force`; same for the workspace document | Exit 2; exact refusal text; input bytes unchanged |
| URI metacharacters | Copy a cache to `a#b.sqlite` and `a?b.sqlite`; run `db-check`, `db-query`, `db-import` | Same results as the plain name; a decoy file `a` is not opened or created |
| `db-query` decode failure | Cache whose selected row is invalid UTF-8 | Exit 2; `error` is `database-unreadable`; no row value or SQLite text |
| Corrected isolation | Run `tests/test_public_surface_boundary.py` on Linux without the R5 variables | Collected, not skipped, passing; exact route sets; no private import |

Unit tests call `import_sqlite` and `import_workspace` directly so the guard is exercised without the CLI; the missing-destination row asserts `ValueError` with the exact text at that level, and exit 2 only at the CLI. CLI tests call `runevidence.cli.main` and `runevidence.rungraph_cli.main` with `tmp_path` and assert the exact JSON `error` value and exit code. Text-mode assertions compare the whole fixed line, not a substring, to catch accidental interpolation.

Existing tests that must change:

- `tests/test_db_import.py:66-79` (`test_db_import_force_keeps_the_replaced_output_bytes`). The first import writes canonical bytes that are not guaranteed to equal the exported source, so a second `--force` over that target may no longer match the source hash. Rebuild the target as a byte-identical copy of the exported source before the forced import, and add the stale-refusal case separately.
- `tests/test_db_import.py:45-63` (`test_db_import_reports_missing_meta_without_a_traceback`). It deletes `schema_version` and asserts the literal `schema_version` appears. Assert the new fixed unsupported text instead.
- `tests/test_workspace_db.py:71-80` (`test_workspace_db_import_force_keeps_the_replaced_output_bytes`). The same canonical-output caveat applies. Force over a byte-identical copy of the workspace document, or expect refusal and add a separate matching case.
- `tests/test_experimental_staged_reader.py:403-416`. Remove the false file-text line, keep the stage-path refusals, rename the test. This changes `READER_HASH`.
- `tests/test_experimental_cli_parser_contract.py:238` and `:230-234`. Refresh `READER_HASH` and `CLI_HASH`; keep `PRIVATE_ROUTE_MARKERS` as it is.

Tests expected to pass unchanged:

- `tests/test_db_export.py`, `tests/test_db_check.py` and `tests/test_db_query.py` do not replace a manifest; the URI change is transparent to plain names.
- `tests/test_workspace_db.py:49-57` and `:60-68` use a new target or a corrupt cache and are unaffected.
- `tests/test_db_roundtrip_examples.py:30-40` imports to a new path. `tests/test_db_roundtrip_examples.py:43-56` overwrites the copied workspace document whose bytes are the export source, so it is already a matching-hash, matching-content case.
- `tests/test_docs_contract.py` only requires that public routes and flags remain named in the README and workspace guide; the edits keep both.

Suggested commands, once the implementation and its pin refresh exist:

```text
pytest -q tests/test_db_import.py tests/test_workspace_db.py tests/test_db_roundtrip_examples.py
pytest -q tests/test_db_export.py tests/test_db_check.py tests/test_db_query.py
pytest -q tests/test_public_surface_boundary.py
pytest -q tests/test_experimental_staged_reader.py -k reader_is_private
pytest -q tests/test_experimental_cli_parser_contract.py
```

The isolation test must be collected without `R5_EVIDENCE_ROOT` and `LOCALAPPDATA`. A skip is a failure for this gate.

## 10. Risks and non-goals

Risks and limits:

- Cache-only control. A person who can write the cache can author content through a new-path import, and can defeat the hash on an existing destination by copying the destination hash. The semantic comparison is what stops edited rows from changing an existing destination; it cannot stop a new-path write, which is authoring by definition.
- TOCTOU between the step 11 re-read and `os.replace`/`os.link`. The window is not closed for an existing destination.
- A new-path import on a filesystem without hard links is refused by the exclusive publish rather than falling back to a blind replace.
- Symlink and alias retargeting. The compared bytes and the replaced path may diverge. URI encoding closes reinterpretation, not aliasing.
- Backup restoration is manual and unproven. The `.bak` is not directory-durable and does not preserve ACLs, owners, alternate streams or hardlinks.
- Workspace members and artifacts are outside the hash and outside the semantic comparison. A workspace document can be byte- and content-identical while a member manifest or an artifact has changed.
- Windows behavior. `workspace_lock` is a no-op there and `_writer_lock` is POSIX-only, so the guard does not add serialization on Windows. `os.link`, `os.replace` durability and ACL behavior are unproven.
- Performance. An existing destination is read three times while replacing (entry, backup, final re-read) and hashed once. This is linear in the destination size.
- The guard does not establish authority, validity or faithful restoration of any document.

Non-goals:

- No migration, cutover, dual-write, shadow promotion or authority switch.
- No public activation of `_experimental_staged_reader`, `_experimental_versioned_manifest`, `_experimental_staged_validation` or any private stage or facade.
- No new route, flag, writer, restore command, automatic reconciliation, content digest or signature.
- No change to the cache schema, export format, meta rows, `db-export` output shape, or the manifest or workspace format.
- No change to `validate`, `inspect`, adapters, artifacts, or the manifest or workspace loader.
- No change to the private staged reader, stage or facade, and no change to the P7 hold.
- No claim of atomic compare-and-swap for an existing destination, crash durability, directory durability, hostile concurrency safety, ACL preservation or Windows parity.
- No replacement hold and no weakening of any evidence-preservation clause.
- No change to error text outside section 6.

## 11. Admission

Decision requested on exactly two changes:

1. **Bounded db surface.** Accept, as one admission, the rule that a new path is authored from the cache and an existing destination is replaced only when the recorded source hash matches the destination bytes and the rebuilt document is semantically equal to the validated destination; the ordered sequence in section 5; the fixed, value-free texts in section 6 (including the schema, version and wrong-kind refusals that now also apply to new-path imports, the new workspace version check, and the export output-path and URI fixes); and the documentation addendum and README/workspace-guide edits in section 8. The alternatives are to reject it, or to accept it with a named narrower scope such as the manifest importer only. Nothing here adopts "only the provenance guard".
2. **Corrected isolation invariant.** Accept the structural invariant in section 7: the existing no-`scratch` route checks stay, the `sqlite` route marker and the `_experimental` source assertion stay, the new fixture-free test asserts the `rungraph` tuple and the two-CLI private-import invariant by text and AST inspection without importing private modules, and the `READER_HASH` and `CLI_HASH` pins are refreshed with the old values kept as historical. The alternative is to defer the isolation correction while keeping the one false assertion quarantined by the skip.

No other behavior change is requested. Acceptance of item 1 does not authorize a cutover, a migration, a dual-write, a public private-module route or a new writer. Acceptance of item 2 does not change production bytes. The P7 hold remains in force either way.
