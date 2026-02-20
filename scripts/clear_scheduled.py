#!/usr/bin/env python3
"""
Cancel scheduled posts from Publer and remove them from scheduled/ folder.

Use this when a content creator sends a new batch to replace posts you already
scheduled. Clears the old posts from Publer so you can schedule the new batch
without duplicates.

Usage:
    python scripts/clear_scheduled.py linkedin/company
    python scripts/clear_scheduled.py linkedin/company --from 2026-03-01 --to 2026-03-31
    python scripts/clear_scheduled.py linkedin/company --dry-run

Or via CLI:
    ./social clear linkedin/company
    ./social clear linkedin/company --from 2026-03-01 --to 2026-03-31
    ./social clear linkedin/company --dry-run
"""

import argparse
import os
import shutil
import sys
from datetime import date
from pathlib import Path

import requests
import yaml

BASE_URL = "https://app.publer.com/api/v1"


def delete_publer_post(api_key: str, workspace_id: str, post_id: str, dry_run: bool = False) -> bool:
    """Cancel a scheduled post in Publer by ID."""
    if dry_run:
        print(f"      [DRY RUN] Would delete Publer post: {post_id}")
        return True

    headers = {
        "Authorization": f"Bearer-API {api_key}",
        "Publer-Workspace-Id": workspace_id,
    }

    resp = requests.delete(
        f"{BASE_URL}/posts/{post_id}",
        headers=headers,
        timeout=10,
    )

    if resp.status_code in (200, 204):
        return True
    else:
        print(f"      ❌ Publer DELETE failed ({resp.status_code}): {resp.text}")
        return False


def parse_date_from_folder(folder_name: str):
    """Extract date from folder name like 2026-03-15_some-title."""
    try:
        date_part = folder_name.split("_")[0]
        return date.fromisoformat(date_part)
    except (ValueError, IndexError):
        return None


def main():
    parser = argparse.ArgumentParser(
        description="Cancel scheduled posts from Publer and clear from scheduled/ folder",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  Clear ALL scheduled posts for linkedin/company:
    ./social clear linkedin/company

  Clear only March 2026:
    ./social clear linkedin/company --from 2026-03-01 --to 2026-03-31

  Preview without deleting:
    ./social clear linkedin/company --from 2026-03-01 --to 2026-03-31 --dry-run
        """,
    )
    parser.add_argument(
        "account_path",
        help="Platform/account (e.g. linkedin/company)",
    )
    parser.add_argument(
        "--from", dest="from_date",
        help="Start date inclusive (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--to", dest="to_date",
        help="End date inclusive (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would be deleted without making any changes",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).parent.parent
    accounts_file = repo_root / "accounts.yaml"
    scheduled_dir = repo_root / "scheduled"

    # Parse platform/account
    parts = args.account_path.strip("/").split("/")
    if len(parts) != 2:
        print("❌ Error: account_path must be platform/account (e.g. linkedin/company)")
        sys.exit(1)
    platform, account = parts

    # Parse date range
    try:
        from_date = date.fromisoformat(args.from_date) if args.from_date else None
        to_date = date.fromisoformat(args.to_date) if args.to_date else None
    except ValueError as e:
        print(f"❌ Invalid date: {e}")
        sys.exit(1)

    # Load accounts config
    if not accounts_file.exists():
        print(f"❌ accounts.yaml not found at {accounts_file}")
        sys.exit(1)

    with open(accounts_file, encoding="utf-8") as f:
        accounts_config = yaml.safe_load(f)

    workspace_id = accounts_config["workspace_id"]
    api_key = os.environ.get("PUBLER_API_KEY", "")

    if not api_key and not args.dry_run:
        print("❌ Error: PUBLER_API_KEY not set")
        print("   Add it to your .env file: PUBLER_API_KEY=your_key_here")
        sys.exit(1)

    # Find matching posts in scheduled/
    account_dir = scheduled_dir / platform / account
    if not account_dir.exists():
        print(f"✅ No scheduled posts found for {platform}/{account}")
        return

    candidates = []
    for post_dir in sorted(account_dir.iterdir()):
        if not post_dir.is_dir() or post_dir.name.startswith("."):
            continue

        post_date = parse_date_from_folder(post_dir.name)
        if post_date is None:
            continue

        if from_date and post_date < from_date:
            continue
        if to_date and post_date > to_date:
            continue

        post_file = post_dir / "post.yaml"
        if not post_file.exists():
            continue

        with open(post_file, encoding="utf-8") as f:
            post_data = yaml.safe_load(f) or {}

        candidates.append({
            "dir": post_dir,
            "name": post_dir.name,
            "date": post_date,
            "title": post_data.get("meta", {}).get("title", "Unknown"),
            "publer_post_id": post_data.get("meta", {}).get("publer_post_id"),
        })

    if not candidates:
        date_range = ""
        if from_date or to_date:
            date_range = f" between {from_date or '...'} and {to_date or '...'}"
        print(f"✅ No scheduled posts found for {platform}/{account}{date_range}")
        return

    # Show preview
    mode = "[DRY RUN] " if args.dry_run else ""
    date_range = f" ({from_date} → {to_date})" if (from_date or to_date) else ""
    print(f"\n{mode}Posts to clear from {platform}/{account}{date_range}:")
    print("=" * 60)

    no_id_count = 0
    for c in candidates:
        if c["publer_post_id"]:
            id_info = f"Publer ID: {c['publer_post_id']}"
        else:
            id_info = "⚠️  No Publer ID — cannot cancel in Publer automatically"
            no_id_count += 1
        print(f"  {c['date']}  {c['title']}")
        print(f"             {id_info}")

    print(f"\nTotal: {len(candidates)} post(s)")
    if no_id_count:
        print(f"⚠️  {no_id_count} post(s) have no saved Publer ID.")
        print(f"   These were scheduled before ID-saving was added.")
        print(f"   You will need to cancel them manually in Publer.")

    if args.dry_run:
        print("\n[DRY RUN] No changes made.")
        return

    # Confirm
    print()
    confirm = input(f"Delete these {len(candidates)} post(s) from Publer and clear from scheduled/? [y/N] ")
    if confirm.strip().lower() != "y":
        print("Aborted.")
        sys.exit(0)

    print()

    cleared = 0
    publer_errors = 0

    for c in candidates:
        print(f"  {c['name']}")

        if c["publer_post_id"]:
            ok = delete_publer_post(api_key, workspace_id, c["publer_post_id"])
            if ok:
                print(f"      ✓ Cancelled in Publer")
            else:
                print(f"      ⚠️  Publer cancellation failed — removing locally anyway")
                publer_errors += 1
        else:
            print(f"      ⚠️  No Publer ID — skipping Publer cancellation (cancel manually)")

        shutil.rmtree(c["dir"])
        print(f"      ✓ Removed from scheduled/")
        cleared += 1

    print()
    print("=" * 60)
    print(f"✓ Cleared {cleared} post(s) from scheduled/")

    if publer_errors:
        print(f"⚠️  {publer_errors} Publer deletion(s) failed — check Publer dashboard to cancel manually")
    if no_id_count:
        print(f"⚠️  {no_id_count} post(s) had no Publer ID — cancel those manually in Publer")

    print()
    print("📋 Next steps:")
    print("   1. Schedule new batch:  ./social schedule")
    print("   2. Push changes:        ./social push")


if __name__ == "__main__":
    main()
