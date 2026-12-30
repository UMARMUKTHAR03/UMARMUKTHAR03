"""Generate dual-theme GitHub Activity Ledger SVGs using official GitHub GraphQL API.

Uses Python standard library only (zero third-party packages).
Reads GITHUB_TOKEN (read-only) and optional GITHUB_REPOSITORY_OWNER from env.
Fails safely: if the API call fails or returns unexpected data, prints a warning
and leaves existing committed SVGs untouched so the profile README stays intact.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"

SANS = "'Inter', 'Segoe UI', -apple-system, BlinkMacSystemFont, 'Liberation Sans', Helvetica, Arial, sans-serif"
MONO = "'JetBrains Mono', 'Cascadia Code', 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace"

THEMES = {
    "dark": {
        "card": "#111720",
        "line": "#212c3b",
        "ink": "#f3f5f8",
        "muted": "#94a3b8",
        "faint": "#64748b",
        "accent": "#10b981",
        "heat": ["#151d28", "#0d3b2e", "#046c4e", "#10b981", "#34d399"],
        "heat_stroke": "#1e293b",
    },
    "light": {
        "card": "#ffffff",
        "line": "#ddd9d0",
        "ink": "#111827",
        "muted": "#4b5563",
        "faint": "#525a66",
        "accent": "#059669",
        "heat": ["#eae7e0", "#bbf7d0", "#4ade80", "#10b981", "#047857"],
        "heat_stroke": "#e0ddd6",
    },
}

LEVEL_MAP = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}

GRAPHQL_QUERY = """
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


def esc(value: str) -> str:
    return html.escape(value, quote=True)


def fetch_calendar(login: str, token: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": login}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{login}-profile-activity-updater",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    if data.get("errors"):
        raise RuntimeError(f"GraphQL errors: {data['errors']}")

    cal = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]
    days = []
    for col, week in enumerate(cal["weeks"]):
        for d in week["contributionDays"]:
            count = int(d["contributionCount"])
            lvl = LEVEL_MAP.get(d.get("contributionLevel", "NONE"), 0)
            days.append(
                {
                    "date": str(d["date"]),
                    "col": col,
                    "row": int(d["weekday"]),
                    "count": count,
                    "level": lvl,
                }
            )
    if len(days) < 300:
        raise RuntimeError(f"Unexpectedly short calendar ({len(days)} days)")

    total = int(cal["totalContributions"])
    active_days = sum(1 for d in days if d["count"] > 0)
    max_day = max(days, key=lambda d: d["count"]) if days else {"date": "", "count": 0}
    return {
        "total": total,
        "active_days": active_days,
        "max_day": max_day,
        "snapshot_date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
        "days": days,
    }


def render_activity_svg(contrib: dict, theme: str) -> str:
    c = THEMES[theme]
    days = contrib["days"]
    cell = 11
    gap = 3
    pitch = cell + gap
    grid_x = 44
    grid_y = 84

    months_seen: set[str] = set()
    month_labels: list[str] = []
    for d in days:
        if d["row"] == 0:
            ym = d["date"][:7]
            if ym not in months_seen:
                months_seen.add(ym)
                dt_obj = dt.date.fromisoformat(d["date"])
                if d["col"] == 0 and dt_obj.day > 24:
                    continue
                month_labels.append(
                    f'<text x="{grid_x + d["col"] * pitch}" y="{grid_y - 9}" '
                    f'font-family="{MONO}" font-size="9" fill="{c["faint"]}">'
                    f'{dt_obj.strftime("%b")}</text>'
                )

    rects: list[str] = []
    for d in days:
        x = grid_x + d["col"] * pitch
        y = grid_y + d["row"] * pitch
        lvl = max(0, min(4, int(d["level"])))
        fill = c["heat"][lvl]
        rects.append(
            f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" '
            f'fill="{fill}" stroke="{c["heat_stroke"]}" stroke-width="0.6"/>'
        )

    legend_x = 684
    legend = [
        f'<text x="{legend_x - 8}" y="198" text-anchor="end" '
        f'font-family="{MONO}" font-size="8.8" fill="{c["faint"]}">Less</text>'
    ]
    for i, hcol in enumerate(c["heat"]):
        legend.append(
            f'<rect x="{legend_x + i * 14}" y="189" width="10" height="10" rx="2" '
            f'fill="{hcol}" stroke="{c["heat_stroke"]}" stroke-width="0.5"/>'
        )
    legend.append(
        f'<text x="{legend_x + 76}" y="198" '
        f'font-family="{MONO}" font-size="8.8" fill="{c["faint"]}">More</text>'
    )

    total = int(contrib["total"])
    active = int(contrib["active_days"])
    max_cnt = int(contrib["max_day"]["count"])
    max_dt = str(contrib["max_day"]["date"])
    snap_dt = str(contrib.get("snapshot_date") or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"))
    title = f"GitHub Activity Ledger — Official public contributions (snapshot {snap_dt} UTC)"
    desc = "Official GitHub contribution heatmap rendered from public account data and refreshed weekly via GitHub Actions."

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 212" width="840" height="212" '
        f'role="img" aria-label="{esc(title)}">\n'
        f"<title>{esc(title)}</title>\n"
        f"<desc>{esc(desc)}</desc>\n"
        f'<rect x="1" y="1" width="838" height="210" rx="12" fill="{c["card"]}" stroke="{c["line"]}" stroke-width="1.5"/>\n'
        f'<text x="28" y="29" font-family="{MONO}" font-size="10" font-weight="700" letter-spacing="1.4" fill="{c["accent"]}">ACTIVITY LEDGER  ·  OFFICIAL GITHUB DATA</text>\n'
        f'<text x="812" y="29" text-anchor="end" font-family="{MONO}" font-size="10" fill="{c["faint"]}">{active} active days  ·  Peak: {max_cnt} ({esc(max_dt)})</text>\n'
        f'<text x="28" y="53" font-family="{SANS}" font-size="16" font-weight="700" fill="{c["ink"]}">{total:,} <tspan font-size="13" font-weight="400" fill="{c["muted"]}">contributions in the last 12 months</tspan></text>\n'
        f'<text x="34" y="{grid_y + 1 * pitch + 9}" text-anchor="end" font-family="{MONO}" font-size="8.5" fill="{c["faint"]}">Mon</text>\n'
        f'<text x="34" y="{grid_y + 3 * pitch + 9}" text-anchor="end" font-family="{MONO}" font-size="8.5" fill="{c["faint"]}">Wed</text>\n'
        f'<text x="34" y="{grid_y + 5 * pitch + 9}" text-anchor="end" font-family="{MONO}" font-size="8.5" fill="{c["faint"]}">Fri</text>\n'
        f"{''.join(month_labels)}\n"
        f"{''.join(rects)}\n"
        f'<text x="28" y="198" font-family="{MONO}" font-size="8.8" fill="{c["faint"]}">Snapshot {esc(snap_dt)} UTC · Updated weekly via GitHub Actions (zero third-party widgets)</text>\n'
        f"{''.join(legend)}\n"
        f"</svg>\n"
    )


def write_outputs(contrib: dict, out_dir: pathlib.Path = ASSETS_DIR) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for theme in ("dark", "light"):
        svg = render_activity_svg(contrib, theme)
        (out_dir / f"activity-{theme}.svg").write_text(svg, encoding="utf-8")


def main() -> int:
    # Optional offline mode: `python scripts/update_activity.py --from-json path.json`
    if len(sys.argv) == 3 and sys.argv[1] == "--from-json":
        contrib = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8"))
        write_outputs(contrib)
        print(f"Rendered activity SVGs from {sys.argv[2]} (total={contrib['total']})")
        return 0

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    login = os.environ.get("GITHUB_REPOSITORY_OWNER", "UMARMUKTHAR03").strip() or "UMARMUKTHAR03"
    if not token:
        print("::warning::GITHUB_TOKEN not set; keeping existing activity SVGs untouched.")
        return 0

    try:
        contrib = fetch_calendar(login, token)
        write_outputs(contrib)
        print(f"Updated activity SVGs for {login}: total={contrib['total']}, active={contrib['active_days']}")
    except (urllib.error.URLError, KeyError, ValueError, RuntimeError, OSError) as exc:
        print(f"::warning::Failed to refresh activity ledger ({exc}); keeping existing SVGs untouched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

