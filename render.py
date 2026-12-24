#!/usr/bin/env python3
"""data.json + profile.json -> your dashboard, build/index.html.

    python render.py

index.html is the design, filled with made-up numbers (demo.py), and is safe to share. Your copy is
the same page with your data between the DATA markers, written to build/, which Git ignores:
    /*DATA:START*/ const DATA = {...}; /*DATA:END*/
pull.py runs this automatically after every pull.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "index.html"         # design + made-up data: goes on GitHub
PAGE = ROOT / "build" / "index.html"   # your data: never leaves your machines
MARKER = re.compile(r"/\*DATA:START\*/.*?/\*DATA:END\*/", re.S)


def _r(v, n=1):
    return round(v, n) if isinstance(v, (int, float)) else v


def _zones_min(z: dict | None) -> dict | None:
    if not z:
        return None
    out = {}
    for k, v in z.items():
        m = re.fullmatch(r"([\d.]+)s", str(v))
        out[k.replace("Time", "")] = round(float(m.group(1)) / 60) if m else None
    return out


def compact_session(s: dict) -> dict:
    out = {
        "title": s.get("title"),
        "type": s.get("type") or ("STRENGTH_TRAINING" if "hevy" in s.get("sources", []) else None),
        "start": s["start"], "end": s.get("end"),
        "duration_min": _r(s.get("duration_min"), 0),
        "calories": _r(s.get("calories"), 0),
        "avg_hr": _r(s.get("avg_hr"), 0), "max_hr": _r(s.get("max_hr"), 0),
        "steps": _r(s.get("steps"), 0), "distance_km": s.get("distance_km"),
        "zones_min": _zones_min(s.get("hr_zones")),
        "sources": s.get("sources", []),
        # Workouts are what you log in Hevy. Everything the Air records on its own is an activity.
        "kind": "workout" if "hevy" in s.get("sources", []) else "activity",
    }
    if "hevy" in s.get("sources", []):
        out["volume"] = s.get("volume")
        out["exercises"] = [{"name": e["name"], "muscle": e["muscle"], "sets": e["working_sets"],
                             "best_set": e["best_set"], "e1rm": e["e1rm"]} for e in s.get("exercises", [])]
    return {k: v for k, v in out.items() if v is not None}


def weekly(daily: list[dict], sessions: list[dict]) -> list[dict]:
    weeks: dict[str, dict] = defaultdict(lambda: defaultdict(list))
    for r in daily:
        d = date.fromisoformat(r["date"])
        wk = (d - timedelta(days=d.weekday())).isoformat()
        for k in ("steps", "active_minutes", "sleep_minutes", "hrv", "resting_hr", "total_calories"):
            if r.get(k) is not None:
                weeks[wk][k].append(r[k])
    sess = defaultdict(lambda: {"activities": 0, "workouts": 0, "activity_min": 0.0, "walk_km": 0.0})
    for s in sessions:
        d = datetime.fromisoformat(s["start"]).astimezone().date()
        wk = (d - timedelta(days=d.weekday())).isoformat()
        if "hevy" in s.get("sources", []):
            sess[wk]["workouts"] += 1
        else:
            sess[wk]["activity_min"] += s.get("duration_min") or 0
            if s.get("type") == "WALKING":  # walks are shown on their own, not as activities
                sess[wk]["walk_km"] += s.get("distance_km") or 0
            else:
                sess[wk]["activities"] += 1
    out = []
    for wk in sorted(set(weeks) | set(sess)):
        w = weeks.get(wk, {})
        avg = lambda k: round(sum(w[k]) / len(w[k]), 1) if w.get(k) else None
        out.append({
            "week": wk, "days": len(w.get("steps", [])),
            "steps_avg": avg("steps"), "active_min_total": round(sum(w.get("active_minutes", []))),
            "sleep_avg": avg("sleep_minutes"), "hrv_avg": avg("hrv"), "rhr_avg": avg("resting_hr"),
            "calories_avg": avg("total_calories"),
            "activities": sess[wk]["activities"], "workouts": sess[wk]["workouts"],
            "activity_min": round(sess[wk]["activity_min"]),
            "walk_km": round(sess[wk]["walk_km"], 1),
        })
    return out


def app_info(with_build: bool) -> dict:
    """Version and recent changes from CHANGELOG.md, plus the commit this copy is running."""
    path, versions = ROOT / "CHANGELOG.md", []
    for line in path.read_text().splitlines() if path.exists() else []:
        if m := re.match(r"## (\S+) - (\d{4}-\d\d-\d\d)", line):
            versions.append({"version": m[1], "date": m[2], "notes": []})
        elif versions and line.startswith("- "):
            versions[-1]["notes"].append(line[2:].strip())
    return {"versions": versions[:3], "build": _commit() if with_build else None}


def _commit() -> str | None:
    """The checked-out commit, read straight from .git so it works without the git program."""
    try:
        head = (ROOT / ".git" / "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head[:7]
        ref = head[5:]
        loose = ROOT / ".git" / ref
        if loose.exists():
            return loose.read_text().strip()[:7]
        packed = (ROOT / ".git" / "packed-refs").read_text()
        return next(line[:7] for line in packed.splitlines() if line.endswith(" " + ref))
    except (OSError, StopIteration):
        return None  # a plain copy without Git


def build(data: dict | None = None, profile: dict | None = None) -> dict:
    app = app_info(with_build=data is None)
    if data is None:
        data = json.loads((ROOT / "data.json").read_text())
        profile_path = ROOT / "profile.json"
        profile = json.loads(profile_path.read_text()) if profile_path.exists() else {}
    profile = profile or {}
    gprof = data.get("profile") or {}

    daily = [{k: _r(v) for k, v in r.items()} for r in data["daily"]]
    sessions = [compact_session(s) for s in data["sessions"]]
    sleep = [{"date": s["date"], "start": s["start"], "end": s["end"],
              "asleep": s["minutes_asleep"], "in_bed": s["minutes_in_bed"],
              "efficiency": s["efficiency"], "stages": s["stages"]}
             for s in data["sleep"] if s.get("main")]
    naps = [{"date": s["date"], "start": s["start"], "end": s["end"], "asleep": s["minutes_asleep"]}
            for s in data["sleep"] if s.get("nap") and s.get("minutes_asleep")]

    return {
        "app": app,
        "pulled_at": data["pulled_at"],
        "range": data["range"],
        "sources": data["sources"],
        "other_sources": data.get("other_sources", {}),
        "me": {
            "name": profile.get("name"),
            "initials": profile.get("initials") or (profile.get("name") or "?")[:1].upper(),
            "age": gprof.get("age"),
            "member_since": profile.get("device_since"),
            "checklist": profile.get("checklist", []),
            "targets": profile.get("targets", {}),
            "notes": profile.get("notes", []),
        },
        "baselines": data["baselines"],
        "daily": daily,
        "weekly": weekly(data["daily"], data["sessions"]),
        "sleep": sleep,
        "naps": naps,
        "sessions": sessions,
        "weight": [{"date": w["date"], "kg": w["value"]} for w in data.get("weight", [])],
        "lifts": data.get("lifts"),
        "gym": data.get("gym", []),
        "warnings": data.get("warnings", []),
    }


def write_page(payload: dict, target: Path) -> int:
    """The template with `payload` as its data, saved to `target`. Returns the data size in bytes."""
    blob = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.read_text()
    if not MARKER.search(html):
        raise ValueError("index.html has no /*DATA:START*/ ... /*DATA:END*/ markers")
    html = MARKER.sub(lambda _: f"/*DATA:START*/ const DATA = {blob}; /*DATA:END*/", html, count=1)
    target.parent.mkdir(exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(html)
    tmp.replace(target)  # atomic, so a request never sees a half-written page
    return len(blob)


def main() -> int:
    payload = build()
    (ROOT / "dashboard_data.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    try:
        size = write_page(payload, PAGE)
    except (OSError, ValueError) as e:
        print(f"render: {e}", file=sys.stderr)
        return 1
    print(f"render: updated build/index.html (pulled {payload['pulled_at']}, {size // 1024} KB of data)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
