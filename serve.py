#!/usr/bin/env python3
"""Serve the dashboard locally so every page load pulls the freshest data.

    .venv/bin/python serve.py            # starts on http://127.0.0.1:8765 and opens it
    .venv/bin/python serve.py --no-open  # start without opening the browser

How it works:
  - The page loads straight away with the last data, then asks this server to refresh.
  - The server runs the same pull as `python pull.py` (Google Health + newest Hevy CSV),
    rewrites build/index.html, and the page reloads itself if anything changed.
  - At most one pull a minute; refreshes in between reuse the last result.
  - It never opens a Google sign-in by itself. When the weekly sign-in has expired the
    page shows a "Sign in to Google" button, which starts it.

It always listens on 127.0.0.1 only, and rejects unexpected Host/Origin headers.

On a server (see docker-compose.yml) Tailscale sits in front of it. Set:
  DASH_URL         https://health.<tailnet>.ts.net, the only address it answers to
  ALLOWED_USERS    comma-separated Tailscale logins that may see it; everyone else gets a 403
  PULL_EVERY_MIN   optional background pull, e.g. 30
The login comes from the Tailscale-User-Login header, which `tailscale serve` sets itself. That is only
trustworthy because nothing except `tailscale serve` can reach 127.0.0.1, so never publish this port.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pull  # noqa: E402
import render  # noqa: E402
import settings_store  # noqa: E402
import widgets  # noqa: E402
from sources import google_health, hevy_csv  # noqa: E402

HOST = "127.0.0.1"
MIN_INTERVAL_S = 60
MAX_CSV_BYTES = 10 * 1024 * 1024
DASH_URL = os.environ.get("DASH_URL", "").strip().rstrip("/")
ALLOWED_USERS = {u.strip().lower() for u in os.environ.get("ALLOWED_USERS", "").split(",") if u.strip()}
PULL_EVERY_MIN = int(os.environ.get("PULL_EVERY_MIN") or 0)
REMOTE = bool(DASH_URL)

_lock = threading.Lock()
_state: dict = {"last_try": 0.0, "last": None}
_signin: dict = {}  # the one sign-in in progress: flow + state


def refresh(interactive: bool = False, force: bool = False) -> dict:
    """One pull at a time. Callers that arrive while one is running wait for it and reuse its result."""
    with _lock:
        fresh_enough = time.time() - _state["last_try"] < MIN_INTERVAL_S
        if not interactive and not force and fresh_enough and _state["last"] is not None:
            return {**_state["last"], "cached": True}
        _state["last_try"] = time.time()
        try:
            result = pull.run(interactive=interactive)
        except Exception as e:  # a failed pull must never take the server down
            result = {"status": "error", "message": str(e)}
        if result["status"] == "signin_needed":
            result["signin"] = "paste" if REMOTE else "browser"
        _state["last"] = result
        return result


def save_hevy(raw: bytes) -> dict:
    """Parse the whole CSV first; only a file that parses is kept, so a bad upload can't break later pulls."""
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "upload.csv").write_bytes(raw)
        try:
            parsed = hevy_csv.load(Path(td), date(1970, 1, 1))
        except (ValueError, UnicodeDecodeError) as e:
            return {"status": "error", "message": f"That isn't a Hevy workout export: {e}"}
    if not parsed["workouts"]:
        return {"status": "error", "message": "That file has no workouts in it."}
    (ROOT / "hevy" / f"upload-{time.strftime('%Y%m%d-%H%M%S')}.csv").write_bytes(raw)
    return refresh(force=True)


def restart_after_update():
    """update.py writes .deployed after changing the code. Exit then; Docker starts the new version."""
    marker = ROOT / ".deployed"
    read = lambda: marker.read_text() if marker.exists() else ""
    before = read()
    while read() == before:
        time.sleep(5)
    with _lock:  # let a sync that's running finish first
        print("Code updated, restarting.", flush=True)
        os._exit(0)


def background_pulls():
    while True:
        refresh()
        time.sleep(PULL_EVERY_MIN * 60)


class Handler(BaseHTTPRequestHandler):
    server_version = "dashboard"

    def _allowed(self) -> bool:
        if REMOTE:
            hosts, origins = {urlparse(DASH_URL).netloc}, {DASH_URL}
            if (self.headers.get("Tailscale-User-Login") or "").lower() not in ALLOWED_USERS:
                return False
        else:
            port = self.server.server_address[1]
            hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
            origins = {f"http://{h}" for h in hosts}
        if self.headers.get("Host") not in hosts:          # blocks DNS-rebinding tricks
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in origins         # blocks other sites' requests

    def _body(self, limit: int) -> bytes | None:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        return self.rfile.read(n) if 0 < n <= limit else None

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")                      # no other site can show this page inside its own
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: dict, code: int = 200):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        if not self._allowed():
            return self._send(403, b"Forbidden", "text/plain")
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            page = render.PAGE if render.PAGE.exists() else render.TEMPLATE   # before the first pull: the labelled demo
            return self._send(200, page.read_bytes(), "text/html; charset=utf-8")
        if path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):   # home screen icon
            return self._send(200, (ROOT / "apple-touch-icon.png").read_bytes(), "image/png")
        if path == "/api/settings":
            return self._json(settings_store.status())   # what's set up, never the keys themselves
        if path == "/api/widget":   # the few numbers the iPhone widgets show
            try:
                numbers = widgets.feed(json.loads((ROOT / "dashboard_data.json").read_text()))
            except (OSError, ValueError):
                return self._json({"status": "error", "message": "No data yet."}, 503)
            return self._json({**numbers, "signin": (_state["last"] or {}).get("status") in ("signin_needed", "setup_needed")})
        if path == "/widget.js":
            here = DASH_URL or f"http://{self.headers.get('Host')}"
            return self._send(200, widgets.script(here).encode(), "text/javascript; charset=utf-8")
        if path == "/api/status":
            return self._json(_state["last"] or {"status": "idle"})
        return self._send(404, b"Not found", "text/plain")

    def do_POST(self):
        if not self._allowed():
            return self._send(403, b"Forbidden", "text/plain")
        path = self.path.split("?")[0]
        if path == "/api/refresh":
            return self._json(refresh(interactive=False))
        if path == "/api/signin" and not REMOTE:
            return self._json(refresh(interactive=True))   # opens Google sign-in in your default browser
        if path == "/api/signin/start" and REMOTE:
            try:
                flow, url, state = google_health.start_remote_signin(ROOT / "client_secret.json")
            except Exception as e:
                return self._json({"status": "error", "message": str(e)})
            _signin.clear()
            _signin.update(flow=flow, state=state)
            return self._json({"status": "ok", "url": url})
        if path == "/api/signin/finish" and REMOTE:
            pasted = (self._body(8192) or b"").decode("utf-8", "replace")
            if not _signin:
                return self._json({"status": "error", "message": "Start the sign-in first."})
            try:
                google_health.finish_remote_signin(_signin["flow"], _signin["state"], pasted, ROOT / "token.json")
            except Exception as e:
                return self._json({"status": "error", "message": str(e)})
            _signin.clear()
            return self._json(refresh(force=True))
        if path == "/api/settings/google":
            try:
                body = json.loads(self._body(16384) or b"")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json({"status": "error", "message": "Nothing usable was sent."}, 400)
            try:
                with _lock:  # not while a sync is using the old key
                    saved = settings_store.save_google(body)
                    _signin.clear()
                    _state["last"] = None
            except ValueError as e:
                return self._json({"status": "error", "message": str(e)})
            return self._json({"status": "ok", "settings": saved, "signin": "paste" if REMOTE else "browser"})
        if path == "/api/hevy":
            raw = self._body(MAX_CSV_BYTES)
            if raw is None:
                self.close_connection = True
                return self._json({"status": "error", "message": "The file is empty or over 10 MB."}, 413)
            return self._json(save_hevy(raw))
        return self._send(404, b"Not found", "text/plain")

    def log_message(self, fmt, *args):  # keep the terminal for pull output
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", help="don't open the browser on start")
    args = ap.parse_args()
    if REMOTE and not ALLOWED_USERS:
        print("DASH_URL is set but ALLOWED_USERS is empty. Refusing to start: anyone on the tailnet could read this.")
        return 1
    if (ROOT / "data.json").exists():
        render.main()  # the last data in the current design, ready before the first request
    try:
        httpd = ThreadingHTTPServer((HOST, args.port), Handler)
    except OSError:
        print(f"Port {args.port} is busy. Is the dashboard server already running? Try http://{HOST}:{args.port}")
        return 1
    url = DASH_URL or f"http://{HOST}:{args.port}"
    print(f"Dashboard at {url}  (Ctrl+C to stop)", flush=True)
    if REMOTE:
        threading.Thread(target=restart_after_update, daemon=True).start()
    if PULL_EVERY_MIN:
        threading.Thread(target=background_pulls, daemon=True).start()
    if not args.no_open and not REMOTE:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
