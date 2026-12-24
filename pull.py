#!/usr/bin/env python3
"""Pull Fitbit Air (Google Health API) + Hevy (CSV export) into data.json.

    python pull.py                 # normal weekly pull
    python pull.py --debug         # also dump raw API responses to raw/ (do this on the first run)
    python pull.py --no-google     # Hevy only, no network
    python pull.py --days 30

Writes data.json (what the dashboard's DATA object is built from) and coverage.txt.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import mean

from sources import hevy_csv

ROOT = Path(__file__).resolve().parent
OPTIONAL = {"spo2", "respiratory_rate", "skin_temp", "weight"}


# ---------------------------------------------------------------- google

def pull_google(days: int, debug: bool, interactive: bool = True) -> tuple[dict, list[str], object]:
    from sources import google_health as gh

    session = gh.authorized_session(ROOT / "client_secret.json", ROOT / "token.json", interactive=interactive)
    c = gh.Client(session, debug_dir=(ROOT / "raw") if debug else None)

    today = date.today()
    start_d = today - timedelta(days=days)
    start_dt = datetime.combine(start_d, datetime.min.time()).astimezone()

    jobs = {
        "profile": lambda: gh.fetch_profile(c),
        "steps": lambda: gh.fetch_daily_rollup(c, "steps", start_d, today, 90, ["countSum", "count"]),
        "total_calories": lambda: gh.fetch_daily_rollup(c, "total-calories", start_d, today, 14,
                                                        ["kcalSum", "energyKcalSum"]),
        "active_minutes": lambda: gh.fetch_daily_rollup(c, "active-minutes", start_d, today, 14, [],
                                                        extract=gh.active_minutes_by_level),
        "resting_hr": lambda: gh.fetch_daily_type(c, "daily-resting-heart-rate", "daily_resting_heart_rate",
                                                  start_d, ["beatsPerMinute"]),
        "hrv": lambda: gh.fetch_daily_type(c, "daily-heart-rate-variability", "daily_heart_rate_variability",
                                           start_d, ["averageHeartRateVariabilityMilliseconds"]),
        "sleep": lambda: gh.fetch_sleep(c, start_dt),
        "exercise": lambda: gh.fetch_exercise(c, start_dt),
        # Optional extras: fine if the Air doesn't record them.
        "spo2": lambda: gh.fetch_daily_type(c, "daily-oxygen-saturation", "daily_oxygen_saturation",
                                            start_d, ["averagePercentage", "percentage"]),
        "respiratory_rate": lambda: gh.fetch_daily_type(c, "daily-respiratory-rate", "daily_respiratory_rate",
                                                        start_d, ["breathsPerMinute"]),
        "skin_temp": lambda: gh.fetch_daily_type(c, "daily-sleep-temperature-derivations",
                                                 "daily_sleep_temperature_derivations", start_d,
                                                 ["nightlyTemperatureCelsius", "relativeTemperatureCelsius"]),
        "weight": lambda: gh.fetch_samples(c, "weight", "weight", start_dt, ["weightGrams"], scale=0.001),
    }
    out, errors = {}, []
    for key, job in jobs.items():
        try:
            out[key] = job()
            n = len(out[key]) if isinstance(out[key], list) else 1
            print(f"  google  {key:<17} {n} records")
        except gh.ApiError as e:
            if key in OPTIONAL and e.status in (400, 403, 404):
                out[key] = "unavailable"  # the Air may simply not record it
                print(f"  google  {key:<17} not available")
                continue
            out[key] = None
            errors.append(f"{key}: {e}")
            print(f"  google  {key:<17} FAILED  {str(e)[:140]}")
        except Exception as e:  # keep going: one bad type shouldn't sink the pull
            out[key] = None
            errors.append(f"{key}: {e}")
            print(f"  google  {key:<17} FAILED  {str(e)[:140]}")
    return out, errors, c


# ---------------------------------------------------------------- merge

def _aware(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso)
    return dt if dt.tzinfo else dt.astimezone()  # Hevy times are local, no zone


def merge_sessions(hevy_workouts: list[dict], air_exercise: list[dict] | None,
                   client, errors: list[str]) -> list[dict]:
    """One session per real workout. Hevy gives the lifts, the Air gives HR and calories."""
    air = list(air_exercise or [])
    used: set[str] = set()
    sessions = []
    for w in hevy_workouts:
        st = _aware(w["start"])
        en = _aware(w["end"]) if w.get("end") else st + timedelta(minutes=60)
        s = {**w, "sources": ["hevy"], "avg_hr": None, "max_hr": None, "calories": None}
        best, best_overlap = None, 0.0
        for a in air:
            if a["id"] in used:
                continue
            ast, aen = _aware(a["start"]), _aware(a["end"])
            overlap = (min(en, aen) - max(st, ast)).total_seconds()
            shorter = min((en - st).total_seconds(), (aen - ast).total_seconds()) or 1
            if overlap > 0 and overlap / shorter >= 0.5 and overlap > best_overlap:
                best, best_overlap = a, overlap
        if best:
            used.add(best["id"])
            s.update(sources=["hevy", "fitbit_air"], air_exercise_id=best["id"], air_type=best["type"],
                     avg_hr=best["avg_hr"], calories=best["calories"], hr_zones=best.get("hr_zones"))
        if client is not None and s["max_hr"] is None:
            try:
                from sources import google_health as gh
                hr = gh.heart_rate_window(client, st, en)
                if hr:
                    s.update(avg_hr=s["avg_hr"] or hr["avg_hr"], max_hr=hr["max_hr"])
                    if "fitbit_air" not in s["sources"]:
                        s["sources"].append("fitbit_air")
            except Exception as e:
                errors.append(f"heart-rate window for {w['start']}: {e}")
        sessions.append(s)
    for a in air:
        if a["id"] not in used:
            sessions.append({**a, "sources": ["fitbit_air"],
                             "title": a.get("display_name") or a["type"].replace("_", " ").title()})
    return sorted(sessions, key=lambda s: _aware(s["start"]))


# ---------------------------------------------------------------- daily table + baselines

PRIMARY_SOURCE = "fitbit_air"  # Apple Health records also arrive via Google Health; kept out of the dashboard
                               # (Apple HRV is SDNN, Fitbit's is RMSSD, so baselines can't be blended)


def _recs(g: dict | None, key: str, source: str | None = PRIMARY_SOURCE) -> list:
    v = (g or {}).get(key)
    if not isinstance(v, list):
        return []
    return [r for r in v if source is None or r.get("source", PRIMARY_SOURCE) == source]


def other_sources(g: dict | None) -> dict:
    """Counts of non-Air records per data type, so nothing is silently dropped."""
    out: dict[str, dict] = {}
    for key, v in (g or {}).items():
        if not isinstance(v, list):
            continue
        for r in v:
            src = r.get("source", PRIMARY_SOURCE)
            if src == PRIMARY_SOURCE:
                continue
            d = r.get("date") or r.get("start", "")[:10]
            e = out.setdefault(src, {}).setdefault(key, {"records": 0, "earliest": d, "latest": d})
            e["records"] += 1
            e["earliest"], e["latest"] = min(e["earliest"], d), max(e["latest"], d)
    return out


def build_daily(g: dict, days: int) -> list[dict]:
    rows: dict[str, dict] = defaultdict(dict)
    for key in ("steps", "total_calories", "active_minutes", "resting_hr", "hrv", "spo2",
                "respiratory_rate", "skin_temp"):
        for r in _recs(g, key):
            rows[r["date"]][key] = round(r["value"], 1)
    for r in _recs(g, "active_minutes"):
        rows[r["date"]]["light_minutes"] = r.get("light")
    for r in _recs(g, "sleep"):
        if r["main"]:
            rows[r["date"]]["sleep_minutes"] = r["minutes_asleep"]
            rows[r["date"]]["sleep_efficiency"] = r["efficiency"]
    for r in _recs(g, "weight"):
        rows[r["date"]]["weight_kg"] = r["value"]
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    return [{"date": d, **v} for d, v in sorted(rows.items()) if d >= cutoff]


def baselines(daily: list[dict]) -> dict:
    """7-day vs 30-day averages. The dashboard's 'readiness' is derived from these and labelled so."""
    out = {}
    for key in ("resting_hr", "hrv", "sleep_minutes", "steps"):
        vals = [(r["date"], r[key]) for r in daily if r.get(key) is not None]
        if not vals:
            continue
        last7 = [v for _, v in vals[-7:]]
        last30 = [v for _, v in vals[-30:]]
        out[key] = {"latest": vals[-1][1], "latest_date": vals[-1][0],
                    "avg_7d": round(mean(last7), 1), "avg_30d": round(mean(last30), 1),
                    "days_of_data": len(vals)}
    signals = []
    if "hrv" in out:
        b = out["hrv"]
        signals.append({"metric": "hrv", "delta_pct": round(100 * (b["latest"] / b["avg_30d"] - 1), 1)})
    if "resting_hr" in out:
        b = out["resting_hr"]
        signals.append({"metric": "resting_hr", "delta_bpm": round(b["latest"] - b["avg_30d"], 1)})
    out["recovery_signals"] = {
        "note": "Derived from HRV and resting HR vs 30-day baseline. Not Fitbit's readiness score.",
        "signals": signals,
    }
    return out


# ---------------------------------------------------------------- coverage

def coverage(g: dict | None, hevy: dict, google_errors: list[str]) -> tuple[list[list[str]], list[str]]:
    rows, warnings = [], []
    if g is None:
        rows.append(["Fitbit Air", "(all)", "-", "-", "-", "skipped (--no-google)"])
    else:
        for key in g:
            recs = _recs(g, key) if isinstance(g[key], list) else g[key]
            if key == "profile":
                continue
            if recs is None:
                rows.append(["Fitbit Air", key, "-", "-", "-", "error"])
                continue
            if recs == "unavailable":
                rows.append(["Fitbit Air", key, "-", "-", "-", "not available"])
                continue
            dates = sorted(r.get("date") or r["start"][:10] for r in recs)
            rows.append(["Fitbit Air", key, str(len(recs)), dates[0] if dates else "-",
                         dates[-1] if dates else "-", "ok" if recs else "no data"])
        for src, types in other_sources(g).items():
            n = sum(t["records"] for t in types.values())
            rows.append([src.replace("_", " ").title(), ", ".join(types), str(n),
                         min(t["earliest"] for t in types.values()), max(t["latest"] for t in types.values()),
                         "ignored (not the Air)"])
        latest = max((r[4] for r in rows if r[0] == "Fitbit Air" and r[4] != "-"), default=None)
        if latest is None:
            warnings.append("No Fitbit Air data came back. Check the API errors above.")
        elif date.fromisoformat(latest) < date.today() - timedelta(days=1):
            warnings.append(f"Newest Fitbit Air data is from {latest}. Open the Fitbit app so the band syncs.")
    if hevy["status"] == "no_export":
        rows.append(["Hevy", "workouts", "0", "-", "-", "no export yet (that's fine)"])
    else:
        ws = hevy["workouts"]
        rows.append(["Hevy", "workouts", str(len(ws)), ws[0]["start"][:10] if ws else "-",
                     ws[-1]["start"][:10] if ws else "-", f"{hevy['export_file']} ({hevy['export_date']})"])
        if hevy.get("unmapped_exercises"):
            warnings.append(f"{len(hevy['unmapped_exercises'])} Hevy exercises have guessed muscle groups. "
                            "Add them to hevy/muscle_map.json: " + ", ".join(hevy["unmapped_exercises"][:8]))
        air_ex = _recs(g, "exercise")
        if air_ex and hevy.get("export_date") and air_ex[-1]["start"][:10] > hevy["export_date"]:
            warnings.append(f"Hevy export is from {hevy['export_date']} but the Air logged a workout on "
                            f"{air_ex[-1]['start'][:10]}. Re-export from Hevy if you lifted since.")
    warnings += [f"API error: {e}" for e in google_errors]
    return rows, warnings


def table(rows: list[list[str]]) -> str:
    head = ["Source", "Data", "Records", "Earliest", "Latest", "Status"]
    rows = [head] + rows
    w = [max(len(str(r[i])) for r in rows) for i in range(len(head))]
    lines = ["  ".join(str(c).ljust(w[i]) for i, c in enumerate(r)) for r in rows]
    lines.insert(1, "  ".join("-" * x for x in w))
    return "\n".join(lines)


# ---------------------------------------------------------------- main

def gym_days(workouts: list[dict]) -> list[dict]:
    """The little the gym tracker needs from each Hevy workout."""
    return [{"date": w["start"][:10], "start": w["start"], "title": w["title"],
             "duration_min": w["duration_min"], "volume": w["volume"], "sets": w["working_sets"],
             "exercises": len(w["exercises"])} for w in workouts]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=90, help="how far back to pull (max 90)")
    ap.add_argument("--no-google", action="store_true", help="skip the Google Health API")
    ap.add_argument("--debug", action="store_true", help="dump raw API responses to raw/")
    ap.add_argument("--no-browser", action="store_true", help="fail instead of opening the browser when sign-in is needed")
    args = ap.parse_args()
    r = run(args.days, no_google=args.no_google, debug=args.debug, interactive=not args.no_browser)
    if r["status"] != "ok":
        print(f"\n{r['message']}", file=sys.stderr)
    return 0 if r["status"] == "ok" else 1


def run(days: int = 90, no_google: bool = False, debug: bool = False, interactive: bool = True) -> dict:
    """One full pull + render. Returns {"status": "ok" | "signin_needed" | "error", "message", "pulled_at"}."""
    days = max(1, min(days, 90))
    since = date.today() - timedelta(days=days)

    print(f"Pulling the last {days} days...")
    # Hevy: keep a full year for the gym tracker; only the last `days` get merged with Air heart rate.
    hevy = hevy_csv.load(ROOT / "hevy", date.today() - timedelta(days=365))
    print(f"  hevy    workouts          {len(hevy['workouts'])} ({hevy['status']})")

    g, g_errors, client = None, [], None
    if not no_google:
        try:
            g, g_errors, client = pull_google(days, debug, interactive)
        except Exception as e:
            from sources.google_health import SetupRequired, SignInRequired
            if isinstance(e, SetupRequired):
                return {"status": "setup_needed", "message": str(e)}
            if isinstance(e, SignInRequired):
                return {"status": "signin_needed", "message": str(e)}
            return {"status": "error", "message": f"Google Health pull failed before any data: {e}"}

    recent_hevy = [w for w in hevy["workouts"] if w["start"][:10] >= since.isoformat()]
    sessions = merge_sessions(recent_hevy, _recs(g, "exercise"), client, g_errors)
    daily = build_daily(g or {}, days)

    data = {
        "pulled_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "range": {"start": since.isoformat(), "end": date.today().isoformat(), "days": days},
        "sources": {
            "fitbit_air": {"label": "Fitbit Air via Google Health",
                           "status": "skipped" if g is None else ("partial" if g_errors else "ok")},
            "hevy": {"label": f"Hevy (export {hevy.get('export_date', '-')})", "status": hevy["status"],
                     "export_file": hevy.get("export_file"), "export_date": hevy.get("export_date"),
                     "unit": hevy.get("unit")},
        },
        "profile": (g or {}).get("profile"),
        "other_sources": other_sources(g),
        "daily": daily,
        "baselines": baselines(daily),
        "sleep": _recs(g, "sleep"),
        "sessions": sessions,
        "lifts": hevy.get("stats"),
        "gym": gym_days(hevy["workouts"]),
        "weight": _recs(g, "weight"),
    }

    rows, warnings = coverage(g, hevy, g_errors)
    report = f"Pulled {data['pulled_at']}\n\n{table(rows)}\n"
    if warnings:
        report += "\nWarnings:\n" + "\n".join(f"- {w}" for w in warnings) + "\n"
    data["warnings"] = warnings

    (ROOT / "data.json").write_text(json.dumps(data, indent=2, default=str))
    (ROOT / "coverage.txt").write_text(report)
    print("\n" + report)
    print(f"Wrote data.json ({len(daily)} days, {len(sessions)} sessions) and coverage.txt")
    import render  # refresh the dashboard's DATA object
    if render.main() != 0:
        return {"status": "error", "message": "render.py could not update build/index.html"}
    return {"status": "ok", "message": "Synced", "pulled_at": data["pulled_at"], "warnings": warnings}


if __name__ == "__main__":
    sys.exit(main())
