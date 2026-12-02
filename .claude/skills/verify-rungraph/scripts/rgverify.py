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
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MARKER = "run.json"
MARKER_KIND = "rungraph-verify-run"
REPO = Path(__file__).resolve().parents[4]
ADAPTERS = ["hydra", "mlflow", "tensorboard", "sacred", "keras", "lightning", "wandb"]
CLI_NAMES = {"runevidence", "rungraph"}
SOURCE_PATHS = ("src", "packages", "pyproject.toml")


def default_root() -> Path:
    return Path(os.environ.get("RGVERIFY_ROOT") or Path(tempfile.gettempdir()) / "rungraph-verify")


def venv_bin(venv: Path) -> Path:
    return venv / ("Scripts" if os.name == "nt" else "bin")


def exe(venv: Path, name: str) -> Path:
    return venv_bin(venv) / (name + (".exe" if os.name == "nt" else ""))


def git(*args: str) -> str:
    out = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else ""


def checkout_state() -> dict:
    return {
        "repo": str(REPO),
        "head": git("rev-parse", "HEAD"),
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        # Source edits after launch make the install stale. Files outside the
        # package sources (.claude/, docs/, .venv/) do not change what is
        # installed, so only src/, packages/ and pyproject.toml are
        # fingerprinted: the uncommitted diff plus the untracked-file list.
        "source_fingerprint": hashlib.sha256(
            (git("diff", "HEAD", "--", *SOURCE_PATHS) + "\0"
             + git("status", "--porcelain", "--untracked-files=all", "--", *SOURCE_PATHS)).encode("utf-8")
        ).hexdigest(),
    }


def pyproject_version() -> str:
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return m.group(1) if m else ""


def run_dir(args) -> Path:
    return Path(args.root).resolve() / args.run_id


def load_marker(d: Path) -> dict:
    marker = d / MARKER
    if not marker.is_file():
        sys.exit(f"REFUSED: {d} has no {MARKER}; it was not created by rgverify launch. Nothing touched.")
    data = json.loads(marker.read_text(encoding="utf-8"))
    if data.get("kind") != MARKER_KIND:
        sys.exit(f"REFUSED: {marker} is not a rungraph-verify marker. Nothing touched.")
    return data


def child_env(venv: Path) -> dict:
    env = dict(os.environ)
    for var in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP"):
        env.pop(var, None)
    env["PATH"] = str(venv_bin(venv)) + os.pathsep + env.get("PATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


# ---------------------------------------------------------------- launch
def cmd_launch(args) -> int:
    run_id = args.run_id or _dt.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"
    d = Path(args.root).resolve() / run_id
    if d.exists():
        sys.exit(f"REFUSED: {d} already exists. Pick another --run-id or clean that run up first.")
    venv, work, evidence = d / "venv", d / "work", d / "evidence"
    for p in (work, evidence):
        p.mkdir(parents=True)
    marker = {
        "kind": MARKER_KIND,
        "run_id": run_id,
        "created": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "launcher_pid": os.getpid(),
        "adapters": bool(args.adapters),
        "expected_version": pyproject_version(),
        **checkout_state(),
    }
    (d / MARKER).write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")
    print(f"Creating venv in {venv}", flush=True)
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    py = exe(venv, "python")
    pip = [str(py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    # A regular (not editable) install, like CI: the venv runs a copy of the
    # package, so later edits in the checkout do not leak into this run.
    print(f"Installing {REPO} (regular install)", flush=True)
    subprocess.run([*pip, str(REPO)], check=True)
    if args.adapters:
        pkgs = [str(REPO / "packages" / f"runevidence-{a}") for a in ADAPTERS]
        print("Installing adapter packages", flush=True)
        subprocess.run([*pip, *pkgs], check=True)
    out = subprocess.run([str(exe(venv, "runevidence")), "--version"], capture_output=True, text=True)
    if out.returncode != 0:
        print(out.stdout + out.stderr)
        sys.exit("NOT READY: runevidence --version failed after install")
    print(f"RUN_ID={run_id}")
    print(f"RUN_DIR={d}")
    print(f"EVIDENCE_DIR={evidence}")
    print(f"READY: {out.stdout.strip()} installed from {marker['head'][:12]} ({marker['branch']})")
    return 0


# ---------------------------------------------------------------- doctor
def cmd_doctor(args) -> int:
    d = run_dir(args)
    checks: list[tuple[bool, str]] = []
    marker_path = d / MARKER
    if not marker_path.is_file():
        print(f"FAIL marker: {marker_path} missing (not a run made by rgverify launch)")
        return 1
    m = json.loads(marker_path.read_text(encoding="utf-8"))
    checks.append((m.get("kind") == MARKER_KIND, f"marker: {marker_path} kind={m.get('kind')}"))
    checks.append((Path(m.get("repo", "")) == REPO, f"checkout: run built from {m.get('repo')}, this checkout is {REPO}"))
    venv = d / "venv"
    for name in ("runevidence", "rungraph"):
        checks.append((exe(venv, name).is_file(), f"binary: {exe(venv, name)}"))
    env = child_env(venv)
    if exe(venv, "runevidence").is_file():
        v = subprocess.run([str(exe(venv, "runevidence")), "--version"], capture_output=True, text=True, env=env)
        got = v.stdout.strip()
        want = f"runevidence {m.get('expected_version')}"
        checks.append((v.returncode == 0 and got == want, f"version: got '{got}', want '{want}'"))
        h = subprocess.run([str(exe(venv, "rungraph")), "--help"], capture_output=True, text=True, env=env)
        checks.append((h.returncode == 0, f"rungraph --help exit {h.returncode}"))
        loc = subprocess.run(
            [str(exe(venv, "python")), "-c", "import runevidence, pathlib; print(pathlib.Path(runevidence.__file__).resolve())"],
            capture_output=True, text=True, env=env,
        ).stdout.strip()
        inside = loc.startswith(str(venv.resolve()))
        checks.append((inside, f"package location: {loc} ({'inside run venv' if inside else 'NOT the run venv: editable or leaked install'})"))
    now = checkout_state()
    same_head = now["head"] == m.get("head")
    checks.append((same_head, f"build freshness: launched at {m.get('head', '')[:12]}, checkout now {now['head'][:12]}"))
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
    d = run_dir(args)
    load_marker(d)
    src = (REPO / (args.src or f"examples/{args.name}")).resolve()
    if REPO not in src.parents or not src.is_dir():
        sys.exit(f"REFUSED: {src} is not a folder inside {REPO}")
    dest = d / "work" / args.name
    if dest.exists():
        sys.exit(f"REFUSED: {dest} already exists")
    shutil.copytree(src, dest)
    print(f"SEEDED {dest} from {src.relative_to(REPO)}")
    return 0


# ---------------------------------------------------------------- cli
def next_seq(evidence: Path) -> int:
    nums = [int(p.name[:3]) for p in evidence.glob("[0-9][0-9][0-9]-*") if p.name[:3].isdigit()]
    return max(nums, default=0) + 1


def safe_label(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", label).strip("-") or "step"


def cmd_cli(args) -> int:
    d = run_dir(args)
    load_marker(d)
    venv = d / "venv"
    cmd = list(args.command)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        sys.exit("usage: rgverify.py cli --run-id ID --label LABEL [--expect-exit N] -- runevidence ...")
    if cmd[0] in CLI_NAMES:
        # Always the binary under test, never whatever is first on the host PATH.
        cmd[0] = str(exe(venv, cmd[0]))
    work = d / "work"
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=child_env(venv))
    shown = " ".join(args.command[1:] if args.command and args.command[0] == "--" else args.command)
    verdict = ""
    if args.expect_exit is not None:
        verdict = "MET" if proc.returncode == args.expect_exit else "NOT MET"
    evidence = d / "evidence"
    path = evidence / f"{next_seq(evidence):03d}-{safe_label(args.label)}.txt"
    lines = [
        f"label: {args.label}",
        f"cwd: {work}",
        f"command: {shown}",
        f"exit: {proc.returncode}",
    ]
    if verdict:
        lines.append(f"expected exit: {args.expect_exit} ({verdict})")
    lines += ["--- stdout ---", proc.stdout.rstrip("\n"), "--- stderr ---", proc.stderr.rstrip("\n"), ""]
    text = "\n".join(lines)
    path.write_text(text, encoding="utf-8")
    print(text)
    print(f"EVIDENCE {path}")
    if args.expect_exit is not None:
        if verdict != "MET":
            print(f"EXPECTATION FAILED: wanted exit {args.expect_exit}, got {proc.returncode}")
            return 1
        return 0
    return proc.returncode


# ---------------------------------------------------------------- files
def cmd_files(args) -> int:
    d = run_dir(args)
    load_marker(d)
    work = (d / "work").resolve()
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
    header = [f"label: {args.label}", f"listing of: {target}", f"files: {len(rows)}", "--- sha256  size  path ---"]
    text = "\n".join(header + (rows or ["(missing or empty)"])) + "\n"
    path.write_text(text, encoding="utf-8")
    print(text, end="")
    print(f"EVIDENCE {path}")
    return 0 if target.is_dir() else 1


# ---------------------------------------------------------------- summary
def cmd_summary(args) -> int:
    d = run_dir(args)
    m = load_marker(d)
    evidence = d / "evidence"
    print(f"run {m['run_id']}  checkout {m['head'][:12]} ({m['branch']})  evidence {evidence}")
    failed = 0
    for p in sorted(evidence.glob("[0-9][0-9][0-9]-*")):
        fields = {}
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith("---"):
                break
            key, _, value = line.partition(": ")
            fields[key] = value
        if "command" in fields:
            exp = fields.get("expected exit", "")
            failed += "NOT MET" in exp
            print(f"  {p.name}: exit {fields['exit']}{'  expected ' + exp if exp else ''}  $ {fields['command']}")
        else:
            print(f"  {p.name}: {fields.get('files', '?')} files listed under {fields.get('listing of', '?')}")
    print("SUMMARY: all expectations met" if not failed else f"SUMMARY: {failed} expectation(s) NOT met")
    return 1 if failed else 0


# ---------------------------------------------------------------- cleanup
def cmd_cleanup(args) -> int:
    d = run_dir(args)
    load_marker(d)
    for sub in ("venv", "work"):
        p = d / sub
        if p.exists():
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
