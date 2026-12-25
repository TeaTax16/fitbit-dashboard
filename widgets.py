"""The small set of numbers the iPhone widgets need, and the script that draws them (widget.js).

Widgets can't run the whole page, so serve.py hands them this instead, at /api/widget. Everything here
comes from the same payload as the page, so a widget and the dashboard always agree.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "widget.js"
GRID_DAYS = 14
CHART_DAYS = 7
# name, field, and whether lower is better. Same rows and order as the page's grid.
ROWS = [("Sleep", "sleep_total", False), ("HRV", "hrv", False), ("Resting HR", "resting_hr", True),
        ("Steps", "steps", False), ("Active", "active_minutes", False)]


def level(value: float, everything: list[float], lower_is_better: bool) -> int:
    """1 to 4: which quarter of your own days this one is in. Matches rank() in index.html."""
    worse = sum(v > value if lower_is_better else v < value for v in everything)
    return min(4, 1 + 4 * worse // len(everything))


def feed(d: dict) -> dict:
    naps: dict[str, float] = {}
    for n in d.get("naps", []):
        naps[n["date"]] = naps.get(n["date"], 0) + n["asleep"]
    daily = [dict(r) for r in d["daily"]]
    for r in daily:
        if r.get("sleep_minutes") is not None:
            r["sleep_total"] = r["sleep_minutes"] + naps.get(r["date"], 0)

    def known(key):
        return [r for r in daily if r.get(key) is not None]

    grid = []
    for name, key, low in ROWS:
        rows = known(key)
        if rows:
            values = [r[key] for r in rows]
            grid.append({"name": name, "key": key, "value": values[-1], "date": rows[-1]["date"],
                         "levels": [0 if r.get(key) is None else level(r[key], values, low) for r in daily[-GRID_DAYS:]]})

    base = d.get("baselines") or {}

    def metric(key):
        b = base.get(key)
        return b and {"value": b["latest"], "date": b["latest_date"], "avg_7d": b.get("avg_7d"), "avg_30d": b.get("avg_30d")}

    out = {
        "date": daily[-1]["date"] if daily else None,
        "pulled_at": d.get("pulled_at"),
        "grid": grid,
        "hrv": metric("hrv"), "resting_hr": metric("resting_hr"),
        "steps": metric("steps"), "sleep": None,
    }
    if out["hrv"]:
        values = [r["hrv"] for r in known("hrv")]
        days = [r for r in daily if r["date"] <= out["hrv"]["date"]][-CHART_DAYS:]
        out["hrv"]["levels"] = [0 if r.get("hrv") is None else level(r["hrv"], values, False) for r in days]
    if out["steps"]:
        out["steps"]["days"] = [{"date": r["date"], "value": r.get("steps")} for r in daily[-CHART_DAYS:]]
    if d.get("sleep"):
        last = d["sleep"][-1]
        nights = [r for r in daily if r["date"] <= last["date"]][-CHART_DAYS:]   # end on the last night, even just after midnight
        out["sleep"] = {
            "value": last["asleep"], "date": last["date"], "nap": naps.get(last["date"], 0),
            "avg_7d": (base.get("sleep_minutes") or {}).get("avg_7d"),
            "days": [{"date": r["date"], "value": r.get("sleep_minutes"), "nap": naps.get(r["date"], 0)} for r in nights],
        }
    return out


def script(server: str) -> str:
    """widget.js with this server's address filled in, ready to paste into Scriptable."""
    return re.sub(r'^const SERVER = "";', lambda _: f"const SERVER = {json.dumps(server)};", SCRIPT.read_text(), count=1, flags=re.M)
