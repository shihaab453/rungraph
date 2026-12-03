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
    status = git("status", "--porcelain", "--untracked-files=all", "--", *SOURCE_PATHS)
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
            (git("diff", "HEAD", "--", *SOURCE_PATHS) + "\0"
             + status + "\0" + _untracked_source_digest()).encode("utf-8")
        ).hexdigest(),
    }


def pyproject_version() -> str:
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return m.group(1) if m else ""


RUN_ID_CHARS = re.compile(r"[A-Za-z0-9.-]+")


def resolve_run_id(root: str, run_id: str) -> Path:
    root_path = Path(root).resolve()
    # Run files must never land in the checkout. Checked before anything is
    # created or removed, for every subcommand.
    if root_path == REPO or REPO in root_path.parents:
        sys.exit(f"REFUSED: root {root_path} is inside the checkout {REPO}; use a directory outside it. Nothing touched.")
    # The documented charset, checked before any path is built or created: only
    # letters, digits, dots and hyphens, and never empty, "." or "..".
    if not run_id or run_id in (".", "..") or RUN_ID_CHARS.fullmatch(run_id) is None:
        sys.exit(f"REFUSED: invalid run id {run_id!r}. Nothing touched.")
    d = (root_path / run_id).resolve()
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
    print(f"RUN_DIR={d}")
    print(f"EVIDENCE_DIR={evidence}")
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
        inside = bool(loc) and loc.startswith(str(venv.resolve()))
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
    checks.append(((d / "work").is_dir() and (d / "evidence").is_dir(), f"dirs: work/ and evidence/ under {d}"))
    for ok, msg in checks:
        print(("PASS " if ok else "FAIL ") + msg)
    healthy = all(ok for ok, _ in checks)
    print("DOCTOR: healthy" if healthy else "DOCTOR: NOT healthy, do not drive this run")
    return 0 if healthy else 1


# ---------------------------------------------------------------- seed
def cmd_seed(args) -> int:
    if os.path.isabs(args.name):
        sys.exit(f"REFUSED: seed NAME must be relative to work/: {args.name}. Nothing touched.")
    d = run_dir(args)
    load_marker(d)
    work = (d / "work").resolve()
    if not work.is_dir():
        sys.exit(f"REFUSED: {work} was cleaned up or not launched. Nothing touched.")
    dest = (work / args.name).resolve()
    if dest == work or work not in dest.parents:
        sys.exit(f"REFUSED: {dest} is outside {work}")
    src = (REPO / (args.src or f"examples/{args.name}")).resolve()
    if REPO not in src.parents or not src.is_dir():
        sys.exit(f"REFUSED: {src} is not a folder inside {REPO}")
    if dest.exists():
        sys.exit(f"REFUSED: {dest} already exists")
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
    nums = [int(p.name[:3]) for p in evidence.glob("[0-9][0-9][0-9]-*") if p.name[:3].isdigit()]
    return max(nums, default=0) + 1


def safe_label(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", label).strip("-") or "step"


def require_single_line_label(label: str) -> None:
    # A label is written as one `label: ...` header line. A newline, U+2028 or
    # a `---` line would forge extra header lines and can make summary read the
    # transcript as a files listing, hiding a failed command.
    lines = label.splitlines()
    if len(lines) != 1 or lines[0] != label or label.startswith("---"):
        sys.exit("REFUSED: label must be a single line. Nothing touched.")


def cmd_cli(args) -> int:
    require_single_line_label(args.label)
    d = run_dir(args)
    load_marker(d)
    venv = d / "venv"
    work = (d / "work").resolve()
    cmd = list(args.command)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        sys.exit("usage: rgverify.py cli --run-id ID --label LABEL [--expect-exit N] -- runevidence ...")
    if not work.is_dir():
        sys.exit(f"REFUSED: {work} was cleaned up or not launched. Nothing touched.")
    if cmd[0] in CLI_NAMES and not exe(venv, cmd[0]).is_file():
        sys.exit(f"REFUSED: {exe(venv, cmd[0])} was cleaned up or not launched. Nothing touched.")
    if cmd[0] in CLI_NAMES:
        # Always the binary under test, never whatever is first on the host PATH.
        cmd[0] = str(exe(venv, cmd[0]))
    try:
        proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=child_env(venv))
        code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
    except OSError as exc:
        code, stdout, stderr = None, "", f"could not start: {exc}"
    shown = shlex.join(args.command[1:] if args.command and args.command[0] == "--" else args.command)
    verdict = ""
    if args.expect_exit is not None:
        verdict = "MET" if code == args.expect_exit else "NOT MET"
    evidence = d / "evidence"
    path = evidence / f"{next_seq(evidence):03d}-{safe_label(args.label)}.txt"
    lines = [
        f"label: {args.label}",
        f"cwd: {work}",
        f"command: {shown}",
        f"exit: {code if code is not None else 'did not start'}",
    ]
    if verdict:
        lines.append(f"expected exit: {args.expect_exit} ({verdict})")
    lines += ["--- stdout ---", stdout.rstrip("\n"), "--- stderr ---", stderr.rstrip("\n"), ""]
    text = "\n".join(lines)
    path.write_text(text, encoding="utf-8")
    print(text)
    print(f"EVIDENCE {path}")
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
    work = (d / "work").resolve()
    if not work.is_dir():
        sys.exit(f"REFUSED: {work} was cleaned up or not launched. Nothing touched.")
    target = (work / (args.path or ".")).resolve()
    if target != work and work not in target.parents:
        sys.exit(f"REFUSED: {target} is outside {work}")
    rows = []
    if target.is_dir():
        for p in sorted(target.rglob("*")):
            if p.is_file():
                data = p.read_bytes()
                rows.append(f"{hashlib.sha256(data).hexdigest()}  {len(data):>8}  {p.relative_to(work).as_posix()}")
    evidence = d / "evidence"
    path = evidence / f"{next_seq(evidence):03d}-{safe_label(args.label)}.files.txt"
    status = 0 if target.is_dir() else 1
    header = [
        f"label: {args.label}",
        f"listing of: {target}",
        f"files: {len(rows)}",
        f"exit: {status}",
        "--- sha256  size  path ---",
    ]
    text = "\n".join(header + (rows or ["(missing or empty)"])) + "\n"
    path.write_text(text, encoding="utf-8")
    print(text, end="")
    print(f"EVIDENCE {path}")
    return status


# ---------------------------------------------------------------- summary
def cmd_summary(args) -> int:
    d = run_dir(args)
    m = load_marker(d)
    evidence = d / "evidence"
    tree = "dirty" if m.get("dirty") else "clean"
    print(f"run {m.get('run_id', d.name)}  checkout {(m.get('head') or '')[:12]} ({m.get('branch', '')})  tree {tree}  evidence {evidence}")
    checked = failed = unasserted = unasserted_bad = 0
    listing_failed: list[tuple[str, str]] = []
    if evidence.is_dir():
        for p in sorted(evidence.glob("[0-9][0-9][0-9]-*")):
            fields = {}
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.startswith("---"):
                    break
                key, _, value = line.partition(": ")
                fields[key] = value
            if "command" in fields:
                exp = fields.get("expected exit", "")
                exit_text = fields.get("exit", "")
                started = exit_text.lstrip("-").isdigit()
                if exp:
                    checked += 1
                    if "NOT MET" in exp or not started:
                        failed += 1
                    verdict = "  expected " + exp
                else:
                    unasserted += 1
                    if not started or int(exit_text) != 0:
                        unasserted_bad += 1
                    verdict = "  no expectation"
                print(f"  {p.name}: exit {exit_text or 'missing'}{verdict}  $ {fields['command']}")
            else:
                print(f"  {p.name}: {fields.get('files', '?')} files listed under {fields.get('listing of', '?')}")
                # A files transcript from an older run has no exit line; treat it as 0.
                exit_text = fields.get("exit", "0")
                if not exit_text.lstrip("-").isdigit() or int(exit_text) != 0:
                    listing_failed.append((p.name, exit_text))
    else:
        print(f"FAIL evidence: {evidence} is missing")
    if evidence.is_dir() and checked == 0:
        print("FAIL: no expectations were checked")
    for name, exit_text in listing_failed:
        print(f"FAIL: files listing {name} exited {exit_text}")
    if failed:
        print(f"FAIL: {failed} expectation(s) failed")
    if unasserted_bad:
        print(f"FAIL: {unasserted_bad} step(s) without an expectation did not finish cleanly")
    ok = (evidence.is_dir() and checked > 0 and failed == 0 and unasserted_bad == 0
          and not listing_failed)
    print(f"SUMMARY: {checked} expectations checked, {failed} failed, {unasserted} without an expectation")
    return 0 if ok else 1


# ---------------------------------------------------------------- cleanup
def cmd_cleanup(args) -> int:
    d = run_dir(args)
    load_marker(d)
    entries = [d / "venv", d / "work"]
    # Preflight both entries before removing either, so a symlink or a plain
    # file is refused with no partial teardown.
    for p in entries:
        if p.is_symlink() or (p.exists() and not p.is_dir()):
            sys.exit(f"REFUSED: {p} is not a plain directory; refusing to remove it. Nothing touched.")
    for p in entries:
        if p.is_dir():
            shutil.rmtree(p)
            print(f"REMOVED {p}")
    evidence = d / "evidence"
    kept = sorted(x.name for x in evidence.iterdir()) if evidence.is_dir() else []
    print(f"KEPT {evidence} ({len(kept)} files) and {d / MARKER}")
    return 0


def main(argv: list[str] | None = None) -> int:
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
