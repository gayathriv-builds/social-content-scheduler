#!/usr/bin/env python3
"""
Generate a weekly performance report from collected metrics.

Reads reports/metrics.csv (built by collect_metrics.py), summarises the
last 7 days using 7d snapshots, and sends a formatted digest to Slack.
Also prints the report to the console.

Usage:
    python scripts/report.py
    python scripts/report.py --weeks 2     # Report on last 2 weeks
    python scripts/report.py --no-slack    # Console only, no Slack

Or via CLI:
    ./social report
    ./social report --no-slack
"""

import argparse
import csv
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import requests
import yaml


# ── CSV reader ─────────────────────────────────────────────

def load_csv(csv_path: Path) -> list[dict]:
    if not csv_path.exists():
        return []
    with open(csv_path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def to_int(val) -> int:
    try:
        return int(float(val or 0))
    except (ValueError, TypeError):
        return 0


def to_float(val) -> float:
    try:
        return float(val or 0)
    except (ValueError, TypeError):
        return 0.0


# ── Report logic ───────────────────────────────────────────

def build_report(rows: list[dict], from_date: date, to_date: date) -> dict:
    """
    Summarise 7d-snapshot rows published in the given date window.
    Returns a dict with totals, per-platform breakdown, and top posts.
    """
    # Filter to 7d snapshots within the window
    window_rows = []
    for row in rows:
        if row.get("snapshot") != "7d":
            continue
        try:
            pub = datetime.fromisoformat(row["published_at"]).date()
        except (ValueError, KeyError):
            continue
        if from_date <= pub <= to_date:
            window_rows.append(row)

    if not window_rows:
        return {"rows": [], "has_data": False}

    # Totals
    totals = defaultdict(int)
    for row in window_rows:
        for field in ("reach", "likes", "comments", "shares", "saves",
                      "video_views", "link_clicks", "post_clicks", "engagement"):
            totals[field] += to_int(row.get(field, 0))

    # Average engagement rate (mean of per-post rates)
    eng_rates = [to_float(r.get("engagement_rate", 0)) for r in window_rows]
    avg_eng_rate = sum(eng_rates) / len(eng_rates) if eng_rates else 0

    # Per-platform breakdown
    by_platform = defaultdict(lambda: defaultdict(int))
    for row in window_rows:
        p = row.get("platform", "unknown")
        for field in ("reach", "likes", "comments", "engagement"):
            by_platform[p][field] += to_int(row.get(field, 0))
        by_platform[p]["posts"] += 1

    # Top posts by reach and engagement
    top_by_reach = sorted(window_rows, key=lambda r: to_int(r.get("reach", 0)), reverse=True)[:3]
    top_by_eng   = sorted(window_rows, key=lambda r: to_float(r.get("engagement_rate", 0)), reverse=True)[:3]

    return {
        "has_data":     True,
        "rows":         window_rows,
        "post_count":   len(window_rows),
        "totals":       dict(totals),
        "avg_eng_rate": avg_eng_rate,
        "by_platform":  {k: dict(v) for k, v in by_platform.items()},
        "top_by_reach": top_by_reach,
        "top_by_eng":   top_by_eng,
    }


def compare_periods(current: dict, previous: dict) -> dict:
    """Return % changes between two periods (None if no previous data)."""
    if not previous.get("has_data") or not current.get("has_data"):
        return {}

    changes = {}
    for field in ("reach", "likes", "comments", "engagement"):
        curr_val = current["totals"].get(field, 0)
        prev_val = previous["totals"].get(field, 0)
        if prev_val > 0:
            pct = ((curr_val - prev_val) / prev_val) * 100
            changes[field] = pct
    return changes


# ── Formatting ─────────────────────────────────────────────

def fmt_num(n: int) -> str:
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n/1_000:.1f}K"
    return str(n)


def change_arrow(pct: float) -> str:
    if pct > 5:
        return f"↑ {pct:+.0f}%"
    if pct < -5:
        return f"↓ {pct:+.0f}%"
    return f"→ {pct:+.0f}%"


PLATFORM_ICONS = {
    "linkedin": "💼", "twitter": "🐦", "instagram": "📸",
    "facebook": "👥", "youtube": "📹", "tiktok": "🎵",
}


def console_report(report: dict, changes: dict, from_date: date, to_date: date):
    """Print the weekly report to the terminal."""
    print()
    print("=" * 60)
    print(f"  WEEKLY SOCIAL REPORT  {from_date} → {to_date}")
    print("=" * 60)

    if not report["has_data"]:
        print("  No 7d-snapshot data found for this period.")
        print("  Run ./social collect-metrics daily to build up data.")
        return

    t = report["totals"]
    print(f"\n  Posts published:  {report['post_count']}")
    print(f"  Total reach:      {fmt_num(t.get('reach', 0))}", end="")
    if "reach" in changes:
        print(f"  {change_arrow(changes['reach'])}", end="")
    print()
    print(f"  Total likes:      {fmt_num(t.get('likes', 0))}", end="")
    if "likes" in changes:
        print(f"  {change_arrow(changes['likes'])}", end="")
    print()
    print(f"  Total comments:   {fmt_num(t.get('comments', 0))}")
    print(f"  Total shares:     {fmt_num(t.get('shares', 0))}")
    print(f"  Avg eng. rate:    {report['avg_eng_rate']:.2f}%")

    if report.get("by_platform"):
        print("\n  By platform:")
        for platform, stats in sorted(report["by_platform"].items()):
            icon = PLATFORM_ICONS.get(platform, "📱")
            print(f"    {icon}  {platform:12}  {stats['posts']} posts  "
                  f"reach {fmt_num(stats.get('reach', 0))}  "
                  f"eng {fmt_num(stats.get('engagement', 0))}")

    print("\n  Top 3 by reach:")
    for i, row in enumerate(report["top_by_reach"], 1):
        title = (row.get("title") or "Untitled")[:45]
        reach = fmt_num(to_int(row.get("reach", 0)))
        print(f"    {i}. {title:45}  {reach} reach")

    print("\n  Top 3 by engagement rate:")
    for i, row in enumerate(report["top_by_eng"], 1):
        title = (row.get("title") or "Untitled")[:45]
        rate  = to_float(row.get("engagement_rate", 0))
        print(f"    {i}. {title:45}  {rate:.1f}%")

    print()


def slack_report_blocks(report: dict, changes: dict,
                        from_date: date, to_date: date) -> list:
    """Build Slack blocks for the weekly digest."""
    if not report["has_data"]:
        return [{
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Weekly Social Report* ({from_date} → {to_date})\n"
                    "No 7d-snapshot data yet. Run `./social collect-metrics` daily to build up data."
                ),
            },
        }]

    t       = report["totals"]
    n_posts = report["post_count"]
    reach   = fmt_num(t.get("reach", 0))
    likes   = fmt_num(t.get("likes", 0))
    comments = fmt_num(t.get("comments", 0))
    shares  = fmt_num(t.get("shares", 0))
    eng_rate = f"{report['avg_eng_rate']:.2f}%"

    reach_line = f"*Total reach:* {reach}"
    if "reach" in changes:
        reach_line += f"   _{change_arrow(changes['reach'])}_"

    likes_line = f"*Likes:* {likes}"
    if "likes" in changes:
        likes_line += f"   _{change_arrow(changes['likes'])}_"

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"📊 Weekly Social Report — {from_date} → {to_date}",
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*{n_posts} posts published*\n\n"
                    f"{reach_line}\n"
                    f"{likes_line}\n"
                    f"*Comments:* {comments}   *Shares:* {shares}\n"
                    f"*Avg engagement rate:* {eng_rate}"
                ),
            },
        },
        {"type": "divider"},
    ]

    # Platform breakdown
    if report.get("by_platform"):
        lines = []
        for platform, stats in sorted(report["by_platform"].items()):
            icon = PLATFORM_ICONS.get(platform, "📱")
            lines.append(
                f"{icon} *{platform.capitalize()}*  {stats['posts']} posts  "
                f"reach {fmt_num(stats.get('reach', 0))}  "
                f"eng {fmt_num(stats.get('engagement', 0))}"
            )
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": "*By platform:*\n" + "\n".join(lines)},
        })
        blocks.append({"type": "divider"})

    # Top posts by reach
    if report.get("top_by_reach"):
        lines = []
        for i, row in enumerate(report["top_by_reach"], 1):
            title = (row.get("title") or "Untitled")[:50]
            reach_val = fmt_num(to_int(row.get("reach", 0)))
            plat  = row.get("platform", "")
            icon  = PLATFORM_ICONS.get(plat, "📱")
            lines.append(f"{i}. {icon} {title}  —  {reach_val} reach")
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*🏆 Top posts by reach:*\n" + "\n".join(lines),
            },
        })

    # Top posts by engagement rate
    if report.get("top_by_eng"):
        lines = []
        for i, row in enumerate(report["top_by_eng"], 1):
            title = (row.get("title") or "Untitled")[:50]
            rate  = to_float(row.get("engagement_rate", 0))
            plat  = row.get("platform", "")
            icon  = PLATFORM_ICONS.get(plat, "📱")
            lines.append(f"{i}. {icon} {title}  —  {rate:.1f}%")
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*🔥 Top posts by engagement rate:*\n" + "\n".join(lines),
            },
        })

    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": "Data from Publer 7-day snapshots via `./social collect-metrics`",
        }],
    })

    return blocks


def send_slack(webhook_url: str, blocks: list):
    if not webhook_url:
        return
    try:
        resp = requests.post(webhook_url, json={"blocks": blocks}, timeout=5)
        if resp.status_code != 200:
            print(f"⚠️  Slack error {resp.status_code}: {resp.text}")
    except Exception as e:
        print(f"⚠️  Slack send failed: {e}")


# ── Main ───────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Generate weekly social media performance report",
    )
    parser.add_argument(
        "--weeks", type=int, default=1,
        help="Number of weeks to report on (default: 1 = last 7 days)",
    )
    parser.add_argument(
        "--no-slack", action="store_true",
        help="Print to console only, skip Slack",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).parent.parent
    csv_file  = repo_root / "reports" / "metrics.csv"
    accounts_file = repo_root / "accounts.yaml"

    slack_marketing = os.environ.get("SLACK_WEBHOOK_MARKETING", "")
    slack_ops       = os.environ.get("SLACK_WEBHOOK_OPS", "")
    webhook         = slack_marketing or slack_ops  # prefer marketing channel

    rows = load_csv(csv_file)

    if not rows:
        print("No data yet. Run ./social collect-metrics daily to build up metrics.")
        sys.exit(0)

    today   = date.today()
    n_days  = 7 * args.weeks

    # Current period
    curr_to   = today - timedelta(days=1)
    curr_from = curr_to - timedelta(days=n_days - 1)

    # Previous period (for comparison)
    prev_to   = curr_from - timedelta(days=1)
    prev_from = prev_to - timedelta(days=n_days - 1)

    current  = build_report(rows, curr_from, curr_to)
    previous = build_report(rows, prev_from, prev_to)
    changes  = compare_periods(current, previous)

    # Console output
    console_report(current, changes, curr_from, curr_to)

    # Slack
    if not args.no_slack:
        if not webhook:
            print("⚠️  No Slack webhook set (SLACK_WEBHOOK_MARKETING or SLACK_WEBHOOK_OPS)")
            print("   Report printed above. Set a webhook to also send to Slack.")
            return

        blocks = slack_report_blocks(current, changes, curr_from, curr_to)
        send_slack(webhook, blocks)
        print("✅ Report sent to Slack.")


if __name__ == "__main__":
    main()
