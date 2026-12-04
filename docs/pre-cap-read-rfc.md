# Pre-cap document read (design RFC): one bounded read seam

Status: design proposal, documentation only. Nothing in `src` or `tests` is implemented by this
document. It is written against `main` at `6b6d4d534004cc3ca14234975d64cc28a4cd436c`
(`6b6d4d5`), and it changes no source, test, schema, cache, export, flag, writer, release or
authority. The fifteen public anchors listed in section 10 are amended by the same docs-first PR;
the feature PR follows from the merged docs commit. The design is fixed and no decision is open.
No number below is a bound, and no figure extends the 300 MiB or 2.5x claim in
`docs/scale-measurement.md`.

## 0. Changes in this version

This is revision 1 of the public RFC. It states the fixed design in one text: the bounded
`fstat`-hinted read, the eleven mutation pairings, the save fold with its recorded outcomes,
the six public behavior changes, the exclusions and named residuals, the corrected one-run
measurements, and the complete fifteen-anchor documentation set. It fixes the section 6 wording
verbatim, so the guide, the write-side RFC, the README and the successor RFCs cannot drift from
the design. No mechanism, cap, text, error code, exit, envelope, timeout or budget changes after
this text.

## 1. Summary and scope

The one document-read seam, `_read_document` (`src/runevidence/workspace.py:441-443`), is a bare
`path.read_bytes()`. The 16 MiB refusal runs after the whole file is in memory: `_load_workspace_core`
reads at `:452` and calls `_refuse_oversized_document` at `:455`. The same seam serves the pre-lock
read in `apply_patch` at `:1491` and the under-lock stale read at `:1529`, so a large document costs
the same in the loader and in the patch route.

The consequence is a memory-safety and refusal-consistency defect. With no limit, a 1 GiB document
reads 1,023.77 MiB of `VmHWM` and then refuses with the delivered text. Under an address-space limit
of 700,000 KiB (683.59 MiB), the same file raises an uncaught `MemoryError` at `:443`, reached from
`:452` through `_indexed_loaded:486`, prints a traceback and exits `1` with no envelope. The
refusal is replaced by a crash whenever the document exceeds the available address space.

This unit bounds the read, not the document. It changes one private function plus one module-level
chunk constant, folds the `save_workspace:1335` expected read, and keeps `MAX_WORKSPACE_BYTES`
(16 MiB, `:30`), the text `workspace document is larger than 16777216 bytes`, every envelope,
`error.code` value and exit `2` exactly as delivered. In scope: `_read_document`, its three call
sites (`:452`, `:1491`, `:1529`) and the `save_workspace:1335` read. Out of scope and named in
section 7: `init --force`, the SQLite digest reads, `db_import`, `_strict_document`, the directory
readers and the manifest readers.

## 2. The defect, measured

The measurements below are one fresh child per size and mode, with `tracemalloc` off,
`VmHWM` reset through `/proc/self/clear_refs`, CPython 3.12.3 on Linux, 4 vCPU and 8,130,932 KiB
of `MemTotal`. The fixture is a sparse NUL file. Every figure is one run and not a bound.

Baseline label: 1,023.77 MiB, the 1 GiB delivered read. A re-check measured 1,023.87 MiB, the
same baseline within run noise. The delivered read at the re-check:

| File bytes | MiB | Delta KiB | Delta MiB | Outcome |
| ---: | ---: | ---: | ---: | --- |
| 16,777,216 | 16.00 | 32,260 | 31.50 | `not valid JSON`, at-cap control |
| 16,777,217 | 16.00 + 1 | 16,300 | 15.92 | the 16 MiB refusal |
| 67,108,864 | 64.00 | 65,424 | 63.89 | the 16 MiB refusal |
| 268,435,456 | 256.00 | 262,080 | 255.94 | the 16 MiB refusal |
| 1,073,741,824 | 1,024.00 | 1,048,444 | 1,023.87 | the 16 MiB refusal |

The delta tracks the file size, not the cap, so the cap is not a read bound. Name the slope
`DELTA_PER_FILE_MIB = 1.0`: the 1 GiB row minus the 64 MiB row is 959.98 MiB for 960 MiB more
file, 0.99998 MiB of peak per MiB of file. Under the bounded seam the same constant is 0.

The delivered at-cap row is a different mode from the bounded at-cap row: the delivered read
succeeds and then `json.loads` decodes the sparse NUL bytes and refuses with `not valid JSON`,
while the bounded row below is a seam-only read control with no decode. The two at-cap figures are
not compared.

The bounded seam, with the first-read head and the `bytearray` growth accumulator, on the same
harness and a fresh child per size:

| File bytes | Delta KiB | Delta MiB | Outcome |
| ---: | ---: | ---: | --- |
| 16,777,216 | 16,388 | 16.00 | at cap, `len = 16,777,216` |
| 16,777,217 | 16,228 | 15.85 | the 16 MiB refusal |
| 67,108,864 | 16,336 | 15.95 | the 16 MiB refusal |
| 268,435,456 | 16,228 | 15.85 | the 16 MiB refusal |
| 1,073,741,824 | 16,248 | 15.87 | the 16 MiB refusal |

The refusal rows are flat from 15.85 to 15.95 MiB across the four over-cap sizes, a plateau of
about 0.99 x cap (16,228 / 16,384 = 0.991, 16,336 / 16,384 = 0.997). The valid at-cap row is
16.00 MiB, 16,388 / 16,384 = 1.0002 x cap. The refusal and the valid at-cap path are about
1 x cap because the seam reads the first `min(hint + 1, cap + 1)` bytes into one `bytes`
object, calls the decision on it, and returns that same object at EOF, so no second cap-sized
buffer is made on either path. The growth path may copy, in the same way the one-byte stream
does. Under a 24 MiB address-space headroom, the cap + 1 document refuses with the delivered
text and exit 2. That row is a regression guard against an at-cap copy in the seam: a second
cap-sized buffer would exhaust the headroom. It is not a base-to-head difference, because the
delivered `41671ca` path also refuses the cap + 1 regular file with the size text and exit 2. The
`MemoryError` in that row belongs to the `90d7fea` seam's `bytearray(handle.read(...))` copy at
`:449`, not the delivered base. The real delivered-base `MemoryError` evidence is the 1 GiB row
under the 700,000 KiB limit in section 1 above.

A sustained one-byte short read is the adversarial shape. A fake file object returns one fresh
byte per `read` call to cap + 1:

| Seam | Mode | Delta KiB | Delta MiB | Outcome |
| --- | --- | ---: | ---: | --- |
| bytearray | `tracemalloc`, no limit, about 35 s | 16,527 | 16.14 | the 16 MiB refusal |
| bytearray | `VmHWM`, 700,000 KiB address-space limit, 3 s | 16,452 | 16.07 | the 16 MiB refusal |
| list and join | `VmHWM`, no limit | 1,458,196 | 1,424.02 | the 16 MiB refusal |
| list and join | 700,000 KiB address-space limit | 131,128 | 128.05 | `MemoryError` |

The two bytearray rows are different modes and different costs, and neither is a bound. The
`tracemalloc` row is 16,923,483 bytes, about 1.009 x cap. The `VmHWM` row is the 3 s row. The
under-2 x cap bound in section 8 applies only to the one-byte stream. A regular-file at-cap read
peaks about 16,777,860 bytes under `tracemalloc`, about 1.0002 x cap, because the seam returns
the first read's bytes directly and makes no second cap-sized buffer.

The list-and-join form is rejected and is the tenth mutation pairing. Its 1,458,196 KiB `VmHWM`
row is about 89 x the 16 MiB + 1 payload (1,458,196 / 16,384 = 89.0). Most of that cost is
`bytes.join`'s per-item buffer array, about 80 bytes x 16,777,217 = 1,310,720 KiB, plus about
147,000 KiB for the list. The same form is about 1,466,473 KiB (1,501,668,490 bytes) under
`tracemalloc`. The 128.05 MiB resident delta is specific to the cached-singleton
`bytes([0x20])` fake and is the list's 8-byte pointer array, 16,777,217 x 8 = 131,072 KiB plus
about 56 KiB of slack; with that fake there are no per-fragment objects, so it is the join's
per-item buffer array that fails under the limit. The `os.urandom` fake reaches about 624 to
626 MiB resident and 2,247,684 KiB under `tracemalloc` before `MemoryError`.

## 3. Direction and options rejected

Direction A is chosen: a bounded read inside the one seam, with the file size as an allocation
hint and a single size decision at the read.

| Option | Why rejected |
| --- | --- |
| A. Bounded read with an `fstat` hint and a `bytearray` accumulator | Recommended; the hint sizes the first request, the bytes decide, and the loop is exercised by a real short read |
| B. `os.stat` size pre-check as the decision | TOCTOU, and a FIFO reports `st_size` 0, so the check passes a pipe of any size into an unbounded read |
| C. Streaming with no hint | The same decision and loop with a fixed 64 KiB first read; absorbed into A, and the hint keeps a 1 KiB document's allocation near 1 KiB |
| D. Per-manifest cap or a document cap change | Out of scope: new public refusal or admission behavior |
| E. Document only, no code | Under memory pressure `MemoryError` replaces the refusal, so a note cannot make the refusal consistent |
| F. A list of fragments joined before the refusal | The `MAX + 1` budget bounds the payload but not the list bookkeeping or the join buffer array; measured at 1,458,196 KiB `VmHWM` and `MemoryError` under 700,000 KiB |

`fstat` is still called under A, but only to size the first allocation. It never refuses, and a
hint of 0 for a FIFO, socket or procfs entry is a normal input, not an error.

## 4. The bounded seam

One change inside the private function plus the module-level `_READ_CHUNK_BYTES` constant. No new
public name:

```python
_READ_CHUNK_BYTES = 64 * 1024


def _read_document(path: Path) -> bytes:
    """The one document-read seam: bounded, refusing oversize at the read."""
    budget = MAX_WORKSPACE_BYTES + 1
    with path.open("rb", buffering=0) as handle:
        hint = max(0, os.fstat(handle.fileno()).st_size)
        head = handle.read(min(hint + 1, budget))
        if len(head) > MAX_WORKSPACE_BYTES:
            _refuse_oversized_document(head)
        if len(head) < budget:
            chunk = handle.read(min(_READ_CHUNK_BYTES, budget - len(head)))
            if not chunk:
                _refuse_oversized_document(head)
                return head
            if len(chunk) > MAX_WORKSPACE_BYTES - len(head):
                raise WorkspaceError(
                    f"workspace document is larger than {MAX_WORKSPACE_BYTES} bytes"
                )
            data = bytearray(head)
            data += chunk
        while len(data) <= MAX_WORKSPACE_BYTES:
            chunk = handle.read(min(_READ_CHUNK_BYTES, budget - len(data)))
            if not chunk:
                break
            data += chunk
    _refuse_oversized_document(data)
    return bytes(data)
```

- `hint` is `max(0, st_size)`, never a refusal. FIFOs, sockets and procfs report 0, so the first
  request is 1 byte and the loop does the work. A 1 GiB regular file asks for `MAX + 1`, so the
  first read is capped at 16,777,217 bytes. Nothing is preallocated at MAX size: the first read
  asks for `min(hint + 1, cap + 1)`, so a 1 KiB document allocates about 1 KiB plus the 64 KiB
  EOF read.
- `buffering=0` makes each `read` one raw read, so a short return is real and the loop is
  exercised, not hidden by a buffered reader that fills to the requested count. The loop stops at
  EOF and requests at most `MAX + 1 - len(data)`, so the buffer never exceeds `MAX + 1`.
- The first read is the head. If it is over the cap, the decision refuses on the head before any
  copy. If it is under the cap and the next small chunk is empty, the file is at cap or short and
  the seam returns the head directly, with no second cap-sized object. If that chunk would push
  the total over the cap, the seam raises the delivered text on the head alone, again with no
  cap-sized copy. Only a genuine growth stream builds the `bytearray` accumulator.
- The accumulator is one `bytearray` extended in place. `data += chunk` grows it amortized
  O(bytes), so the bookkeeping is O(1) in the number of fragments, not O(fragments). There is no
  list and no join.
- The refusal path and the valid at-cap regular path are about 1 x cap: the first read's `bytes`
  object is the one decision's input and the returned object, and neither path allocates a
  second cap-sized buffer. The growth path may copy when it builds the accumulator.
- The one decision stays `len(data) > MAX_WORKSPACE_BYTES` in `_refuse_oversized_document`
  (`:1298-1300`). An over-cap read calls the helper on the head, a short or at-cap read calls it
  on the head before returning, and the growth path calls it on the accumulator after the loop.
  The helper only calls `len`, so no call makes a full copy. The hint, the requested size and the
  file position never refuse.
- `_refuse_oversized_document(data: bytes)` keeps its `bytes` annotation for the delivered
  callers and is called with a `bytearray` from the growth path. Only `len` is used, so the two
  call shapes are interchangeable. The growth crossing raises the exact delivered text directly
  because the head alone is within the cap and the helper cannot refuse on it.
- The caller gets exactly the bytes consumed. Rows pin `len(data)` and `tell()` or the returned
  object length, not the arguments of a mocked `read`, except for the read-count spy, which pins
  the requested count.
- The signature `_read_document(path: Path) -> bytes` is unchanged. Private wrappers in the test
  bootstrap and the scale vectors keep counting.
- The loader keeps `_refuse_oversized_document(data)` at `:455` as the delivered invariant and
  monkeypatched-cap guard. A row monkeypatches the seam to return `MAX + 1` and asserts the loader
  still raises the delivered text. On seam output it cannot fire, so the seam's own call is
  load-bearing; the patch pre-lock row is its mutation pairing.
- `MAX_WORKSPACE_BYTES` is read at call time, so a monkeypatched cap still sizes the read. The
  read is read-only: no staging, no write, no unlink, and the document stays byte-identical. A
  refusal builds no object from the bytes.

Boundary. A cap document returns 16,777,216 bytes, `len(data) > MAX` is false and the document
parses as today. Cap + 1 refuses after 16,777,217 bytes, and `tell()` is 16,777,217. A source
longer than cap + 1 is never read past `MAX + 1`. The real-cap control is a sparse NUL file, so it
proves the read size and the decision, not a valid parse. The boundary proof is the monkeypatched
small-cap row, where cap - 1 and cap documents parse through the loader and the patch read, and
cap + 1 refuses with the exact text. A stale hint only sizes a request: a file that grew after
`fstat` is caught by the loop, a file that shrank returns a short read and EOF, and a FIFO with
`st_size` 0 reads 1 byte first and then chunks.

## 5. Call sites, order and the save fold

| Site | Today | After |
| --- | --- | --- |
| `_load_workspace_core:452` | reads all, then `:455` refuses | refuses at the read, same text |
| `discover:1191` | appended to `errors`, exit 2 | identical row, text, exit 2 |
| `apply_patch:1491` | reads all, then the SHA check | refuses before `expected_sha256` and the SHA |
| `apply_patch:1529` (non-dry) | reads all, then `!= current` | refuses under the lock before the compare |
| `save_workspace:1332` | canonical cap, unchanged | unchanged |
| `save_workspace:1335` | bare expected read, now folded | reads `min(len(expected_bytes) + 1, st_size + 1)`, then 64 KiB chunks on growth |
| dry-run arm `:1538` | unchanged | unchanged, inherits the `:1491` refusal |
| `init --force` (`rungraph_cli.py:200-201`) | `copy2` plus expected read | excluded, section 7 |
| SQLite digest (`workspace_db.py:130`, `:202`) | expected read | excluded, section 7 |

The patch order is the pin:

1. format and version (`:1486-1487`);
2. non-empty operations (`:1489-1490`);
3. bounded initial read and size refusal;
4. `expected_sha256` presence and SHA compare (`:1493-1498`);
5. operations, model and reference validation (`:1499-1526`);
6. lock (`:1528`), only when not a dry run;
7. bounded under-lock read and size refusal, only when not a dry run;
8. stale compare (`:1529-1530`), then the `save_workspace` call at `:1531`, only when not a dry
   run.

Steps 6 to 8 are inside the `if not dry_run` branch, so a dry run keeps step 4 as its only SHA
check and then runs the dry-run size arm after step 5.

A malformed patch keeps `patch must be a rungraph-patch 0.1 document` or `patch needs a non-empty
operations list`, because those checks run first. The initial over-cap read can refuse before the
`expected_sha256` check, so a direct caller with no SHA and an over-cap document gets the size
text, not `expected_sha256 is required when the workspace document exists`. On the non-dry path,
a within-cap stale document still wins over an oversized proposed result: the compare at
`:1529-1530` runs before the `save_workspace` call at `:1531`, whose canonical check is `:1332`.
That compare runs only inside `if not dry_run`, and the dry-run size arm is the `else` branch at
`:1532-1538`, so the two are mutually exclusive and never run in sequence. A direct `apply_patch`
caller receives the `WorkspaceError` that carries the exact text, with the document intact and no
staging or write. On the CLI, `_author` catches that exception and returns the authoring envelope
with `error.code: "refused"`, the command name in the envelope `command` field, and exit `2`; the
`command` field is an envelope field, not a refusal code. A `--dry-run` inherits the `:1491` size
refusal with the same text and exit and prints no plan, because its only SHA check is the initial
one at step 4.

The shrink case is recorded in section 6. A direct `apply_patch` caller whose current document is
over the cap and whose patch would shrink the result below the cap succeeds today, because the
full document is loaded, the SHA matches, the operations shrink the loaded model, and
`save_workspace` sees a canonical result built from that model under the cap. After the bounded
read the same call raises `WorkspaceError` at `:1491` with the delivered size text before any
operation runs or any result size is computed, and the CLI `_author` handler maps it to the
authoring envelope with `error.code: "refused"` and exit `2`. The read is size-first at that read
even for a shrinking patch.

The `save_workspace:1335` residual is folded as its own bounded read:

```python
if expected_bytes is not None:
    try:
        with path.open("rb") as handle:
            limit = len(expected_bytes) + 1
            size = max(0, os.fstat(handle.fileno()).st_size)
            first = min(limit, size + 1)
            current = bytearray(first)
            count = handle.readinto(current)
            del current[count:]
            while len(current) < limit:
                chunk = handle.read(min(_READ_CHUNK_BYTES, limit - len(current)))
                if not chunk:
                    break
                current += chunk
    except OSError:
        current = b""
    if current != expected_bytes:
        raise WorkspaceError("stale workspace document; retry")
```

- Equality is preserved. Equal reads `len(expected)`; shorter reads fewer; longer reads
  `len(expected) + 1`, which can never equal. A 1 GiB file with a small expected reads small.
- The first request is `min(len(expected_bytes) + 1, st_size + 1)`, not always
  `len(expected_bytes) + 1`. A short on-disk file allocates by its own size, so a 290-byte file
  against a 67 MiB expected asks for 291 bytes and refuses stale rather than reserving 67 MiB.
  A file that grew after `fstat` is caught by the loop, which continues in 64 KiB chunks up to
  `len(expected_bytes) + 1`.
- The fold allocates the on-disk-sized first buffer, not a second expected-sized buffer. It does
  not add one byte to the caller's buffer. A small expected allocates small, and a direct
  caller's large expected is already resident, so the read adds a buffer of at most the on-disk
  size plus one byte.
- `except OSError: current = b""` and the stale text are unchanged, including the open-error
  swallow. Rows cover equal, shorter, longer, `OSError`, a 1 GiB on-disk file with a small
  expected, and a 290-byte file against a 67 MiB expected under a 24 MiB headroom.
- On the CLI patch path `expected_bytes == current` from the seam, so this read is at most
  `MAX + 1`.
- A direct caller that passes a 1 GiB `expected_bytes` already holds it; the read allocates a
  first buffer of at most `min(1 GiB + 1, st_size + 1)`, and that residual is unbounded by the
  cap (section 7).
- A direct caller with `expected_bytes` on a FIFO is an unrecorded exotic residual: the open
  blocks until a writer opens, then the bounded loop reads up to `len(expected_bytes) + 1` bytes
  or blocks for more, so the outcome is writer-dependent and the fold neither asserts nor claims
  a bound for it.

The `apply_patch` peak is not one buffer. Before the lock, `current` (the returned document, up to
16 MiB) is held. The non-dry path then takes the under-lock read. During accumulation the live set
is the first `current`, the second accumulator and the final nonempty chunk. On success the empty
chunk ends the loop and the returned bytes are allocated after it, so the accumulation path's
peak is its accumulator plus the returned bytes, with no final chunk resident, about two caps
above the first `current`; the at-cap direct-return read is about 1 x cap. That read is compared
and released before the save. `save_workspace` then builds
`canonical_document(document)` (up to 16 MiB) and re-reads `min(len(expected_bytes) + 1,
st_size + 1)` (up to 16 MiB + 1 for an equal on-disk file), so the pre-lock current, the canonical
data and the re-read can be co-resident: at least three bounded buffers, up to about 48 MiB, plus
the model and manifests. The seam's own transient at the cap is the first read's head, returned
directly; the growth path may add an accumulator copy. The returned bytes are the `current`
already counted. This is indicative, not a bound.

## 6. Public behavior and fixed texts

The delivered stale-first sentence is reworded, not supplemented. Exact wording:

> An in-cap stale document keeps `stale workspace document; retry`. A document over the cap at
> either patch read (the initial read or the under-lock read) is refused with `workspace document
> is larger than 16777216 bytes`, refused, exit 2, at that read and before the stale check, even
> when the patch would shrink the result below the cap. The dry-run size arm stays after
> `_validate_refs`.

The refusal vocabulary is unchanged: the same text, `error.code` values, exit `2` and envelope.
Six outcomes change and are recorded:

1. The precedence for an over-cap document at a patch read. It is refused at that read, before
   the stale check, where the delivered route loaded the full document first.
2. The former `MemoryError`, traceback and exit `1` under memory pressure, which becomes the
   delivered refusal with the size text and exit `2`.
3. The shrink case: a direct patch caller with an over-cap current document and a would-shrink
   patch goes from success to a `WorkspaceError` with the size text; the CLI maps that exception
   to the refused envelope and exit `2`, described below.
4. The FIFO writer error: a writer can now receive `EPIPE` or `SIGPIPE` where the delivered read
   drained the pipe, described below.
5. The save fold's direct-caller outcomes: a silent save becomes a stale refusal, and a crash on
   a direct save becomes a stale refusal, described below.
6. The over-cap read preempts a later I/O error: a read error that the delivered path would have
   raised after the first cap + 1 bytes is never reached, so the delivered `cannot read` becomes
   the size refusal. The code is unchanged and the row is the after-the-limit injection row.

Outcome 5 is a fifth outcome and not part of outcome 2. Outcome 2 is the load read's exit-1
`MemoryError` becoming the delivered size refusal. Outcome 6 is the read-order consequence of
outcome 1 and not a new text. The old broad sentence "a document that is both stale and over-cap
is stale" is false after this change and is replaced in all three public places, not left
standing beside a qualifier.

Shrink-patch behavior. A direct `apply_patch` caller whose current document is over the cap and
whose patch would shrink the result below the cap succeeds today. After the bounded read the same
call raises `WorkspaceError` at `:1491` with the delivered size text before any operation runs or
any result size is computed; the CLI `_author` handler maps that exception to the authoring
envelope with `error.code: "refused"` and exit `2`. The read is size-first at that read even for a
shrinking patch. The public note and a test row state this success-to-refusal change.

FIFO writer behavior. A writer that streams an over-cap FIFO well past cap + 1 can now get
`EPIPE` (or `SIGPIPE` on a writer that leaves the default disposition) once the seam refuses and
closes, where the delivered all-bytes read drained the pipe and the writer completed. A measured
writer of 2 x cap + 2 bytes receives `EPIPE` and exits `3` under the bounded seam, against
`DRAINED`, exit `0`, under the delivered read. A writer whose stream ends within about one pipe
buffer past cap + 1 can still complete; a writer of exactly cap + 2 bytes drained and exited `0`.
A writer that writes one byte per `write` reaches the same `EPIPE` outcome once the reader refuses
and closes. The reader refusal is unchanged and the writer-side error is possible, not guaranteed.
This is a public behavior note, pinned by POSIX rows that use a long stream and a one-byte writer.

Save-fold direct-caller behavior. First, a fair one-byte reader returns one byte for the first
read and raises `OSError` on the next. With `expected_bytes = b"y"` the delivered read is
`path.read_bytes()`, which reads all bytes in one call, receives the one byte and never reaches
the later error, so the byte equals the expected and the save proceeds. It does not ask for
`len(expected_bytes) + 1`. Under the bounded fold the first request is
`min(len(expected_bytes) + 1, st_size + 1)`, then the loop asks again, reaches the `OSError`, the
swallow sets `current = b""`, and the call raises `stale workspace document; retry`. Second, under
a 700,000 KiB address-space limit, a 1 GiB on-disk document with a small expected raises
`MemoryError` today because the delivered read reads the whole file, and refuses stale under the
fold because the fold reads only `min(len(expected_bytes) + 1, st_size + 1)` bytes. Third, under a
24 MiB headroom, a 290-byte on-disk file against a 67 MiB expected refuses stale under the new
`fstat`-hinted fold, which reads `min(limit, st_size + 1)` = 291 bytes. The `MemoryError` belongs
to the `90d7fea` fold's first allocation, which reserved `len(expected_bytes) + 1`, or 67 MiB + 1;
the delivered base also refuses stale on this file, because `path.read_bytes()` reads the 290
bytes and the equality check fails. The row is a regression guard for the `fstat` hint,
not a base-to-head change. All three are recorded here and pinned by rows. The open-error swallow
and the stale text are unchanged.

Text, `error.code`, exit `2`, envelope and the 16 MiB cap are unchanged. No new text, error code,
exit, envelope or cap is introduced. The broader claim that there is no public behavior change is
not correct and is not made: the refusal vocabulary is unchanged, but the precedence, the shrink
success-to-refusal, the FIFO writer error, the former exit-1 crash outcome and the save fold's
direct-caller swallow and crash outcomes change.

## 7. Exclusions and residuals

The unit does not bound every workspace read and does not bound the whole patch transaction. Out
of scope and named:

- `init --force` (`rungraph_cli.py:200-201`), `shutil.copy2` plus `expected = path.read_bytes()`.
- The SQLite digest reads (`workspace_db.py:130`, `:202`).
- The SQLite document read `workspace_db.py:274`
  `_read_document(connection: sqlite3.Connection)` and `db_import.py:233`
  `_read_document(connection: sqlite3.Connection, schema_version: str)`.
- `_strict_document`, the directory readers and the manifest readers.

Two residuals are named and not asserted as bounded:

- The save fold's direct-caller large expected: a direct caller passing a 1 GiB
  `expected_bytes` already holds it, and the fold's first request is at most
  `min(1 GiB + 1, st_size + 1)`, so a short on-disk file allocates small but an
  equal 1 GiB file still allocates a second 1 GiB buffer.
- The save fold's direct-caller FIFO: the outcome depends on the writer, as section 5 states.

The canonical result, the loaded model and the member manifests keep their delivered memory. No
admission or new cap is claimed.

## 8. Tests and mutation probes

The feature PR adds default-suite rows and names the opt-in rows:

1. Small-document `tracemalloc`: a 969-byte valid document through the seam alone peaks at about
   66,795 to 66,977 bytes (about 65.2 to 65.4 KiB), the seam and loader peak, under 1 MiB. The
   peak is the 64 KiB EOF read, not the document. A complete `validate --json` in process is a
   different measurement and peaked about 1.12 to 1.2 MiB on the same fixture, so the sub-1 MiB
   assertion targets the seam only and a CLI row records its own peak without that assertion.
2. Named bands: `tests/test_full_set_decomposition.py:1693` and
   `tests/test_row_route_streamed_load.py:934` stay green. An unconditional `MAX + 1` allocation
   probe fails both and row 1.
3. Read-count spy: a `Path.open` proxy whose `read(n)` (and `readinto(buffer)` for the save
   fold) records every requested count and delegates. Load an over-cap document (cap + 1 bytes is
   enough) and assert the exact request list is `[MAX_WORKSPACE_BYTES + 1]`, every request is at
   most `MAX + 1`, and the total returned bytes are at most `MAX + 1`. The at-cap row asserts
   `[CAP + 1, 1]`, the head read plus the one-byte EOF probe, and the 969-byte row asserts
   `[970, 64 KiB]`. The assertion compares the whole recorded request list, not just the first
   count, with the message "the exact request list does not match". Restoring the delivered bare
   read records no request and fails; `read(MAX + 2)` fails the exact count. This row runs on
   every platform, with no `/proc` and no address-space limit. The same direct call asserts
   `WorkspaceError` with the exact size text at cap + 1.
4. Boundary at a monkeypatched small cap: cap - 1 and cap parse, cap + 1 refuses with the exact
   text, for the loader and the initial patch read; at-cap bytes are identical to the base.
5. Routes: `validate`, `graph` and `report` keep the pinned envelope, text, exit `2` and
   `error.code: "workspace"`. CLI `discover` prints `rungraph-discover` with
   `errors: ["workspace document is larger than 16777216 bytes"]` and exit `2`.
6. Loader defensive `:455`: a seam monkeypatched to return `MAX + 1` still raises the text.
7. Patch pre-lock: an over-cap read at `:1491` refuses with the size text, no staging, write or
   member read, and the document intact; on the CLI it exits `2`. A missing SHA gets the size text
   before the SHA requirement; a dry run gets the size text, no plan, exit `2`. The shrink row: a
   direct caller with an over-cap current document and a would-shrink patch gets `WorkspaceError`
   with the size text at the read, no operations, document intact, and the CLI maps it to the
   refused envelope and exit `2`; an in-cap stale document keeps the stale text.
8. Growth injection points, all through `apply_patch`: growth after the loader returns and before
   `apply_patch` starts refuses at the initial patch read; growth after that read and before the
   lock refuses at the under-lock read; growth under the lock also refuses there. Each refusal
   keeps the size text, not stale, the lock released and the document intact. Going through
   `apply_patch`, not the loader, keeps the loader `:455` check from masking the hint mutant.
9. Preserved stale rows keep the stale text, and a within-cap stale document with an oversized
   proposed result keeps stale.
10. A raw reader returning 1 byte and then more is coalesced in the accumulator; `len` and
    `tell()` are pinned. Growth before EOF is the same loop.
11. FIFO pair: at cap succeeds when the writer closes; cap + 1 refuses with the writer held open
    after writing cap + 1 bytes, so the reader must refuse before the writer closes. A mutant that
    asks for cap + 2 blocks on the open writer and fails the row by timing out, not by passing
    after the writer closes. The `EPIPE` row and the one-byte-writer row record the possible, not
    guaranteed, writer error. Open errors keep the three delivered texts, and a loader directory
    row stays. The FIFO rows call `_read_document` directly, or go through `apply_patch`, not the
    loader, so the loader `:455` check cannot mask the read regression.
12. Injected mid-read errors: the fake honors every requested size and raises only past the
    injected prefix. Before the limit keeps `cannot read`; beyond the limit is never reached and
    the size refusal wins, with the failing read asserted not called rather than a fake-specific
    call count.
13. `save_workspace`: equal, shorter, longer, the `OSError` swallow, and a 1 GiB on-disk file
    with a small expected that reads small and refuses stale. The save-site read-count spy pins
    the first request as `min(len(expected_bytes) + 1, st_size + 1)` and no `read(-1)`; the
    1 GiB row carries the same spy, and a short-file cell pins an 11-byte first request against
    a 401-byte limit. Fifth-outcome rows: a fair one-byte reader returns one byte for the first
    request, whatever its size, then raises `OSError` on the next; with a one-byte expected the
    true base `path.read_bytes()` fold receives the byte in its one unsized read, never reaches
    the error, and stages the saved file, while the bounded fold asks again by the on-disk hint,
    reaches the error, swallows it and refuses stale. Under the 700,000 KiB limit, a 1 GiB
    on-disk document with a small expected raises stale under the fold where the delivered path
    raises `MemoryError`; and under a 24 MiB headroom, a 290-byte file against a 67 MiB expected
    refuses stale with no `MemoryError`. The last two rows are Linux only.
14. Sustained short-read killing row, `tracemalloc`, opt-in. A one-byte-per-call fake at the
    real cap runs the CLI `validate`: the seam refuses at cap + 1 with the exact size text,
    exit `2`, no traceback or `MemoryError`, and a seam peak under 2 x cap, measured 16,527 KiB
    in the fix-round run. The list-and-join form peaks about 1,466,473 KiB and fails the bound.
15. Sustained short-read, `VmHWM`, 3.6 s, Linux only. The same one-byte stream at the real cap
    under 700,000 KiB: exact size text, exit `2`, no traceback or `MemoryError`, and a `VmHWM`
    delta under 2 x cap, measured about 15.7 to 16.3 MiB. The list form dies with `MemoryError`.
16. Pins: the signature `_read_document(path) -> bytes`, counted document reads in the full-set
    scenario, and both tracer wrappers still counting. The db-check harness patches
    `pathlib.Path.read_bytes` at `tests/test_db_check_export_load.py:638-653` with
    `_counted_read_bytes` counting the document path; on the bounded seam with no test edit, 13
    rows fail, the first at `:309` (`assert counts["document_reads"] == 2`), because the seam does
    not call `Path.read_bytes`. The feature PR must edit that test file explicitly: a wrapper that
    counts the bounded seam when present and the SQLite digest read once each, keeps the old-source
    fallback and the existing failure-path counts. Those 13 rows are the reason the edit is
    required, not optional. The count observes the seam call only, not the save fold, and
    `test_head_row_is_the_delivered_output` is a named regression.
17. Opt-in Linux row: a fresh child imports the CLI, sets the address-space limit to 700,000 KiB
    and runs `validate` on the 1 GiB sparse document; it asserts the exact envelope, size text,
    exit `2` and no traceback or `MemoryError`. Windows skips because the limit does not exist
    there.
17b. Opt-in Linux row, 24 MiB headroom: the parent pre-creates the 16 MiB file, then a fresh
    child sets `RLIMIT_AS` to its current `VmSize` plus 24 MiB and reads the existing file. A
    cap + 1 document refuses with the size text and exit `2`, and an at-cap direct `apply_patch`
    reaches the `expected_sha256 is required when the workspace document exists` check instead
    of raising `MemoryError`. The refusal path and the valid at-cap path fit because each is
    about 1 x cap. No child serializes the fixture after the limit is set.
17c. Opt-in Linux row, 24 MiB headroom, growth: the parent pre-creates the at-cap file, and the
    child's reader grows it to cap + 1 after the seam's first read returns. The seam must refuse
    with the exact size text, not `MemoryError`, because it raises on the head plus chunk
    crossing before any cap-sized copy.
18. Determinism: every fixture is fixed, the sparse NUL sizes and the 969-byte document, and no
    row uses an RNG. The one-byte fake is deterministic by construction.

Mutation probes, eleven pairings, each numbered and each with a row that must fail:

| # | Probe | Row that must fail |
| ---: | --- | --- |
| 1 | Restore the delivered bare read in the seam, or restore it only at one call site | seam restore: read-count spy and the 1 GiB address-space row; a call-site-only restore at `:1491`: patch pre-lock over-cap row; at `:1529`: under-lock growth row |
| 2 | Allocate `read(MAX + 1)` unconditionally | small-document `tracemalloc`; both named bands |
| 3 | Read `MAX + 2`, or decide at `MAX + 1` | read-count spy exact count; cap + 1; a source longer than cap + 1 |
| 4 | Delete the seam's `_refuse_oversized_document(data)` call, or move the refusal to the caller | a direct `_read_document` assertion that cap + 1 raises `WorkspaceError` with the exact text; patch pre-lock over-cap row (the loader `:455` check masks it, so no loader row can) |
| 5 | Decide on the `fstat` hint | FIFO pair called through `_read_document` or `apply_patch`, not the loader, so the loader `:455` check cannot mask it; growth after a stale hint |
| 6 | Drop the short-read loop | short then more; growth before EOF; sustained one-byte rows |
| 7 | Restore the expected read in the save fold, or allocate `len(expected) + 1` for the first request | save-site read-count row for both; the 290-byte short-file row for the allocate variant, while the `read_bytes()` variant still refuses stale on the short file |
| 8 | Drop the bounded under-lock read | under-lock growth row only, not the pre-lock growth row |
| 9 | Change `>` to `>=` | at-cap byte identity |
| 10 | Return the list of fragments and join before the refusal | the `tracemalloc` killing row and the address-space row; outcome-only rows are not enough |
| 11 | Bypass a within-cap stale compare | the in-PR in-cap stale row with an oversized proposed result |

The opt-in rows are Linux only where `/proc` or an address-space limit is used. No row asserts a
time budget or a new bound.

## 9. Measurement

The feature records one fresh child per row, `tracemalloc` off, `VmHWM` reset through
`/proc/self/clear_refs`, a fresh child per size and mode, and no limit except where stated. The
figures in section 2 are the corrected ones:

- Baseline: one label, 1,023.77 MiB, on the 1 GiB delivered row. The re-check at 1,023.87 MiB is
  the same baseline within run noise and is named, not used as a second label. The 683.59 MiB
  `MemoryError` is separate. The slope label is `DELTA_PER_FILE_MIB = 1.0`, and under the bounded
  seam the same constant is 0.
- The bounded refusal table is flat from 16,228 to 16,336 KiB across the four over-cap sizes,
  about 0.99 x cap, because the first read's `bytes` object is the decision's input and no second
  cap-sized copy is made on the refusal path. The valid at-cap read is 16,388 KiB, about
  1.0002 x cap, because the seam returns the first read's `bytes` directly. The at-cap seam read
  is about 16,777,860 bytes under `tracemalloc`, not a parse, and is the same order as the
  `VmHWM` row.
- At-cap modes: the delivered at-cap row is 31.50 MiB and includes the JSON decode attempt that
  refuses with `not valid JSON`; the bounded at-cap row is 16.00 MiB and is a read-only seam
  control. The two are different modes and are not compared.
- The 24 MiB headroom rows: a cap + 1 document refuses with the size text and exit `2` at about
  1 x cap, an at-cap direct `apply_patch` reaches the SHA requirement instead of `MemoryError`,
  and a file grown from cap to cap + 1 after the first read refuses with the size text, not
  `MemoryError`. The refusal, at-cap and crossing paths fit in the headroom; no cell is asserted
  as a memory figure.
- The sustained one-byte rows: the `tracemalloc` row peaks 16,527 KiB in the fix-round run and
  costs about 35 s, so it is opt-in or kept cheap; the `VmHWM` row under the 700,000 KiB limit is
  the 3 s row at 16,452 KiB (16.07 MiB). Both refuse. The list form is 1,458,196 KiB `VmHWM`
  unbounded, about 1,466,473 KiB under `tracemalloc`, and raises `MemoryError` under the limit.
  The under-2 x cap bound is for the one-byte stream only.

No figure here is a bound, no admission is claimed, and no sentence extends the 300 MiB or 2.5x
claim. The 16 MiB at-cap control is size-only and is not a valid parse.

## 10. Documentation changes

The docs-first PR amends the fifteen public anchors below. The set is complete: the two patch
statements, the README, the full-set and single-pass residual lines, the discover sketch, refusal
order, memory table, order note and residual, and the db-check and row-route residual lines.

1. `docs/rungraph-workspace.md:286-288`: replace the sentence "a document that is both stale and
   over-cap is stale" with the section 6 blockquote. An in-cap stale document keeps the stale
   text.
2. `docs/rungraph-workspace.md:304-316`: the loader reads at most 16,777,217 bytes through the
   bounded seam, and the cap check runs at the end of that read, before decode.
3. `docs/write-side-cap-rfc.md:196-210` and `:372`: reword the section opening, the Authoring
   non-dry row, the Authoring dry-run row, the "Authoring is stale-first" paragraph and the
   "Authoring non-dry stays stale-first" bullet to the section 6 wording. The dry-run size arm
   stays after `_validate_refs`.
4. `README.md:446`: replace "the non-dry path keeps the stale check first" with the qualified
   rule: in-cap stale keeps stale, an over-cap document at either read is size-first at that read,
   including a shrink patch.
5. `docs/full-set-decomposition-rfc.md:223-228`: replace the bare-read description and the direct
   document-read reference with the bounded seam and the delivered `WorkspaceError`. Keep the
   `apply_patch` references at `:1471` and `:1505`, the RFC's declared `c699c12` base, including
   the same pair at `:207` and `:210`, and note that the current code line numbers have moved and
   this RFC carries the current anchors.
6. `docs/full-set-decomposition-rfc.md:493`: change the residual label from a pre-cap document
   parse to a pre-cap document read. Mark that read as specified by this RFC with the implementation
   landing in the pre-cap read feature, keep the per-manifest byte cap or refusal before parse as the
   residual, and keep its "new public behavior" sentence.
7. `docs/full-set-decomposition-rfc.md:509`: replace the bare-read description with a bounded read
   that raises the delivered size error. Keep the existing `try` and under-lock compare sentences.
8. `docs/discover-declared-load-rfc.md:154-158`: replace the sentence that puts the cap check after
   a full read with the bounded read and the cap check at its end, before decode.
9. `docs/discover-declared-load-rfc.md:56`: replace the section 3.1 sketch's direct document read
   with `data = _read_document(path)`.
10. `docs/discover-declared-load-rfc.md:303`: the memory-table row becomes "the document read into
    `bytes` at the seam, at most cap + 1 bytes, refused at the read", and no longer says the
    allocation tracks the file size.
11. `docs/discover-declared-load-rfc.md:320`: the order note becomes "read, then the cap at the end
    of that read, then decode". Delete both clauses that describe a full read before the cap.
12. `docs/discover-declared-load-rfc.md:520`: the residual bullet says the cap bounds the read, not
    the bytes after it.
13. `docs/db-check-export-load-rfc.md:257`: the residual says the document read is bounded at the
    seam before the byte-cap check.
14. `docs/row-route-streamed-load-rfc.md:218`: the residual says the document read is bounded at the
    seam before the byte-cap check.
15. `docs/single-pass-detail-rfc.md:506`: change the residual's pre-cap parse label to a read. Mark
    the document read as specified by this RFC with the implementation landing in the pre-cap read
    feature and keep the per-manifest byte cap and refusal as the residual.

The docs-first PR also runs the fixed stale-wording grep over `docs/` and `README.md`. Every hit
outside the fifteen anchors is either a different read, a true description of an excluded reader,
an in-scope document-read statement that is kept, such as `docs/db-check-export-load-rfc.md:159`,
or this RFC's own description of the defect and the fixed texts, and each is listed with its
reason in the PR body. The anchor set above is complete.

## 11. Verification and delivery order

The order is fixed:

1. This docs-first PR lands the RFC and the fifteen anchors. It changes no source, test, schema,
   cache, export, flag, writer, release or authority.
2. The docs PR must be green on the six required CI jobs: Ubuntu and Windows on Python 3.10 and
   3.14 with the newest dependencies, plus Ubuntu and Windows on Python 3.10 with the minimum
   pinned dependencies. The workflow also runs a macOS Python 3.12 job in the same pytest matrix;
   the six jobs above are the required jobs `CONTRIBUTING.md` names. The docs PR also runs
   `tests/test_docs_contract.py` and the seven-phrase grep. The repository has no separate link
   checker; every relative link in the amended pages resolves, and the docs contract suite is the
   automated check.
3. The docs PR merges, then the feature PR starts from the merged docs commit. No code lands
   before the docs PR merges.
4. The feature PR carries the seam, the save fold, the default and opt-in rows, the read-count
   spy, the short-read killing rows, the FIFO one-byte writer, the save-site read count, the fifth
   outcome rows, the explicit db-check harness edit at
   `tests/test_db_check_export_load.py:638-653`, the probes and the one-run measurements.
5. The feature branch runs the full default suite in a clean HOME, so local git identity
   configuration cannot alter captured CLI output. A prototype run of the full default suite on
   this seam, with the db-check harness edit and a clean HOME, recorded 7,616 passed, 336 skipped,
   223 deselected and 7 subtests in 255.60 s. The feature records its own fresh run; the prototype
   figure is one run and not a bound.
6. The docs-first PR precedes the feature PR, and the feature PR must be green on the same six
   required checks before merge. The design marker is added in the docs-first PR at the
   full-set, single-pass, db-check and row-route anchors. This feature PR flips those markers to
   delivered by the pre-cap read feature, keeps the per-manifest residual, and records the
   post-merge confirmation of the full-set residual as the remaining check.

## 12. Decisions requested

None. The design is fixed: the bounded `fstat`-hinted first-read seam, the 64 KiB growth chunk,
the bytearray growth accumulator, the one `len(data) > MAX` decision in
`_refuse_oversized_document`, the save fold, the six recorded outcomes, the exclusions and the
fifteen anchors. No alternative is open for selection.

## 13. Non-goals

No new cap, refusal text, error code, exit, envelope, timeout or budget. `MAX_WORKSPACE_BYTES`,
`PEAK_BUDGET_MB = 300.0`, `RATIO_BUDGET = 2.5`, `MAX_MEMBERS` (10,000),
`NESTING_BUDGET_MB = 200.0`, `CONSTRUCTION_LIMIT_BYTES = 144_004_437`, `MAX_FILE_BYTES` (50 MiB)
and every exit and timeout stay unmoved. No admission is claimed and no sentence here extends the
300 MiB or 2.5x claim. No per-manifest cap, no streaming rewrite of the patch transaction and no
change to the canonical writer.

P7 holds verbatim: "S3P3P7 PARTIAL/SAFETY HOLD. Real directory writes and public activation
remain NO-GO pending a separately reviewed design and independent adjudication."
