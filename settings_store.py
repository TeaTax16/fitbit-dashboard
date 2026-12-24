"""What the Settings screen saves and shows.

Secrets go in and never come back out: status() says whether a key is saved, never what it is.
Files are written so only their owner can read them, and Git ignores all of them.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CLIENT = ROOT / "client_secret.json"
TOKEN = ROOT / "token.json"
STORE = ROOT / "settings.json"

AUTH_URL = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def write_private(path: Path, text: str) -> None:
    """Replace a file in one step, readable only by its owner from the first byte."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(text)
    tmp.replace(path)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def note_signin() -> None:
    write_private(STORE, json.dumps({**_read(STORE), "google_signed_in_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}))


def parse_client(body: dict) -> tuple[str, str, str | None]:
    """Client ID, secret and project from Google's downloaded file, or from the two typed fields."""
    project = None
    if body.get("file"):
        try:
            data = json.loads(body["file"])
            kind = next(iter(data))
            inner = data[kind]
            cid, secret, project = inner["client_id"], inner["client_secret"], inner.get("project_id")
        except (ValueError, LookupError, TypeError, StopIteration, AttributeError):
            raise ValueError("That isn't the file Google gives you. Download the JSON from your OAuth client's page.") from None
        if kind != "installed":
            raise ValueError("That file is for a web client. In Google Cloud, create one of type Desktop app.")
    else:
        cid, secret = body.get("client_id"), body.get("client_secret")
    cid, secret = str(cid or "").strip(), str(secret or "").strip()
    if not re.fullmatch(r"[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com", cid):
        raise ValueError("That client ID doesn't look right. It ends in .apps.googleusercontent.com")
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,100}", secret):
        raise ValueError("That client secret doesn't look right. It usually starts with GOCSPX-")
    if not re.fullmatch(r"[a-z0-9-]{1,64}", str(project or "")):
        project = None
    return cid, secret, project


def check_with_google(cid: str, secret: str) -> None:
    """Ask Google whether it knows this ID and secret, by trading in a code that can't work.
    A right pair is told the code is bad; a wrong pair is told the client is."""
    import requests
    try:
        r = requests.post(TOKEN_URL, timeout=15, data={"client_id": cid, "client_secret": secret, "code": "healthgrid-check",
                                                       "grant_type": "authorization_code", "redirect_uri": "http://localhost:8199/"})
        error = r.json().get("error")
    except (requests.RequestException, ValueError):
        raise ValueError("Couldn't reach Google to check it, so nothing was changed. Try again in a minute.") from None
    if error == "invalid_client":
        raise ValueError("Google doesn't recognise that ID and secret together. Nothing was changed.")
    if error == "deleted_client":
        raise ValueError("That client was deleted in Google Cloud. Nothing was changed.")
    if error != "invalid_grant":
        raise ValueError(f"Google gave an unexpected answer ({error or r.status_code}). Nothing was changed.")


def save_google(body: dict) -> dict:
    cid, secret, project = parse_client(body)
    check_with_google(cid, secret)
    old = _read(CLIENT).get("installed") or {}
    same = old.get("client_id") == cid
    # Google's own addresses are fixed here, never taken from the upload: they're where sign-ins are sent.
    write_private(CLIENT, json.dumps({"installed": {"client_id": cid, "client_secret": secret, "auth_uri": AUTH_URL, "token_uri": TOKEN_URL,
                                                    "project_id": project or (old.get("project_id") if same else None),
                                                    "redirect_uris": ["http://localhost"]}}))
    if same and TOKEN.exists():
        write_private(TOKEN, json.dumps({**_read(TOKEN), "client_secret": secret}))   # keep the sign-in, use the new secret
    elif TOKEN.exists():
        TOKEN.unlink()                                                                # it belonged to the old client
        write_private(STORE, json.dumps({k: v for k, v in _read(STORE).items() if k != "google_signed_in_at"}))
    return status()


def status() -> dict:
    client, token = _read(CLIENT).get("installed") or {}, _read(TOKEN)
    cid = client.get("client_id") or ""
    exports = sorted((ROOT / "hevy").glob("*.csv"), key=lambda p: p.stat().st_mtime)
    return {
        "google": {"saved": bool(cid and client.get("client_secret")), "project": client.get("project_id"),
                   "client": f"…{cid.split('.')[0][-6:]}" if cid else None, "signed_in": bool(token.get("refresh_token")),
                   "signed_in_at": _read(STORE).get("google_signed_in_at")},
        "hevy": {"saved": bool(exports), "at": datetime.fromtimestamp(exports[-1].stat().st_mtime, timezone.utc).isoformat(timespec="seconds") if exports else None},
    }
