#!/usr/bin/env python3
"""Verification harness for the runevidence and rungraph CLIs.

Builds this checkout into a private, throwaway virtual environment (a regular
install, the way a user gets it), runs real CLI commands inside a scratch work
folder, and records every command, stdout, stderr and exit code as evidence.

Layout of one verification run (default root: <system temp>/rungraph-verify):

    <root>/<run-id>/
      run.json     marker: who made this run, from which checkout and commit
      venv/        the private install under test         (removed by cleanup)
      work/        scratch copies of examples, user folders (removed by cleanup)
      evidence/    transcripts and file listings           (kept by cleanup)

Subcommands (see SKILL.md for the full recipe):

    launch   [--run-id ID] [--root DIR] [--adapters]
    doctor   --run-id ID [--root DIR]
    seed     --run-id ID [--root DIR] NAME [--from REPO_RELATIVE_DIR]
    cli      --run-id ID [--root DIR] --label LABEL [--expect-exit N] -- CMD ...
    files    --run-id ID [--root DIR] --label LABEL [WORK_RELATIVE_DIR]
    summary  --run-id ID [--root DIR]
    cleanup  --run-id ID [--root DIR]

Only the standard library is used, so any Python 3.10+ can run it.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MARKER = "run.json"
MARKER_KIND = "rungraph-verify-run"
# The complete marker shape written by launch. A marker missing any of these
# fields, or holding a value of the wrong type, is refused by every subcommand
# that reads it instead of raising a TypeError later.
MARKER_FIELDS = (
    ("kind", str),
    ("run_id", str),
    # The absolute run directory this marker was written for. The run id alone
    # is not enough: two roots can both hold a run named "proof", so a marker
    # copied between them would otherwise authorize cleanup of the wrong tree.
    ("run_dir", str),
    ("created", str),
    ("repo", str),
    ("head", str),
    ("branch", str),
    ("expected_version", str),
    ("dirty", bool),
    ("adapters", bool),
    ("source_fingerprint", str),
)
REPO = Path(__file__).resolve().parents[4]
ADAPTERS = ["hydra", "mlflow", "tensorboard", "sacred", "keras", "lightning", "wandb"]
CLI_NAMES = {"runevidence", "rungraph"}
SOURCE_PATHS = ("src", "packages", "pyproject.toml")
ENV_DROP = ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP")
ADAPTER_PROBE = (
    "import importlib.metadata as m, json; "
    "dist = [(d.metadata['Name'] or '') for d in m.distributions()]; "
    "eps = [ep.name for ep in m.entry_points(group='runevidence.adapters')]; "
    "print(json.dumps({'dist': dist, 'eps': eps}))"
)


def default_root() -> Path:
    return Path(os.environ.get("RGVERIFY_ROOT") or Path(tempfile.gettempdir()) / "rungraph-verify")


def venv_bin(venv: Path) -> Path:
    return venv / ("Scripts" if os.name == "nt" else "bin")


def exe(venv: Path, name: str) -> Path:
    return venv_bin(venv) / (name + (".exe" if os.name == "nt" else ""))


def git(*args: str) -> str:
    out = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else ""


def git_bytes(*args: str) -> bytes:
    out = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True)
    return out.stdout if out.returncode == 0 else b""


def _untracked_source_digest() -> str:
    digest = hashlib.sha256()
    # -z turns off core.quotePath, so a non-ASCII path arrives as raw bytes
    # instead of a quoted, unopenable "caf\303\251.py" string. os.fsdecode turns
    # those bytes back into the on-disk name.
    listing = git_bytes("ls-files", "-z", "--others", "--exclude-standard", "--", *SOURCE_PATHS)
    for raw in listing.split(b"\0"):
        if not raw:
            continue
        rel = os.fsdecode(raw)
        digest.update(raw + b"\0")
        try:
            digest.update((REPO / rel).read_bytes())
        except OSError:
            digest.update(b"<unreadable>")
        digest.update(b"\0")
    return digest.hexdigest()


def checkout_state() -> dict:
    # Bytes, not text: a tracked source file can hold non-UTF-8 bytes, and
    # decoding the diff or status with the host encoding would crash doctor.
    # The fingerprint hashes the raw bytes git emitted, so the bytes on disk
    # decide staleness whether or not they are valid UTF-8.
    status = git_bytes("status", "--porcelain", "--untracked-files=all", "--", *SOURCE_PATHS)
    diff = git_bytes("diff", "HEAD", "--", *SOURCE_PATHS)
    return {
        "repo": str(REPO),
        "head": git("rev-parse", "HEAD"),
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": bool(status),
        # Source edits after launch make the install stale. Files outside the
        # package sources (.claude/, docs/, .venv/) do not change what is
        # installed, so only src/, packages/ and pyproject.toml are
        # fingerprinted: the uncommitted diff, the status list and the bytes
        # of every untracked file, so editing an untracked source file also
        # makes the install stale.
        "source_fingerprint": hashlib.sha256(
            diff + b"\0" + status + b"\0" + _untracked_source_digest().encode("ascii")
        ).hexdigest(),
    }


def pyproject_version() -> str:
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return m.group(1) if m else ""


RUN_ID_CHARS = re.compile(r"[A-Za-z0-9.-]+")
# Evidence files are numbered with a growing prefix, so a run past 999 writes
# 1000-label.txt. Both the writer and summary read the whole prefix; matching
# only three digits would make step 1000 invisible and then overwrite it.
SEQ = re.compile(r"^(\d+)-")

# Characters that end a line for Python's str.splitlines(), escaped so a
# user value can never split a header line. U+001C to U+001E are file, group
# and record separators: splitlines() treats them as line breaks too.
DISPLAY_ESCAPES = str.maketrans({
    "\r": "\\r",
    "\n": "\\n",
    "\v": "\\v",
    "\f": "\\f",
    "\x1c": "\\u001c",
    "\x1d": "\\u001d",
    "\x1e": "\\u001e",
    "\x85": "\\u0085",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
})


def safe_text(text: str) -> str:
    """Make every byte that is not valid UTF-8 visible as a backslash escape.

    Labels, arguments and file names can hold lone surrogates when the
    filesystem handed us a non-UTF-8 byte. Encoding with backslashreplace
    turns each into text such as \\udcff, so the transcript stays valid UTF-8
    instead of raising UnicodeEncodeError halfway through a write and leaving
    an empty evidence file.
    """
    return text.encode("utf-8", errors="backslashreplace").decode("utf-8")


def display_value(text: str) -> str:
    """One-line display form of a user-derived header value.

    cwd, listing targets and listing row paths come from the filesystem or the
    command line. A line break in one of them would add a forged header line
    (for example `expected exit: 0 (MET)`), so every line break is escaped.
    """
    return text.translate(DISPLAY_ESCAPES)


def display_command(argv: list[str]) -> str:
    """One-line display form of argv for the command: header."""
    return shlex.join(argv).translate(DISPLAY_ESCAPES)


def dir_problem(path: Path) -> str | None:
    """Return why a run subdirectory is unsafe, "missing", or None when plain."""
    if path.is_symlink():
        return f"{path} is not a plain directory"
    if not path.exists():
        return "missing"
    if not path.is_dir():
        return f"{path} is not a plain directory"
    resolved = path.resolve()
    if resolved == REPO or REPO in resolved.parents:
        return f"{path} resolves inside the checkout"
    return None


def plain_dir(path: Path, missing: str) -> Path:
    """Resolve a run subdirectory, refusing anything but a plain outside dir."""
    problem = dir_problem(path)
    if problem is None:
        return path.resolve()
    if problem == "missing":
        sys.exit(missing)
    sys.exit(f"REFUSED: {problem}. Nothing touched.")


def writable_dir(path: Path, missing: str) -> Path:
    """Resolve a directory that must accept a new file, refusing a read-only one.

    The mode check catches a 0555 directory even when the process is privileged
    enough for os.access to say yes, and os.access catches the effective
    permission case, so a transcript can never be lost after the command ran.
    """
    resolved = plain_dir(path, missing)
    try:
        mode = resolved.stat().st_mode
    except OSError:
        mode = 0
    if mode & 0o222 == 0 or not os.access(resolved, os.W_OK | os.X_OK):
        sys.exit(f"REFUSED: {resolved} is not writable. Nothing touched.")
    return resolved


# Characters that make a root value span more than one line. A root is a
# directory name, so any of these is refused outright: the venv's generated
# console scripts are line based, and a path holding one cannot be built.
ROOT_BREAK_CHARS = frozenset("\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029")


def resolve_run_id(root: str, run_id: str) -> Path:
    # Refuse a multi-line root before Path() or any file operation, so the
    # refusal is clean instead of a traceback from the venv builder.
    if any(ch in ROOT_BREAK_CHARS for ch in root):
        sys.exit("REFUSED: root must be a single line. Nothing touched.")
    root_path = Path(root).resolve()
    # The raw argument can be clean while the path it resolves to is not: a
    # symlink can point at a directory whose name holds a line break. Check the
    # resolved form too, before anything is created or removed.
    if any(ch in ROOT_BREAK_CHARS for ch in str(root_path)):
        sys.exit("REFUSED: root must be a single line. Nothing touched.")
    # Run files must never land in the checkout. Checked before anything is
    # created or removed, for every subcommand.
    if root_path == REPO or REPO in root_path.parents:
        sys.exit(f"REFUSED: root {root_path} is inside the checkout {REPO}; use a directory outside it. Nothing touched.")
    if root_path.exists() and not root_path.is_dir():
        sys.exit(f"REFUSED: {root_path} is not a directory; use a directory outside the checkout. Nothing touched.")
    # The documented charset, checked before any path is built or created: only
    # letters, digits, dots and hyphens, and never empty, "." or "..".
    if not run_id or run_id in (".", "..") or RUN_ID_CHARS.fullmatch(run_id) is None:
        sys.exit(f"REFUSED: invalid run id {run_id!r}. Nothing touched.")
    # A longer id used to reach the venv build and raise OSError ENAMETOOLONG.
    if len(run_id) > 100:
        sys.exit("REFUSED: run id is too long (max 100 characters). Nothing touched.")
    d = (root_path / run_id).resolve()
    # A clean root and a clean id can still resolve to a directory whose name
    # holds a line break when the run id is a symlink. Refuse that resolved path
    # too, before the containment and symlink-name checks, with its own reason.
    if any(ch in ROOT_BREAK_CHARS for ch in str(d)):
        sys.exit("REFUSED: run directory must be a single line. Nothing touched.")
    # The root can be safe while the resolved run directory is not: a symlinked
    # run id, or --root <parent> --run-id <checkout basename>, can land exactly
    # on the checkout. Check containment first so that a symlinked run
    # directory inside the checkout gets the containment reason, not the
    # vaguer invalid-id reason below. Refused before any marker is read.
    if d == REPO or REPO in d.parents:
        sys.exit(f"REFUSED: run directory {d} is the checkout or inside it; use a directory outside it. Nothing touched.")
    # A symlinked run id would make every later command write into a directory
    # whose real name is not the id the operator typed, so the marker and the
    # evidence folder would describe a run that does not exist under that name.
    if (root_path / run_id).is_symlink() or d.name != run_id:
        sys.exit(f"REFUSED: run id {run_id} resolves to a different directory; use a real directory name. Nothing touched.")
    if root_path not in d.parents:
        sys.exit(f"REFUSED: invalid run id {run_id!r}. Nothing touched.")
    return d


def run_dir(args) -> Path:
    return resolve_run_id(args.root, args.run_id)


def marker_problem(data: object) -> str | None:
    """Return what is wrong with a marker, or None when the shape is valid."""
    if not isinstance(data, dict):
        return "is not a JSON object"
    if "kind" not in data:
        return "is missing kind"
    if data["kind"] != MARKER_KIND:
        return f"has kind {data['kind']!r}, want {MARKER_KIND!r}"
    missing = [name for name, _ in MARKER_FIELDS if name not in data]
    if missing:
        return "is missing " + ", ".join(missing)
    for name, typ in MARKER_FIELDS:
        value = data[name]
        ok = type(value) is bool if typ is bool else isinstance(value, typ)
        if not ok:
            return f"has {name} of type {type(value).__name__}, want {typ.__name__}"
    return None


def load_marker(d: Path) -> dict:
    marker = d / MARKER
    if not marker.is_file():
        sys.exit(f"REFUSED: {d} has no {MARKER}; it was not created by rgverify launch. Nothing touched.")
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        sys.exit(f"REFUSED: {marker} is unreadable or not JSON ({exc}). Nothing touched.")
    problem = marker_problem(data)
    if problem is not None:
        sys.exit(f"REFUSED: {marker} {problem}. Nothing touched.")
    # A marker copied in from another run still has the right shape, so bind it
    # to its directory: otherwise cleanup could remove this run's venv/ and
    # work/ on the strength of a marker that describes a different run. The run
    # id check catches a different id; the run_dir check catches the same id
    # under a second root, where the directory name alone cannot tell them
    # apart.
    if data["run_id"] != d.name:
        sys.exit(f"REFUSED: {marker} belongs to run {data['run_id']!r}, not {d.name!r}. Nothing touched.")
    if data["run_dir"] != str(d):
        sys.exit(f"REFUSED: {marker} belongs to run directory {data['run_dir']}, not {d}. Nothing touched.")
    return data


def base_env() -> dict:
    env = dict(os.environ)
    for var in ENV_DROP:
        env.pop(var, None)
    return env


def child_env(venv: Path) -> dict:
    env = base_env()
    env["PATH"] = str(venv_bin(venv)) + os.pathsep + env.get("PATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _run(argv: list[str], env: dict) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(argv, capture_output=True, text=True, env=env)
    except OSError:
        return None


# ---------------------------------------------------------------- launch
def cmd_launch(args) -> int:
    run_id = args.run_id if args.run_id is not None else (
        _dt.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"
    )
    d = resolve_run_id(args.root, run_id)
    if d.exists():
        sys.exit(f"REFUSED: {d} already exists. Pick another --run-id, or remove the old run directory with rm -rf {d}")
    venv, work, evidence = d / "venv", d / "work", d / "evidence"
    for p in (work, evidence):
        p.mkdir(parents=True)
    state = checkout_state()
    marker = {
        "kind": MARKER_KIND,
        "run_id": run_id,
        "run_dir": str(d),
        "created": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "repo": state["repo"],
        "head": state["head"],
        "branch": state["branch"],
        "expected_version": pyproject_version(),
        "dirty": state["dirty"],
        "adapters": bool(args.adapters),
        "source_fingerprint": state["source_fingerprint"],
    }
    (d / MARKER).write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")
    print(f"Creating venv in {venv}", flush=True)
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, env=base_env())
    py = exe(venv, "python")
    pip = [str(py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    # A regular (not editable) install, the same kind a user gets: the venv
    # runs a copy of the package, so later edits in the checkout do not leak
    # into this run.
    print(f"Installing {REPO} (regular install)", flush=True)
    subprocess.run([*pip, str(REPO)], check=True, env=base_env())
    if args.adapters:
        pkgs = [str(REPO / "packages" / f"runevidence-{a}") for a in ADAPTERS]
        print("Installing adapter packages", flush=True)
        subprocess.run([*pip, *pkgs], check=True, env=base_env())
    out = subprocess.run([str(exe(venv, "runevidence")), "--version"], capture_output=True, text=True,
                         env=child_env(venv))
    if out.returncode != 0:
        print(out.stdout + out.stderr)
        sys.exit("NOT READY: runevidence --version failed after install")
    print(f"RUN_ID={run_id}")
    print(f"RUN_DIR={display_value(str(d))}")
    print(f"EVIDENCE_DIR={display_value(str(evidence))}")
    tree = " (dirty tree)" if marker["dirty"] else ""
    print(f"READY: {out.stdout.strip()} installed from {marker['head'][:12]} ({marker['branch']}){tree}")
    return 0


# ---------------------------------------------------------------- doctor
def cmd_doctor(args) -> int:
    d = run_dir(args)
    checks: list[tuple[bool, str]] = []
    marker_path = d / MARKER
    if not marker_path.is_file():
        print(f"FAIL marker: {marker_path} missing (not a run made by rgverify launch)")
        print("DOCTOR: NOT healthy, do not drive this run")
        return 1
    try:
        m = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"FAIL marker: {marker_path} unreadable or not JSON ({exc})")
        print("DOCTOR: NOT healthy, do not drive this run")
        return 1
    problem = marker_problem(m)
    if problem is not None:
        print(f"FAIL marker: {marker_path} {problem}")
        print("DOCTOR: NOT healthy, do not drive this run")
        return 1
    if m["run_id"] != d.name:
        print(f"FAIL marker: {marker_path} belongs to run {m['run_id']!r}, not {d.name!r}")
        print("DOCTOR: NOT healthy, do not drive this run")
        return 1
    if m["run_dir"] != str(d):
        print(f"FAIL marker: {marker_path} belongs to run directory {m['run_dir']}, not {d}")
        print("DOCTOR: NOT healthy, do not drive this run")
        return 1
    checks.append((True, f"marker: {marker_path} kind={m['kind']}"))
    checks.append((Path(m["repo"]) == REPO, f"checkout: run built from {m['repo']}, this checkout is {REPO}"))
    checks.append((True, "launch tree: " + ("dirty" if m["dirty"] else "clean")))
    venv = d / "venv"
    runevidence_bin, rungraph_bin, python_bin = (
        exe(venv, "runevidence"), exe(venv, "rungraph"), exe(venv, "python"),
    )
    for name, path in (("runevidence", runevidence_bin), ("rungraph", rungraph_bin)):
        checks.append((path.is_file(), f"binary: {path}"))
    env = child_env(venv)
    if runevidence_bin.is_file():
        v = _run([str(runevidence_bin), "--version"], env)
        got = v.stdout.strip() if v is not None else ""
        want = f"runevidence {m.get('expected_version')}"
        checks.append((v is not None and v.returncode == 0 and got == want, f"version: got '{got}', want '{want}'"))
    if rungraph_bin.is_file():
        h = _run([str(rungraph_bin), "--help"], env)
        checks.append((h is not None and h.returncode == 0,
                       "rungraph --help exit " + (str(h.returncode) if h is not None else "did not start")))
    if python_bin.is_file():
        loc_proc = _run(
            [str(python_bin), "-c", "import runevidence, pathlib; print(pathlib.Path(runevidence.__file__).resolve())"],
            env,
        )
        loc = loc_proc.stdout.strip() if loc_proc is not None else ""
        # A string prefix says a sibling such as venv-copy is "inside" venv.
        # Compare resolved paths: equal to the venv, or strictly under it.
        venv_path = venv.resolve()
        try:
            located = Path(loc).resolve() if loc else None
        except OSError:
            located = None
        inside = bool(located) and (located == venv_path or venv_path in located.parents)
        checks.append((inside, f"package location: {loc} ({'inside run venv' if inside else 'NOT the run venv: editable or leaked install'})"))
    if m.get("adapters"):
        probe = _run([str(python_bin), "-c", ADAPTER_PROBE], env) if python_bin.is_file() else None
        info = {"dist": [], "eps": []}
        if probe is not None and probe.returncode == 0:
            try:
                parsed = json.loads(probe.stdout)
                if isinstance(parsed, dict):
                    info = parsed
            except (TypeError, UnicodeError, json.JSONDecodeError):
                pass
        dists = {name.lower().replace("_", "-") for name in info.get("dist", []) if isinstance(name, str)}
        eps = {name for name in info.get("eps", []) if isinstance(name, str)}
        missing = [name for name in ADAPTERS if f"runevidence-{name}" not in dists or name not in eps]
        checks.append((not missing, "adapters: " + (
            "all 7 installed and registered" if not missing else "missing " + ", ".join(missing)
        )))
    now = checkout_state()
    same_head = now["head"] == m.get("head")
    checks.append((same_head, f"build freshness: launched at {(m.get('head') or '')[:12]}, checkout now {now['head'][:12]}"))
    clean_src = now["source_fingerprint"] == m.get("source_fingerprint")
    checks.append((clean_src, "source edits since launch: " + ("none" if clean_src else "YES, relaunch to test them")))
    for name in ("work", "evidence"):
        problem = dir_problem(d / name)
        detail = "is a plain directory outside the checkout" if problem is None else problem
        checks.append((problem is None, f"dirs: {name}/ {detail}"))
    for ok, msg in checks:
        print(("PASS " if ok else "FAIL ") + msg)
    healthy = all(ok for ok, _ in checks)
    print("DOCTOR: healthy" if healthy else "DOCTOR: NOT healthy, do not drive this run")
    return 0 if healthy else 1


# ---------------------------------------------------------------- seed
def cmd_seed(args) -> int:
    if os.path.isabs(args.name):
        sys.exit(f"REFUSED: seed NAME must be relative to work/: {args.name}. Nothing touched.")
    if args.name == ".":
        sys.exit("REFUSED: seed NAME must name a folder inside work/: . Nothing touched.")
    d = run_dir(args)
    load_marker(d)
    work = plain_dir(d / "work", f"REFUSED: {d / 'work'} was cleaned up or not launched. Nothing touched.")
    plain_dir(d / "evidence", f"REFUSED: {d / 'evidence'} is missing; this run was not launched or was modified. Nothing touched.")
    dest = (work / args.name).resolve()
    # A name that resolves to work/ itself (`.`, `./`, `sub/..`) is not an
    # escape, so it gets the "must name a folder" reason rather than the
    # confusing "work is outside work" text.
    if dest == work:
        sys.exit(f"REFUSED: seed NAME must name a folder inside work/: {args.name}. Nothing touched.")
    if work not in dest.parents:
        sys.exit(f"REFUSED: {dest} is outside {work}. Nothing touched.")
    src = (REPO / (args.src or f"examples/{args.name}")).resolve()
    if REPO not in src.parents or not src.is_dir():
        sys.exit(f"REFUSED: {src} is not a folder inside {REPO}. Nothing touched.")
    if dest.exists():
        sys.exit(f"REFUSED: {dest} already exists. Nothing touched.")
    # An ancestor of the destination can be a file, which makes copytree raise
    # NotADirectoryError. Check the chain first so the refusal is clean.
    parent = work
    for part in dest.relative_to(work).parts[:-1]:
        parent = parent / part
        if parent.exists() and not parent.is_dir():
            sys.exit(f"REFUSED: {parent} is a file, not a directory; cannot seed {dest}. Nothing touched.")
    try:
        shutil.copytree(src, dest)
    except OSError as exc:
        sys.exit(f"REFUSED: could not seed {dest} ({exc}). Nothing touched.")
    print(f"SEEDED {dest} from {src.relative_to(REPO)}")
    return 0


# ---------------------------------------------------------------- cli
def next_seq(evidence: Path) -> int:
    nums = [
        int(m.group(1))
        for p in evidence.iterdir()
        if (m := SEQ.match(p.name)) is not None and p.is_file()
    ]
    return max(nums, default=0) + 1


def free_evidence_path(evidence: Path, label: str, suffix: str = ".txt") -> Path:
    """First evidence path at or after next_seq() that nothing occupies.

    next_seq() counts only files, so an existing directory or symlink at
    `NNN-label.txt` used to be chosen, and the write raised IsADirectoryError
    after the child command had already run. Skip every occupied candidate,
    whether it is a file, a directory or a symlink, and choose a path before
    starting a command so a collision cannot cost its effects.
    """
    seq = next_seq(evidence)
    while True:
        candidate = evidence / f"{seq:03d}-{safe_label(label)}{suffix}"
        # lexists also sees a broken symlink, which open() would follow or fail on.
        if not os.path.lexists(candidate):
            return candidate
        seq += 1


def safe_label(label: str) -> str:
    """Filename-safe form of the label.

    Most filesystems cap one name at 255 bytes. A 252-character label passes
    the single-line check but the `NNN-<label>.txt` name would exceed the cap,
    so the command would run and no transcript would be written. The prefix
    already keeps names unique, so the sanitized stem is cut to 120 characters.
    """
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "-", label).strip("-") or "step"
    return stem[:120]


def require_single_line_label(label: str) -> None:
    # A label is written as one `label: ...` header line. A newline, U+2028 or
    # a `---` line would forge extra header lines and can make summary read the
    # transcript as a files listing, hiding a failed command. A label that
    # cannot be encoded is refused too: it cannot be recorded honestly.
    try:
        label.encode("utf-8")
    except UnicodeEncodeError:
        sys.exit("REFUSED: label must be valid UTF-8. Nothing touched.")
    lines = label.splitlines()
    if len(lines) != 1 or lines[0] != label or label.startswith("---"):
        sys.exit("REFUSED: label must be a single line. Nothing touched.")


def cmd_cli(args) -> int:
    require_single_line_label(args.label)
    d = run_dir(args)
    load_marker(d)
    venv = d / "venv"
    # A missing or non-plain evidence/ is refused before the command runs, so a
    # command can never do its work with nowhere to record the transcript. A
    # read-only evidence/ is refused for the same reason: the command would run
    # and then the transcript write would fail after its effects already exist.
    work = plain_dir(d / "work", f"REFUSED: {d / 'work'} was cleaned up or not launched. Nothing touched.")
    evidence = writable_dir(d / "evidence", f"REFUSED: {d / 'evidence'} is missing; this run was not launched or was modified. Nothing touched.")
    cmd = list(args.command)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        sys.exit("usage: rgverify.py cli --run-id ID --label LABEL [--expect-exit N] -- runevidence ...")
    if cmd[0] in CLI_NAMES and not exe(venv, cmd[0]).is_file():
        sys.exit(f"REFUSED: {exe(venv, cmd[0])} was cleaned up or not launched. Nothing touched.")
    # The transcript records what the user typed, not the resolved venv path.
    typed = list(cmd)
    if cmd[0] in CLI_NAMES:
        # Always the binary under test, never whatever is first on the host PATH.
        cmd[0] = str(exe(venv, cmd[0]))
    # Choose the transcript path before starting the child: a candidate that is
    # already occupied by a file, directory or symlink is skipped, so the write
    # can never fail after the command has run.
    path = free_evidence_path(evidence, args.label)
    try:
        # Bytes, not text: text=True applies universal newlines and would turn
        # CRLF into LF, so the transcript would not hold the child's bytes.
        proc = subprocess.run(cmd, cwd=work, capture_output=True, env=child_env(venv))
        code = proc.returncode
        stdout = proc.stdout
        stderr = proc.stderr
    except OSError as exc:
        code = None
        stdout = b""
        stderr = f"could not start: {exc}".encode("utf-8")
    shown = display_command(typed)
    verdict = ""
    if args.expect_exit is not None:
        verdict = "MET" if code == args.expect_exit else "NOT MET"
    header = [
        f"label: {args.label}",
        f"cwd: {display_value(str(work))}",
        f"command: {shown}",
        f"argv: {json.dumps(typed, ensure_ascii=True)}",
        f"exit: {code if code is not None else 'did not start'}",
    ]
    if verdict:
        header.append(f"expected exit: {args.expect_exit} ({verdict})")
    # The header is UTF-8 text, one line per field. Each captured stream then
    # follows its own length-prefixed marker as the exact bytes the child
    # wrote, closed by one delimiter newline that is not part of the stream.
    # The declared lengths are authoritative, so a reader takes exactly N and
    # M bytes and never has to look for a newline inside the stream. Invalid
    # UTF-8 and a missing final newline survive unchanged; write_bytes writes
    # those bytes as-is with no newline translation.
    header_text = safe_text("\n".join(header) + "\n")
    parts = [header_text.encode("utf-8")]
    for name, body in (("stdout", stdout), ("stderr", stderr)):
        parts.append(f"--- {name} ({len(body)} bytes) ---\n".encode("utf-8"))
        parts.append(body)
        parts.append(b"\n")
    path.write_bytes(b"".join(parts))
    # The operator console may show U+FFFD in place of invalid bytes; only the
    # evidence file is exact. The section labels are repeated so the console
    # stays readable without the file's raw framing.
    print(header_text, end="")
    for name, body in (("stdout", stdout), ("stderr", stderr)):
        print(f"--- {name} ({len(body)} bytes) ---")
        print(body.decode("utf-8", errors="replace"), end="")
        if body and not body.endswith(b"\n"):
            print()
    print(f"EVIDENCE {display_value(str(path))}")
    if code is None:
        return 1
    if args.expect_exit is not None:
        if verdict != "MET":
            print(f"EXPECTATION FAILED: wanted exit {args.expect_exit}, got {code}")
            return 1
        return 0
    return code


# ---------------------------------------------------------------- files
def cmd_files(args) -> int:
    require_single_line_label(args.label)
    d = run_dir(args)
    load_marker(d)
    work = plain_dir(d / "work", f"REFUSED: {d / 'work'} was cleaned up or not launched. Nothing touched.")
    evidence = writable_dir(d / "evidence", f"REFUSED: {d / 'evidence'} is missing; this run was not launched or was modified. Nothing touched.")
    target = (work / (args.path or ".")).resolve()
    if target != work and work not in target.parents:
        sys.exit(f"REFUSED: {target} is outside {work}")
    rows = []
    if target.is_dir():
        for p in sorted(target.rglob("*")):
            if p.is_file():
                data = p.read_bytes()
                rel = display_value(p.relative_to(work).as_posix())
                rows.append(f"{hashlib.sha256(data).hexdigest()}  {len(data):>8}  {rel}")
    path = free_evidence_path(evidence, args.label, ".files.txt")
    status = 0 if target.is_dir() else 1
    header = [
        f"label: {args.label}",
        f"listing of: {display_value(str(target))}",
        f"files: {len(rows)}",
        f"exit: {status}",
        "--- sha256  size  path ---",
    ]
    text = safe_text("\n".join(header + (rows or ["(missing or empty)"])) + "\n")
    path.write_text(text, encoding="utf-8", newline="")
    print(text, end="")
    print(f"EVIDENCE {display_value(str(path))}")
    return status


# ---------------------------------------------------------------- summary
def evidence_files(evidence: Path) -> list[Path]:
    """Numbered evidence files, ordered by the whole numeric prefix."""
    found = []
    for p in evidence.iterdir():
        m = SEQ.match(p.name)
        if m is not None and p.is_file():
            found.append((int(m.group(1)), p.name, p))
    found.sort(key=lambda item: (item[0], item[1]))
    return [p for _, _, p in found]


STDOUT_MARKER = re.compile(rb"--- stdout \((\d+) bytes\) ---\n")
STDERR_MARKER = re.compile(rb"--- stderr \((\d+) bytes\) ---\n")


def command_sections(raw: bytes, header_end: int) -> bool:
    """Check a command transcript's stream framing against its declared lengths.

    The writer puts a stdout marker line, exactly N stdout bytes, one
    delimiter newline, a stderr marker line, exactly M stderr bytes and one
    final newline, and nothing else. The declared lengths are authoritative,
    so the check walks the bytes instead of searching for marker text that a
    stream could contain itself. A transcript with either section removed, a
    length that does not match its delimiter, or any byte after the final
    newline is malformed.
    """
    tail = raw[header_end:]
    out = STDOUT_MARKER.match(tail)
    if out is None:
        return False
    size = int(out.group(1))
    err_at = out.end() + size
    if tail[err_at:err_at + 1] != b"\n":
        return False
    err = STDERR_MARKER.match(tail, err_at + 1)
    if err is None:
        return False
    end = err.end() + int(err.group(1))
    # The final newline is the last byte of the file. Bytes appended after it
    # would otherwise be accepted, so the section must end exactly there.
    return end + 1 == len(tail) and tail[end:end + 1] == b"\n"


FILES_DELIMITER = b"--- sha256  size  path ---\n"
# The one row shape cmd_files writes: a lowercase sha256, whitespace, a decimal
# size and a non-empty escaped path. Checking the bytes of every row matters
# because a count alone accepts a blank row in place of a real one.
FILES_ROW = re.compile(rb"^[0-9a-f]{64}\s+[0-9]+\s+.+$")
FILES_MISSING_ROW = b"(missing or empty)"


def files_section(raw: bytes, header_end: int, fields: dict) -> bool:
    """Check a files transcript's delimiter, count and row lines.

    A header with no delimiter, no status or no rows was accepted before, so a
    truncated or row-stripped listing looked like a valid empty one. The bytes
    after the header must start with the exact delimiter line, the `files:`
    value must be a number, and the row count must equal it. Every row must
    also match the shape cmd_files writes, so a blank or malformed row is
    malformed even when the count agrees. The single `(missing or empty)` row
    stands for zero files.
    """
    tail = raw[header_end:]
    if not tail.startswith(FILES_DELIMITER):
        return False
    count_text = fields.get("files", "")
    if not count_text.isdigit():
        return False
    body = tail[len(FILES_DELIMITER):]
    if not body.endswith(b"\n"):
        return False
    rows = body[:-1].split(b"\n")
    if rows == [FILES_MISSING_ROW]:
        rows = []
    elif not all(FILES_ROW.match(row) for row in rows):
        return False
    return len(rows) == int(count_text)


def cmd_summary(args) -> int:
    d = run_dir(args)
    m = load_marker(d)
    # work/ is not read here and may be gone after cleanup, but a symlink or a
    # file in its place is still a modified run and is refused.
    work_problem = dir_problem(d / "work")
    if work_problem not in (None, "missing"):
        sys.exit(f"REFUSED: {work_problem}. Nothing touched.")
    evidence = d / "evidence"
    evidence_problem = dir_problem(evidence)
    if evidence_problem not in (None, "missing"):
        sys.exit(f"REFUSED: {evidence_problem}. Nothing touched.")
    tree = "dirty" if m.get("dirty") else "clean"
    print(display_value(
        f"run {m.get('run_id', d.name)}  checkout {(m.get('head') or '')[:12]}"
        f" ({m.get('branch', '')})  tree {tree}  evidence {evidence}"
    ))
    checked = failed = unasserted = unasserted_bad = 0
    listing_failed: list[tuple[str, str]] = []
    malformed: list[str] = []
    if evidence_problem is None:
        for p in evidence_files(evidence):
            try:
                raw = p.read_bytes()
            except OSError:
                malformed.append(p.name)
                continue
            # Only the header is UTF-8 text. The streams after the first
            # "--- " line can hold any byte, so decode just the prefix and
            # never the whole file.
            lines = raw.split(b"\n")
            cut = next((i for i, line in enumerate(lines) if line.startswith(b"--- ")), len(lines))
            header = b"\n".join(lines[:cut])
            try:
                header_text = header.decode("utf-8")
            except UnicodeError:
                malformed.append(p.name)
                continue
            header_end = len(header) + (1 if cut < len(lines) else 0)
            header_lines = header_text.splitlines()
            if not header_lines or not header_lines[0].startswith("label: "):
                malformed.append(p.name)
                continue
            # Split every header line on its first colon, not on ": ". A line
            # such as `expected exit:` has no space after the colon; splitting
            # on ": " would leave the whole line as a key that no check reads,
            # so the step would silently lose its expectation.
            fields = {}
            for line in header_lines:
                key, _, value = line.partition(":")
                fields[key.strip()] = value.strip()
            # A command transcript needs both stream sections. A transcript
            # with the sections removed is not a transcript this tool can read.
            if "command" in fields and "exit" in fields:
                if not command_sections(raw, header_end):
                    malformed.append(p.name)
                    continue
                exp = fields.get("expected exit", "")
                exit_text = fields.get("exit", "")
                started = exit_text.lstrip("-").isdigit()
                if "expected exit" in fields:
                    # The verdict word is display only. Recompute it from the
                    # recorded exit and the expected number, so a transcript
                    # that says MET over a mismatched exit still fails. A
                    # present but empty or non-numeric expectation is
                    # malformed: it cannot be checked, so it must not pass as
                    # an unasserted step.
                    want = re.match(r"^(-?\d+)(?:\s|$)", exp.strip())
                    if want is None:
                        malformed.append(p.name)
                        continue
                    checked += 1
                    met = started and int(exit_text) == int(want.group(1))
                    if not met:
                        failed += 1
                    verdict = f"  expected {want.group(1)} ({'MET' if met else 'NOT MET'})"
                else:
                    unasserted += 1
                    if not started or int(exit_text) != 0:
                        unasserted_bad += 1
                    verdict = "  no expectation"
                # command: is display only; argv: holds the exact replay list.
                print(f"  {p.name}: exit {exit_text or 'missing'}{verdict}  $ {fields['command']}")
            elif "files" in fields:
                if not files_section(raw, header_end, fields):
                    malformed.append(p.name)
                    continue
                print(f"  {p.name}: {fields.get('files', '?')} files listed under {fields.get('listing of', '?')}")
                # A files transcript from an older run has no exit line; treat it as 0.
                exit_text = fields.get("exit", "0")
                if not exit_text.lstrip("-").isdigit() or int(exit_text) != 0:
                    listing_failed.append((p.name, exit_text))
            else:
                malformed.append(p.name)
    else:
        print(f"FAIL evidence: {evidence} is missing")
    for name in malformed:
        print(f"FAIL: {name} is not a readable transcript")
    if evidence_problem is None and checked == 0:
        print("FAIL: no expectations were checked")
    for name, exit_text in listing_failed:
        print(f"FAIL: files listing {name} exited {exit_text}")
    if failed:
        print(f"FAIL: {failed} expectation(s) failed")
    if unasserted_bad:
        print(f"FAIL: {unasserted_bad} step(s) without an expectation did not finish cleanly")
    ok = (evidence_problem is None and checked > 0 and failed == 0 and unasserted_bad == 0
          and not listing_failed and not malformed)
    print(f"SUMMARY: {checked} expectations checked, {failed} failed, {unasserted} without an expectation")
    return 0 if ok else 1


# ---------------------------------------------------------------- cleanup
def cmd_cleanup(args) -> int:
    d = run_dir(args)
    load_marker(d)
    entries = [d / "venv", d / "work"]
    # Cleanup keeps evidence/ as the surviving proof, so it must be a real
    # directory of this run before anything is removed. A symlink, a broken
    # symlink, a plain file or one resolving into the checkout is refused, and
    # a missing evidence/ means this run was already modified.
    evidence = d / "evidence"
    evidence_problem = dir_problem(evidence)
    if evidence_problem == "missing":
        sys.exit(f"REFUSED: {evidence} is missing; this run was not launched or was modified. Nothing touched.")
    if evidence_problem is not None:
        sys.exit(f"REFUSED: {evidence_problem}. Nothing touched.")
    # Preflight both entries before removing either, so a symlink or a plain
    # file is refused with no partial teardown.
    for p in entries:
        if p.is_symlink() or (p.exists() and not p.is_dir()):
            sys.exit(f"REFUSED: {p} is not a plain directory; refusing to remove it. Nothing touched.")
        if p.exists():
            resolved = p.resolve()
            if resolved == REPO or REPO in resolved.parents:
                sys.exit(f"REFUSED: {p} resolves inside the checkout. Nothing touched.")
    for p in entries:
        if p.is_dir():
            shutil.rmtree(p)
            print(f"REMOVED {p}")
    kept = sorted(x.name for x in evidence.iterdir())
    print(f"KEPT {evidence} ({len(kept)} files) and {d / MARKER}")
    return 0


def main(argv: list[str] | None = None) -> int:
    # A path or argument from a non-UTF-8 filesystem can hold lone surrogates.
    # Printing one would raise UnicodeEncodeError, so escape it instead of
    # letting a refusal or a report crash on the terminal encoding.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, OSError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="rgverify.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, need_id=True):
        p = sub.add_parser(name)
        p.add_argument("--root", default=str(default_root()))
        p.add_argument("--run-id", required=need_id)
        p.set_defaults(fn=fn)
        return p

    p = add("launch", cmd_launch, need_id=False)
    p.add_argument("--adapters", action="store_true", help="also install the seven adapter packages")
    add("doctor", cmd_doctor)
    p = add("seed", cmd_seed)
    p.add_argument("name")
    p.add_argument("--from", dest="src", help="repo-relative folder (default examples/NAME)")
    p = add("cli", cmd_cli)
    p.add_argument("--label", required=True)
    p.add_argument("--expect-exit", type=int)
    p.add_argument("command", nargs=argparse.REMAINDER)
    p = add("files", cmd_files)
    p.add_argument("--label", required=True)
    p.add_argument("path", nargs="?")
    add("summary", cmd_summary)
    add("cleanup", cmd_cleanup)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
