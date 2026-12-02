"""Linux resident-memory measurement harness for the scale vectors.

One child process per vector. The parent builds every fixture, writes a
``spec.json`` beside the artifact root and starts ``sys.executable -c`` with an
absolute prepare deadline. The child arms one ``SIGALRM`` before importing the
project, prepares the fixture, resets the kernel peak counter through
``/proc/self/clear_refs``, runs exactly one operation and reports post-reset
``VmHWM`` values as one JSON object.

The counters are ``VmRSS`` and ``VmHWM`` from ``/proc/self/status``. The reset
writes ``5`` to ``/proc/self/clear_refs``, which sets ``VmHWM`` to the current
``VmRSS``. ``baseline_kb`` is the post-reset ``VmHWM`` and ``peak_kb`` is the
same counter after the operation, so ``delta_mb`` is peak additional resident
memory, not a lifetime allocation total.

This module is a test helper. It never writes production code, changes a cap or
changes a finding.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
PROJECT_PATHS = (
    REPO / "src",
    REPO / "packages" / "runevidence-tensorboard" / "src",
    REPO / "tests",
)

STATUS_PATH = Path("/proc/self/status")
CLEAR_REFS_PATH = Path("/proc/self/clear_refs")
MEMINFO_PATH = Path("/proc/meminfo")

# The delivered address-space ceiling (tests/test_tensorboard_events.py).
ADDRESS_SPACE_LIMIT = 2_500_000 * 1024

# A reset that leaves a larger gap did not take effect. Linux split-RSS
# counting can move VmHWM by a few hundred KiB, so the tolerance is not zero.
RESET_TOLERANCE_KB = 512

# A few hundred KiB of noise can push the peak below the baseline.
DELTA_FLOOR_MB = -0.5

RESET_DEADLINE_S = 10.0
CHILD_MARGIN_S = 30.0

SKIP_EXIT = 77
REQUIRED_ENV = "RUNEVIDENCE_SCALE_REQUIRED"
WORKSPACE_FULL_ENV = "RUNEVIDENCE_SCALE_WORKSPACE_FULL"
# Additive test-support seam: when set, the child imports the project from
# this source root instead of this checkout. It is inert when unset.
SOURCE_ROOT_ENV = "RUNEVIDENCE_SCALE_SOURCE_ROOT"

LINUX_ONLY_REASON = "VmHWM and clear_refs are Linux-only"

REPORT_KEYS = frozenset(
    {
        "delta_mb",
        "seconds",
        "baseline_kb",
        "peak_kb",
        "reset_gap_kb",
        "nproc",
        "mem_total_kb",
        "python",
        "kernel",
        "outcome",
    }
)


class PrepareDeadline(Exception):
    """The child spent its one absolute preparation budget."""


class OperationDeadline(Exception):
    """The measured operation exceeded its own deadline."""


class ResetDeadline(Exception):
    """The reset and its proof exceeded the fixed reset deadline."""


class MeasurementError(RuntimeError):
    """A counter is missing or malformed."""


class ScaleUnavailable(RuntimeError):
    """The host cannot provide the counters (exit 77)."""


class ScaleFailure(RuntimeError):
    """A child failed, was killed or wrote no usable report."""

    def __init__(
        self,
        message: str,
        *,
        stdout: str = "",
        stderr: str = "",
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.stdout = stdout
        self.stderr = stderr
        self.payload = payload


class PrepareDeadlineExceeded(RuntimeError):
    """The parent noticed the absolute deadline before launching a child."""


# The child reports a caught ``BaseException`` as
# ``{"outcome": "error", "error": "<Class>: <text>"}`` and exits 6. A child
# ``MemoryError`` is the one accepted record-only residual; a deadline, a
# wrong source root or any other error is still a failed row.
OOM_EXIT_CODE = 6


def memory_failure(exc: ScaleFailure) -> dict[str, Any] | None:
    """Return the recorded OOM outcome when ``exc`` is a child MemoryError.

    Returns ``None`` for every other failure shape so a caller that accepts
    the pre-declared OOM residual can re-raise anything else.
    """
    payload = exc.payload or {}
    if payload.get("outcome") != "error":
        return None
    error = payload.get("error") or ""
    if not error.startswith("MemoryError"):
        return None
    if not str(exc).startswith(f"child exited {OOM_EXIT_CODE}:"):
        return None
    return {"outcome": "oom", "exit_code": OOM_EXIT_CODE, "error": error}


class SessionBuildDeadline(RuntimeError):
    """The cumulative session fixture build exceeded its allowance."""


def _prepare_expired(signum: int, frame: Any) -> None:
    raise PrepareDeadline("prepare exceeded its absolute deadline")


def _operation_expired(signum: int, frame: Any) -> None:
    raise OperationDeadline("the measured operation exceeded its deadline")


def _reset_expired(signum: int, frame: Any) -> None:
    raise ResetDeadline("the reset and proof exceeded their deadline")


def read_vm(status_path: Path = STATUS_PATH) -> tuple[int, int]:
    """Return ``(VmRSS_kb, VmHWM_kb)`` from ``/proc/self/status``."""
    rss: int | None = None
    peak: int | None = None
    try:
        with status_path.open("r", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    rss = int(line.split()[1])
                elif line.startswith("VmHWM:"):
                    peak = int(line.split()[1])
    except OSError as exc:
        raise MeasurementError(f"cannot read {status_path}: {exc}") from None
    if rss is None or peak is None:
        raise MeasurementError(f"{status_path} has no VmRSS and VmHWM")
    return rss, peak


def reset_peak(clear_refs_path: Path = CLEAR_REFS_PATH) -> None:
    """Set the kernel peak counter to the current resident size.

    This is the one reset helper: every measured vector and the reset-proof
    self-test calls it. Removing the write leaves VmHWM at its stale value.
    """
    with clear_refs_path.open("wb") as handle:
        handle.write(b"5\n")


def release_prepare() -> None:
    """Drop what preparation can release before the reset."""
    import ctypes
    import gc

    gc.collect()
    try:
        libc = ctypes.CDLL(None)
        trim = getattr(libc, "malloc_trim", None)
    except OSError:
        return
    if trim is not None:
        try:
            trim(0)
        except (OSError, ValueError):
            pass


def measurement_unavailable() -> str | None:
    """Return the skip reason when the Linux counters are unavailable."""
    if not STATUS_PATH.is_file():
        return "/proc/self/status is unavailable"
    if not CLEAR_REFS_PATH.is_file():
        return "/proc/self/clear_refs is unavailable"
    try:
        read_vm()
    except MeasurementError as exc:
        return str(exc)
    return None


def nproc() -> int:
    return os.cpu_count() or 0


def mem_total_kb() -> int:
    try:
        with MEMINFO_PATH.open("r", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1])
    except (OSError, ValueError):
        return 0
    return 0


def python_version() -> str:
    return platform.python_version()


def kernel_release() -> str:
    return platform.release()


def child_timeout(
    prepare_deadline: float, operation_deadline_s: float, *, now: float | None = None
) -> float:
    """Outer subprocess timeout computed at launch.

    The prepare part is relative to the absolute deadline, so time already
    spent building shrinks the outer timeout instead of being added twice.
    """
    current = time.monotonic() if now is None else now
    return (
        prepare_deadline
        - current
        + RESET_DEADLINE_S
        + operation_deadline_s
        + CHILD_MARGIN_S
    )


def child_environment() -> dict[str, str]:
    environment = dict(os.environ)
    paths = list(PROJECT_PATHS)
    override = os.environ.get(SOURCE_ROOT_ENV)
    if override:
        root = Path(override)
        paths = [
            root / "src",
            root / "packages" / "runevidence-tensorboard" / "src",
            *paths,
        ]
    environment["PYTHONPATH"] = os.pathsep.join(str(path) for path in paths)
    return environment


def run_child(
    spec_path: Path,
    prepare_deadline: float,
    operation_deadline_s: float,
    *,
    fixed_timeout_s: float | None = None,
) -> dict[str, Any]:
    """Run one measurement child and return its JSON report.

    ``prepare_deadline`` is absolute on the shared monotonic clock. A parent
    build that already passed it refuses to launch anything.
    """
    if time.monotonic() > prepare_deadline:
        raise PrepareDeadlineExceeded(
            "the prepare deadline passed before the child could start"
        )
    timeout = (
        fixed_timeout_s
        if fixed_timeout_s is not None
        else child_timeout(prepare_deadline, operation_deadline_s)
    )
    command = [
        sys.executable,
        "-c",
        CHILD_SOURCE,
        "--prepare-deadline",
        repr(prepare_deadline),
        "--spec",
        str(spec_path),
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=REPO,
            env=child_environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ScaleFailure(
            f"child exceeded its {timeout:.1f} s launch timeout",
            stdout=_text(exc.stdout),
            stderr=_text(exc.stderr),
        ) from None
    stdout = _text(completed.stdout)
    stderr = _text(completed.stderr)
    payload = _payload(stdout)
    if completed.returncode == SKIP_EXIT:
        reason = (payload or {}).get("unavailable", "measurement unavailable")
        raise ScaleUnavailable(str(reason))
    if completed.returncode != 0:
        detail = (payload or {}).get("error") or stderr.strip() or stdout.strip()
        raise ScaleFailure(
            f"child exited {completed.returncode}: {detail}",
            stdout=stdout,
            stderr=stderr,
            payload=payload,
        )
    if payload is None:
        raise ScaleFailure("child wrote no JSON report", stdout=stdout, stderr=stderr)
    return payload


def _text(value: bytes | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def _payload(stdout: str) -> dict[str, Any] | None:
    if not stdout.strip():
        return None
    try:
        value = json.loads(stdout)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


CHILD_SOURCE = r'''
import os
import sys
import time
import signal
from pathlib import Path


def _argument(name):
    return sys.argv[sys.argv.index(name) + 1]


_PREPARE_DEADLINE = float(_argument("--prepare-deadline"))
_SPEC_PATH = _argument("--spec")


class _ArmExpired(Exception):
    pass


def _arm_expired(signum, frame):
    raise _ArmExpired()


def _emit(payload):
    import json

    sys.stdout.write(json.dumps(payload))
    sys.stdout.write("\n")
    sys.stdout.flush()


remaining_prepare_s = _PREPARE_DEADLINE - time.monotonic()
if remaining_prepare_s <= 0:
    _emit({"outcome": "prepare-deadline", "remaining_prepare_s": remaining_prepare_s})
    raise SystemExit(4)
signal.signal(signal.SIGALRM, _arm_expired)
signal.setitimer(signal.ITIMER_REAL, remaining_prepare_s)

try:
    import json
    import resource
    import scale_harness

    signal.signal(signal.SIGALRM, scale_harness._prepare_expired)
    _reason = scale_harness.measurement_unavailable()
    if _reason is not None:
        _emit({"unavailable": _reason})
        raise SystemExit(77)
    with open(_SPEC_PATH, "r", encoding="utf-8") as _handle:
        _spec = json.load(_handle)
    _limit = scale_harness.ADDRESS_SPACE_LIMIT
    resource.setrlimit(resource.RLIMIT_AS, (_limit, _limit))
    import scale_vectors
    import runevidence

    # Record the source tree that actually imported, never the requested one.
    # A set override that did not win the import is a failure, not a fallback.
    _package_file = str(Path(runevidence.__file__).resolve())
    _requested = os.environ.get(scale_harness.SOURCE_ROOT_ENV, "")
    _requested_path = str(Path(_requested).resolve()) if _requested else ""
    if _requested:
        _root_path = Path(_requested).resolve()
        try:
            _under = Path(_package_file).is_relative_to(_root_path)
        except AttributeError:  # Python 3.8 fallback, not used here
            _under = _root_path == Path(_package_file).parent or _root_path in Path(_package_file).parents
        if not _under:
            _emit(
                {
                    "outcome": "wrong-source-root",
                    "error": (
                        f"imported package {_package_file} is not under the "
                        f"requested source root {_requested_path}"
                    ),
                    "imported_package": _package_file,
                    "requested_source_root": _requested_path,
                }
            )
            raise SystemExit(6)

    if _spec.get("mode") == "probe":
        _started = time.perf_counter()
        _facts = scale_vectors.run_probe(_spec)
        _seconds = time.perf_counter() - _started
        signal.setitimer(signal.ITIMER_REAL, 0)
        _emit({"outcome": "ok", "seconds": _seconds, "facts": _facts})
        raise SystemExit(0)

    if _spec.get("mode") == "declared_probe":
        # The named declared-load probes keep the preparation timer armed
        # through prepare(), then replace it with the reset and operation
        # timers. The sample and stdout byte length stay in the record.
        _prepare_started = time.monotonic()
        _plan = scale_vectors.prepare(_spec)
        _prepare_seconds = time.monotonic() - _prepare_started
        if time.monotonic() > _PREPARE_DEADLINE:
            _emit({"outcome": "prepare-deadline", "prepare_seconds": _prepare_seconds})
            raise SystemExit(4)
        signal.signal(signal.SIGALRM, scale_harness._reset_expired)
        signal.setitimer(signal.ITIMER_REAL, scale_harness.RESET_DEADLINE_S)
        scale_harness.release_prepare()
        scale_harness.reset_peak()
        _baseline_rss, _baseline = scale_harness.read_vm()
        _reset_gap = abs(_baseline - _baseline_rss)
        signal.setitimer(signal.ITIMER_REAL, 0)
        if _reset_gap > scale_harness.RESET_TOLERANCE_KB:
            _emit({"outcome": "clear-refs-did-not-reset", "reset_gap_kb": _reset_gap})
            raise SystemExit(5)
        _operation_deadline_s = float(_spec["operation_deadline_s"])
        signal.signal(signal.SIGALRM, scale_harness._operation_expired)
        signal.setitimer(signal.ITIMER_REAL, _operation_deadline_s)
        _operation_started = time.perf_counter()
        _result = _plan.operation()
        _seconds = time.perf_counter() - _operation_started
        signal.setitimer(signal.ITIMER_REAL, 0)
        _peak_rss, _peak = scale_harness.read_vm()
        _facts = _plan.describe(_result)
        _report = {
            "outcome": "ok",
            "delta_mb": (_peak - _baseline) / 1024.0,
            "seconds": _seconds,
            "prepare_seconds": _prepare_seconds,
            "baseline_kb": _baseline,
            "peak_kb": _peak,
            "reset_gap_kb": _reset_gap,
            "nproc": scale_harness.nproc(),
            "mem_total_kb": scale_harness.mem_total_kb(),
            "python": scale_harness.python_version(),
            "kernel": scale_harness.kernel_release(),
            "source_root": _package_file,
            "requested_source_root": _requested_path,
            "facts": _facts,
        }
        _emit(_report)
        raise SystemExit(0)

    _prepare_started = time.monotonic()
    _plan = scale_vectors.prepare(_spec)
    signal.setitimer(signal.ITIMER_REAL, 0)
    _prepare_seconds = time.monotonic() - _prepare_started
    if time.monotonic() > _PREPARE_DEADLINE:
        _emit({"outcome": "prepare-deadline", "prepare_seconds": _prepare_seconds})
        raise SystemExit(4)

    signal.signal(signal.SIGALRM, scale_harness._reset_expired)
    signal.setitimer(signal.ITIMER_REAL, scale_harness.RESET_DEADLINE_S)
    scale_harness.release_prepare()
    scale_harness.reset_peak()
    _baseline_rss, _baseline = scale_harness.read_vm()
    _reset_gap = abs(_baseline - _baseline_rss)
    signal.setitimer(signal.ITIMER_REAL, 0)
    if _reset_gap > scale_harness.RESET_TOLERANCE_KB:
        _emit({"outcome": "clear-refs-did-not-reset", "reset_gap_kb": _reset_gap})
        raise SystemExit(5)

    _operation_deadline_s = float(_spec["operation_deadline_s"])
    signal.signal(signal.SIGALRM, scale_harness._operation_expired)
    signal.setitimer(signal.ITIMER_REAL, _operation_deadline_s)
    _operation_started = time.perf_counter()
    _result = _plan.operation()
    _seconds = time.perf_counter() - _operation_started
    signal.setitimer(signal.ITIMER_REAL, 0)
    _peak_rss, _peak = scale_harness.read_vm()
    _facts = _plan.describe(_result)
    _post = _plan.post_check() if _plan.post_check is not None else None
    _report = {
        "outcome": "ok",
        "delta_mb": (_peak - _baseline) / 1024.0,
        "seconds": _seconds,
        "prepare_seconds": _prepare_seconds,
        "baseline_kb": _baseline,
        "peak_kb": _peak,
        "reset_gap_kb": _reset_gap,
        "nproc": scale_harness.nproc(),
        "mem_total_kb": scale_harness.mem_total_kb(),
        "python": scale_harness.python_version(),
        "kernel": scale_harness.kernel_release(),
        "source_root": _package_file,
        "requested_source_root": _requested_path,
        "facts": _facts,
    }
    if _post is not None:
        _report["post"] = _post
    _emit(_report)
except SystemExit:
    raise
except BaseException as _exc:
    if isinstance(_exc, _ArmExpired) or type(_exc).__name__ == "PrepareDeadline":
        _outcome = "prepare-deadline"
    elif type(_exc).__name__ == "OperationDeadline":
        _outcome = "operation-deadline"
    elif type(_exc).__name__ == "ResetDeadline":
        _outcome = "reset-deadline"
    else:
        _outcome = "error"
    try:
        _emit({"outcome": _outcome, "error": "%s: %s" % (type(_exc).__name__, _exc)})
    except BaseException:
        pass
    raise SystemExit(6)
'''
