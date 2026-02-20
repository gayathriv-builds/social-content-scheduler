#!/usr/bin/env python3
"""
Notify about posts in the queue.

This script scans the queue directory and sends a detailed alert to Slack
about all posts waiting to be scheduled.
"""

import os
import sys
from pathlib import Path

import requests
import yaml

# ============================================================
# PATHS
# ============================================================

REPO_ROOT = Path(__file__).parent.parent
QUEUE_DIR = REPO_ROOT / "queue"

# ============================================================
# HELPERS
# ============================================================

def load_yaml(path: Path) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def send_slack_notification(webhook_url: str, message: str):
    """Send a message to Slack via webhook."""
    if not webhook_url:
        return

    try:
        response = requests.post(
            webhook_url,
            json={"text": message},
            timeout=5
        )
        if response.status_code != 200:
            print(f"Slack notification failed: {response.status_code}")
    except Exception as e:
        print(f"Failed to send Slack notification: {e}")


def get_platform_icon(platform: str) -> str:
    """Get emoji icon for platform."""
    icons = {
        "linkedin": "💼",
        "twitter": "🐦",
        "instagram": "📸",
        "facebook": "👥",
        "youtube": "📹",
        "tiktok": "🎵",
    }
    return icons.get(platform, "📱")


def get_type_icon(post_type: str) -> str:
    """Get emoji icon for post type."""
    icons = {
        "status": "📝",
        "photo": "🖼️",
        "video": "🎥",
        "carousel": "🎠",
        "pdf": "📄",
        "poll": "📊",
        "link": "🔗",
        "thread": "🧵",
        "long_post": "📜",
    }
    return icons.get(post_type, "📄")


def discover_posts(queue_dir: Path) -> list[dict]:
    """
    Walk queue/{platform}/{account}/{post_folder}/ and return list of posts.
    """
    posts = []

    for platform_dir in queue_dir.iterdir():
        if not platform_dir.is_dir() or platform_dir.name.startswith("."):
            continue

        platform = platform_dir.name

        for account_dir in platform_dir.iterdir():
            if not account_dir.is_dir() or account_dir.name.startswith("."):
                continue

            account = account_dir.name

            for post_dir in account_dir.iterdir():
                if not post_dir.is_dir() or post_dir.name.startswith("."):
                    continue

                post_yaml = post_dir / "post.yaml"
                if not post_yaml.exists():
                    continue

                try:
                    post_data = load_yaml(post_yaml)
                    posts.append({
                        "platform": platform,
                        "account": account,
                        "folder": post_dir.name,
                        "path": f"{platform}/{account}/{post_dir.name}",
                        "data": post_data,
                        "post_dir": post_dir,
                    })
                except Exception as e:
                    print(f"Error reading {post_yaml}: {e}")

    return posts


def format_post_details(post: dict) -> str:
    """Format a single post's details for Slack."""
    platform = post["platform"]
    account = post["account"]
    data = post["data"]

    platform_icon = get_platform_icon(platform)

    meta = data.get("meta", {})
    content = data.get("content", {})

    post_type = content.get("type", "status")
    type_icon = get_type_icon(post_type)

    title = meta.get("title", "Untitled")
    creator = meta.get("creator", "Unknown")
    target_date = meta.get("target_date", "Not set")
    notes = meta.get("notes", "")

    # Get text preview
    text = content.get("text", "")
    text_preview = text.strip().split("\n")[0][:100]
    if len(text) > 100:
        text_preview += "..."

    # Check for media
    media = content.get("media", [])
    media_files = []
    if media:
        for m in media:
            if isinstance(m, dict):
                media_files.append(m.get("file", "unknown"))
            else:
                media_files.append(str(m))

    # Build message
    lines = [
        f"{platform_icon} *{platform.title()}/{account}* {type_icon} {post_type.replace('_', ' ').title()}",
        f"   • *Title:* {title}",
        f"   • *Creator:* {creator}",
        f"   • *Target Date:* {target_date}",
    ]

    if text_preview:
        lines.append(f"   • *Preview:* {text_preview}")

    if media_files:
        lines.append(f"   • *Media:* {', '.join(media_files)}")

    if notes:
        lines.append(f"   • *Notes:* {notes}")

    return "\n".join(lines)


def main():
    # Get webhook
    slack_webhook_ops = os.environ.get("SLACK_WEBHOOK_OPS", "")

    if not slack_webhook_ops:
        print("Warning: SLACK_WEBHOOK_OPS not set, no notifications will be sent")
        sys.exit(0)

    # Discover posts
    posts = discover_posts(QUEUE_DIR)

    if not posts:
        print("No posts in queue")
        msg = "📭 *Queue Update*\n\nThe queue is empty - no posts waiting to be scheduled."
        send_slack_notification(slack_webhook_ops, msg)
        return

    # Group by platform/account
    by_platform_account = {}
    for post in posts:
        key = f"{post['platform']}/{post['account']}"
        if key not in by_platform_account:
            by_platform_account[key] = []
        by_platform_account[key].append(post)

    # Build notification
    msg_lines = [
        f"📬 *New Posts in Queue* ({len(posts)} total)",
        "",
    ]

    for key in sorted(by_platform_account.keys()):
        posts_in_group = by_platform_account[key]
        msg_lines.append(f"*{key}* ({len(posts_in_group)} post{'s' if len(posts_in_group) > 1 else ''}):")
        msg_lines.append("")

        for post in posts_in_group:
            msg_lines.append(format_post_details(post))
            msg_lines.append("")

    msg = "\n".join(msg_lines)

    # Send notification
    send_slack_notification(slack_webhook_ops, msg)
    print(f"✓ Sent notification about {len(posts)} post(s) to #social-ops")


if __name__ == "__main__":
    main()
