#!/usr/bin/env python3
"""
Check incoming/ folder for new batch submissions and alert to Slack.

Scans incoming/ directory, parses CSV files, and sends detailed alerts
to #social-ops channel when new content is waiting to be processed.

Usage:
    python scripts/incoming_alert.py

Or via CLI:
    ./social incoming-alert
"""

import csv
import os
import sys
from collections import defaultdict
from pathlib import Path

import requests


def scan_incoming_folder(incoming_dir):
    """Scan incoming/ for batch folders and analyze contents."""
    if not incoming_dir.exists():
        return []

    batches = []

    for batch_dir in incoming_dir.iterdir():
        if not batch_dir.is_dir():
            continue

        if batch_dir.name.startswith('.'):
            continue

        csv_file = batch_dir / 'posts.csv'

        if not csv_file.exists():
            # Folder exists but no CSV - flag as incomplete
            batches.append({
                'name': batch_dir.name,
                'status': 'incomplete',
                'error': 'Missing posts.csv'
            })
            continue

        # Parse CSV to get post count and breakdown
        try:
            with open(csv_file, encoding='utf-8') as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            # Count by platform
            platform_counts = defaultdict(int)
            for row in rows:
                platform = row.get('platform', 'unknown').strip().lower()
                platform_counts[platform] += 1

            batches.append({
                'name': batch_dir.name,
                'status': 'ready',
                'total_posts': len(rows),
                'platforms': dict(platform_counts),
                'csv_path': str(csv_file.relative_to(incoming_dir.parent))
            })

        except Exception as e:
            batches.append({
                'name': batch_dir.name,
                'status': 'error',
                'error': str(e)
            })

    return batches


def format_slack_message(batches):
    """Format Slack message with batch details."""
    if not batches:
        return {
            "text": "✅ Incoming folder is empty - no batches waiting to be processed."
        }

    # Count totals
    ready_batches = [b for b in batches if b['status'] == 'ready']
    incomplete_batches = [b for b in batches if b['status'] == 'incomplete']
    error_batches = [b for b in batches if b['status'] == 'error']

    # Build message
    blocks = []

    # Header
    if ready_batches:
        emoji = "📥"
        header_text = f"{emoji} *New Batch{'es' if len(ready_batches) > 1 else ''} Uploaded to Incoming*"
    else:
        emoji = "⚠️"
        header_text = f"{emoji} *Issues Found in Incoming Folder*"

    blocks.append({
        "type": "header",
        "text": {
            "type": "plain_text",
            "text": header_text.replace("*", "")
        }
    })

    # Ready batches (main content)
    for batch in ready_batches:
        total = batch['total_posts']
        platforms = batch['platforms']

        # Format platform breakdown
        platform_list = []
        for platform, count in sorted(platforms.items()):
            platform_list.append(f"• {platform.capitalize()}: {count}")
        platform_text = "\n".join(platform_list)

        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Batch:* `{batch['name']}`\n*Total Posts:* {total}\n*Platforms:*\n{platform_text}"
            }
        })

        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Action needed:*\n```./social process incoming/{batch['name']}```"
            }
        })

        blocks.append({"type": "divider"})

    # Incomplete batches
    for batch in incomplete_batches:
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"⚠️ *Incomplete:* `{batch['name']}`\n_{batch['error']}_"
            }
        })

    # Error batches
    for batch in error_batches:
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"❌ *Error:* `{batch['name']}`\n_{batch['error']}_"
            }
        })

    # Summary footer
    if ready_batches:
        total_posts = sum(b['total_posts'] for b in ready_batches)
        blocks.append({
            "type": "context",
            "elements": [{
                "type": "mrkdwn",
                "text": f"💡 Total: {len(ready_batches)} batch{'es' if len(ready_batches) > 1 else ''}, {total_posts} posts"
            }]
        })

    return {"blocks": blocks}


def send_slack_alert(webhook_url, message):
    """Send formatted message to Slack."""
    try:
        response = requests.post(
            webhook_url,
            json=message,
            headers={'Content-Type': 'application/json'},
            timeout=10
        )

        if response.status_code == 200:
            return True
        else:
            print(f"❌ Slack API error: {response.status_code} - {response.text}")
            return False

    except Exception as e:
        print(f"❌ Failed to send Slack alert: {e}")
        return False


def main():
    # Setup paths
    repo_root = Path(__file__).parent.parent
    incoming_dir = repo_root / 'incoming'

    # Get Slack webhook from environment
    webhook_url = os.getenv('SLACK_WEBHOOK_OPS')

    if not webhook_url:
        print("❌ Error: SLACK_WEBHOOK_OPS not set in environment")
        print("   Add it to your .env file:")
        print("   SLACK_WEBHOOK_OPS=https://hooks.slack.com/services/...")
        sys.exit(1)

    # Scan incoming folder
    print("🔍 Scanning incoming/ folder...")
    batches = scan_incoming_folder(incoming_dir)

    if not batches:
        print("✅ Incoming folder is empty - nothing to process")
        # Optionally send "all clear" message to Slack
        # Uncomment if you want notification even when empty:
        # message = {"text": "✅ Incoming folder is empty - no batches waiting."}
        # send_slack_alert(webhook_url, message)
        return

    # Print summary to console
    ready_batches = [b for b in batches if b['status'] == 'ready']
    incomplete_batches = [b for b in batches if b['status'] == 'incomplete']
    error_batches = [b for b in batches if b['status'] == 'error']

    print(f"\n📦 Found {len(batches)} batch{'es' if len(batches) > 1 else ''}:")

    for batch in ready_batches:
        print(f"\n  ✅ {batch['name']}")
        print(f"     Posts: {batch['total_posts']}")
        for platform, count in sorted(batch['platforms'].items()):
            print(f"     - {platform}: {count}")

    for batch in incomplete_batches:
        print(f"\n  ⚠️  {batch['name']} - {batch['error']}")

    for batch in error_batches:
        print(f"\n  ❌ {batch['name']} - {batch['error']}")

    # Format and send Slack message
    print("\n📤 Sending alert to #social-ops...")
    message = format_slack_message(batches)

    if send_slack_alert(webhook_url, message):
        print("✅ Alert sent successfully!")
    else:
        print("❌ Failed to send alert")
        sys.exit(1)


if __name__ == '__main__':
    main()
