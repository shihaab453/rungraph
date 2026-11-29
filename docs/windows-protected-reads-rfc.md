# Windows protected reads for the optional adapters (RFC)

**Status: PROPOSED. No code, test, schema or public-route change is part of this document.**

- Date: 2026-11-29
- Base evidence: `28ad5471b999ff356a1a3c1812bb03814b85d055`
- Scope: the protected read used by the Sacred, Keras, Lightning and W&B adapters, and every
  existing caller of `checks/files._open_protected`. JSON manifests remain the authority.
- Labels: **Fact** means read at the cited anchor; **Inference** means a design judgment.

## 0. Decision in one paragraph

Add a Windows-native protected reader inside `src/runevidence/checks/files.py`, selected by a
new per-root predicate, while leaving `_DIR_FD` and the path fallback in place. It opens the
root with `CreateFileW`, verifies a real directory, then opens every component with
`NtCreateFile` relative to the verified parent (`FILE_OPEN_REPARSE_POINT`, `FILE_DIRECTORY_FILE`
or `FILE_NON_DIRECTORY_FILE`, read/write sharing, no delete sharing). A reparse parent refuses
as `symlinked-parent`; a leaf link follows the alias policy. Identity is `FILE_ID_INFO`, before
and after. A spelling precheck refuses device names, alternate data streams, trailing dot or
space, and drive-relative spellings. Only fixed local NTFS is admitted. The four adapter gates
use "protected reads are available for this root", so they succeed on supported roots and still
refuse elsewhere. POSIX stays as is.

## 1. Problem and scope

**Fact.** `_DIR_FD` is computed once from `os.open`, `os.stat` and `os.readlink` membership in
`os.supports_dir_fd` (`src/runevidence/checks/files.py:317-328`). On Windows it is false, so
`_open_protected` takes the path fallback (`src/runevidence/checks/files.py:607-609`). That
fallback opens the final component with `O_NOFOLLOW|O_NONBLOCK` and checks identity before and
after, but its docstring says "a parent swap is not detectable without a descriptor walk"
(`:566-571`). The design comment says the boundary is the descriptor walk, never a `resolve()`
or path-prefix check (`:282-288`).

**Fact.** The four adapters refuse before extraction when `_DIR_FD` is false: Sacred
(`packages/runevidence-sacred/src/runevidence_sacred/adapter.py:83-87`), Keras
(`packages/runevidence-keras/src/runevidence_keras/adapter.py:54-58`), Lightning
(`packages/runevidence-lightning/src/runevidence_lightning/adapter.py:61-65`) and W&B
(`packages/runevidence-wandb/src/runevidence_wandb/adapter.py:83-87`).

**Fact.** TensorBoard, core checks, workspace manifest reads and locator rehash already call
`_read_snapshot_parts`, so on Windows they already use the weaker fallback
(`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:822`,
`src/runevidence/workspace.py:295-299`, `src/runevidence/edit.py:853-858`). MLflow and the
summary refresh call `summaries.read_bounded`, which has its own `_read_direct` fallback
(`src/runevidence/summaries.py:147`, `181-234`, `src/runevidence/edit.py:395`).

**Inference.** The four adapters refuse because they promise a stronger boundary than the
fallback, while the reader they call would silently use that fallback. The bounded fix is a
native branch in the shared reader, not a weaker adapter promise. Out of scope: MLflow and
`summaries.read_bounded`; directory artifacts; the legacy streaming hash; any new CLI surface.

## 2. Current behavior inventory

**Fact.** The snapshot reader compares the pre-read identity to `fstat`, reads to EOF, then
compares the post-read name stat (`src/runevidence/checks/files.py:1496-1547`). The TensorBoard
branch adds `fstat`-sized allocation and a shrink/grow classification (`:1550-1622`); the scan
reader charges bytes against a budget and also checks the post-read identity (`:1625-1707`).

**Fact.** `_post_read_stat` re-stats the leaf name relative to the held parent and returns
`None` when there is no parent, which is exactly the path fallback
(`src/runevidence/checks/files.py:671-674`, `1651-1652`). `_identity` is `(st_dev, st_ino)`
(`:667-668`).

**Fact.** The states are `ok`, `over-cap`, `missing`, `unreadable`, `changed`,
`symlinked-parent`, `refused-path`, `refused-alias` and `escapes-root`
(`src/runevidence/checks/files.py:1456-1459`). Fixed finding texts live in `_targeted_failure`
(`:1130-1262`); a `refused-path` is `locator-unreadable`, never a race.

**Fact.** The spelling gate is `_parts_for`: `..`, `.`, empty components, leading separators
and NUL are refused (`src/runevidence/checks/files.py:397-416`). `_targeted_parts` separates a
bad shape from a containment refusal (`:419-430`); `_shape_problem` names only `dotdot` and
`empty` (`:433-446`). Absoluteness follows the host (`:812-820`); the Windows-shaped diagnostic
is legacy-only (`:823-838`, `935-942`).

**Fact.** The Windows directory scanner already proves the native pattern: `NtCreateFile` with
`RootDirectory`, `FILE_OPEN_REPARSE_POINT`, read/write sharing and no delete sharing
(`src/runevidence/directory_scanner.py:1-20`, `1520-1540`), restricted to a fixed local drive
whose volume name is `NTFS` (`:1590-1615`). Its identity is the 64-bit
`GetFileInformationByHandle` pair, not `FILE_ID_INFO` (`:1439-1444`, `1656-1668`).

**Inference.** The scanner is a working proof of the primitives, but it is internal and
development-only (`src/runevidence/directory_scanner.py:1-4`). The new reader should copy the
small primitive set rather than import that module, so a production check does not depend on a
development-only scanner policy.

## 3. Mechanism

The native branch is entered only when `_DIR_FD` is false and the new Windows predicate is true.
The selection point stays in `_open_protected`:

```
if not _DIR_FD:
    if _win_protected(root):
        return _open_protected_win(root, parts, depth)
    return _open_protected_path(root, parts, depth)
<existing POSIX walk, unchanged>
```

**Fact.** The POSIX walk opens the root with `O_NOFOLLOW|O_DIRECTORY`, then each parent relative
to its verified parent, holding only the immediate parent for the leaf
(`src/runevidence/checks/files.py:613-657`). The Windows walk mirrors that: the root and each
intermediate handle close as soon as the next component is open. The held parent blocks a
leaf-name replacement; an ancestor rename cannot redirect an open child handle.

Mechanism table:

| Property | POSIX `_open_protected` | Path fallback | Native Windows |
| --- | --- | --- | --- |
| Anchor | root `dir_fd`, then `openat` per parent | full `root.joinpath(*parts)` name at each step | root `HANDLE`, then `NtCreateFile(RootDirectory=parent)` |
| Parent swap proof | next `O_NOFOLLOW` open fails | none; a check and the open are separate | next relative open is against the verified parent; a reparse parent is refused |
| Leaf link | `O_NOFOLLOW`, `readlinkat`, `_resolve_alias` | `lstat`, `readlink`, `_resolve_alias`, recurse | `FILE_OPEN_REPARSE_POINT`, `FSCTL_GET_REPARSE_POINT`, alias policy, recurse |
| Pre-read identity | name `lstat` then `fstat(fd)` | name `lstat` | `FILE_ID_INFO` on the opened leaf handle |
| Post-read identity | name `stat` relative to held parent | none | fresh `FILE_ID_INFO` through the held parent |
| Read loop | `os.read(fd)` | `os.read(fd)` | CRT fd from `msvcrt.open_osfhandle`, then `os.read(fd)` |
| Usable on | POSIX with `dir_fd` | every other host | fixed local NTFS on Windows |

Step detail:

1. `CreateFileW(root, GENERIC_READ, FILE_SHARE_READ|FILE_SHARE_WRITE, OPEN_EXISTING,
   FILE_FLAG_BACKUP_SEMANTICS|FILE_FLAG_OPEN_REPARSE_POINT)`, then `FileBasicInfo` and
   `FILE_ID_INFO`. Require `FILE_ATTRIBUTE_DIRECTORY`, no reparse, recall-on-data-access or
   offline attribute.
2. Open each parent with `NtCreateFile` (`FILE_READ_DATA|FILE_TRAVERSE|FILE_READ_ATTRIBUTES|
   SYNCHRONIZE`, `FILE_DIRECTORY_FILE|FILE_OPEN_REPARSE_POINT|FILE_SYNCHRONOUS_IO_NONALERT`,
   share `READ|WRITE`, no delete). A directory reparse point is `symlinked-parent`; any other
   non-directory result is `changed`. The leaf uses `FILE_NON_DIRECTORY_FILE|FILE_SEQUENTIAL_ONLY`;
   a reparse attribute is a link candidate, and any non-disk or non-regular result is `changed`.
3. Wrap the leaf `HANDLE` with `msvcrt.open_osfhandle(handle, os.O_RDONLY|os.O_BINARY)`. The CRT
   fd becomes `_Protected.fd`, so `os.fstat`, `os.read` and `stat.S_ISREG` stay unchanged.
   `O_BINARY` preserves the reason it is set on the POSIX leaf flags
   (`src/runevidence/checks/files.py:297-306`).
4. Capture `FILE_ID_INFO` on the handle and `os.fstat(fd)` for mode and size; a mismatch is
   `changed`. Read through the existing loop, then re-open the leaf through the held parent with
   `FILE_READ_ATTRIBUTES|SYNCHRONIZE|FILE_OPEN_REPARSE_POINT` and compare the 128-bit id. A leaf
   reparse target is read with `FSCTL_GET_REPARSE_POINT`; backslashes and an NT `\??\` prefix are
   normalized before the alias policy, because `_resolve_alias` splits on `/` only
   (`src/runevidence/checks/files.py:508-563`).
5. Close the CRT fd with `os.close`, directory handles with `CloseHandle`, and never close the
   leaf handle twice.

**Inference.** Wrapping the leaf as a CRT fd avoids rewriting the four read loops and the
`fstat` sizing rules; the new code is the walk and the identity query, not a parallel reader.

## 4. Identity and state mapping

`FILE_ID_INFO` is a 16-byte `FileId.Identifier` plus a 64-bit `VolumeSerialNumber`, represented
as `(int(volume_serial), int.from_bytes(identifier, "little"))`. It is not the `(st_dev, st_ino)`
pair `_identity` returns on POSIX (`src/runevidence/checks/files.py:667-668`), so `_Protected`
gains a `backend` tag and an `identity` field, and comparisons route through three helpers:

`_pre_identity(opened)` is POSIX `_identity(opened.before)` or the stored Windows pair;
`_current_identity(opened, current)` is POSIX `_identity(current)` or `FILE_ID_INFO` from the
CRT fd's handle; `_post_read_identity(opened)` is POSIX `_identity(_post_read_stat(opened))`,
the fresh Windows name query, or `None` on the path fallback.

**Fact.** The call sites compare `_identity(current) != _identity(opened.before)` and
`_identity(after) != _identity(opened.before)` (`src/runevidence/checks/files.py:1507-1508`,
`1533-1537`, `1668-1669`, `1694-1701`, `690-708`). The helpers preserve the POSIX values and the
fallback's `None` behavior.

State mapping:

| Event | Native result | Existing state | Public outcome |
| --- | --- | --- | --- |
| Root not found or denied | not-found / denied | `missing` / `unreadable` | `missing-file` / `locator-unreadable`, exit 1 |
| Root is a reparse point or not a directory | reparse / no directory attribute | `symlinked-parent` / `changed` | `artifact-changed`, exit 1 |
| Parent not found or denied | not-found / denied / in use | `missing` / `unreadable` | `missing-file` / `locator-unreadable`, exit 1 |
| Parent is a directory reparse point or not a directory | reparse / no directory attribute | `symlinked-parent` / `changed` | `artifact-changed`, exit 1 |
| Leaf missing or not a regular disk file | not-found / wrong type | `missing` / `changed` | `missing-file` / `artifact-changed`, exit 1 |
| Leaf is a link | reparse attribute | alias resolution | `refused-alias`, `escapes-root`, or recurse |
| Pre-read or post-read id differs, or leaf gone | two ids / not-found | `changed` | `artifact-changed`, exit 1 |
| Post-read other failure | denied / sharing violation | `unreadable` | `locator-unreadable`, exit 1 |
| Bytes over cap | read total | `over-cap` | existing over-cap handling |
| Spelling refused | precheck | `refused-path` | `locator-unreadable`, exit 1 |

**Inference.** The post-read re-open is not redundant even with no delete sharing: another
process may have opened the leaf with delete sharing first, leaving a delete pending, and the
re-open is the check that turns that into `changed`. It is also the exact structural analogue of
the POSIX name stat.

## 5. Spelling and refusals

On Windows only, before any open, each final component is checked. The guard is `os.name ==
"nt"`, so POSIX names containing `:`, a trailing dot or a device name are untouched. The
existing `_parts_for` rules run first (`src/runevidence/checks/files.py:397-416`). For targeted
artifacts the check sits at the top of `_prepare_target`, before its `_stat_path`, so a device
name gets the fixed refusal rather than a stat-derived `missing` or `not-a-file`.

Refused on Windows, with a fixed value-free `refused-path` text, no new finding code and no new
exit code:

| Spelling | Why | Result |
| --- | --- | --- |
| any component containing `:` or NUL | alternate data stream (`file:stream`), drive prefix; NUL cannot be opened | `refused-path` |
| `CON`, `PRN`, `AUX`, `NUL`, `COM1`-`COM9`, `LPT1`-`LPT9`, `CONIN$`, `CONOUT$`, `CLOCK$`, case-insensitive, stem before the first dot | Win32 opens a device, not a file | `refused-path` |
| component ending in `.` or ` ` | Win32 strips the suffix and opens a different name | `refused-path` |
| `C:x`, `C:/x`, `\\\\server\\share\\x` | drive-relative; drive-absolute or UNC outside the root | `refused-path` (drive-relative) or `escapes-root` (outside) |
| `\\?\C:\...`, `\??\C:\...`, `\x` | extended, NT or rooted spelling; cannot be verified relative to the root | `refused-path`, `escapes-root` or `missing` |

Not refused, deliberately: an in-root absolute spelling such as `C:/work/run/x.jsonl` keeps the
legacy `absolute-path` warning and containment branch (`src/runevidence/checks/files.py:944-1004`),
because the precheck sees the reduced components. A hard link is not a reparse point and opens
normally, the same as POSIX: the folder boundary is a name boundary, not an inode boundary. A
short 8.3 name is a name in the same directory, not an escape.

`_shape_problem` gains a third value, `windows`, so `_targeted_failure` selects this text
without guessing; POSIX never produces it.

New fixed text, reachable only on Windows:

> artifact path uses a device name, alternate data stream, trailing dot or space, or drive
> spelling that cannot be opened safely; write the plain relative file path

Hint: Windows treats names such as `NUL` or `file:stream` as devices or streams, and strips a
trailing dot or space. Use the exact on-disk relative name.

**Inference.** A single text for all Windows spelling refusals is preferable to five texts: the
action is identical, the text stays value-free, and it reuses `refused-path` and
`locator-unreadable` rather than adding a finding code.

## 6. Volume support and capability

The capability is a predicate, not a constant, because support depends on the root's volume. The
new name is `_win_protected(root)`; a module-level `_WIN_PROTECTED` boolean could not express
"Windows against a supported volume" when one process reads two volumes.

```
_WIN_PLATFORM = os.name == "nt"

def _win_protected(root: Path) -> bool:
    if not _WIN_PLATFORM:
        return False
    try:
        absolute = abspath(root); drive = splitdrive(absolute)[0]
        h = CreateFileW(absolute, backup_semantics | open_reparse_point)
        require(directory and not reparse and not cloud and not offline)
        require(GetDriveTypeW(drive + "\\") == DRIVE_FIXED)
        require(GetVolumeInformationByHandleW(h) == "NTFS")
        return True
    except OSError:
        return False

def _protected_reads_available(root: Path) -> bool:
    return _DIR_FD or _win_protected(root)
```

`_open_protected` selects the native branch with `_win_protected(root)`; cache that boolean per
absolute root for one check pass so a 1,000-artifact folder does not re-probe the volume 1,000
times. Each adapter gate calls `_protected_reads_available(root)` once before extraction; tests
may monkeypatch `_win_protected` to force the fallback or the refusal.

Volume table:

| Root | `GetDriveTypeW` / FS | `_win_protected` | Adapter |
| --- | --- | --- | --- |
| fixed local NTFS, ordinary directory | `DRIVE_FIXED` / `NTFS` | true | native reader |
| fixed local NTFS, reparse or cloud root | reparse / recall / offline | false (root refused) | volume refusal text |
| ReFS, FAT, exFAT | `DRIVE_FIXED` / not `NTFS` | false | volume refusal text |
| removable or mapped network drive | `DRIVE_REMOVABLE` / `DRIVE_REMOTE` | false | volume refusal text |
| UNC root or no drive letter | not a fixed local drive | false | volume refusal text |
| Windows without the NT API | probe fails | false | volume refusal text |
| POSIX with `dir_fd` | not evaluated | false | existing POSIX path |

The reader also refuses a cloud placeholder leaf at open time: a cloud-family reparse tag
(`IO_REPARSE_TAG_CLOUD`, the numbered variants, `IO_REPARSE_TAG_ONEDRIVE`) is not a symlink or
junction and is not followed. It maps to `unreadable` with the existing fixed text. Root-level
cloud detection is best effort; the per-leaf refusal is the actual boundary.

## 7. Adapter integration and compatibility

Each of the four gates becomes:

```
if not check_files._protected_reads_available(root):
    raise AdapterError(<existing text on a non-Windows host, or the volume text on Windows>)
```

No other adapter behavior changes. The existing read calls, caps, run layout, manifest shapes and
exit code 2 for an adapter refusal stay exactly as they are.

Refusal texts: on a non-Windows host without `dir_fd`, each adapter keeps its existing string
verbatim (Sacred `:85-86`, Keras `:56-57`, Lightning `:63-64`, W&B `:85-86`), which is true
there. On Windows with an unsupported volume or root, one shared fixed sentence is used, with
the adapter name as the only variable: "the NAME adapter needs protected reads that this Windows
host cannot provide for this folder; use --adapter generic. Nothing was written."

**Inference.** Keeping the POSIX-worded string on Windows would be false. The new sentence is
the one distinct volume-type refusal this design needs; it adds no exit code.

Callers outside the four adapters: core targeted checks, TensorBoard, workspace manifest reads
and locator rehash get the native reader automatically because they call `_read_snapshot_parts`
(`src/runevidence/workspace.py:295-299`, `src/runevidence/edit.py:853-858`). MLflow and the
summary refresh keep `summaries.read_bounded` and its `_read_direct` fallback
(`src/runevidence/summaries.py:147`, `181-234`). The legacy streaming hash is unprotected before
and after (`src/runevidence/checks/files.py:1383-1388`).

The path fallback remains, is still selected whenever `_win_protected(root)` is false, and gains
no warning, log line or finding. It stays documented as the weaker path.

## 8. Documentation changes and the existing inconsistency

The following public statements become stale and must change with the implementation:

- `docs/platform.md:24-27` marks Keras, Lightning, Sacred and W&B as refused on Windows;
  `:29-33` says "The three refusing adapters" while the table lists four.
- `docs/qualification.md:249-252` and `docs/adapters.md:112-113`, `128-129`, `146-151`,
  `166-167` repeat the POSIX-only requirement.
- `README.md:1515-1517` names Keras, Lightning and Sacred and omits W&B; `1520-1521` links the
  POSIX explanation.

A second, older inconsistency is about directory reads. `docs/platform.md:52-53` and
`docs/qualification.md:247-248` say directory-artifact checking is Linux-only, while
`src/runevidence/directory_scanner.py:1409-1410` implements a Windows backend and
`tests/test_directory_scanner.py:575-608` exercises it on Windows. That is a backend, not an
admitted feature: the directory-artifact gate remains Linux/ext4 only, and the docs should say
so rather than implying no Windows reader exists.

Required wording after implementation:

- Platform matrix and prose: four adapters "yes on fixed local NTFS; refused on other Windows
  volumes"; the native reader opens each component relative to its verified parent, refuses
  parent reparse points, and checks `FILE_ID_INFO` before and after.
- Qualification and adapter pages: protected reads are POSIX `dir_fd` or Windows native NT
  relative open on fixed local NTFS; ReFS, FAT, network, removable and cloud roots refuse.
  Remove "POSIX directory-descriptor" as the only supported mechanism.
- README platform behaviour: all four adapters, fixed local NTFS, other volumes refuse, and the
  path fallback is documented as weaker.

## 9. Test plan, CI and verification

Collection changes:

- Remove the four module-level `pytestmark` skips (Sacred `:15-18`, Keras `:15-18`,
  Lightning `:15-18`, W&B `:16-19`) and gate individual tests on
  `_protected_reads_available(tmp_path)` through a fixture.
- Keep `_DIR_FD` monkeypatch and path-fallback tests meaningful: a test that sets
  `_DIR_FD = False` must also force `_win_protected` false, or run only where the native
  capability is false. Today those are Sacred `:288-292`, Keras `:126-139` and Lightning
  `:81-94`; W&B has none, a gap to close. The fallback tests at
  `tests/test_scan_walker.py:475-483` and `tests/test_summaries.py:137-160` stay unchanged.
- Keep POSIX-only tests, including `tests/test_locator_safety.py:168-190`, gated on `_DIR_FD`;
  the Windows parent case is a separate native test.

New native tests, marked `windows` in the style of `tests/test_directory_scanner.py:131`:

| Test | What it proves |
| --- | --- |
| junction parent | a parent reparse point is `symlinked-parent`, finding text and exit 1 unchanged |
| hard-linked leaf | a hard link is opened normally and reports the same `FILE_ID_INFO`; documented name-boundary limit |
| device names, ADS, trailing dot or space | `NUL`, `nul.txt`, `COM1.log`, `file:stream`, `name.` and `name ` are `refused-path`, exit 1; no stream is opened |
| drive-relative spelling | `C:x` is `refused-path`; `C:/outside/x` is `escapes-root` |
| in-root absolute spelling | the legacy `absolute-path` warning and the read are unchanged |
| held-handle parent swap | while the reader holds the parent, rename and junction replacement fail; the read of the original succeeds |
| injected post-read id mismatch | a different `FILE_ID_INFO` maps to `changed`, and no bytes are accepted |
| capability false | `_win_protected` forced false gives exit 2, no manifest, exact volume text |
| cloud placeholder | a cloud reparse leaf is `unreadable` (injected tag, because CI cannot create a real placeholder) |

CI placement:

- `windows-latest` is a fixed local NTFS root, so `_win_protected` is true there. The native
  tests run on the three Windows jobs: 3.10 latest, 3.14 latest and 3.10 minimum
  (`../.github/workflows/ci.yml:35-48`).
- The POSIX suites and refusal tests run on every job; macOS (`ci.yml:46-48`) proves the
  fallback. `tests/conftest.py:174-189` already provides `make_dir_link`, a junction via
  `mklink /J` without elevation.

Cannot be tested in CI:

- ReFS, FAT, exFAT, network, removable and volume-GUID roots: GitHub-hosted `windows-latest`
  offers only a fixed local NTFS workspace.
- A real OneDrive or Dropbox placeholder, 128-bit ReFS ids, a volume mounted into a fixed
  drive's folder (the section 11 gap), a hostile microsecond race, Windows Server, ARM64,
  non-English locales, and long paths without policy.

Verification plan:

1. On Linux and macOS, run the full suite and a fixed report corpus before and after; compare
   `validate --json` bytes for identical findings, ordering and exit codes. On Linux, assert
   `_DIR_FD` stays true, `_win_protected` false, and the Windows branch is never evaluated.
2. On Windows, run the corpus with the native reader and with `_win_protected` forced false;
   clean-file findings must match, and link cases must match their expected states.
3. Manual qualification on a Windows VM with a ReFS volume and a mapped network drive: each
   adapter exits 2 with the volume text, a junctioned root exits 2, and a clean fixed NTFS root
   produces the same manifest as Linux.
4. Grep for stale "POSIX directory-descriptor" and "three refusing" text, and re-run the four
   adapter suites with module skips removed; a failure must name the missing capability.

## 10. Admission request and compatibility contract

Request to the review panel: admit lifting the documented Windows safety boundary for these
four adapters, limited to fixed local NTFS, on the mechanism and evidence above.

The request is bounded because the native reader proves the same property as the POSIX walk:
each component opens relative to the handle verified immediately before it, so the chain checked
is the chain opened. Parent reparse points are refused, leaf links follow one policy, and
identity is checked before and after. The fallback remains for every other case.

Compatibility contract:

1. No manifest, schema, CLI flag, command, finding code or exit code is added or changed.
2. POSIX with `dir_fd` keeps the same code path, identity values, finding texts and exit codes.
   The evidence is the unchanged branch plus the byte-identical corpus comparison in section 9.
3. On Windows, the four adapters change from exit 2 refusal to success on a supported root.
   Unsupported roots still exit 2, with the new fixed volume sentence and no manifest.
4. `_DIR_FD` keeps its meaning: POSIX `dir_fd` availability and the path-fallback selector.
   `_win_protected` is additive and can be forced false in tests.
5. The new spelling refusals reuse `locator-unreadable`, so the exit code is the existing 1.
6. The path fallback is not removed and gains no output; core checks on unsupported volumes
   stay silently on the weaker path. Nothing reads a network, writes a manifest or changes the
   offline guarantee.
7. Rollback is a code revert of the predicate and the native branch; there is no runtime flag
   and no stored state to migrate.

## 11. Non-goals, residual risks and open questions

Non-goals:

- No native reader for `summaries.read_bounded`, so MLflow and the summary refresh stay on the
  path fallback.
- No Windows admission for directory artifacts. The scanner backend exists, but the public
  feature gate stays Linux/ext4 only.
- No ReFS, FAT, exFAT, network, removable or cloud-volume support; no long-path or `\\?\`
  support.
- No protection for the legacy streaming hash, and no change to `_DIR_FD`, the POSIX walk,
  `_resolve_alias` on POSIX, or any POSIX finding text.
- No new invalid-character policy beyond the listed colon, NUL, device, trailing dot or space,
  and drive spellings.
- No hostile-writer guarantee. Handles and sharing modes block ordinary replacement, not a
  kernel filter or a backup-privileged actor.

Residual risks:

- The root open is the one full-path lookup; a swap before it is outside the proof, and the root handle is the trust anchor after it.
- A hard link inside the root to a file whose other name is outside is read, the same as POSIX:
  a documented name-boundary limit, not a regression.
- Cloud detection at the root is best effort; the per-leaf reparse refusal is the real boundary.
- A network volume mounted under a fixed drive letter could pass the scanner-style
  `GetDriveTypeW` check if it reports `NTFS`. A future revision should compare the root handle's
  volume serial with the drive's volume serial; this RFC does not widen the scanner's rule.
- `FILE_ID_INFO` adds one open and query per artifact; short names and case matching are unchanged.
