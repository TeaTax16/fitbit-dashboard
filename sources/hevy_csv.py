"""Hevy CSV export -> workouts + lift stats.

Hevy exports one row per set. Columns are read by header name (with aliases),
never by position, so a changed export fails loudly instead of silently.

The output shape is what a future hevy_api.py (v2, Hevy Pro) should also
return, so the dashboard never has to change when the source does.
"""
from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

# Canonical field -> accepted header names (lowercased).
HEADER_ALIASES = {
    "title": ["title", "workout_title", "workout name", "name"],
    "start_time": ["start_time", "start time", "start", "date"],
    "end_time": ["end_time", "end time", "end"],
    "exercise": ["exercise_title", "exercise title", "exercise", "exercise_name"],
    "set_index": ["set_index", "set index", "set_order", "set"],
    "set_type": ["set_type", "set type", "type"],
    "weight_kg": ["weight_kg", "weight (kg)"],
    "weight_lb": ["weight_lbs", "weight_lb", "weight (lbs)", "weight (lb)"],
    "reps": ["reps", "repetitions"],
    "rpe": ["rpe"],
    "distance_km": ["distance_km", "distance (km)"],
    "duration_s": ["duration_seconds", "duration (s)", "duration"],
}
REQUIRED = ["title", "start_time", "exercise", "reps"]

# Hevy has used a few date formats over time; ISO is tried first.
DATE_FORMATS = [
    "%d %b %Y, %H:%M",
    "%d %B %Y, %H:%M",
    "%b %d, %Y, %I:%M %p",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d/%m/%Y %H:%M",
    "%m/%d/%Y %H:%M",
]

# Fallback when an exercise isn't in muscle_map.json. First match wins.
MUSCLE_KEYWORDS = [
    (r"\b(running|run|treadmill|bike|cycling|elliptical|stair ?master|walking|walk|ski erg|rowing machine|rower)\b", "cardio"),
    (r"romanian|rdl|stiff|good morning|leg curl|hamstring|nordic", "hamstrings"),
    (r"hip thrust|glute|kickback", "glutes"),
    (r"squat|leg press|lunge|split squat|leg extension|step up|hack", "quads"),
    (r"deadlift|back extension|hyperextension", "back"),
    (r"calf", "calves"),
    (r"bench|chest|fly|flye|crossover|push up|pushup|dip|pec", "chest"),
    (r"overhead press|shoulder press|military|lateral raise|front raise|rear delt|face pull|arnold|upright row", "shoulders"),
    (r"pull up|pullup|chin up|chinup|pulldown|row|lat |shrug", "back"),
    (r"curl", "biceps"),
    (r"tricep|skull|pushdown|extension", "triceps"),
    (r"crunch|plank|sit up|\bab\b|\babs\b|leg raise|russian twist|wheel|core", "core"),
]


def _norm(h: str) -> str:
    return h.strip().lower().replace("\ufeff", "")


def _map_headers(headers: list[str]) -> dict[str, str]:
    lowered = {_norm(h): h for h in headers}
    found = {}
    for field, aliases in HEADER_ALIASES.items():
        for a in aliases:
            if a in lowered:
                found[field] = lowered[a]
                break
    missing = [f for f in REQUIRED if f not in found]
    if missing:
        raise ValueError(
            f"Hevy CSV is missing required columns {missing}. "
            f"Headers seen: {headers}. Update HEADER_ALIASES in sources/hevy_csv.py."
        )
    if "weight_kg" not in found and "weight_lb" not in found:
        raise ValueError(f"Hevy CSV has no weight column. Headers seen: {headers}")
    return found


def parse_dt(s: str) -> datetime | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        pass
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"Unrecognised Hevy date format: {s!r}. Add it to DATE_FORMATS.")


def _num(s) -> float | None:
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def e1rm(weight: float, reps: float) -> float | None:
    """Epley estimate. Ignores sets over 12 reps, where it gets unreliable."""
    if not weight or not reps or reps <= 0 or reps > 12:
        return None
    return weight if reps == 1 else weight * (1 + reps / 30)


def muscle_for(exercise: str, muscle_map: dict[str, str]) -> tuple[str, bool]:
    """Returns (muscle group, guessed?)."""
    if exercise in muscle_map:
        return muscle_map[exercise], False
    low = exercise.lower()
    for pattern, muscle in MUSCLE_KEYWORDS:
        if re.search(pattern, low):
            return muscle, True
    return "other", True


def newest_export(folder: Path) -> Path | None:
    csvs = sorted(folder.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    return csvs[0] if csvs else None


def load(folder: Path, since: date) -> dict:
    """Parse the newest CSV in `folder`. Always returns a dict; status says what happened."""
    folder.mkdir(parents=True, exist_ok=True)
    map_path = folder / "muscle_map.json"
    muscle_map = json.loads(map_path.read_text()) if map_path.exists() else {}

    export = newest_export(folder)
    if not export:
        return {"status": "no_export", "message": "No Hevy CSV in hevy/ yet.", "workouts": []}

    with export.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        cols = _map_headers(reader.fieldnames or [])
        rows = list(reader)

    unit = "kg" if "weight_kg" in cols else "lb"
    wcol = cols["weight_kg"] if unit == "kg" else cols["weight_lb"]

    # Group rows into workouts keyed by (title, start_time).
    workouts: dict[tuple, dict] = {}
    unmapped: set[str] = set()
    for r in rows:
        start = parse_dt(r[cols["start_time"]])
        if start is None or start.date() < since:
            continue
        end = parse_dt(r.get(cols.get("end_time", ""), "")) if "end_time" in cols else None
        key = (r[cols["title"]], start)
        w = workouts.setdefault(key, {
            "title": r[cols["title"]],
            "start": start,
            "end": end,
            "exercises": {},
        })
        name = r[cols["exercise"]].strip()
        muscle, guessed = muscle_for(name, muscle_map)
        if guessed:
            unmapped.add(name)
        ex = w["exercises"].setdefault(name, {"name": name, "muscle": muscle,
                                              "muscle_guessed": guessed, "sets": []})
        set_type = (r.get(cols.get("set_type", ""), "") or "normal").strip().lower()
        ex["sets"].append({
            "type": set_type,
            "weight": _num(r.get(wcol)),
            "reps": _num(r.get(cols["reps"])),
            "rpe": _num(r.get(cols["rpe"])) if "rpe" in cols else None,
            "distance_km": _num(r.get(cols["distance_km"])) if "distance_km" in cols else None,
            "duration_s": _num(r.get(cols["duration_s"])) if "duration_s" in cols else None,
        })

    out = []
    for (title, start), w in sorted(workouts.items(), key=lambda kv: kv[0][1]):
        exercises = list(w["exercises"].values())
        volume = 0.0
        for ex in exercises:
            working = [s for s in ex["sets"] if s["type"] != "warmup"]
            ex_vol = sum((s["weight"] or 0) * (s["reps"] or 0) for s in working)
            ex["volume"] = round(ex_vol, 1)
            ex["working_sets"] = len(working)
            best = max(working, key=lambda s: e1rm(s["weight"], s["reps"]) or 0, default=None)
            ex["best_set"] = ({"weight": best["weight"], "reps": best["reps"]}
                              if best and e1rm(best["weight"], best["reps"]) else None)
            ex["e1rm"] = round(e1rm(best["weight"], best["reps"]), 1) if ex["best_set"] else None
            volume += ex_vol
        end = w["end"]
        out.append({
            "id": f"hevy-{start.isoformat()}",
            "source": "hevy",
            "title": title,
            "start": start.isoformat(),
            "end": end.isoformat() if end else None,
            "duration_min": round((end - start).total_seconds() / 60) if end else None,
            "volume": round(volume, 1),
            "working_sets": sum(ex["working_sets"] for ex in exercises),
            "exercises": exercises,
        })

    return {
        "status": "ok" if out else "empty",
        "export_file": export.name,
        "export_date": datetime.fromtimestamp(export.stat().st_mtime).date().isoformat(),
        "unit": unit,
        "workouts": out,
        "unmapped_exercises": sorted(unmapped),
        "stats": lift_stats(out, unit) if out else None,
    }


def _week(d: date) -> str:
    return (d - timedelta(days=d.weekday())).isoformat()  # Monday of that week


def lift_stats(workouts: list[dict], unit: str) -> dict:
    weekly_volume: dict[str, float] = defaultdict(float)
    weekly_sessions: dict[str, int] = defaultdict(int)
    weekly_muscle: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    e1rm_trend: dict[str, list] = defaultdict(list)
    best_so_far: dict[str, float] = {}
    prs = []
    last_trained: dict[str, str] = {}

    for w in workouts:  # already chronological
        d = datetime.fromisoformat(w["start"]).date()
        wk = _week(d)
        weekly_volume[wk] += w["volume"]
        weekly_sessions[wk] += 1
        for ex in w["exercises"]:
            weekly_muscle[wk][ex["muscle"]] += ex["volume"]
            if ex["working_sets"]:
                last_trained[ex["muscle"]] = d.isoformat()
            if ex["e1rm"]:
                e1rm_trend[ex["name"]].append({"date": d.isoformat(), "e1rm": ex["e1rm"],
                                                "best_set": ex["best_set"]})
                prev = best_so_far.get(ex["name"])
                if prev is not None and ex["e1rm"] > prev:
                    prs.append({"date": d.isoformat(), "exercise": ex["name"], "e1rm": ex["e1rm"],
                                "previous": prev, "best_set": ex["best_set"]})
                if prev is None or ex["e1rm"] > prev:
                    best_so_far[ex["name"]] = ex["e1rm"]

    today = date.today()
    # Main lifts = the 5 exercises logged most often.
    main = sorted(e1rm_trend, key=lambda n: len(e1rm_trend[n]), reverse=True)[:5]
    return {
        "unit": unit,
        "weekly": [{"week": k, "volume": round(weekly_volume[k], 1), "sessions": weekly_sessions[k],
                    "by_muscle": {m: round(v, 1) for m, v in weekly_muscle[k].items()}}
                   for k in sorted(weekly_volume)],
        "main_lifts": main,
        "e1rm_trend": {n: e1rm_trend[n] for n in main},
        "best_e1rm": {n: v for n, v in best_so_far.items()},
        "prs": prs[-20:],
        "days_since_muscle": {m: (today - date.fromisoformat(d)).days
                              for m, d in sorted(last_trained.items())},
    }
