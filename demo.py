#!/usr/bin/env python3
"""Fill index.html with made-up data, so the repo shows a working dashboard and nobody's health.

    python demo.py             # new random numbers, ending today
    python demo.py --seed 7    # the same numbers every time

Everything here is invented with random numbers. It never reads data.json, profile.json,
raw/ or hevy/. The fake records go through the same code as real ones, so every card works.
"""
from __future__ import annotations

import argparse
import math
import random
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pull
import render
from sources import hevy_csv

DAYS = 90
PROFILE = {"name": "Demo", "initials": "D",
           "checklist": [{"label": "8,000 steps", "auto": "steps", "target": 8000}, {"label": "Stretch"}]}
PLANS = {
    "Push": [("Bench Press (Barbell)", 60), ("Overhead Press (Barbell)", 38), ("Triceps Pushdown", 25)],
    "Pull": [("Deadlift (Barbell)", 95), ("Lat Pulldown (Cable)", 52), ("Bicep Curl (Dumbbell)", 11)],
    "Legs": [("Squat (Barbell)", 80), ("Leg Press (Machine)", 130), ("Standing Calf Raise", 45)],
}


def at(d: date, hour: float) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(minutes=round(hour * 60))


def fake_gym(rnd: random.Random, today: date) -> tuple[dict, list[tuple[datetime, datetime]]]:
    """A year of lifting, written as a Hevy CSV and read back by the real parser."""
    rows = ['"title","start_time","end_time","exercise_title","set_index","set_type","weight_kg","reps","rpe"']
    times, names, n = [], list(PLANS), 0
    breaks = {rnd.randrange(6, 48) for _ in range(4)}  # a few weeks off
    for back in range(363, 0, -1):
        d = today - timedelta(days=back)
        if back // 7 in breaks or rnd.random() > (0.6 if d.weekday() in (0, 2, 4) else 0.12):
            continue
        title = names[n % 3]
        n += 1
        start = at(d, rnd.uniform(17, 19.5))
        end = start + timedelta(minutes=rnd.randint(42, 78))
        times.append((start, end))
        progress = 1 + 0.22 * (1 - back / 363)
        for name, base in PLANS[title]:
            for i in range(rnd.randint(3, 4)):
                weight = round(base * progress * rnd.uniform(0.94, 1.04) / 2.5) * 2.5
                rows.append(f'"{title}","{start:%Y-%m-%d %H:%M}","{end:%Y-%m-%d %H:%M}","{name}","{i}","normal",'
                            f'"{weight}","{rnd.randint(5, 10)}","{rnd.randint(7, 9)}"')
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "demo.csv").write_text("\n".join(rows))
        (Path(td) / "muscle_map.json").write_text((render.ROOT / "hevy" / "muscle_map.json").read_text())
        parsed = hevy_csv.load(Path(td), today - timedelta(days=365))
    return parsed, times


def fake_air(rnd: random.Random, today: date, gym_times) -> dict:
    g: dict[str, list] = {k: [] for k in ("steps", "total_calories", "active_minutes", "resting_hr", "hrv", "spo2",
                                          "respiratory_rate", "skin_temp", "sleep", "exercise", "weight")}
    for i in range(DAYS + 1):
        d = today - timedelta(days=DAYS - i)
        iso, wave = d.isoformat(), math.sin(i / 9)
        active = rnd.randint(12, 85)
        g["steps"].append({"date": iso, "value": rnd.randint(4200, 14500)})
        g["total_calories"].append({"date": iso, "value": rnd.randint(2050, 2900)})
        g["active_minutes"].append({"date": iso, "value": active, "light": rnd.randint(110, 260)})
        g["resting_hr"].append({"date": iso, "value": round(59 - i / 30 - 1.5 * wave + rnd.uniform(-1.5, 1.5))})
        g["hrv"].append({"date": iso, "value": round(47 + i / 18 + 5 * wave + rnd.uniform(-9, 9), 1)})
        g["spo2"].append({"date": iso, "value": round(rnd.uniform(95.2, 98.4), 1)})
        g["respiratory_rate"].append({"date": iso, "value": round(rnd.uniform(13.4, 15.8), 1)})
        g["skin_temp"].append({"date": iso, "value": round(rnd.uniform(33.3, 34.5), 1)})
        start = at(d - timedelta(days=1), rnd.uniform(22.3, 24.6))
        asleep, awake = rnd.randint(355, 505), rnd.randint(12, 58)
        deep, rem = round(asleep * rnd.uniform(.14, .22)), round(asleep * rnd.uniform(.19, .27))
        g["sleep"].append({"date": iso, "start": start.isoformat(), "end": (start + timedelta(minutes=asleep + awake)).isoformat(),
                           "minutes_asleep": asleep, "minutes_in_bed": asleep + awake, "main": True,
                           "efficiency": round(100 * asleep / (asleep + awake)),
                           "stages": {"deep": deep, "rem": rem, "light": asleep - deep - rem, "awake": awake}})
        if rnd.random() < 0.1 or i == DAYS:  # a nap now and then, and always one today
            st, m = at(d, rnd.uniform(13, 16)), rnd.randint(18, 75)
            g["sleep"].append({"date": iso, "start": st.isoformat(), "end": (st + timedelta(minutes=m + 6)).isoformat(),
                               "minutes_asleep": m, "minutes_in_bed": m + 6, "main": False, "nap": True,
                               "efficiency": round(100 * m / (m + 6)), "stages": {}})
        if i % 6 == 0:
            g["weight"].append({"date": iso, "value": round(74.5 - i / 45 + rnd.uniform(-.4, .4), 1)})
        for kind, label, chance, hour, mins, km_per_min in (("WALKING", "Walk", .6, (7.5, 16), (12, 48), .085),
                                                            ("RUNNING", "Run", .2, (6.5, 8), (22, 52), .17),
                                                            ("BIKING", "Cycle", .08, (9, 15), (30, 95), .33)):
            if i < DAYS and rnd.random() < chance:
                st, m = at(d, rnd.uniform(*hour)), rnd.randint(*mins)
                g["exercise"].append(_exercise(f"{kind}-{i}", kind, label, st, m, rnd, round(m * km_per_min * rnd.uniform(.85, 1.1), 2)))
    for n, (st, en) in enumerate(gym_times):  # the band also notices the lifting, so the merge has something to do
        if st.date() >= today - timedelta(days=DAYS):
            g["exercise"].append(_exercise(f"lift-{n}", "STRENGTH_TRAINING", "Strength training", st, (en - st).seconds // 60, rnd, None))
    g["exercise"].sort(key=lambda e: e["start"])
    return g


def _exercise(eid, kind, label, start, minutes, rnd, km) -> dict:
    return {"id": eid, "source": "fitbit_air", "type": kind, "display_name": label, "start": start.isoformat(),
            "end": (start + timedelta(minutes=minutes)).isoformat(), "duration_min": minutes,
            "calories": round(minutes * rnd.uniform(5, 10)), "avg_hr": rnd.randint(98, 152), "distance_km": km}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, help="repeatable numbers")
    rnd = random.Random(ap.parse_args().seed)
    today = date.today()
    hevy, times = fake_gym(rnd, today)
    since = (today - timedelta(days=DAYS)).isoformat()
    g = fake_air(rnd, today, times)
    daily = pull.build_daily(g, DAYS)
    data = {
        "pulled_at": at(today, 8).isoformat(),
        "range": {"start": since, "end": today.isoformat(), "days": DAYS},
        "sources": {"fitbit_air": {"label": "Fitbit Air (made-up data)", "status": "demo"},
                    "hevy": {"label": "Hevy (made-up data)", "status": "demo", "unit": "kg"}},
        "daily": daily, "baselines": pull.baselines(daily), "sleep": g["sleep"], "weight": g["weight"],
        "sessions": pull.merge_sessions([w for w in hevy["workouts"] if w["start"][:10] >= since], g["exercise"], None, []),
        "lifts": hevy["stats"], "gym": pull.gym_days(hevy["workouts"]),
        "warnings": ["Every number on this page is made up. Run pull.py to build one from your own data."],
    }
    payload = {"demo": True, **render.build(data, PROFILE)}
    render.write_page(payload, render.TEMPLATE)
    print(f"demo: wrote made-up data to {render.TEMPLATE.name} ({len(daily)} days, {len(hevy['workouts'])} gym sessions)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
