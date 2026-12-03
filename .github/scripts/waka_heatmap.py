"""Render WakaTime's "Activity last year" calendar as an SVG heatmap.

Usage:  WAKATIME_TOKEN=waka_tok_... python waka_heatmap.py OUTPUT.svg
        python waka_heatmap.py OUTPUT.svg --demo   (random data, no API call)
"""

import base64
import datetime as dt
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from html import escape

API = "https://wakatime.com/api/v1/users/current/insights/days/last_year"

# Colours taken from the WakaTime profile page.
BG = "#0d1117"
TEXT = "#e6edf3"
MUTED = "#8b949e"
EMPTY = "#161b22"
LEVELS = ["#263a56", "#35557d", "#4f7cb0", "#7fa8d6", "#dbe7f5"]

CELL, GAP = 11, 3
STEP = CELL + GAP
LEFT, TOP = 44, 62  # space for weekday labels and title + month labels
PAD = 16


SUMMARIES = "https://wakatime.com/api/v1/users/current/summaries?start={start}&end={end}"


def fail(msg: str) -> None:
    """Exit with an error that GitHub shows as an annotation on the run page."""
    print(f"::error::{msg}")
    sys.exit(1)


def get_json(url: str, token: str):
    """Return (status, json). WakaTime answers 202 while it is still computing stats."""
    req = urllib.request.Request(url, headers={"Authorization": token})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as err:
        body = err.read().decode(errors="replace")[:300]
        print(f"::warning::WakaTime {err.code} for {url.split('?')[0]}: {body}")
        return err.code, None


def from_insights(token: str) -> dict:
    for attempt in range(6):
        status, payload = get_json(API, token)
        if status in (401, 403):
            fail(f"WakaTime rejected the token ({status}). Copy your personal OAuth token "
                 "(starts with waka_tok_) from https://wakatime.com/oauth into the "
                 "WAKATIME_TOKEN repo secret.")
        days = (payload or {}).get("data", {}).get("days") or []
        if status == 200 and days:
            out = {}
            for d in days:
                secs = d.get("total")
                if secs is None:
                    secs = d.get("total_seconds", 0)
                out[dt.date.fromisoformat(d["date"])] = float(secs or 0)
            return out
        still_computing = status == 202 or (payload or {}).get("data", {}).get("is_up_to_date") is False
        if not still_computing:
            break
        print(f"WakaTime is still computing last year's stats, retrying ({attempt + 1}/6)...")
        time.sleep(20)
    return {}


def from_summaries(token: str, today: dt.date) -> dict:
    status, payload = get_json(
        SUMMARIES.format(start=today - dt.timedelta(days=364), end=today), token)
    out = {}
    for s in (payload or {}).get("data", []):
        date = s.get("range", {}).get("date")
        if date:
            out[dt.date.fromisoformat(date)] = float(s.get("grand_total", {}).get("total_seconds", 0))
    return out


def fetch_days(secret: str, today: dt.date) -> dict:
    secret = secret.strip()
    if secret.startswith("waka_tok_"):
        token = f"Bearer {secret}"  # OAuth access token
    else:
        token = "Basic " + base64.b64encode(secret.encode()).decode()
    days = from_insights(token)
    if not days:
        print("Insights unavailable, falling back to daily summaries")
        days = from_summaries(token, today)
    return days


def demo_days(end: dt.date) -> dict:
    rnd = random.Random(42)
    return {
        end - dt.timedelta(days=i): (0 if rnd.random() < 0.35 else rnd.uniform(600, 6 * 3600))
        for i in range(366)
    }


def fmt(seconds: float) -> str:
    h, m = divmod(int(seconds) // 60, 60)
    if h and m:
        return f"{h} hrs {m} mins"
    if h:
        return f"{h} hrs"
    return f"{m} mins"


def level(seconds: float, cuts: list) -> int:
    if seconds <= 0:
        return -1
    for i, c in enumerate(cuts):
        if seconds <= c:
            return i
    return len(LEVELS) - 1


def render(days: dict, today: dt.date) -> str:
    # Grid ends on the Saturday of this week; columns are Sun..Sat weeks.
    end = today + dt.timedelta(days=(5 - today.weekday()) % 7)
    start = end - dt.timedelta(days=53 * 7 - 1)

    active = sorted(v for v in days.values() if v > 0)
    cuts = [active[int(len(active) * q / len(LEVELS)) - 1] for q in range(1, len(LEVELS))] if active else []

    width = LEFT + 53 * STEP + PAD
    height = TOP + 7 * STEP + 40
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
        "<style>.c{animation:f .6s ease-out both}@keyframes f{from{opacity:0}to{opacity:1}}</style>",
        f'<rect width="{width}" height="{height}" rx="10" fill="{BG}"/>',
        f'<text x="{PAD}" y="28" fill="{TEXT}" font-size="15" font-weight="700">ACTIVITY LAST YEAR</text>',
    ]

    for row, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        y = TOP + row * STEP + CELL - 1
        parts.append(f'<text x="{PAD}" y="{y}" fill="{MUTED}" font-size="11">{name}</text>')

    last_month = None
    total = 0.0
    for col in range(53):
        week_start = start + dt.timedelta(weeks=col)
        if week_start.month != last_month and week_start.day <= 7:
            if col < 51:  # avoid a clipped label at the far right
                parts.append(
                    f'<text x="{LEFT + col * STEP}" y="{TOP - 8}" fill="{MUTED}" font-size="11">'
                    f'{week_start.strftime("%b")}</text>'
                )
            last_month = week_start.month
        for row in range(7):
            day = week_start + dt.timedelta(days=row)
            if day > today:
                continue
            secs = days.get(day, 0.0)
            total += secs
            lv = level(secs, cuts)
            color = EMPTY if lv < 0 else LEVELS[lv]
            tip = f"{day:%a, %b %d %Y}: {fmt(secs)}" if secs else f"{day:%a, %b %d %Y}: no activity"
            parts.append(
                f'<rect class="c" x="{LEFT + col * STEP}" y="{TOP + row * STEP}" width="{CELL}" '
                f'height="{CELL}" rx="2" fill="{color}" style="animation-delay:{col * 12}ms">'
                f"<title>{escape(tip)}</title></rect>"
            )

    # Total + legend along the bottom.
    by = TOP + 7 * STEP + 22
    parts.append(
        f'<text x="{LEFT}" y="{by}" fill="{MUTED}" font-size="11">'
        f"{escape(fmt(total))} coded in the last year</text>"
    )
    lx = width - PAD - (len(LEVELS) + 1) * STEP - 36
    parts.append(f'<text x="{lx - 32}" y="{by}" fill="{TEXT}" font-size="11" font-weight="600">Less</text>')
    for i, c in enumerate([EMPTY] + LEVELS):
        parts.append(f'<rect x="{lx + i * STEP}" y="{by - CELL + 1}" width="{CELL}" height="{CELL}" rx="2" fill="{c}"/>')
    parts.append(
        f'<text x="{lx + (len(LEVELS) + 1) * STEP + 4}" y="{by}" fill="{TEXT}" font-size="11" '
        f'font-weight="600">More</text>'
    )

    parts.append("</svg>")
    return "\n".join(parts)


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    out_path = sys.argv[1]
    today = dt.datetime.now(dt.timezone.utc).date()
    if "--demo" in sys.argv:
        days = demo_days(today)
    else:
        key = os.environ.get("WAKATIME_TOKEN", "")
        if not key.strip():
            fail("WAKATIME_TOKEN secret is missing. Copy your personal OAuth token from "
                 "https://wakatime.com/oauth and add it under repo Settings -> "
                 "Secrets and variables -> Actions.")
        days = fetch_days(key, today)
        if not days:
            fail("WakaTime returned no days; not overwriting the existing heatmap")
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(render(days, today))
    print(f"wrote {out_path} ({len(days)} days)")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # surface crashes on the Actions run page
        fail(f"{type(exc).__name__}: {exc}")
