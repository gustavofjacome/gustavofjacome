#!/usr/bin/env python3
"""Generate custom dark & light GitHub contribution graph SVGs matching gustavofjacome's profile theme.

Uses GitHub GraphQL API when GITHUB_TOKEN is set, with automatic fallback to GitHub's
public contributions calendar page when running locally without a token.
Zero third-party Python dependencies (stdlib only).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

MONO = "ui-monospace, 'Cascadia Code', 'Fira Code', 'JetBrains Mono', SFMono-Regular, Menlo, Monaco, Consolas, monospace"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

MONTHS_PT = ["", "Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

THEMES = {
    "dark": {
        "bg": "#0D1117",
        "surface": "#131922",
        "surface2": "#0F151E",
        "border": "#212B38",
        "border_strong": "#303E50",
        "text": "#F1F5F9",
        "text_sec": "#94A3B8",
        "text_muted": "#64748B",
        "cyan": "#38BDF8",
        "emerald": "#34D399",
        "gold": "#FBBF24",
        "pill_bg": "#18212E",
        "pill_bd": "#283546",
        # 5-level heatmap palette (0..4): obsidian -> deep blue -> cyan -> bright cyan -> emerald
        "levels": ["#161E29", "#0E3A54", "#0284C7", "#38BDF8", "#34D399"],
        "cell_stroke": "#1E293B",
    },
    "light": {
        "bg": "#FFFFFF",
        "surface": "#F8FAFC",
        "surface2": "#F1F5F9",
        "border": "#E2E8F0",
        "border_strong": "#CBD5E1",
        "text": "#0F172A",
        "text_sec": "#475569",
        "text_muted": "#64748B",
        "cyan": "#0284C7",
        "emerald": "#059669",
        "gold": "#B45309",
        "pill_bg": "#F1F5F9",
        "pill_bd": "#CBD5E1",
        "levels": ["#E2E8F0", "#BAE6FD", "#38BDF8", "#0284C7", "#059669"],
        "cell_stroke": "#CBD5E1",
    },
}

LEVEL_MAP = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}


def fetch_via_graphql(username: str, token: str) -> tuple[int, list[list[dict]]]:
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
                contributionLevel
                weekday
              }
            }
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "gustavofjacome-profile-chart",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL error: {data['errors']}")
    cal = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]
    weeks: list[list[dict]] = []
    for w in cal["weeks"]:
        days = []
        for d in w["contributionDays"]:
            days.append(
                {
                    "date": d["date"],
                    "count": int(d["contributionCount"]),
                    "level": LEVEL_MAP.get(d["contributionLevel"], 0),
                    "weekday": int(d["weekday"]),
                }
            )
        weeks.append(days)
    return int(cal["totalContributions"]), weeks


def fetch_via_public_html(username: str) -> tuple[int, list[list[dict]]]:
    url = f"https://github.com/users/{username}/contributions"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        html = resp.read().decode("utf-8", errors="replace")

    # Map component id -> exact count from <tool-tip for="...">
    counts_by_id: dict[str, int] = {}
    for m in re.finditer(r'<tool-tip[^>]*for="([^"]+)"[^>]*>(.*?)</tool-tip>', html, re.S):
        comp_id, text = m.group(1), m.group(2).strip()
        num_m = re.match(r"(\d+)\s+contribution", text)
        counts_by_id[comp_id] = int(num_m.group(1)) if num_m else 0

    # Parse every day cell with data-date, id, data-level
    days_by_date: dict[str, dict] = {}
    for m in re.finditer(r'<td\b[^>]*data-date="(\d{4}-\d{2}-\d{2})"[^>]*>', html):
        tag = m.group(0)
        date_str = m.group(1)
        id_m = re.search(r'id="([^"]+)"', tag)
        lvl_m = re.search(r'data-level="([0-4])"', tag)
        comp_id = id_m.group(1) if id_m else ""
        level = int(lvl_m.group(1)) if lvl_m else 0
        count = counts_by_id.get(comp_id, 0)
        d_obj = dt.date.fromisoformat(date_str)
        # GitHub Sunday=0 .. Saturday=6
        weekday = (d_obj.weekday() + 1) % 7
        days_by_date[date_str] = {
            "date": date_str,
            "count": count,
            "level": level,
            "weekday": weekday,
        }

    if not days_by_date:
        raise RuntimeError("Could not parse contribution days from GitHub public page.")

    sorted_days = [days_by_date[k] for k in sorted(days_by_date.keys())]
    weeks: list[list[dict]] = []
    cur_week: list[dict] = []
    for d in sorted_days:
        if d["weekday"] == 0 and cur_week:
            weeks.append(cur_week)
            cur_week = []
        cur_week.append(d)
    if cur_week:
        weeks.append(cur_week)

    total = sum(d["count"] for d in sorted_days)
    # Prefer header total if available
    tot_m = re.search(r"([\d,]+)\s+contributions?\s+in the last year", html)
    if tot_m:
        total = int(tot_m.group(1).replace(",", ""))
    return total, weeks


def compute_stats(weeks: list[list[dict]]) -> dict:
    all_days = [d for w in weeks for d in w]
    all_days.sort(key=lambda x: x["date"])

    active_days = sum(1 for d in all_days if d["count"] > 0)
    peak = max((d["count"] for d in all_days), default=0)

    best_streak = 0
    cur_streak = 0
    for d in all_days:
        if d["count"] > 0:
            cur_streak += 1
            if cur_streak > best_streak:
                best_streak = cur_streak
        else:
            cur_streak = 0

    return {
        "active_days": active_days,
        "peak": peak,
        "best_streak": best_streak,
        "last_date": all_days[-1]["date"] if all_days else dt.date.today().isoformat(),
    }


def render_svg(mode: str, total: int, weeks: list[list[dict]], stats: dict) -> str:
    t = THEMES[mode]
    W, H = 880, 224

    # Keep last 53 weeks at most so grid fits nicely inside 880px
    weeks = weeks[-53:]
    n_weeks = len(weeks)

    cell = 11.5
    gap = 3.5
    step = cell + gap  # 15.0 px per week -> 53 * 15 = 795 px
    grid_w = n_weeks * step - gap
    grid_x = 58.0 + max(0.0, (795.0 - grid_w) / 2.0)
    grid_y = 76.0

    # Month labels (place when a week contains day 1..7 of a new month)
    month_labels: list[str] = []
    last_month = None
    last_label_x = -100.0
    for wi, week in enumerate(weeks):
        if not week:
            continue
        first_d = dt.date.fromisoformat(week[0]["date"])
        # Prefer first day of month if inside this week, else week[0]
        m_num = first_d.month
        for d in week:
            dd = dt.date.fromisoformat(d["date"])
            if dd.day == 1:
                m_num = dd.month
                break
        if m_num != last_month:
            # Skip partial leading week at the end of a month so the next month label isn't crowded out
            if wi == 0 and first_d.day > 20:
                last_month = m_num
                continue
            lx = grid_x + wi * step
            if lx - last_label_x >= 30:
                month_labels.append(
                    f'<text x="{lx:.1f}" y="{grid_y - 10:.1f}" font-family="{MONO}" '
                    f'font-size="10" fill="{t["text_muted"]}">{MONTHS_PT[m_num]}</text>'
                )
                last_label_x = lx
            last_month = m_num

    # Day-of-week labels (Seg=1, Qua=3, Sex=5)
    dow_labels = []
    for row_idx, lbl in ((1, "Seg"), (3, "Qua"), (5, "Sex")):
        ly = grid_y + row_idx * step + 9.2
        dow_labels.append(
            f'<text x="{grid_x - 10:.1f}" y="{ly:.1f}" text-anchor="end" '
            f'font-family="{MONO}" font-size="9.5" fill="{t["text_muted"]}">{lbl}</text>'
        )

    # Grid cells
    rects = []
    for wi, week in enumerate(weeks):
        cx = grid_x + wi * step
        for d in week:
            cy = grid_y + d["weekday"] * step
            lvl = max(0, min(4, d["level"]))
            fill = t["levels"][lvl]
            stroke_attr = f' stroke="{t["cell_stroke"]}" stroke-width="0.6"' if lvl == 0 else ""
            rects.append(
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cell}" height="{cell}" rx="2.5" fill="{fill}"{stroke_attr}/>'
            )

    # Legend (Menos [][][][][] Mais)
    leg_y = 202.0
    leg_cells = []
    leg_start_x = 740.0
    for i, col in enumerate(t["levels"]):
        lx = leg_start_x + i * 14.5
        st = f' stroke="{t["cell_stroke"]}" stroke-width="0.6"' if i == 0 else ""
        leg_cells.append(f'<rect x="{lx:.1f}" y="{leg_y - 9.5:.1f}" width="10.5" height="10.5" rx="2.2" fill="{col}"{st}/>')

    # Stats badges top-right
    stat_items = [
        ("ATIVOS", f'{stats["active_days"]}d', t["cyan"]),
        ("SEQUÊNCIA", f'{stats["best_streak"]}d', t["emerald"]),
        ("PICO", f'{stats["peak"]}/dia', t["gold"]),
    ]
    stat_svg = []
    rx = 852.0
    for lbl, val, col in reversed(stat_items):
        txt = f"{lbl} {val}"
        pw = int(round(len(txt) * 7.0 + 22))
        rx -= pw
        stat_svg.append(
            f'<rect x="{rx:.1f}" y="20" width="{pw}" height="24" rx="5" fill="{t["pill_bg"]}" stroke="{t["pill_bd"]}" stroke-width="1"/>'
            f'<text x="{rx + pw/2:.1f}" y="35.5" text-anchor="middle" font-family="{MONO}" font-size="10.5">'
            f'<tspan fill="{t["text_muted"]}">{escape(lbl)} </tspan>'
            f'<tspan font-weight="700" fill="{col}">{escape(val)}</tspan></text>'
        )
        rx -= 8.0

    # Format Brazilian date for footer
    try:
        ld = dt.date.fromisoformat(stats["last_date"])
        updated_str = ld.strftime("%d/%m/%Y")
    except ValueError:
        updated_str = stats["last_date"]

    total_fmt = f"{total:,}".replace(",", ".")

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Gráfico de contribuições no GitHub — {total_fmt} contribuições no último ano">
  <rect x="1" y="1" width="{W-2}" height="{H-2}" rx="12" fill="{t['surface']}" stroke="{t['border']}" stroke-width="1.2"/>

  <!-- Header -->
  <rect x="24" y="22" width="3" height="20" rx="1.5" fill="{t['cyan']}"/>
  <text x="36" y="37" font-family="{MONO}" font-size="11.5" font-weight="700"><tspan fill="{t['text']}">{total_fmt} contribuições</tspan><tspan font-weight="400" fill="{t['text_muted']}">  // últimos 12 meses</tspan></text>

  <!-- Right Stat Pills -->
  {"".join(stat_svg)}

  <!-- Month & Day Labels -->
  {"".join(month_labels)}
  {"".join(dow_labels)}

  <!-- Contribution Cells -->
  {"".join(rects)}

  <!-- Footer -->
  <text x="{grid_x:.1f}" y="{leg_y:.1f}" font-family="{MONO}" font-size="9.8" fill="{t['text_muted']}">atualizado em {updated_str}</text>
  <text x="{leg_start_x - 8:.1f}" y="{leg_y:.1f}" text-anchor="end" font-family="{MONO}" font-size="9.8" fill="{t['text_muted']}">Menos</text>
  {"".join(leg_cells)}
  <text x="{leg_start_x + 5 * 14.5 + 4:.1f}" y="{leg_y:.1f}" font-family="{MONO}" font-size="9.8" fill="{t['text_muted']}">Mais</text>
</svg>'''


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", default=os.environ.get("GITHUB_USER", "gustavofjacome"))
    parser.add_argument("--out", default="assets")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        try:
            total, weeks = fetch_via_graphql(args.user, token)
            source = "graphql"
        except Exception as exc:
            print(f"GraphQL failed ({exc}), falling back to public HTML...", file=sys.stderr)
            total, weeks = fetch_via_public_html(args.user)
            source = "public-html"
    else:
        total, weeks = fetch_via_public_html(args.user)
        source = "public-html"

    stats = compute_stats(weeks)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    for mode in ("dark", "light"):
        svg = render_svg(mode, total, weeks, stats)
        ET.fromstring(svg)
        dest = out_dir / f"contributions-{mode}.svg"
        dest.write_text(svg + "\n", encoding="utf-8")
        print(f"OK {dest} ({len(svg)} bytes, source={source}, total={total})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
