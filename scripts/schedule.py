#!/usr/bin/env python3
"""
Social content scheduler — reads post.yaml files from queue/{platform}/{account}/
and schedules them via the Publer API.

Folder structure:
    queue/{platform}/{account}/{YYYY-MM-DD_description}/post.yaml

Usage:
    python schedule.py                    # Schedule all posts in queue/
    python schedule.py --dry-run          # Preview without API calls
    python schedule.py --post linkedin/company/2026-02-17_scim-tax
    python schedule.py --validate         # Only validate post files
"""

import argparse
import json
import logging
import os
import shutil
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests
import yaml
from dateutil import parser as dateparser

# ============================================================
# PATHS
# ============================================================

REPO_ROOT = Path(__file__).parent.parent
QUEUE_DIR = REPO_ROOT / "queue"
SCHEDULED_DIR = REPO_ROOT / "scheduled"
ACCOUNTS_FILE = REPO_ROOT / "accounts.yaml"
SCHEDULE_FILE = REPO_ROOT / "schedule.yaml"

# ============================================================
# CONSTANTS
# ============================================================

BASE_URL = "https://app.publer.com/api/v1"
JOB_POLL_INTERVAL = 3  # seconds between status checks
JOB_POLL_MAX_ATTEMPTS = 20  # max poll attempts (60 seconds total)

CHAR_LIMITS = {
    "linkedin": 3000,
    "twitter": 280,
    "instagram": 2200,
    "facebook": 63206,
    "tiktok": 4000,
    "youtube": 5000,
}

VALID_PLATFORMS = {"linkedin", "twitter", "instagram", "facebook", "tiktok", "youtube"}
VALID_TYPES = {"status", "photo", "video", "carousel", "pdf", "poll", "link", "thread", "long_post"}
MEDIA_TYPES = {"photo", "video", "carousel", "pdf"}
MANUAL_TYPES = {"thread"}  # Types that can't be scheduled via API

# Map file extensions to Publer media types
EXT_TO_MEDIA_TYPE = {
    ".png": "image", ".jpg": "image", ".jpeg": "image",
    ".gif": "image", ".webp": "image",
    ".mp4": "video", ".mov": "video", ".avi": "video", ".webm": "video",
    ".pdf": "document",
}


# ============================================================
# HELPERS
# ============================================================

def extract_publer_post_id(result: dict) -> str | None:
    """
    Try to extract a Publer post ID from a completed job result payload.
    Tries several known response shapes; logs the full payload if none match
    so the extraction can be fixed if needed.
    """
    payload = result.get("payload", {})

    # Shape 1: payload.posts[0].id
    posts = payload.get("posts", [])
    if posts and isinstance(posts[0], dict) and posts[0].get("id"):
        return str(posts[0]["id"])

    # Shape 2: payload.post_id
    if payload.get("post_id"):
        return str(payload["post_id"])

    # Shape 3: payload.id
    if payload.get("id"):
        return str(payload["id"])

    # Nothing found — log so we can fix it
    logging.warning(f"  Could not extract Publer post ID. Full payload: {json.dumps(payload)}")
    logging.warning(f"  This post cannot be cancelled via './social clear' later.")
    return None

def load_yaml(path: Path) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def media_type_from_file(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return EXT_TO_MEDIA_TYPE.get(ext, "image")


def send_slack_notification(webhook_url: str, message: str):
    """Send a message to Slack via webhook."""
    if not webhook_url:
        return  # Skip if webhook not configured

    try:
        response = requests.post(
            webhook_url,
            json={"text": message},
            timeout=5
        )
        if response.status_code != 200:
            logging.warning(f"Slack notification failed: {response.status_code}")
    except Exception as e:
        logging.warning(f"Failed to send Slack notification: {e}")


def discover_posts(queue_dir: Path, specific_post: str = None) -> list[dict]:
    """
    Walk queue/{platform}/{account}/{post_folder}/ and return list of dicts:
    [{"platform": ..., "account": ..., "post_dir": Path, "rel_path": ...}, ...]
    """
    posts = []

    if specific_post:
        # e.g. --post linkedin/company/2026-02-17_scim-tax
        post_path = queue_dir / specific_post
        if not post_path.exists():
            logging.error(f"Post folder not found: {post_path}")
            sys.exit(1)
        parts = Path(specific_post).parts
        if len(parts) != 3:
            logging.error(f"Post path must be platform/account/post_folder, got: {specific_post}")
            sys.exit(1)
        posts.append({
            "platform": parts[0],
            "account": parts[1],
            "post_dir": post_path,
            "rel_path": specific_post,
        })
        return posts

    # Scan all platforms -> accounts -> post folders
    for platform_dir in sorted(queue_dir.iterdir()):
        if not platform_dir.is_dir() or platform_dir.name.startswith("."):
            continue
        for account_dir in sorted(platform_dir.iterdir()):
            if not account_dir.is_dir() or account_dir.name.startswith("."):
                continue
            for post_dir in sorted(account_dir.iterdir()):
                if not post_dir.is_dir() or post_dir.name.startswith("."):
                    continue
                rel = f"{platform_dir.name}/{account_dir.name}/{post_dir.name}"
                posts.append({
                    "platform": platform_dir.name,
                    "account": account_dir.name,
                    "post_dir": post_dir,
                    "rel_path": rel,
                })

    return posts


# ============================================================
# PUBLER API CLIENT
# ============================================================

class PublerClient:
    def __init__(self, api_key: str, workspace_id: str, dry_run: bool = False):
        self.api_key = api_key
        self.workspace_id = workspace_id
        self.dry_run = dry_run
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer-API {api_key}",
            "Publer-Workspace-Id": workspace_id,
        })

    def upload_media_file(self, file_path: Path) -> dict:
        """Upload a local file. Returns dict with id and type."""
        if self.dry_run:
            logging.info(f"  [DRY RUN] Would upload: {file_path.name}")
            return {
                "id": f"dry_run_{file_path.stem}",
                "type": media_type_from_file(file_path.name),
            }

        headers = {
            "Authorization": f"Bearer-API {self.api_key}",
            "Publer-Workspace-Id": self.workspace_id,
        }

        mime_hint = None
        ext = file_path.suffix.lower()
        if ext == ".mp4":
            mime_hint = "video/mp4"
        elif ext == ".mov":
            mime_hint = "video/quicktime"
        elif ext == ".pdf":
            mime_hint = "application/pdf"

        with open(file_path, "rb") as f:
            file_tuple = (file_path.name, f, mime_hint) if mime_hint else (file_path.name, f)
            resp = requests.post(
                f"{BASE_URL}/media",
                headers=headers,
                files={"file": file_tuple},
            )

        if resp.status_code != 200:
            logging.error(f"  Upload failed for {file_path.name}: {resp.status_code} {resp.text}")
            resp.raise_for_status()

        data = resp.json()
        if "error" in data:
            raise Exception(f"Upload error for {file_path.name}: {data['error']}")

        media_id = data["id"]
        media_type = data.get("type", media_type_from_file(file_path.name))
        logging.info(f"  Uploaded {file_path.name} -> {media_id} ({media_type})")
        return {"id": media_id, "type": media_type}

    def upload_media_url(self, url: str, name: str) -> dict:
        """Upload media from a URL (async). Returns dict with id and type."""
        if self.dry_run:
            logging.info(f"  [DRY RUN] Would upload from URL: {url}")
            return {"id": "dry_run_url", "type": "image"}

        resp = self.session.post(
            f"{BASE_URL}/media/from-url",
            json={
                "media": [{"url": url, "name": name}],
                "type": "single",
            },
        )
        resp.raise_for_status()
        job_id = resp.json().get("job_id")
        if job_id:
            result = self.poll_job(job_id)
            if result.get("status") == "complete":
                payload = result.get("payload", {})
                media_id = payload.get("id", "unknown")
                return {"id": media_id, "type": "image"}
        raise Exception(f"Failed to upload media from URL: {url}")

    def schedule_post(self, payload: dict) -> str:
        """Schedule a post. Returns job_id."""
        if self.dry_run:
            networks = payload["bulk"]["posts"][0].get("networks", {})
            accounts = payload["bulk"]["posts"][0].get("accounts", [])
            logging.info(f"  [DRY RUN] Would schedule:")
            logging.info(f"    Networks: {list(networks.keys())}")
            for a in accounts:
                logging.info(f"    Account {a['id']} at {a.get('scheduled_at', 'auto')}")
            return "dry_run_job"

        resp = self.session.post(
            f"{BASE_URL}/posts/schedule",
            json=payload,
        )
        if resp.status_code != 200:
            logging.error(f"  Schedule failed: {resp.status_code} {resp.text}")
            resp.raise_for_status()

        job_id = resp.json().get("job_id")
        logging.info(f"  Submitted job: {job_id}")
        return job_id

    def poll_job(self, job_id: str) -> dict:
        """Poll until job completes or fails."""
        if self.dry_run:
            return {"status": "complete", "payload": {"failures": {}}}

        for attempt in range(JOB_POLL_MAX_ATTEMPTS):
            resp = self.session.get(f"{BASE_URL}/job_status/{job_id}")
            resp.raise_for_status()
            data = resp.json()

            status = data.get("status", "unknown")
            if status == "complete":
                failures = data.get("payload", {}).get("failures", {})
                if failures:
                    logging.warning(f"  Job {job_id} completed with failures: {json.dumps(failures, indent=2)}")
                else:
                    logging.info(f"  Job {job_id}: complete (no failures)")
                return data
            elif status in ("error", "failed"):
                logging.error(f"  Job {job_id}: {status} — {data}")
                return data

            time.sleep(JOB_POLL_INTERVAL)

        logging.error(f"  Job {job_id}: timed out after {JOB_POLL_MAX_ATTEMPTS * JOB_POLL_INTERVAL}s")
        return {"status": "timeout"}


# ============================================================
# VALIDATION
# ============================================================

def validate_post(post: dict, post_dir: Path, platform: str, account: str, accounts_config: dict) -> list[str]:
    """Validate a post.yaml. Returns list of error strings (empty = valid)."""
    errors = []

    # Check platform is valid
    if platform not in VALID_PLATFORMS:
        errors.append(f"Unknown platform folder: '{platform}' (must be one of {VALID_PLATFORMS})")

    # Check account exists in accounts.yaml
    folders = accounts_config.get("folders", {})
    platform_accounts = folders.get(platform, {})
    if account not in platform_accounts:
        errors.append(f"Unknown account folder: '{account}' not found under folders.{platform} in accounts.yaml")
    else:
        publer_id = platform_accounts[account]
        if publer_id.startswith("CONNECT"):
            errors.append(f"Account '{platform}/{account}' not yet connected in Publer (publer_id is placeholder)")

    # Required top-level keys
    for key in ["meta", "content"]:
        if key not in post:
            errors.append(f"Missing required key: '{key}'")

    # Check meta
    meta = post.get("meta", {})
    if not meta.get("target_date"):
        errors.append("Missing meta.target_date")

    # Check content
    content = post.get("content", {})
    content_type = content.get("type", "status")
    if content_type not in VALID_TYPES:
        errors.append(f"Invalid content type: '{content_type}' (must be one of {VALID_TYPES})")

    if not content.get("text", "").strip():
        errors.append("Missing or empty content.text")

    # Check media files exist
    if content_type in MEDIA_TYPES:
        media_list = content.get("media", [])
        if not media_list:
            errors.append(f"Content type '{content_type}' requires media but none specified")
        for item in media_list:
            if "file" in item:
                file_path = post_dir / item["file"]
                if not file_path.exists():
                    errors.append(f"Media file not found: {item['file']}")
            elif "url" not in item:
                errors.append("Media item must have 'file' or 'url'")

    # Check thread fields
    if content_type == "thread":
        if platform != "twitter":
            errors.append("Threads are only supported on Twitter/X")
        text = content.get("text", "")
        tweets = [t.strip() for t in text.split("---") if t.strip()]
        if len(tweets) < 2:
            errors.append("Thread requires at least 2 tweets separated by ---")
        if len(tweets) > 25:
            errors.append(f"Thread has {len(tweets)} tweets, max is 25")
        for i, tweet in enumerate(tweets, 1):
            if len(tweet) > 280:
                errors.append(f"Tweet {i} is {len(tweet)} chars, exceeds 280 limit")

    # Check long_post fields
    if content_type == "long_post":
        if platform != "twitter":
            errors.append("Long-form posts are only supported on Twitter/X (requires X Premium)")
        text = content.get("text", "")
        if len(text) > 25000:
            errors.append(f"Long post is {len(text)} chars, exceeds 25,000 limit")

    # Check poll fields
    if content_type == "poll":
        poll = content.get("poll", {})
        options = poll.get("options", [])
        if len(options) < 2:
            errors.append("Poll requires at least 2 options")
        if len(options) > 4:
            errors.append("Poll supports max 4 options")
        if not poll.get("duration_days"):
            errors.append("Poll requires duration_days")

    # Check link fields
    if content_type == "link":
        if not content.get("link_url"):
            errors.append("Content type 'link' requires link_url")

    # Character limit check (skip for thread/long_post — they have their own checks above)
    if content_type not in ("thread", "long_post"):
        text = content.get("text", "")
        limit = CHAR_LIMITS.get(platform, 99999)
        if len(text) > limit:
            errors.append(f"Text is {len(text)} chars, exceeds {platform} limit of {limit}")

    return errors


# ============================================================
# SCHEDULING TIME RESOLUTION
# ============================================================

def resolve_schedule_time(
    post_folder_name: str,
    account_key: str,
    platform: str,
    target_date: str,
    schedule_config: dict,
    assigned_slots: dict,
) -> str:
    """Determine the scheduled_at ISO timestamp for a post."""

    # 1. Check manual overrides
    overrides = schedule_config.get("overrides", {}) or {}
    if post_folder_name in overrides:
        post_overrides = overrides[post_folder_name]
        if isinstance(post_overrides, dict) and account_key in post_overrides:
            return post_overrides[account_key]

    # 2. Use default slots
    target = dateparser.parse(target_date).date()
    platform_defaults = schedule_config.get("defaults", {}).get(platform, {})
    slots = platform_defaults.get("slots", {})
    min_gap = timedelta(hours=platform_defaults.get("min_gap_hours", 2))

    # Try target date, then next 7 days
    for day_offset in range(8):
        check_date = target + timedelta(days=day_offset)
        day_name = check_date.strftime("%A").lower()
        day_slots = slots.get(day_name, [])

        for slot_time in day_slots:
            hour, minute = map(int, slot_time.split(":"))
            candidate = datetime(check_date.year, check_date.month, check_date.day, hour, minute)

            # Skip past times (with 5 min buffer)
            if candidate < datetime.now() + timedelta(minutes=5):
                continue

            # Check for conflicts on same account
            slot_key = account_key
            if slot_key in assigned_slots:
                last = assigned_slots[slot_key]
                if abs(candidate - last) < min_gap:
                    continue

            assigned_slots[slot_key] = candidate
            tz_offset = "-05:00"
            return candidate.strftime(f"%Y-%m-%dT%H:%M:%S{tz_offset}")

    # Fallback: target date at noon
    fallback = datetime(target.year, target.month, target.day, 12, 0)
    return fallback.strftime("%Y-%m-%dT%H:%M:%S-05:00")


# ============================================================
# PAYLOAD BUILDER
# ============================================================

def build_and_schedule(
    post: dict,
    post_dir: Path,
    platform: str,
    account: str,
    accounts_config: dict,
    schedule_config: dict,
    client: PublerClient,
    assigned_slots: dict,
) -> bool:
    """
    Build Publer API payload and schedule the post.
    Returns True on success, False on failure.
    """
    content = post["content"]
    publer_id = accounts_config["folders"][platform][account]
    account_key = f"{platform}/{account}"
    post_folder_name = post_dir.name

    # ── Upload media ──
    media_refs = []
    for item in content.get("media", []):
        if "file" in item:
            result = client.upload_media_file(post_dir / item["file"])
        else:
            result = client.upload_media_url(item["url"], item.get("url"))
        ref = {"id": result["id"], "type": result["type"]}
        alt_text = item.get("alt_text", "")
        if alt_text:
            ref["alt_text"] = alt_text
        media_refs.append(ref)

    # ── Resolve schedule time ──
    scheduled_at = resolve_schedule_time(
        post_folder_name, account_key, platform,
        post["meta"]["target_date"],
        schedule_config, assigned_slots,
    )
    logging.info(f"  {account_key} -> {scheduled_at}")

    # ── Build network content block ──
    content_type = content.get("type", "status")
    text = content.get("text", "").strip()

    # Long-form post: send as status with details.type = long_post
    if content_type == "long_post":
        net_block = {"type": "status", "text": text, "details": {"type": "long_post"}}
    else:
        net_block = {"type": content_type, "text": text}

    if content_type in MEDIA_TYPES and media_refs:
        net_block["media"] = media_refs

    if content_type == "link":
        net_block["url"] = content.get("link_url", "")

    if content_type == "poll":
        poll = content.get("poll", {})
        net_block["options"] = poll.get("options", [])
        net_block["duration"] = poll.get("duration_days", 1) * 24 * 60

    # ── Build payload ──
    payload = {
        "bulk": {
            "state": "scheduled",
            "posts": [{
                "networks": {platform: net_block},
                "accounts": [{"id": publer_id, "scheduled_at": scheduled_at}],
            }],
        }
    }

    # ── Schedule ──
    job_id = client.schedule_post(payload)
    result = client.poll_job(job_id)

    if result.get("status") == "complete":
        failures = result.get("payload", {}).get("failures", {})
        if failures:
            logging.warning(f"  Completed with failures: {json.dumps(failures)}")
            return False

        # Save Publer post ID so the post can be cancelled later via ./social clear
        if not client.dry_run:
            publer_post_id = extract_publer_post_id(result)
            if publer_post_id:
                post["meta"]["publer_post_id"] = publer_post_id
                post_file = post_dir / "post.yaml"
                with open(post_file, "w", encoding="utf-8") as f:
                    yaml.dump(post, f, default_flow_style=False,
                              allow_unicode=True, sort_keys=False)
                logging.info(f"  Saved Publer post ID: {publer_post_id}")

        return True
    else:
        logging.error(f"  Job did not complete: {result.get('status')}")
        return False


# ============================================================
# MAIN
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="Schedule social media posts via Publer API",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python schedule.py                                          Schedule all posts
  python schedule.py --dry-run                                Preview only
  python schedule.py --validate                               Validate only
  python schedule.py --post linkedin/company/2026-02-17_launch Schedule one post
        """,
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview without API calls")
    parser.add_argument("--validate", action="store_true", help="Only validate post files")
    parser.add_argument("--post", type=str, help="Schedule a specific post (platform/account/folder)")
    parser.add_argument("--verbose", action="store_true", help="Debug logging")
    args = parser.parse_args()

    # Setup logging
    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-8s %(message)s",
        datefmt="%H:%M:%S",
    )

    # Load configs
    if not ACCOUNTS_FILE.exists():
        logging.error(f"accounts.yaml not found at {ACCOUNTS_FILE}")
        sys.exit(1)
    if not SCHEDULE_FILE.exists():
        logging.error(f"schedule.yaml not found at {SCHEDULE_FILE}")
        sys.exit(1)

    accounts_config = load_yaml(ACCOUNTS_FILE)
    schedule_config = load_yaml(SCHEDULE_FILE)
    workspace_id = accounts_config["workspace_id"]

    # API key
    api_key = os.environ.get("PUBLER_API_KEY", "")
    if not api_key and not args.validate:
        logging.error("PUBLER_API_KEY environment variable not set")
        logging.error("Set it with: export PUBLER_API_KEY='your_key_here'")
        sys.exit(1)

    # Slack webhooks (optional)
    slack_webhook_marketing = os.environ.get("SLACK_WEBHOOK_MARKETING", "")
    slack_webhook_ops = os.environ.get("SLACK_WEBHOOK_OPS", "")

    client = PublerClient(api_key, workspace_id, dry_run=args.dry_run)

    # Discover posts
    post_entries = discover_posts(QUEUE_DIR, args.post)

    if not post_entries:
        logging.info("No posts in queue/ — nothing to do.")
        return

    logging.info(f"Found {len(post_entries)} post(s) in queue/")
    if args.dry_run:
        logging.info("[DRY RUN MODE — no API calls will be made]")
    if args.validate:
        logging.info("[VALIDATE MODE — checking files only]")

    print()

    # Process
    results = {"success": [], "failed": [], "skipped": []}
    assigned_slots = {}

    for entry in post_entries:
        post_dir = entry["post_dir"]
        platform = entry["platform"]
        account = entry["account"]
        rel_path = entry["rel_path"]

        post_file = post_dir / "post.yaml"
        if not post_file.exists():
            logging.warning(f"SKIP {rel_path}: no post.yaml found")
            results["skipped"].append(rel_path)
            continue

        logging.info(f"{'─' * 50}")
        logging.info(f"POST: {rel_path}")

        post = load_yaml(post_file)

        # Validate
        errors = validate_post(post, post_dir, platform, account, accounts_config)
        if errors:
            logging.error(f"  VALIDATION FAILED:")
            for err in errors:
                logging.error(f"    ✗ {err}")
            results["failed"].append((rel_path, errors))
            continue

        logging.info(f"  Validation: OK")
        content_type = post['content'].get('type', 'status')
        logging.info(f"  Type: {content_type}")
        logging.info(f"  Account: {platform}/{account}")

        # Thread: validate and preview, but flag for manual scheduling
        if content_type == "thread":
            tweets = [t.strip() for t in post['content'].get('text', '').split('---') if t.strip()]
            logging.info(f"  Thread with {len(tweets)} tweets:")
            for i, tweet in enumerate(tweets, 1):
                logging.info(f"    Tweet {i} ({len(tweet)} chars): {tweet[:80]}{'...' if len(tweet) > 80 else ''}")
            if args.validate:
                results["success"].append(rel_path)
            else:
                logging.info(f"  *** MANUAL: Create this thread in Publer UI (threads can't be scheduled via API) ***")
                results["skipped"].append(f"{rel_path} (THREAD — create manually in Publer)")

                # Notify via Slack
                if slack_webhook_ops:
                    thread_preview = "\n".join([f"  {i}. {tweet[:100]}..." if len(tweet) > 100 else f"  {i}. {tweet}"
                                                for i, tweet in enumerate(tweets, 1)])
                    msg = f"🧵 *Manual Thread Required*\n*Post:* {rel_path}\n*Tweets:* {len(tweets)}\n\n{thread_preview}\n\n_Create this thread in Publer UI_"
                    send_slack_notification(slack_webhook_ops, msg)
            continue

        if args.validate:
            results["success"].append(rel_path)
            continue

        # Build and schedule
        try:
            success = build_and_schedule(
                post, post_dir, platform, account,
                accounts_config, schedule_config,
                client, assigned_slots,
            )

            if success:
                results["success"].append(rel_path)
                if not args.dry_run:
                    dest = SCHEDULED_DIR / platform / account / post_dir.name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(post_dir), str(dest))
                    logging.info(f"  Moved to scheduled/{platform}/{account}/")
                    # Remove media files — keep only post.yaml as a record
                    for f in dest.iterdir():
                        if f.name != "post.yaml":
                            f.unlink()
                            logging.info(f"  Cleaned up: {f.name}")

                    # Notify via Slack
                    if slack_webhook_ops:
                        meta = post.get('meta', {})
                        content = post.get('content', {})

                        post_title = meta.get('title', 'Untitled')
                        creator = meta.get('creator', 'Unknown')
                        target_date = meta.get('target_date', 'Not set')
                        post_type = content.get('type', 'status')

                        # Get text preview
                        text = content.get('text', '')
                        text_preview = text.strip().split('\n')[0][:80]
                        if len(text) > 80:
                            text_preview += "..."

                        # Platform icon
                        icons = {"linkedin": "💼", "twitter": "🐦", "instagram": "📸",
                                "facebook": "👥", "youtube": "📹", "tiktok": "🎵"}
                        platform_icon = icons.get(platform, "📱")

                        msg = (f"{platform_icon} *Post Scheduled*\n"
                               f"*Title:* {post_title}\n"
                               f"*Platform:* {platform}/{account}\n"
                               f"*Type:* {post_type}\n"
                               f"*Creator:* {creator}\n"
                               f"*Target Date:* {target_date}\n"
                               f"*Preview:* {text_preview}")

                        send_slack_notification(slack_webhook_ops, msg)
            else:
                results["failed"].append((rel_path, ["Scheduling completed with failures"]))

        except Exception as e:
            logging.error(f"  ERROR: {e}")
            results["failed"].append((rel_path, [str(e)]))

    # Summary
    print()
    logging.info("=" * 50)
    logging.info("SUMMARY")
    logging.info(f"  Scheduled: {len(results['success'])}")
    logging.info(f"  Failed:    {len(results['failed'])}")
    logging.info(f"  Skipped:   {len(results['skipped'])}")

    if results["success"]:
        logging.info(f"  Success: {', '.join(results['success'])}")

    if results["failed"]:
        logging.info(f"  Failed posts:")
        for name, errs in results["failed"]:
            logging.error(f"    {name}:")
            for err in errs:
                logging.error(f"      - {err}")
        sys.exit(1)

    # Send Slack notification summary
    if slack_webhook_ops and not args.validate:
        mode = "DRY RUN" if args.dry_run else "SCHEDULED"
        emoji = "✅" if not results["failed"] else "⚠️"

        msg_parts = [f"{emoji} *Social Content {mode}*"]
        msg_parts.append(f"• Scheduled: {len(results['success'])}")
        if results['failed']:
            msg_parts.append(f"• Failed: {len(results['failed'])}")
        if results['skipped']:
            msg_parts.append(f"• Skipped: {len(results['skipped'])} (manual threads)")

        if results['failed']:
            msg_parts.append("\n*Failed posts:*")
            for name, errs in results['failed']:
                msg_parts.append(f"  • {name}: {errs[0]}")

        send_slack_notification(slack_webhook_ops, "\n".join(msg_parts))


if __name__ == "__main__":
    main()
