"""Google Health API (v4) client for Fitbit Air data. Read-only.

Endpoint and field names come from the v4 reference (Dec 2026):
  list:        GET  /v4/users/me/dataTypes/{type}/dataPoints?filter=...&pageSize=&pageToken=
  dailyRollUp: POST /v4/users/me/dataTypes/{type}/dataPoints:dailyRollUp
Some details were not confirmed in the docs (marked UNCONFIRMED). Every fetch
is defensive: a failure is recorded and the pull carries on. Run with --debug
on the first pull to dump raw responses into raw/ and check the shapes.
"""
from __future__ import annotations

import json
import random
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import settings_store

BASE = "https://health.googleapis.com/v4/users/me"
SCOPE_PREFIX = "https://www.googleapis.com/auth/googlehealth."
SCOPES = [
    SCOPE_PREFIX + "sleep.readonly",
    SCOPE_PREFIX + "health_metrics_and_measurements.readonly",  # HR, HRV, resting HR, SpO2, weight
    SCOPE_PREFIX + "activity_and_fitness.readonly",              # steps, calories, active minutes, exercise
    SCOPE_PREFIX + "profile.readonly",
]

THROTTLE_S = 0.23          # keeps well under 300 requests/minute per user
RETRY_STATUSES = {429, 500, 503, 504}
MAX_RETRIES = 5


class SignInRequired(Exception):
    """Raised instead of opening the browser when interactive=False (scheduled or server-driven pulls)."""


class SetupRequired(Exception):
    """No Google client saved yet. It's added on the Settings screen."""


class ApiError(Exception):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f"HTTP {status} from {url}: {body[:300]}")
        self.status = status


# ---------------------------------------------------------------- auth

def authorized_session(client_secret: Path, token_path: Path, interactive: bool = True):
    """Returns a requests-compatible session. Opens the browser when a (re)login is needed.

    In OAuth Testing mode Google expires refresh tokens after 7 days, so expect a
    browser login about once a week.
    """
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import AuthorizedSession, Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if creds and not set(SCOPES).issubset(set(creds.scopes or [])):
            creds = None  # scopes changed since last login
    if creds and not creds.valid and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            print("Google sign-in expired (Testing mode tokens last 7 days).")
            creds = None
    if not creds or not creds.valid:
        if not client_secret.exists():
            raise SetupRequired("Google isn't set up yet. Add your client on the Settings screen.")
        if not interactive:
            raise SignInRequired("Google sign-in needed (it expires every 7 days in Testing mode).")
        flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES)
        creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
        settings_store.note_signin()
    settings_store.write_private(token_path, creds.to_json())
    return AuthorizedSession(creds)


REMOTE_REDIRECT = "http://localhost:8199/"  # nothing listens here: the browser shows an error page whose address holds the code


def start_remote_signin(client_secret: Path):
    """Returns (flow, url, state). Works with the same Desktop client, from any device."""
    from google_auth_oauthlib.flow import Flow
    flow = Flow.from_client_secrets_file(str(client_secret), SCOPES, redirect_uri=REMOTE_REDIRECT,
                                         autogenerate_code_verifier=True)
    url, state = flow.authorization_url(access_type="offline", prompt="consent")
    return flow, url, state


def finish_remote_signin(flow, state: str, pasted: str, token_path: Path) -> None:
    """`pasted` is the full http://localhost:8199/?... address from the browser."""
    import hmac
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(pasted.strip()).query)
    if "error" in q:
        raise ValueError(f"Google said: {q['error'][0]}")
    if not q.get("code") or not q.get("state"):
        raise ValueError("That address has no sign-in code. Copy the whole address, starting with http://localhost:8199")
    if not hmac.compare_digest(q["state"][0], state):
        raise ValueError("That address is from an older sign-in. Start again.")
    granted = set((q.get("scope") or [""])[0].split())
    if granted and not set(SCOPES).issubset(granted):
        raise ValueError("Some permissions were left unticked. Start again and tick all four.")
    flow.fetch_token(code=q["code"][0])
    settings_store.write_private(token_path, flow.credentials.to_json())
    settings_store.note_signin()


# ---------------------------------------------------------------- helpers

def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    s = re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00"))  # trim nanoseconds
    return datetime.fromisoformat(s)


def civil_date(obj) -> str | None:
    """{'year':2026,'month':4,'day':20} or {'date': {...}} or 'YYYY-MM-DD' -> 'YYYY-MM-DD'."""
    if obj is None:
        return None
    if isinstance(obj, str):
        return obj[:10]
    if isinstance(obj, dict):
        if "date" in obj:
            return civil_date(obj["date"])
        if {"year", "month", "day"} <= obj.keys():
            return date(int(obj["year"]), int(obj["month"]), int(obj["day"])).isoformat()
    return None


def civil_dt(d: date, end_of_day: bool = False) -> dict:
    t = {"hours": 23, "minutes": 59, "seconds": 59, "nanos": 0} if end_of_day else \
        {"hours": 0, "minutes": 0, "seconds": 0, "nanos": 0}
    return {"date": {"year": d.year, "month": d.month, "day": d.day}, "time": t}


def duration_min(s: str | None) -> float | None:
    """Protobuf Duration string '1834s' or '1834.5s' -> minutes."""
    if not s:
        return None
    m = re.fullmatch(r"([\d.]+)s", str(s))
    return round(float(m.group(1)) / 60, 1) if m else None


def num(v) -> float | None:
    """int64 values arrive as strings."""
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


TIME_KEYS = {"name", "dataSource", "civilStartTime", "civilEndTime", "startTime", "endTime"}


def payload(point: dict) -> dict:
    """A data point has exactly one payload key (heartRate, sleep, steps...). Return it."""
    for k, v in point.items():
        if k not in TIME_KEYS and isinstance(v, dict):
            return v
    return {}


def source_of(point: dict) -> str:
    """'fitbit_air', 'apple_health', or the platform name. Rollups carry no dataSource."""
    ds = point.get("dataSource") or {}
    platform = ds.get("platform", "")
    if platform == "FITBIT":
        return "fitbit_air"
    if platform == "HEALTH_KIT":
        return "apple_health"
    return platform.lower() or "unknown"


def device_of(point: dict) -> str | None:
    return ((point.get("dataSource") or {}).get("device") or {}).get("displayName")


def first_number(d: dict, prefer: list[str]) -> float | None:
    for k in prefer:
        if k in d and num(d[k]) is not None:
            return num(d[k])
    for k, v in d.items():
        if k in ("date", "interval", "sampleTime", "metadata"):
            continue
        if num(v) is not None:
            return num(v)
    return None


# ---------------------------------------------------------------- client

class Client:
    def __init__(self, session, debug_dir: Path | None = None):
        self.s = session
        self.debug_dir = debug_dir
        self._last = 0.0

    def _request(self, method: str, url: str, **kw) -> dict:
        for attempt in range(MAX_RETRIES + 1):
            wait = THROTTLE_S - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            r = self.s.request(method, url, timeout=60, **kw)
            if r.status_code < 400:
                return r.json() if r.content else {}
            if r.status_code in RETRY_STATUSES and attempt < MAX_RETRIES:
                retry_after = num(r.headers.get("Retry-After"))
                time.sleep(retry_after if retry_after else (2 ** attempt) + random.random())
                continue
            raise ApiError(r.status_code, r.text, url)
        raise RuntimeError("unreachable")

    def _dump(self, name: str, data):
        if self.debug_dir:
            self.debug_dir.mkdir(parents=True, exist_ok=True)
            (self.debug_dir / f"{name}.json").write_text(json.dumps(data, indent=2))

    def get(self, path: str) -> dict:
        return self._request("GET", f"{BASE}/{path}")

    def list_points(self, data_type: str, filt: str, page_size: int) -> list[dict]:
        url = f"{BASE}/dataTypes/{data_type}/dataPoints"
        points, token = [], None
        while True:
            params = {"filter": filt, "pageSize": page_size}
            if token:
                params["pageToken"] = token
            resp = self._request("GET", url, params=params)
            points.extend(resp.get("dataPoints", []))
            token = resp.get("nextPageToken")
            if not token:
                return points

    def list_with_fallback(self, data_type: str, field: str, build, page_size: int) -> list[dict]:
        """Filter fields are snake_case per the reference, but one doc example uses camelCase.
        Try snake_case first, fall back to camelCase on HTTP 400."""
        snake = field
        camel = re.sub(r"_(\w)", lambda m: m.group(1).upper(), field)
        try:
            pts = self.list_points(data_type, build(snake), page_size)
        except ApiError as e:
            if e.status != 400 or camel == snake:
                raise
            pts = self.list_points(data_type, build(camel), page_size)
        self._dump(data_type, pts[:50])
        return pts

    def daily_rollup(self, data_type: str, start: date, end: date, chunk_days: int,
                     family: str | None = "users/me/dataSourceFamilies/google-wearables") -> list[dict]:
        """dailyRollUp in chunks. `end` is inclusive. Per OpenFit's observed behaviour the range
        end is sent as the last day at 23:59:59 (the reference says exclusive; UNCONFIRMED)."""
        url = f"{BASE}/dataTypes/{data_type}/dataPoints:dailyRollUp"
        out, cur = [], start
        while cur <= end:
            chunk_end = min(cur + timedelta(days=chunk_days - 1), end)
            body = {"range": {"start": civil_dt(cur), "end": civil_dt(chunk_end, end_of_day=True)},
                    "windowSizeDays": 1, "pageSize": chunk_days}
            if family:
                body["dataSourceFamily"] = family
            token = None
            while True:
                if token:
                    body["pageToken"] = token
                resp = self._request("POST", url, json=body)
                out.extend(resp.get("rollupDataPoints", []))
                token = resp.get("nextPageToken")
                if not token:
                    break
            cur = chunk_end + timedelta(days=1)
        self._dump(f"{data_type}.dailyRollUp", out[:50])
        return out


# ---------------------------------------------------------------- fetchers
# Each returns a list of plain records for data.json.

def fetch_profile(c: Client) -> dict:
    p = c.get("profile")
    c._dump("profile", p)
    return p


def fetch_daily_rollup(c: Client, data_type: str, start: date, end: date, chunk_days: int,
                       prefer: list[str], extract=None) -> list[dict]:
    recs = []
    for pt in c.daily_rollup(data_type, start, end, chunk_days):
        d = civil_date(pt.get("civilStartTime"))
        body = payload(pt)
        if extract:
            extra = extract(body)
            if d and extra:
                recs.append({"date": d, "source": "fitbit_air", **extra})
            continue
        val = first_number(body, prefer)
        if d and val is not None:
            recs.append({"date": d, "source": "fitbit_air", "value": val})
    return sorted(recs, key=lambda r: r["date"])


def active_minutes_by_level(body: dict) -> dict | None:
    """{'activeMinutesRollupByActivityLevel': [{'activityLevel': 'LIGHT', 'activeMinutesSum': '243'}, ...]}
    value = moderate + vigorous (Fitbit's 'active minutes'); light kept separately."""
    levels = {str(r.get("activityLevel", "")).lower(): num(r.get("activeMinutesSum")) or 0
              for r in body.get("activeMinutesRollupByActivityLevel", []) or []}
    if not levels:
        return None
    return {"value": levels.get("moderate", 0) + levels.get("vigorous", 0), "light": levels.get("light", 0),
            "moderate": levels.get("moderate", 0), "vigorous": levels.get("vigorous", 0)}


def fetch_daily_type(c: Client, data_type: str, field: str, start: date,
                     prefer: list[str]) -> list[dict]:
    pts = c.list_with_fallback(data_type, field, lambda f: f'{f}.date >= "{start.isoformat()}"', 1000)
    recs = []
    for pt in pts:
        body = payload(pt)
        d = civil_date(body.get("date")) or civil_date((body.get("sampleTime") or {}).get("civilTime"))
        val = first_number(body, prefer)
        if d and val is not None:
            recs.append({"date": d, "value": val, "source": source_of(pt), "device": device_of(pt)})
    return sorted(recs, key=lambda r: r["date"])


def fetch_samples(c: Client, data_type: str, field: str, start: datetime, prefer: list[str],
                  scale: float = 1.0) -> list[dict]:
    pts = c.list_with_fallback(
        data_type, field, lambda f: f'{f}.sample_time.physical_time >= "{iso_z(start)}"', 1000)
    recs = []
    for pt in pts:
        body = payload(pt)
        t = parse_ts((body.get("sampleTime") or {}).get("physicalTime"))
        val = first_number(body, prefer)
        if t and val is not None:
            recs.append({"time": t.isoformat(), "date": t.astimezone().date().isoformat(),
                         "value": round(val * scale, 2), "source": source_of(pt), "device": device_of(pt)})
    return sorted(recs, key=lambda r: r["time"])


STAGE_NAMES = {"DEEP": "deep", "LIGHT": "light", "REM": "rem", "AWAKE": "awake",
               "WAKE": "awake", "RESTLESS": "restless", "ASLEEP": "asleep"}


def fetch_sleep(c: Client, start: datetime) -> list[dict]:
    pts = c.list_with_fallback("sleep", "sleep",
                               lambda f: f'{f}.interval.end_time >= "{iso_z(start)}"', 25)
    recs = []
    for pt in pts:
        s = payload(pt)
        iv = s.get("interval", {})
        st, en = parse_ts(iv.get("startTime")), parse_ts(iv.get("endTime"))
        if not (st and en):
            continue
        summ = s.get("summary", {})
        stages = {}
        for row in summ.get("stagesSummary", []) or []:
            key = STAGE_NAMES.get(str(row.get("type", "")).upper().replace("STAGE_", ""),
                                  str(row.get("type", "")).lower())
            stages[key] = stages.get(key, 0) + (num(row.get("minutes")) or 0)
        if not stages:  # derive from the stage list if no summary
            for row in s.get("stages", []) or []:
                a, b = parse_ts(row.get("startTime")), parse_ts(row.get("endTime"))
                if a and b:
                    key = STAGE_NAMES.get(str(row.get("type", "")).upper(), str(row.get("type", "")).lower())
                    stages[key] = stages.get(key, 0) + (b - a).total_seconds() / 60
        asleep = num(summ.get("minutesAsleep"))
        if asleep is None and stages:
            asleep = sum(v for k, v in stages.items() if k != "awake")
        in_bed = num(summ.get("minutesInSleepPeriod")) or (en - st).total_seconds() / 60
        meta = s.get("metadata") or {}
        recs.append({
            "source": source_of(pt),
            "nap": bool(meta.get("nap")),
            "flagged_main": bool(meta.get("mainSleep")),
            "date": civil_date(iv.get("civilEndTime")) or en.astimezone().date().isoformat(),
            "start": st.isoformat(), "end": en.isoformat(),
            "minutes_asleep": round(asleep) if asleep is not None else None,
            "minutes_awake": num(summ.get("minutesAwake")),
            "minutes_in_bed": round(in_bed),
            "minutes_to_fall_asleep": num(summ.get("minutesToFallAsleep")),
            "efficiency": round(100 * asleep / in_bed) if asleep and in_bed else None,
            "stages": {k: round(v) for k, v in stages.items()},
        })
    # One main sleep per day: the one Google marks as such, or the longest if none is. A nap never counts as
    # the night, even on a day with no night recorded.
    by_date: dict[tuple, dict] = {}
    size = lambda r: (r["flagged_main"], r["minutes_in_bed"])
    for r in recs:
        k = (r["date"], r["source"])
        if not r["nap"] and (k not in by_date or size(r) > size(by_date[k])):
            by_date[k] = r
    for r in recs:
        r["main"] = by_date.get((r["date"], r["source"])) is r
        del r["flagged_main"]
    return sorted(recs, key=lambda r: r["start"])


def fetch_exercise(c: Client, start: datetime) -> list[dict]:
    # interval.start_time / end_time are rejected (INVALID_DATA_POINT_FILTER); civil_start_time works.
    pts = c.list_with_fallback("exercise", "exercise",
                               lambda f: f'{f}.interval.civil_start_time >= "{start.date().isoformat()}"', 25)
    recs = []
    for pt in pts:
        e = payload(pt)
        iv = e.get("interval", {})
        st, en = parse_ts(iv.get("startTime")), parse_ts(iv.get("endTime"))
        if not (st and en):
            continue
        m = e.get("metricsSummary", {}) or {}
        dist_mm = num(m.get("distanceMillimeters"))
        recs.append({
            "id": pt.get("name"),
            "source": source_of(pt),
            "type": e.get("exerciseType") or "EXERCISE",
            "display_name": e.get("displayName"),
            "start": st.isoformat(), "end": en.isoformat(),
            "duration_min": duration_min(e.get("activeDuration")) or round((en - st).total_seconds() / 60),
            "calories": num(m.get("caloriesKcal")),
            "avg_hr": num(m.get("averageHeartRateBeatsPerMinute")),
            "steps": num(m.get("steps")),
            "distance_km": round(dist_mm / 1e6, 2) if dist_mm else None,
            "hr_zones": m.get("heartRateZoneDurations"),
        })
    return sorted(recs, key=lambda r: r["start"])


def heart_rate_window(c: Client, start: datetime, end: datetime) -> dict | None:
    """Average / max HR between two aware datetimes, from intraday heart-rate samples."""
    def build(f):
        return (f'{f}.sample_time.physical_time >= "{iso_z(start)}" AND '
                f'{f}.sample_time.physical_time < "{iso_z(end)}"')
    pts = c.list_with_fallback("heart-rate", "heart_rate", build, 10000)
    bpm = [num(payload(p).get("beatsPerMinute")) for p in pts if source_of(p) == "fitbit_air"]
    bpm = [b for b in bpm if b]
    if not bpm:
        return None
    return {"avg_hr": round(sum(bpm) / len(bpm)), "max_hr": round(max(bpm)), "samples": len(bpm)}
