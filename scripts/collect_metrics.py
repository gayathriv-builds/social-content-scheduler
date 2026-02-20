#!/usr/bin/env python3
"""
Collect engagement metrics for published posts at 24h and 7d snapshots.

Run this daily (manually or via cron). Each run:
  1. Fetches post_insights from Publer for all connected accounts
  2. Registers newly published posts in reports/metrics_log.json
  3. Saves a 24h snapshot for posts published ~1 day ago
  4. Saves a 7d snapshot for posts published ~7 days ago
  5. Appends new rows to reports/metrics.csv
  6. Sends a Slack notification per new snapshot

Usage:
    python scripts/collect_metrics.py
    python scripts/collect_metrics.py --dry-run

Or via CLI:
    ./social collect-metrics
    ./social collect-metrics --dry-run
"""

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

BASE_URL = "https://app.publer.com/api/v1"

# How long after publish before each snapshot is eligible
SNAPSHOT_WINDOWS = {
    "24h": timedelta(hours=22),   # collect after 22h (gives a little flexibility)
    "7d":  timedelta(days=6, hours=22),
}

# Stop trying to collect a snapshot after this long (post too old, data won't improve)
SNAPSHOT_EXPIRY = {
    "24h": timedelta(days=4),
    "7d":  timedelta(days=14),
}

METRICS_FIELDS = [
    "reach", "likes", "comments", "shares", "saves",
    "video_views", "link_clicks", "post_clicks",
    "engagement", "engagement_rate", "click_through_rate", "reach_rate",
]

CSV_COLUMNS = [
    "post_id", "title", "platform", "account", "published_at",
    "snapshot", "collected_at",
] + METRICS_FIELDS


# ── Publer API ─────────────────────────────────────────────

def fetch_post_insights(api_key: str, workspace_id: str, account_id: str,
                        from_date: str, to_date: str) -> list:
    """
    GET /api/v1/analytics/{account_id}/post_insights
    Returns list of post dicts with metrics.
    Handles pagination (10 posts per page).
    """
    headers = {
        "Authorization": f"Bearer-API {api_key}",
        "Publer-Workspace-Id": workspace_id,
    }
    params = {
        "from": from_date,
        "to":   to_date,
        "sort_by": "scheduled_at",
        "sort_type": "DESC",
    }

    all_posts = []
    page = 0

    while True:
        params["page"] = page
        try:
            resp = requests.get(
                f"{BASE_URL}/analytics/{account_id}/post_insights",
                headers=headers,
                params=params,
                timeout=15,
            )
        except requests.RequestException as e:
            print(f"   ❌ Request failed: {e}")
            break

        if resp.status_code == 404:
            break
        if resp.status_code != 200:
            print(f"   ❌ API error {resp.status_code}: {resp.text[:200]}")
            break

        data = resp.json()
        posts = data.get("posts", [])
        if not posts:
            break

        all_posts.extend(posts)

        # 10 posts per page — stop if we got fewer than 10
        if len(posts) < 10:
            break
        page += 1

    return all_posts


def parse_published_at(post: dict) -> datetime | None:
    """Extract and parse published_at / scheduled_at from a Publer post."""
    for field in ("published_at", "scheduled_at"):
        val = post.get(field)
        if val:
            try:
                # Handle ISO strings with or without timezone
                dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt
            except (ValueError, TypeError):
                continue
    return None


def extract_metrics(post: dict) -> dict:
    """Pull metric fields from a Publer post_insights entry."""
    return {field: post.get(field, 0) or 0 for field in METRICS_FIELDS}


# ── Metrics log ────────────────────────────────────────────

def load_metrics_log(path: Path) -> dict:
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_metrics_log(path: Path, log: dict):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2, default=str)


def append_to_csv(csv_path: Path, rows: list[dict]):
    """Append metric rows to the CSV, writing header if file is new."""
    is_new = not csv_path.exists()
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        if is_new:
            writer.writeheader()
        writer.writerows(rows)


# ── Slack ──────────────────────────────────────────────────

def send_slack(webhook_url: str, blocks: list):
    if not webhook_url:
        return
    try:
        resp = requests.post(webhook_url, json={"blocks": blocks}, timeout=5)
        if resp.status_code != 200:
            print(f"   ⚠️  Slack error {resp.status_code}: {resp.text}")
    except Exception as e:
        print(f"   ⚠️  Slack send failed: {e}")


def snapshot_slack_blocks(post_entry: dict, snapshot: str, metrics: dict) -> list:
    """Build Slack blocks for a single post snapshot notification."""
    platform = post_entry["platform"]
    icons = {
        "linkedin": "💼", "twitter": "🐦", "instagram": "📸",
        "facebook": "👥", "youtube": "📹", "tiktok": "🎵",
    }
    icon = icons.get(platform, "📱")
    label = "24-Hour" if snapshot == "24h" else "7-Day"

    title    = post_entry.get("title") or post_entry.get("text_preview", "Post")
    account  = post_entry.get("account", "")

    reach    = int(metrics.get("reach", 0))
    likes    = int(metrics.get("likes", 0))
    comments = int(metrics.get("comments", 0))
    shares   = int(metrics.get("shares", 0))
    eng_rate = metrics.get("engagement_rate", 0)
    eng_rate_str = f"{float(eng_rate):.1f}%" if eng_rate else "—"

    extra_lines = []
    if metrics.get("video_views"):
        extra_lines.append(f"▶️  Video views: {int(metrics['video_views']):,}")
    if metrics.get("link_clicks"):
        extra_lines.append(f"🔗 Link clicks: {int(metrics['link_clicks']):,}")
    extra = "\n".join(extra_lines)

    body = (
        f"*Reach:* {reach:,}   *Engagement rate:* {eng_rate_str}\n"
        f"👍 {likes:,}  💬 {comments:,}  🔁 {shares:,}"
    )
    if extra:
        body += f"\n{extra}"

    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"{icon} *{label} Snapshot — {title}*\n"
                    f"_{platform}/{account}_\n\n"
                    f"{body}"
                ),
            },
        },
        {"type": "divider"},
    ]


# ── Main ───────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Collect 24h and 7d engagement snapshots for published posts",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would be collected without writing any files or sending Slack messages",
    )
    args = parser.parse_args()

    repo_root    = Path(__file__).parent.parent
    accounts_file = repo_root / "accounts.yaml"
    reports_dir   = repo_root / "reports"
    log_file      = reports_dir / "metrics_log.json"
    csv_file      = reports_dir / "metrics.csv"

    reports_dir.mkdir(exist_ok=True)

    with open(accounts_file, encoding="utf-8") as f:
        accounts_config = yaml.safe_load(f)

    workspace_id = accounts_config["workspace_id"]
    api_key      = os.environ.get("PUBLER_API_KEY", "")
    slack_ops    = os.environ.get("SLACK_WEBHOOK_OPS", "")

    if not api_key:
        print("❌ Error: PUBLER_API_KEY not set")
        sys.exit(1)

    now       = datetime.now(tz=timezone.utc)
    from_date = (now - timedelta(days=15)).strftime("%Y-%m-%d")
    to_date   = now.strftime("%Y-%m-%d")

    metrics_log = load_metrics_log(log_file)
    new_csv_rows: list[dict] = []
    slack_blocks: list       = []

    print(f"\n📊 Collecting metrics ({from_date} → {to_date})")
    print("=" * 60)

    for platform, accounts in accounts_config.get("folders", {}).items():
        connected = {
            acct: pid
            for acct, pid in accounts.items()
            if not pid.startswith("CONNECT")
        }
        if not connected:
            continue

        for account_name, account_id in connected.items():
            print(f"\n  {platform}/{account_name}")

            posts = fetch_post_insights(
                api_key, workspace_id, account_id, from_date, to_date
            )

            if not posts:
                print(f"   No published posts found in window")
                continue

            print(f"   Found {len(posts)} published post(s)")

            for post in posts:
                post_id     = str(post.get("id", ""))
                published_at = parse_published_at(post)

                if not post_id or not published_at:
                    continue

                # Age of the post
                age = now - published_at

                # Register post in log if new
                if post_id not in metrics_log:
                    text_preview = (post.get("text", "") or "")[:80].replace("\n", " ")
                    metrics_log[post_id] = {
                        "title":        post.get("title") or text_preview or "Untitled",
                        "text_preview": text_preview,
                        "platform":     platform,
                        "account":      account_name,
                        "account_id":   account_id,
                        "published_at": published_at.isoformat(),
                        "snapshots":    {},
                    }
                    print(f"   + Registered: {metrics_log[post_id]['title'][:50]}")

                entry = metrics_log[post_id]

                # Check each snapshot window
                for snapshot_key, min_age in SNAPSHOT_WINDOWS.items():
                    max_age = SNAPSHOT_EXPIRY[snapshot_key]

                    already_collected = snapshot_key in entry["snapshots"]
                    too_young = age < min_age
                    too_old   = age > max_age

                    if already_collected or too_young or too_old:
                        continue

                    # Time to collect this snapshot
                    metrics = extract_metrics(post)
                    collected_at = now.isoformat()

                    title_short = entry["title"][:40]
                    print(f"   ✓ {snapshot_key} snapshot: {title_short}")
                    for k, v in metrics.items():
                        if v:
                            print(f"        {k}: {v}")

                    if not args.dry_run:
                        entry["snapshots"][snapshot_key] = {
                            "collected_at": collected_at,
                            **metrics,
                        }

                        new_csv_rows.append({
                            "post_id":      post_id,
                            "title":        entry["title"],
                            "platform":     platform,
                            "account":      account_name,
                            "published_at": entry["published_at"],
                            "snapshot":     snapshot_key,
                            "collected_at": collected_at,
                            **metrics,
                        })

                        slack_blocks.extend(
                            snapshot_slack_blocks(entry, snapshot_key, metrics)
                        )

    # Write outputs
    print()
    if args.dry_run:
        print("[DRY RUN] No files written, no Slack messages sent.")
        return

    save_metrics_log(log_file, metrics_log)
    print(f"✓ Updated {log_file.relative_to(repo_root)}")

    if new_csv_rows:
        append_to_csv(csv_file, new_csv_rows)
        print(f"✓ Appended {len(new_csv_rows)} row(s) to {csv_file.relative_to(repo_root)}")

        if slack_ops and slack_blocks:
            header = [{
                "type": "header",
                "text": {"type": "plain_text", "text": "📈 Post Performance Snapshots"},
            }]
            send_slack(slack_ops, header + slack_blocks)
            print(f"✓ Sent {len(new_csv_rows)} snapshot(s) to Slack")
    else:
        print("✅ No new snapshots due — nothing to collect today.")


if __name__ == "__main__":
    main()
