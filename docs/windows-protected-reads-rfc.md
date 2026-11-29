# Windows protected reads for the optional adapters (RFC)

**Status: PROPOSED. No code, test, schema or public-route change is part of this document.**

- Date: 2026-11-29
- Base evidence: `28ad5471b999ff356a1a3c1812bb03814b85d055`
- Scope: the protected read used by the Sacred, Keras, Lightning and W&B adapters, and every
  existing caller of `checks/files._open_protected`. JSON manifests remain the authority.
- Labels: **Fact** means read at the cited anchor; **Inference** means a design judgment.

## 0. Decision in one paragraph

Add a Windows-native protected reader inside `src/runevidence/checks/files.py`. Admission is a
per-extract native root context, not a probe: `_admit_native_root` opens the selected root once,
verifies it on that handle, and keeps the handle as the anchor. The four adapters call it before
discovery and hold it through extraction; every read opens each component with `NtCreateFile`
relative to the verified parent. After admission a native error is a closed state (`unreadable`,
`changed`, `missing`), never a fallback. Parent reparse points refuse as `symlinked-parent`; only
a leaf symlink is resolved, under `_resolve_alias`, on the same anchor. Identity is
`FILE_ID_INFO` before and after; absolute legacy reads stay on the weaker path, outside the
guarantee. POSIX stays as is.

## 1. Problem and scope

**Fact.** `_DIR_FD` is computed once from `os.open`, `os.stat` and `os.readlink` membership in
`os.supports_dir_fd` (`src/runevidence/checks/files.py:317-328`). On Windows it is false, so
`_open_protected` takes the path fallback (`:607-609`). The fallback opens the leaf with
`O_NOFOLLOW|O_NONBLOCK` and checks identity, but "a parent swap is not detectable without a
descriptor walk" (`:566-571`); the boundary is the descriptor walk, never a `resolve()` or
path-prefix check (`:282-288`). The four adapters refuse before extraction when `_DIR_FD` is
false: Sacred (`packages/runevidence-sacred/src/runevidence_sacred/adapter.py:83-87`), Keras
(`packages/runevidence-keras/src/runevidence_keras/adapter.py:54-58`), Lightning
(`packages/runevidence-lightning/src/runevidence_lightning/adapter.py:61-65`), W&B
(`packages/runevidence-wandb/src/runevidence_wandb/adapter.py:83-87`).

**Fact.** TensorBoard, core checks, workspace manifest reads and locator rehash already call
`_read_snapshot_parts` and use the weaker fallback on Windows
(`packages/runevidence-tensorboard/src/runevidence_tensorboard/adapter.py:822-826`,
`src/runevidence/workspace.py:295-299`, `src/runevidence/edit.py:853-858`). MLflow and the
summary refresh call `summaries.read_bounded`, whose `_read_direct` fallback returns `not-regular`
for a link, reparse point or directory (`src/runevidence/summaries.py:147`, `154-156`,
`181-234`).

**Inference.** The four adapters refuse because they promise a stronger boundary than the
fallback. The bounded fix is a native branch in the shared reader; MLflow, `summaries.read_bounded`,
the legacy hash, and any CLI or scanner change are out of scope.

## 2. Current behavior inventory

**Fact.** The snapshot reader compares the pre-read identity to `fstat`, reads to EOF, then
compares a post-read name stat (`src/runevidence/checks/files.py:1496-1547`). The TensorBoard
branch adds `fstat`-sized allocation and a shrink/grow classification (`:1550-1622`); its
post-read comparison at `:1591-1596` still compares the POSIX-shaped `(st_dev, st_ino)` tuple, so
it must be converted with the other call sites; the scan reader checks the same identities
(`:1625-1707`).

**Fact.** `_post_read_stat` re-stats the leaf name relative to the held parent and returns `None`
when there is no parent (`:671-674`). `_identity` is `(st_dev, st_ino)` (`:667-668`).
`_LEAF_FLAGS`/`_DIR_FLAGS` use conditional `getattr(os, "O_NOFOLLOW", 0)` and friends
(`:293-306`, `tests/test_locator_snapshot.py:94-99`); fixed texts live in `_targeted_failure`
(`:1130-1262`).

**Fact.** `_parts_for` refuses `..`, `.`, empty components, leading separators and NUL
(`:397-416`); `_targeted_parts` separates shape from containment (`:419-430`); `_shape_problem`
names only `dotdot` and `empty` (`:433-446`). Absoluteness follows the host (`:812-820`); the
Windows-shaped diagnostic is legacy-only (`:823-838`, `935-942`).

**Fact.** The Windows scanner proves the native pattern: `NtCreateFile` with the parent
`RootDirectory` from the verified `ObjectAttributes`
(`src/runevidence/directory_scanner.py:1512-1516`), `FILE_OPEN_REPARSE_POINT`, read sharing plus
write sharing only for ancestors, no delete sharing (`:1509-1537`), restricted to a fixed local
drive whose volume is `NTFS` and whose `QueryDosDeviceW` is `\Device\...` (`:1590-1615`). Its
identity is the 64-bit `GetFileInformationByHandle` pair (`:1439-1444`, `1656-1668`). It is
internal and development-only (`:1-4`); the new reader copies the primitive set, not the policy.

## 3. Admission: one native root context per extract

```python
@dataclass
class _NativeRoot:
    handle: int                 # root HANDLE, held for the whole extract
    final_path: str             # GetFinalPathNameByHandleW, exact case
    volume: str                 # filesystem name, from the same handle
    identity: tuple[int, int]   # FILE_ID_INFO of the opened root

def _admit_native_root(root: Path) -> Optional[_NativeRoot]:
    if _DIR_FD or not _native_reader_on():
        return None
    return _open_native_root(root)   # verifies, or raises _NativeRootRefusal
```

```python
def _open_protected(root, parts, depth=0, *, native=None):
    if native is not None:
        return _open_protected_native(native, parts, depth)
    if not _DIR_FD:
        return _open_protected_path(root, parts, depth)
    <existing POSIX walk, unchanged>
```

The fallback is selected by `not _DIR_FD and native is None`, never by `_DIR_FD` alone. There is
no `_win_protected(root)` probe and no per-root boolean cache: the context opens once per extract,
once per targeted artifact in a core check, and once per `_read_snapshot_parts` call for other
callers. A volume cache is optional and keyed by the open handle's volume serial.

**Failure closed.** `_open_protected_native` has no call to `_open_protected_path` and no
`except` that re-enters it. A sharing violation, a delete-pending open, an identity mismatch, an
unfollowable tag, or an unexpected NTSTATUS returns an existing finding state, and
`_read_snapshot_parts` never retries with the fallback when `native` is not `None`.

**Capability split.** The *volume capability* (fixed local NTFS) decides whether the native reader
may be used; a miss leaves core checks on the path fallback. *Root attributes* are checked inside
`_open_native_root`; a reparse or non-directory root refuses, never falls back, because following
it would move the anchor. A core check maps that to `changed`, matching the POSIX root open
(`:614-616`); an adapter maps it to the volume text and exit 2. The reader never returns
`symlinked-parent` for a root; that state is only for a parent.

## 4. Root and volume contract

**Fact.** `init` resolves the selected path (`src/runevidence/cli.py:2127`), so the CLI root is
the target; a direct adapter call can still present a junction or symlink.

1. `CreateFileW(root, GENERIC_READ, FILE_SHARE_READ|FILE_SHARE_WRITE, OPEN_EXISTING,
   FILE_FLAG_BACKUP_SEMANTICS|FILE_FLAG_OPEN_REPARSE_POINT)`: the reparse flag opens the entry
   itself, so the attributes describe the root the caller named.
2. `FileBasicInfo`: a directory is required, and `FILE_ATTRIBUTE_REPARSE_POINT` is a refusal
   (`reparse-root`). Cloud or offline attributes refuse too.
3. `GetFinalPathNameByHandleW`, then `GetVolumePathNameW`. Reject `\\?\UNC\...`,
   `\\?\Volume{GUID}\...` and forms with no drive letter. The drive comes from this final path;
   `\\?\` is stripped only for the volume calls, never used as an open name or admitted from a
   manifest.
4. `GetDriveTypeW(volume_root)` must be `DRIVE_FIXED`, and `QueryDosDeviceW(drive)` must start
   `\Device\`, rejecting subst or redirected drives (`src/runevidence/directory_scanner.py:1599-1601`).
5. `FileFsDeviceInformation` on the root handle: reject `FILE_REMOTE_DEVICE` (0x4) and
   `FILE_REMOVABLE_MEDIA` (0x8); `GetVolumeInformationByHandleW` on the same handle (the handle
   form of `GetVolumeInformationW`) must report `NTFS`.

**Inference.** Steps 3 to 5 prove the volume from the walk's own handle. `GetDriveTypeW(drive +
"\\")` alone does not: a removable NTFS volume mounted inside a fixed drive passes it, and the
device query plus `QueryDosDeviceW` close that. Ancestors cannot smuggle a remote volume because
every later component opens relative to an already-open handle with `FILE_OPEN_REPARSE_POINT`,
and a reparse parent refuses. No ancestor `QueryDosDeviceW` walk is needed.

Refusal reasons are fixed (`reparse-root`, `not-a-directory`, `unc-root`, `volume-guid-root`,
`not-fixed`, `redirected-drive`, `not-ntfs`, `no-nt-api`). In an adapter, a proven unsupported
volume or reparse root maps to the volume sentence in section 11 (exit 2); in a core check a
reparse root is `changed` and a volume miss falls back. A transient root-open failure
(`STATUS_SHARING_VIOLATION`, `STATUS_ACCESS_DENIED`, `STATUS_DELETE_PENDING`,
`STATUS_OBJECT_NAME_NOT_FOUND`) is not an unsupported host: it uses the adapter's existing
unreadable-root error, never the volume sentence.

All four adapters call `_admit_native_root` at the top of `discover` and again at the top of
`extract`, before any discovery work, so a discovery error cannot pre-empt the volume refusal.

| Root | On the opened root | Result |
| --- | --- | --- |
| fixed local NTFS, plain directory | fixed, local, `\Device\...`, NTFS | native reader |
| reparse or non-directory root | reparse or missing directory attribute | adapter: volume text, exit 2; core: `changed` |
| fixed drive, ReFS or FAT volume | fixed, local, not NTFS | adapter: volume text; core: fallback |
| mapped network or removable volume | `DRIVE_REMOTE`/`DRIVE_REMOVABLE`, remote or removable device, or `\\?\UNC\` | adapter: volume text; core: fallback |
| volume mounted at a folder | parent is a mount-point reparse | `symlinked-parent` (parent slot) |
| Windows without the NT API | probe raises | `no-nt-api` refusal |

## 5. The native walk

The native walk keeps the POSIX properties: it anchors on the held root instead of a `dir_fd`,
proves no parent swap by opening each name relative to the verified parent, and reads through the
same `os.read` loop on a CRT fd. Identity is the one row that differs; section 10 covers it.

1. Take `native.handle`; never reopen the root.
2. Each parent: `NtCreateFile` with `RootDirectory=parent_handle`, the single component as the
   name, `FILE_READ_DATA|FILE_TRAVERSE|FILE_READ_ATTRIBUTES|SYNCHRONIZE`,
   `FILE_DIRECTORY_FILE|FILE_OPEN_REPARSE_POINT|FILE_SYNCHRONOUS_IO_NONALERT`, share
   `FILE_SHARE_READ|FILE_SHARE_WRITE`, no delete sharing. Every open sets `OBJ_CASE_INSENSITIVE`
   (0x40), so the NT namespace matches case as Win32 does; the scanner passes 0, a difference.
3. On `STATUS_NOT_A_DIRECTORY`, make one attribute-only re-open of the component without
   `FILE_DIRECTORY_FILE` and with `FILE_OPEN_REPARSE_POINT`; a reparse attribute is
   `symlinked-parent`, anything else `changed`. That mirrors `_parent_component_state`
   (`files.py:466-482`), so a parent-slot symlink to a *file* is not misreported. The probe
   handle closes on every success and failure path; no handle leaks per probe.
4. The leaf: `FILE_READ_DATA|FILE_READ_ATTRIBUTES|SYNCHRONIZE`,
   `FILE_NON_DIRECTORY_FILE|FILE_SEQUENTIAL_ONLY|FILE_OPEN_REPARSE_POINT`, share
   `FILE_SHARE_READ` only. Files do not share write. A reparse attribute is a link candidate;
   any non-disk or non-regular result is `changed`.
5. Wrap the leaf `HANDLE` with `msvcrt.open_osfhandle(handle, os.O_RDONLY|os.O_BINARY)`; the CRT
   fd becomes `_Protected.fd`, so `os.fstat`, `os.read` and `stat.S_ISREG` stay unchanged.
6. `_Protected` keeps its slots (`state`, `fd`, `parent_fd`, `leaf`, `before`) and gains a
   `backend` tag plus a distinct `win_parent` field for the Windows `HANDLE`. No raw `HANDLE` is
   stored in `parent_fd` or passed to `os.close`. `_post_read_stat` dispatches on the backend;
   `_close_protected` closes `parent_fd` with `os.close` and `win_parent` with `CloseHandle`.

The POSIX walk holds only the immediate parent for the leaf (`:613-657`); the Windows walk does
the same except the root context, which lives for the extract. A held folder handle without delete
sharing blocks renaming or replacing that folder, not a sibling entry; the leaf name is re-checked.

## 6. Leaf reparse policy

On the leaf, `FILE_OPEN_REPARSE_POINT` opens the entry, not its target. If the attributes show a
reparse point, `FSCTL_GET_REPARSE_POINT` fills a `REPARSE_DATA_BUFFER`: `ReparseTag` (32 bits),
`ReparseDataLength` (16), `Reserved` (16), then tag data; offsets are bytes from the start.

| Tag | Value | Data | State |
| --- | --- | --- | --- |
| `IO_REPARSE_TAG_SYMLINK` | `0xA000000C` | `SubstituteName`, `Flags` | resolved below |
| `IO_REPARSE_TAG_MOUNT_POINT` | `0xA0000003` | junction or volume mount | `changed` (refused, not followed) |
| cloud family, `IO_REPARSE_TAG_ONEDRIVE`, `WOF`, `DEDUP` | cloud tags, `0x80000017`, `0x80000013` | none | `unreadable` |
| `IO_REPARSE_TAG_LX_SYMLINK` / `_AF_UNIX` | `0xA000001D` / `0x80000023` | none | `unreadable` |
| `IO_REPARSE_TAG_APPEXECLINK` | `0x8000001B` | none | `unreadable` |
| anything else | any | none | `unreadable` |

Only `IO_REPARSE_TAG_SYMLINK` is followed. `SubstituteName` is the target the filesystem uses and
the only name read; `PrintName` is display text, may differ in case or form, and is never opened.
`Flags & SYMLINK_FLAG_RELATIVE` (1) means the substitute is relative to the link's parent;
otherwise it is absolute and almost always starts `\??\`. Cleanup runs before any open:

- `\??\UNC\...`, `\\?\...`, `\??\Volume{GUID}\...`, `Volume{GUID}` and `GLOBALROOT` are refused,
  never reduced to a root-relative name: `escapes-root` when the namespace cannot be attributed,
  `refused-alias` when the shape cannot be verified.
- A drive-absolute `\??\X:\...` is normalized only when the drive and the following components
  match the root's `final_path` exactly, case by case; the remainder becomes root-relative
  components, checked again, and a case-only or partial match is `escapes-root`.
- A rooted target (exactly one leading backslash, no drive, `\x`) is `refused-alias` identically
  on Python 3.10 and 3.14: `ntpath.isabs` returns True before 3.13 and False from 3.13, so the
  reader classifies rootedness itself and never calls `_is_absolute` on a target. A doubled
  backslash is a UNC form, refused above.
- A relative substitute is split on `/` after backslash normalization and passed to
  `_resolve_alias(root, parents, substitute)`; `..` may climb only out of those parents, and a
  `..` inside the target itself is `refused-alias`.

Resolution re-enters `_open_protected_native(native, parts, depth + 1)` with the same
`_NativeRoot`, so the anchor is retained and `_MAX_SYMLINK_DEPTH` applies; every resolved
component is spelling-checked, and a failure is `refused-alias`. A leaf directory reparse fails
`FILE_NON_DIRECTORY_FILE` before tag inspection, so it is `changed`, not alias-resolved, whether
symlink or junction. POSIX resolves an outside directory symlink first and reports `escapes-root`;
that divergence is documented in section 11, and a leaf junction is never followed.

## 7. Spelling enforcement inside the reader

The rules are enforced in `_open_protected_native` on every component before `NtCreateFile`, and
that check is authoritative. Workspace member reads, edit rehash, the adapters and TensorBoard
call the reader directly and never pass through `_prepare_target`; `metrics.jsonl:hidden` must be
refused before any open, or the reader would open a stream whose bytes are not the file's.
`_parts_for` runs first. Refuse when a component
contains `:` or ends in `.` or a space, or when its device stem matches:

```python
stem = component.split(".", 1)[0].rstrip(" ").upper()
reserved = stem in {"CON", "PRN", "AUX", "NUL", "CLOCK$", "CONIN$", "CONOUT$"}
numbered = re.fullmatch(r"(COM|LPT)([1-9]|\u00b9|\u00b2|\u00b3)", stem)
```

This reproduces Win32 parsing: the base is before the first dot, trailing spaces are ignored, an
extension does not rescue a reserved name, and the superscript COM/LPT forms are reserved. The
reason is Win32 compatibility, not a device open: `NtCreateFile` does no Win32 parsing, so `NUL`
and `file:stream` would be literal names, while every Win32 caller reads them as a device or
stream.

**Delivered precedence.** An embedded NUL in a targeted artifact stays the delivered
`missing-file` plus `claim-at-risk` (`tests/test_artifact_path_errors.py:73-83`). The precheck
returns `None` for a NUL path, so `_prepare_target`'s branch runs; NUL never becomes
`refused-path`. Existing shape messages keep precedence, and Windows spellings are enforced only
for components that reach the native reader.

`_shape_problem` (`:433-446`) takes only `raw` and returns `empty` first, so `\\?\C:\...`
classifies as `empty`, and a raw scan would reject every in-root `C:` spelling. The checks
therefore sit after `_targeted_parts`/`_absolute_parts`, on those components, including
link-resolved ones. `_shape_problem` gains `windows` after `dotdot` and `empty`, for message
selection only; `_stat_path` and `_absolute_path_finding` keep their order and text. In
`_targeted_failure`, `refused-path` narrows to `dotdot`, `windows`, then the existing text.

New fixed text, reachable only on Windows:

> artifact path uses a device name, alternate data stream, trailing dot or space, or drive
> spelling that cannot be opened safely; write the plain relative file path

Hint: Windows treats names such as `NUL` or `file:stream` as devices or streams, and strips a
trailing dot or space. Use the exact on-disk relative name.

## 8. Absolute spellings and `_within`

The native reader accepts manifest-relative components only. For an absolute in-root spelling,
the components must match the root's `final_path` exactly, case by case, before the remainder is
used; only then is it opened natively, with the existing `absolute-path` warning. A case-only
prefix, a short 8.3 form, or any other inexact attribution keeps the legacy branch and its
warning. Absolute legacy reads stay on the weaker path, outside the native guarantee; adapter
manifests write relative paths, so every adapter read is native.

`_within` case folding cannot authorize a native open. `_real`/`_within` use `os.path.normcase`,
which lowercases on Windows, and compare resolved strings (`:86-104`). Two spellings differing
only in case compare equal, and `resolve()` follows the links the walk refuses. `_within` is a
pathname claim, not a handle-relative proof; exact-case attribution is the stronger rule needed.

## 9. Public validation path

The precheck sequence: (1) NUL defers to `_prepare_target` (delivered `missing-file`);
(2) containment runs first, so an outside spelling keeps `escapes-root`; (3) the Windows component
check runs only inside the root and only for `targeted=True`, so legacy outcomes are unchanged;
(4) the check covers link-resolved components too, the walk-level check is authoritative, and
`_prepare_target` only selects text.

```python
if targeted:
    native, refusal = _targeted_native(root)
    if refusal is not None:
        return _targeted_failure(art, out, refusal)
    state, shape = _targeted_precheck(root, art, native)
    if state is not None:
        return _targeted_failure(art, out, state, shape=shape)
target = _prepare_target(...)
```

`_targeted_precheck` runs: NUL deferral; `_targeted_parts` (a None is `refused-path`);
definitive containment for a UNC, volume-GUID, device or other-root absolute spelling
(`escapes-root`, without any stat); the Windows component check (`refused-path`, shape `windows`);
and, when a native root is held, an attribute-only parent walk returning `symlinked-parent` at the
first reparse parent. It opens no data and does not repeat the leaf classification.

An outside UNC spelling is never stat'ed before containment: the precheck classifies it from the
spelling and returns `escapes-root`, so `_prepare_target` is not called. A missing or dangling
outside junction therefore yields `path_escapes_root` or `symlinked-parent`, not
`reference-failed`. POSIX ordering is unchanged.

## 10. Identity, state and failure closed

`FILE_ID_INFO` is a 16-byte `FileId.Identifier` plus a 64-bit `VolumeSerialNumber`, represented as
`(int(volume_serial), int.from_bytes(identifier, "little"))`. `_Protected` carries a `backend`
tag, an `identity` field and a native id. `_pre_identity(opened)` is POSIX
`_identity(opened.before)` or the stored native pair; `_current_identity(opened, current)` is
POSIX `_identity(current)` or `FILE_ID_INFO` from the CRT fd's handle; `_post_read_identity(opened)`
is POSIX `_identity(_post_read_stat(opened))`, the fresh native name query, or `None` on the path
fallback.

**Pre-read and double open.** `_pre_identity` and `_current_identity` both query the same
handle, so comparing them can never differ; no such comparison is added. The POSIX
lstat-vs-fstat shape is replaced by the handle identity captured at the relative open (the kernel
bound the name to the object against the verified parent) plus the opened-path bookkeeping.
`_read_snapshot_parts` keeps `os.fstat` for mode and size. The only native identity comparison is
post-read: re-open the leaf by name through the held parent and compare `FILE_ID_INFO`; that
second open is the sole Windows equivalent of the POSIX name stat.

The conversion list is `:690-708`, `:1507-1508`, `:1536`, `:1591-1596` in
`_read_tensorboard_snapshot` (`:1550-1596`), `:1668-1669` and `:1700-1701`. On POSIX and the
fallback, `_post_read_identity` calls the module-global `_post_read_stat` so existing
monkeypatches keep coverage; all four `opened.before` asserts are unchanged.

NTSTATUS mapping is total, with no new finding or exit code:

| NTSTATUS | Value | State |
| --- | --- | --- |
| `STATUS_OBJECT_NAME_NOT_FOUND` / `_PATH_NOT_FOUND` | `0xC0000034` / `0xC000003A` | `missing` |
| `STATUS_OBJECT_NAME_INVALID` | `0xC0000033` | `refused-path` |
| `STATUS_OBJECT_NAME_COLLISION` | `0xC0000035` | `changed` |
| `STATUS_SHARING_VIOLATION` / `STATUS_ACCESS_DENIED` | `0xC0000043` / `0xC0000022` | `unreadable` |
| `STATUS_DELETE_PENDING` | `0xC0000056` | `unreadable` |
| `STATUS_REPARSE_POINT_NOT_RESOLVED` | `0xC000028A` | `symlinked-parent` (parent), `unreadable` (leaf) |
| `STATUS_NOT_A_DIRECTORY` | `0xC0000103` | `changed` (parent, after the probe) |
| `STATUS_FILE_IS_A_DIRECTORY` | `0xC00000BA` | `changed` (leaf) |
| anything else | any | `unreadable` |

`STATUS_DELETE_PENDING` normally surfaces to Win32 as `ERROR_ACCESS_DENIED`; it is `unreadable`,
never `changed`, because a pending delete is an access condition, not evidence of replacement.

**Sharing rule.** Windows evaluates sharing when a handle is opened, against every existing
handle. A prior handle granted DELETE access makes any new open that does not share delete fail
with `STATUS_SHARING_VIOLATION`, whatever share mode that prior handle declared. The post-read
re-open is the detector: it fails and the bytes are not accepted. There is no delete-pending flag
to observe and no separate state to read.

| Event | Native result | State | Public outcome |
| --- | --- | --- | --- |
| Reparse or non-directory root | admission refusal | adapter volume text; core `changed` | exit 2, or `artifact-changed` |
| Root missing or denied | not-found / denied | `missing` / `unreadable` | `missing-file` / `locator-unreadable` |
| Parent reparse, or not a directory | reparse / type | `symlinked-parent` / `changed` | `artifact-changed` |
| Leaf missing, junction, not regular | not-found / directory / type | `missing` / `changed` | `missing-file` / `artifact-changed` |
| Leaf symlink in root | tag + substitute | alias policy | recurse on the same anchor |
| Leaf symlink outside or unsupported | tag + target | `escapes-root` / `refused-alias` | containment refusal |
| Any other reparse tag | tag | `unreadable` | `locator-unreadable` |
| Pre or post id differs, leaf gone | two ids / not-found | `changed` | `artifact-changed` |
| Post-read sharing violation, unknown | NTSTATUS | `unreadable` | `locator-unreadable` |
| Over cap | read total | `over-cap` | existing over-cap handling |
| Spelling refused | precheck or walk | `refused-path` | `locator-unreadable` |

## 11. Adapter integration and compatibility

```python
native = check_files._admit_native_root(root)   # raises _NativeRootRefusal
if native is None and not check_files._DIR_FD:
    raise AdapterError(<existing POSIX-host text>)
```

Both `discover` and `extract` begin with that admission, so an unsupported volume or reparse root
produces the volume sentence even if discovery would have failed. `extract` holds the context and
passes it to every `_read_snapshot_parts(root, parts, cap=..., native=native)` call (Sacred
`:227`, W&B `:227`). Read calls, caps, run layout, manifest shapes and exit code 2 are unchanged.

On a non-Windows host without `dir_fd`, each adapter keeps its string verbatim (Sacred `:85-86`,
Keras `:56-57`, Lightning `:63-64`, W&B `:85-86`), which is true there. On Windows with a proven
unsupported volume or reparse root, one shared sentence is used, with the adapter name as the
only variable: "the NAME adapter needs protected reads that this Windows host cannot provide for
this folder; use --adapter generic. Nothing was written." A transient root-open failure uses the
existing unreadable-root error, not this sentence.

Other callers: core targeted checks, TensorBoard, workspace reads and rehash get the native
reader through `_read_snapshot_parts` (`src/runevidence/workspace.py:295-299`,
`src/runevidence/edit.py:853-858`), each admitting its own root. MLflow and the summary refresh
keep `summaries.read_bounded` (`:154-156`, `195-206`); the legacy streaming hash stays
unprotected (`files.py:1383-1388`); the path fallback gains no warning or finding.

**Sacred junction gap.** Sacred filters run directories with `Path.is_symlink()`
(`packages/runevidence-sacred/src/runevidence_sacred/adapter.py:267-273`), false for a junction,
so a junction-only run reaches the read, which refuses `symlinked-parent`; the `AdapterError`
differs from the symlink case. The sweep and test plan cover it.

| Case | POSIX `dir_fd` | Windows native |
| --- | --- | --- |
| Leaf directory symlink or junction | alias policy, then non-regular `changed`; outside is `escapes-root` | `FILE_NON_DIRECTORY_FILE` `changed` before tag inspection |
| Root is a link or junction | root `O_NOFOLLOW` fails as `changed` | core `changed`; adapter volume text |
| Core check on a reparse root | `changed`; path fallback follows | refuses, never falls back |
| Core read under an in-root junction parent | `symlinked-parent` | `symlinked-parent` (same) |

## 12. Documentation changes

The following statements become stale with the implementation:

- `docs/platform.md:24-27` marks Keras, Lightning, Sacred and W&B as refused on Windows;
  `:29-33` says "The three refusing adapters" while the table lists four.
- `docs/qualification.md:249-252`, `docs/adapters.md:112-113`, `128-129`, `146-151`, `166-167`,
  `tests/test_e2e_qualification.py:157-158`, and the four package READMEs: Keras `:19`,
  Lightning `:22`, Sacred `:33`, W&B `:20`.
- `docs/schema-0.3-locators.md:96-99` and `docs/schema-0.4-csv-cell.md:139-142` say the parent
  race is not closed on Windows and no parity is claimed.
- `README.md:1515-1517` names Keras, Lightning and Sacred and omits W&B; `1520-1521` links the
  POSIX explanation.

Directory artifacts need two separate statements. Authoring is Linux-gated in the CLI
(`src/runevidence/cli.py:3351-3352`, `3386-3387`, `3094-3095`). The public read-only opt-in has
no platform gate: it calls `scan_directory` (`src/runevidence/checks/files.py:1771`), which on
Windows reaches `_WindowsBackend` (`src/runevidence/directory_scanner.py:527-533`). The docs
should name both; this RFC adds no Windows admission and does not call the text false.

## 13. Test plan, CI and verification

Two selectors replace the capability probe. `_native_reader_on()` is a module predicate a test
can monkeypatch false; `_DIR_FD` keeps its POSIX meaning. The fallback is selected by
`not _DIR_FD and not native`; a fallback test forces both, since `_DIR_FD` alone is not enough.

- Remove the four module-level `pytestmark` skips (Sacred `:15-18`, Keras `:15-18`, Lightning
  `:15-18`, W&B `:16-19`) and gate tests with a fixture reporting the capability for `tmp_path`.
  Removal is per test, never per module.
- The pre-read identity test that mutates `st_ino` and forbids `os.read`
  (`tests/test_scan_walker.py:399-414`) selects the fallback with both selectors false. The two
  patch-based `_post_read_stat` tests are scoped to the POSIX/fallback branch (`:417-465`), and
  the fallback-named test (`:417-434`) forces the native capability false.
- The `_DIR_FD = False` refusal tests (Sacred `:288-292`, Keras `:126-135`, Lightning `:81-90`;
  W&B has none) also force the native capability false. `tests/test_locator_safety.py:168-195`
  stays POSIX-gated; the summary fallback tests (`tests/test_summaries.py:136-159`) are unchanged.

New native tests, marked `windows` in the style of `tests/test_directory_scanner.py:131`:

| Test | What it proves |
| --- | --- |
| junction parent | parent reparse is `symlinked-parent`, text and exit 1 unchanged |
| reparse root | adapter exit 2 with volume text; core `changed`; never `symlinked-parent`; no fallback |
| leaf symlinks | in-root resolves under `_resolve_alias` and reads on the same anchor; outside is `escapes-root` |
| `\??\` absolute target | in-root substitute normalized and read; outside refused |
| relative target with `..` | may climb real parents; `..` in the target is `refused-alias` |
| non-symlink tags | mount point, cloud, WOF, dedup, LX, AF_UNIX, AppExecLink map per section 6 |
| device forms | `NUL`, `NUL .txt`, `nul.txt`, `COM1.log`, `COM\u00b9.txt`, `file:stream`, `name.`, `name ` are `refused-path` |
| drive-relative and outside | `C:x` is `refused-path`; `C:/outside/x` and UNC are `escapes-root` without a stat |
| in-root absolute | exact long `final_path` attributed; its 8.3 form and case-only prefix stay legacy |
| held-handle swap | `_TEST_AFTER_PARENT_OPEN` renames and junction-replaces the held parent; the original is read |
| injected tag and id | `_TEST_REPARSE_BUFFER` fakes the tag; a different `FILE_ID_INFO` is `changed` |
| post-read sharing violation | `STATUS_SHARING_VIOLATION` is `unreadable`; no fallback read |
| capability false | exit 2, no manifest, exact volume text |
| Sacred junction run | a junction-only run directory produces the documented `AdapterError` |
| core-check tightening | a validated manifest with an in-root junction parent becomes `artifact-changed` |

`_TEST_AFTER_PARENT_OPEN` is a module-private callable invoked after each parent open, and
`_TEST_REPARSE_BUFFER` a module-private bytes override for `FSCTL_GET_REPARSE_POINT`, in the style
of the scanner's private policy seam. Both default to `None`.

CI: `windows-latest` is a fixed local NTFS root, so admission succeeds; the native tests run on
the three Windows jobs (`.github/workflows/ci.yml:34-47`) and the POSIX suites run everywhere.
macOS runs the POSIX walk because `_DIR_FD` is true, so it does not prove the fallback; no CI host
lacks `dir_fd`, and the fallback runs only when both selectors are forced. Untestable in CI:
ReFS/FAT/exFAT/network/removable/volume-GUID roots, a real cloud placeholder, 128-bit ReFS ids, a
volume mounted into a folder, a microsecond race, Windows Server/ARM64/locales, long paths.

Verification: (1) on Linux and macOS run the full suite and a fixed corpus before and after,
comparing `validate --json` bytes; on Linux assert `_DIR_FD` true, no native admission, and the
Windows branch never evaluated. (2) On Windows run the corpus with the native reader and with the
native selector false; findings and link states must match. (3) On a Windows VM with a ReFS
volume and a mapped drive, each adapter exits 2 with the volume text, a junctioned root exits 2,
and a clean fixed NTFS root matches Linux. (4) Grep for stale POSIX-only text and re-run the
adapter suites with module skips removed.

## 14. Admission request and compatibility contract

Request to the review panel: admit lifting the documented Windows safety boundary for these four
adapters, limited to fixed local NTFS, on the mechanism and evidence above. The request is bounded
because the native reader proves the same property as the POSIX walk: each component opens
relative to the handle verified immediately before it, the root is proven on its own handle,
reparse roots and parents refuse, leaf symlinks follow one policy, and identity is checked before
and after. The fallback remains only for roots never admitted.

1. No manifest, schema, CLI flag, command, finding code or exit code is added or changed.
2. POSIX with `dir_fd` keeps the same code path, identity values, finding texts and exit codes;
   the evidence is the unchanged branch plus the byte-identical corpus comparison.
3. On Windows the four adapters change from exit 2 to success on an admitted root; unsupported
   roots still exit 2 with the new fixed sentence and no manifest.
4. `_DIR_FD` keeps its meaning; `_native_reader_on` is additive, consulted only when `_DIR_FD`
   is false, and can be forced false in tests.
5. Spelling refusals reuse `locator-unreadable`, so the exit code is the existing 1.
6. The path fallback is not removed and gains no output; unsupported volumes stay silently on
   the weaker path, and nothing reads a network or writes a manifest.
7. The Windows differences are the four rows in section 11, each documented and each stricter
   than or equal to the fallback.
8. Rollback is a code revert of the admission helper and the native branch; there is no runtime
   flag and no stored state.
9. Core checks are deliberately tightened on supported Windows roots: `validate`, TensorBoard,
   workspace load and rehash move from the fallback to the native walk, so an in-root junction
   parent that reads today becomes `symlinked-parent`/`artifact-changed`, or a manifest-load
   error. That is the point of the change, and it is listed in section 11.

## 15. Non-goals and residual risks

Non-goals: no native reader for `summaries.read_bounded`; no Windows admission for directory
artifacts, authoring or read-only; no ReFS, FAT, exFAT, network, removable, cloud, long-path or
`\\?\` support. `FILE_ID_INFO` can represent 128-bit ReFS ids, but ReFS is refused as a volume
and the scanner's 64-bit identity stays independent. No protection for the legacy streaming
hash, no change to `_DIR_FD`, the POSIX walk, `_resolve_alias` on POSIX, or any POSIX text. No
invalid-character policy beyond colon, NUL, device forms, trailing dot or space, and drive
spellings. No hostile-writer guarantee.

Residual risks: the root open is the one full-path lookup, so a swap before it is outside the
proof. A hard link inside the root to an outside file is read, the same as POSIX. Leaf cloud
detection is exact by tag; root-level detection is best effort. A mapped network drive is
rejected by `DRIVE_REMOTE`, `QueryDosDeviceW` and the device query. A remote target could only
reach the reader through an in-root symlink or folder mount, both refused as reparse points.
What remains unproven is a device that misreports its locality; `FILE_ID_INFO` adds one open.
