#!/usr/bin/env python3
"""Keep this folder on the latest commit of the main branch. Runs in its own container on the server.

    python update.py          # check every UPDATE_EVERY_MIN minutes
    python update.py --once   # check now, then stop

  - New code is tried in a temporary folder first. If it doesn't load, the running version stays.
  - Only files tracked by Git change. Sign-in, data, Hevy exports, profile.json and .env are ignored by
    Git, so they are never touched.
  - After an update it writes the commit to .deployed; serve.py sees that and restarts itself.
  - A separate container, so it keeps working (and can fetch the fix) even if the dashboard is broken.

Settings: UPDATE_REPO (git address), UPDATE_KEY_DIR (holds deploy_key and known_hosts), UPDATE_EVERY_MIN.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = os.environ.get("UPDATE_REPO", "")
KEYS = os.environ.get("UPDATE_KEY_DIR", "")
EVERY_MIN = max(1, int(os.environ.get("UPDATE_EVERY_MIN") or 5))
NEEDS_REBUILD = ("Dockerfile", "requirements.txt", "docker-compose.yml")
TRY_IT = ("import pathlib, demo, pull, render, serve, update;"
          "render.write_page({'demo': True}, pathlib.Path('build/try.html'))")


def log(msg: str):
    print(f"{time.strftime('%Y-%m-%d %H:%M')} {msg}", flush=True)


def git(*args: str, raw: bool = False):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if KEYS:
        env["GIT_SSH_COMMAND"] = (f"ssh -i {KEYS}/deploy_key -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 "
                                  f"-o UserKnownHostsFile={KEYS}/known_hosts -o StrictHostKeyChecking=yes")
    out = subprocess.run(["git", "-c", f"safe.directory={ROOT}", *args], cwd=ROOT, env=env, capture_output=True, timeout=120)
    if out.returncode:
        raise RuntimeError(out.stderr.decode(errors="replace").strip()[-400:] or f"git {args[0]} failed")
    return out.stdout if raw else out.stdout.decode().strip()


def problem_with(commit: str) -> str | None:
    """Load the new version in a temporary folder. Returns the error, or None if it's fine."""
    with tempfile.TemporaryDirectory() as td:
        with tarfile.open(fileobj=io.BytesIO(git("archive", commit, raw=True))) as tar:
            tar.extractall(td, filter="data")
        try:
            r = subprocess.run([sys.executable, "-B", "-c", TRY_IT], cwd=td, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return "it didn't finish loading within a minute"
        return None if r.returncode == 0 else (r.stderr.strip().splitlines() or ["unknown error"])[-1]


def check(rejected: str | None = None) -> str | None:
    """One check. Returns the commit that was refused, if any, so it isn't tried again every time."""
    if not (ROOT / ".git").exists():
        git("init", "-q", "-b", "main")
    git("fetch", "-q", "--no-tags", REPO, "main")
    new = git("rev-parse", "FETCH_HEAD")
    try:
        old = git("rev-parse", "-q", "--verify", "HEAD")
    except RuntimeError:
        old = None  # first run
    if new == old or new == rejected:
        return rejected
    error = problem_with(new)
    if error:
        log(f"NOT updating to {new[:7]}, it doesn't load: {error}. Still running {old[:7] if old else 'the copied version'}.")
        return new
    changed = git("diff", "--name-only", old, new).splitlines() if old else []
    git("reset", "-q", "--hard", new)
    (ROOT / ".deployed").write_text(new + "\n")
    log(f"updated to {new[:7]}: {git('log', '-1', '--format=%s', new)}")
    rebuild = [f for f in changed if f in NEEDS_REBUILD]
    if rebuild:
        log(f"{', '.join(rebuild)} changed. Run this on the server to apply it: docker compose up -d --build")
    if "update.py" in changed and "--once" not in sys.argv:
        os.execv(sys.executable, [sys.executable, "-u", str(ROOT / "update.py")])  # carry on as the new updater
    return None


def main() -> int:
    if not REPO:
        log("UPDATE_REPO is not set")
        return 1
    if "--once" in sys.argv:
        return 1 if check() else 0
    log(f"following main every {EVERY_MIN} min")
    rejected = None
    while True:
        try:
            rejected = check(rejected)
        except Exception as e:  # GitHub or the network being down must not stop later checks
            log(f"check failed, will try again: {e}")
        time.sleep(EVERY_MIN * 60)


if __name__ == "__main__":
    sys.exit(main())
