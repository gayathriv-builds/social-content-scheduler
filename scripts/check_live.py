#!/usr/bin/env python3
"""
Check for published posts and share links to Slack.

This script:
1. Reads the scheduled/ directory to find posts that were scheduled
2. Polls Publer API for published posts
3. Matches them up and posts links to #marketing-feed on Slack
4. Tracks which posts have already been shared (to avoid duplicates)
"""

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import requests
import yaml

# ============================================================
# PATHS
# ============================================================

REPO_ROOT = Path(__file__).parent.parent
SCHEDULED_DIR = REPO_ROOT / "scheduled"
ACCOUNTS_FILE = REPO_ROOT / "accounts.yaml"
SHARED_LOG_FILE = REPO_ROOT / ".shared_posts.json"

# ============================================================
# HELPERS
# ============================================================

def load_yaml(path: Path) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def load_shared_log() -> set:
    """Load the set of post IDs that have already been shared to Slack."""
    if SHARED_LOG_FILE.exists():
        with open(SHARED_LOG_FILE) as f:
            return set(json.load(f))
    return set()


def save_shared_log(shared_ids: set):
    """Save the set of shared post IDs."""
    with open(SHARED_LOG_FILE, "w") as f:
        json.dump(list(shared_ids), f, indent=2)


def get_published_posts(api_key: str, workspace_id: str, hours_back: int = 24):
    """Fetch published posts from Publer API."""
    url = "https://app.publer.com/api/v1/posts"
    headers = {
        "Authorization": f"Bearer-API {api_key}",
        "Publer-Workspace-ID": workspace_id,
    }
    params = {
        "state": "published",
        "limit": 100,  # Get recent published posts
    }

    try:
        response = requests.get(url, headers=headers, params=params, timeout=10)
        response.raise_for_status()
        posts = response.json()

        # Filter to posts published in last N hours
        cutoff = datetime.now() - timedelta(hours=hours_back)
        recent_posts = []

        for post in posts:
            # published_at might be in different formats, try to parse
            pub_date_str = post.get("published_at")
            if pub_date_str:
                try:
                    pub_date = datetime.fromisoformat(pub_date_str.replace("Z", "+00:00"))
                    if pub_date.replace(tzinfo=None) > cutoff:
                        recent_posts.append(post)
                except Exception:
                    # If date parsing fails, include it anyway
                    recent_posts.append(post)

        return recent_posts

    except Exception as e:
        print(f"Error fetching published posts: {e}")
        return []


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


def main():
    # Load config
    accounts_config = load_yaml(ACCOUNTS_FILE)
    workspace_id = accounts_config["workspace_id"]

    # Get API key and webhooks
    api_key = os.environ.get("PUBLER_API_KEY", "")
    slack_webhook_marketing = os.environ.get("SLACK_WEBHOOK_MARKETING", "")

    if not api_key:
        print("Error: PUBLER_API_KEY environment variable not set")
        sys.exit(1)

    if not slack_webhook_marketing:
        print("Warning: SLACK_WEBHOOK_MARKETING not set, no notifications will be sent")

    # Load log of already-shared posts
    shared_log = load_shared_log()

    # Get published posts from Publer
    print("Checking for published posts...")
    published_posts = get_published_posts(api_key, workspace_id, hours_back=24)
    print(f"Found {len(published_posts)} posts published in last 24 hours")

    # Process each published post
    new_shares = []
    for post in published_posts:
        post_id = post.get("id")
        if not post_id or post_id in shared_log:
            continue  # Already shared or no ID

        # Get post details
        post_title = post.get("text", "")[:100]  # First 100 chars
        post_link = post.get("post_link")  # URL to the live post
        networks = post.get("networks", [])

        if not post_link:
            continue  # No live link available

        # Get platform and account info
        platform_name = networks[0] if networks else "Unknown"
        account_name = post.get("account", {}).get("name", "Unknown")

        # Create Slack message
        icon = get_platform_icon(platform_name.lower())
        msg = f"{icon} *New Post Live*\n*Account:* {account_name}\n*Platform:* {platform_name}\n*Link:* {post_link}"

        if post_title:
            preview = post_title.replace("\n", " ")
            if len(preview) > 100:
                preview = preview[:97] + "..."
            msg += f"\n*Preview:* {preview}"

        # Send to Slack
        if slack_webhook_marketing:
            send_slack_notification(slack_webhook_marketing, msg)
            print(f"✓ Shared: {account_name} on {platform_name}")
            new_shares.append(post_id)
        else:
            print(f"[DRY RUN] Would share: {account_name} on {platform_name} - {post_link}")

    # Update shared log
    if new_shares:
        shared_log.update(new_shares)
        save_shared_log(shared_log)
        print(f"\nShared {len(new_shares)} new post(s) to #marketing-feed")
    else:
        print("\nNo new posts to share")


if __name__ == "__main__":
    main()
