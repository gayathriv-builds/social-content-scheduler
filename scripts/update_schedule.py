#!/usr/bin/env python3
"""
Fetch best posting times from Publer analytics and update schedule.yaml.

Calls the Publer Best Times to Post API for each connected account, reads
the engagement heatmap, and updates the slots in schedule.yaml with
data-backed times.

Falls back gracefully if Publer doesn't have enough data yet — it will
print a clear message and leave schedule.yaml untouched.

Usage:
    python scripts/update_schedule.py
    python scripts/update_schedule.py --days 60     # analyse last 60 days of data
    python scripts/update_schedule.py --dry-run     # preview without saving

Or via CLI:
    ./social update-schedule
    ./social update-schedule --days 60
    ./social update-schedule --dry-run
"""

import argparse
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import requests
import yaml

BASE_URL = "https://app.publer.com/api/v1"

# Days in the order Publer returns them
DAYS_OF_WEEK = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
PUBLER_DAYS  = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# Reasonable posting window (hour indices, inclusive)
POSTING_WINDOW_START = 7   # 7am
POSTING_WINDOW_END   = 21  # 9pm


# ── Publer API ─────────────────────────────────────────────

def fetch_best_times(api_key: str, workspace_id: str, account_id: str,
                     from_date: date, to_date: date) -> dict | None:
    """
    Call GET /api/v1/analytics/{account_id}/best_times
    Returns the raw heatmap dict or None on error.
    """
    headers = {
        "Authorization": f"Bearer-API {api_key}",
        "Publer-Workspace-Id": workspace_id,
    }
    params = {
        "from": from_date.isoformat(),
        "to":   to_date.isoformat(),
    }

    try:
        resp = requests.get(
            f"{BASE_URL}/analytics/{account_id}/best_times",
            headers=headers,
            params=params,
            timeout=15,
        )
    except requests.RequestException as e:
        print(f"   ❌ Request failed: {e}")
        return None

    if resp.status_code == 404:
        print(f"   ⚠️  Account {account_id} not found in Publer analytics")
        return None
    if resp.status_code != 200:
        print(f"   ❌ API error {resp.status_code}: {resp.text}")
        return None

    return resp.json()


# ── Data quality ───────────────────────────────────────────

def is_data_sufficient(heatmap: dict) -> bool:
    """
    Returns False if the heatmap is all zeros (no performance data yet).
    Returns True if Publer has enough history to make recommendations.
    """
    total = sum(
        score
        for day_name in PUBLER_DAYS
        for score in heatmap.get(day_name, [0] * 24)
    )
    return total > 0


# ── Slot selection ─────────────────────────────────────────

def pick_top_slots(day_scores: list, num_slots: int = 2,
                   min_gap_hours: int = 2) -> list[str]:
    """
    Given 24 hourly scores for one day, return the top N posting times
    as "HH:MM" strings, respecting:
      - Only hours within the posting window (7am–9pm)
      - A minimum gap between chosen slots
    Returns an empty list if the day has no score (skip that day entirely).
    """
    if not any(s > 0 for s in day_scores):
        return []

    # Build (score, hour) pairs limited to the posting window
    candidates = [
        (day_scores[h], h)
        for h in range(POSTING_WINDOW_START, POSTING_WINDOW_END + 1)
    ]

    # Sort by score descending
    candidates.sort(key=lambda x: x[0], reverse=True)

    chosen = []
    for score, hour in candidates:
        if len(chosen) >= num_slots:
            break
        # Check minimum gap against already-chosen hours
        if all(abs(hour - h) >= min_gap_hours for h in chosen):
            chosen.append(hour)

    # Return in chronological order as "HH:MM"
    chosen.sort()
    return [f"{h:02d}:00" for h in chosen]


def slots_from_heatmap(heatmap: dict, min_gap_hours: int,
                       slots_per_day: int = 2) -> dict:
    """
    Convert a Publer best-times heatmap into a schedule.yaml slots dict.
    Days with no data are omitted (no posting that day).
    """
    slots = {}
    for publer_day, yaml_day in zip(PUBLER_DAYS, DAYS_OF_WEEK):
        day_scores = heatmap.get(publer_day, [0] * 24)
        times = pick_top_slots(day_scores, num_slots=slots_per_day,
                               min_gap_hours=min_gap_hours)
        if times:
            slots[yaml_day] = times
    return slots


# ── schedule.yaml writer ───────────────────────────────────

def build_schedule_yaml(current: dict, updates: dict, updated_on: date) -> str:
    """
    Merge `updates` (platform → new slots) into the current schedule config
    and serialise to YAML string with a header comment.

    `updates` is a dict like:
        {"linkedin": {"monday": ["09:00", "12:00"], ...}}
    """
    config = current.copy()

    for platform, new_slots in updates.items():
        if platform in config.get("defaults", {}):
            config["defaults"][platform]["slots"] = new_slots

    # Serialise
    raw = yaml.dump(config, default_flow_style=False,
                    allow_unicode=True, sort_keys=False)

    header = (
        "# Posting Schedule Configuration\n"
        "# All times in US Eastern (America/New_York).\n"
        f"# Slots last updated from Publer analytics on {updated_on} (see update-schedule command).\n"
        "#\n"
        "# The script picks the next available slot for each platform on the target date.\n"
        "# Use the \"overrides\" section to pin specific posts to exact times.\n\n"
    )
    return header + raw


# ── Main ───────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Update schedule.yaml with best posting times from Publer analytics",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  Use default 90-day window:
    ./social update-schedule

  Use last 60 days:
    ./social update-schedule --days 60

  Preview without saving:
    ./social update-schedule --dry-run
        """,
    )
    parser.add_argument(
        "--days", type=int, default=90,
        help="Number of past days to analyse (default: 90)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show recommended slots without updating schedule.yaml",
    )
    args = parser.parse_args()

    repo_root     = Path(__file__).parent.parent
    accounts_file = repo_root / "accounts.yaml"
    schedule_file = repo_root / "schedule.yaml"

    # Load configs
    with open(accounts_file, encoding="utf-8") as f:
        accounts_config = yaml.safe_load(f)
    with open(schedule_file, encoding="utf-8") as f:
        schedule_config = yaml.safe_load(f)

    workspace_id = accounts_config["workspace_id"]
    api_key = os.environ.get("PUBLER_API_KEY", "")

    if not api_key:
        print("❌ Error: PUBLER_API_KEY not set")
        print("   Add it to your .env file: PUBLER_API_KEY=your_key_here")
        sys.exit(1)

    to_date   = date.today()
    from_date = to_date - timedelta(days=args.days)

    print(f"\n📊 Fetching Publer best-times data ({from_date} → {to_date})")
    print("=" * 60)

    updates = {}       # platform → new slots
    no_data = []       # platforms skipped due to insufficient data
    errors  = []       # platforms that errored

    for platform, accounts in accounts_config.get("folders", {}).items():
        # Find the first connected account for this platform
        connected = {
            acct: publer_id
            for acct, publer_id in accounts.items()
            if not publer_id.startswith("CONNECT")
        }

        if not connected:
            continue  # No connected accounts for this platform yet

        # Use the first connected account (usually "company")
        account_name, account_id = next(iter(connected.items()))

        print(f"\n  {platform}/{account_name} (ID: {account_id})")

        heatmap = fetch_best_times(api_key, workspace_id, account_id, from_date, to_date)

        if heatmap is None:
            errors.append(platform)
            continue

        if not is_data_sufficient(heatmap):
            print(f"   ⚠️  Not enough performance data yet — keeping existing slots")
            no_data.append(platform)
            continue

        # Pick slots using the platform's existing min_gap_hours
        platform_cfg = schedule_config.get("defaults", {}).get(platform, {})
        min_gap = platform_cfg.get("min_gap_hours", 2)
        new_slots = slots_from_heatmap(heatmap, min_gap_hours=min_gap)

        # Show the recommendation
        print(f"   ✓ Data found — recommended slots:")
        for day, times in new_slots.items():
            current_times = platform_cfg.get("slots", {}).get(day, [])
            changed = "  ← changed" if times != current_times else ""
            print(f"      {day:10} {times}{changed}")

        updates[platform] = new_slots

    # Summary
    print()
    print("=" * 60)

    if not updates and not no_data:
        print("✅ No connected accounts found — nothing to update.")
        return

    if no_data:
        print(f"⏳ Kept existing slots (no data yet): {', '.join(no_data)}")
    if errors:
        print(f"❌ Errors fetching data for: {', '.join(errors)}")

    if not updates:
        print("\n✅ schedule.yaml unchanged — run again once Publer has more post history.")
        return

    print(f"\n✓ Got data for: {', '.join(updates.keys())}")

    if args.dry_run:
        print("\n[DRY RUN] schedule.yaml not updated.")
        return

    # Write updated schedule.yaml
    new_content = build_schedule_yaml(schedule_config, updates, updated_on=date.today())
    with open(schedule_file, "w", encoding="utf-8") as f:
        f.write(new_content)

    print(f"\n✅ schedule.yaml updated with Publer-recommended posting times.")
    print(f"   Review the changes: cat schedule.yaml")
    print(f"   Commit when happy:  git add schedule.yaml && git commit -m 'Update schedule from Publer analytics'")


if __name__ == "__main__":
    main()
