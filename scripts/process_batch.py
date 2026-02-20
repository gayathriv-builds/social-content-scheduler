#!/usr/bin/env python3
"""
Process batch content uploads from founders.

Founders upload a folder to incoming/ containing:
  - posts.csv (their content)
  - media/ subfolder (their images/videos)

Usage:
    python scripts/process_batch.py incoming/march-batch-2026/

Or via CLI:
    ./social process incoming/march-batch-2026/
"""

import argparse
import csv
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import yaml


def slugify(text):
    """Convert title to folder-safe slug."""
    slug = text.lower()
    slug = re.sub(r'[^a-z0-9\s-]', '', slug)  # Remove special chars
    slug = re.sub(r'\s+', '-', slug)           # Spaces to dashes
    slug = re.sub(r'-+', '-', slug)            # Collapse multiple dashes
    return slug.strip('-')


def parse_csv(csv_path):
    """Parse CSV and validate structure."""
    required_cols = ['date', 'platform', 'account', 'title', 'type', 'text']

    with open(csv_path, encoding='utf-8') as f:
        reader = csv.DictReader(f)

        # Validate columns
        if not reader.fieldnames:
            print("Error: CSV file is empty or malformed")
            sys.exit(1)

        missing = set(required_cols) - set(reader.fieldnames)
        if missing:
            print(f"Error: CSV missing required columns: {', '.join(missing)}")
            print(f"Found columns: {', '.join(reader.fieldnames)}")
            sys.exit(1)

        rows = list(reader)

    if not rows:
        print("Error: CSV has no data rows")
        sys.exit(1)

    return rows


def validate_accounts(rows, accounts_config):
    """Check all platform/account combos are valid."""
    errors = []

    for i, row in enumerate(rows, 1):
        platform = row.get('platform', '').strip().lower()
        account = row.get('account', '').strip().lower()

        if not platform or not account:
            errors.append(f"Row {i}: Missing platform or account")
            continue

        # Check platform exists
        if platform not in accounts_config.get('folders', {}):
            errors.append(f"Row {i}: Invalid platform '{platform}'")
            continue

        # Check account exists
        if account not in accounts_config['folders'][platform]:
            errors.append(f"Row {i}: Invalid account '{account}' for platform '{platform}'")
            continue

        # Check account is connected (not placeholder)
        publer_id = accounts_config['folders'][platform][account]
        if publer_id == "CONNECT_IN_PUBLER":
            errors.append(f"Row {i}: Account '{platform}/{account}' not yet connected in Publer")

    return errors


def create_post_folder(row, queue_dir):
    """Create folder structure for a post."""
    date = row['date'].strip()
    platform = row['platform'].strip().lower()
    account = row['account'].strip().lower()
    title_slug = slugify(row['title'])

    folder_name = f"{date}_{title_slug}"
    post_dir = queue_dir / platform / account / folder_name

    post_dir.mkdir(parents=True, exist_ok=True)

    return post_dir


def generate_post_yaml(row, template_dir):
    """Generate post.yaml content from CSV row."""
    content_type = row['type'].strip().lower()

    # Load appropriate template
    template_file = template_dir / f"{content_type}.yaml"
    if content_type == 'status':
        template_file = template_dir / "text-only.yaml"

    if not template_file.exists():
        # Fallback to basic structure
        post_data = {'meta': {}, 'content': {}}
    else:
        with open(template_file, encoding='utf-8') as f:
            post_data = yaml.safe_load(f) or {'meta': {}, 'content': {}}

    # Fill in meta section
    creator = row.get('creator', '').strip() or row['account'].strip().lower()
    post_data['meta'] = {
        'title': row['title'].strip(),
        'creator': creator,
        'target_date': row['date'].strip(),
        'notes': row.get('notes', '').strip()
    }

    # Fill in content section
    post_data['content'] = {
        'type': content_type,
        'text': row['text']
    }

    # Add media if present
    media_file = row.get('media_file', '').strip()
    if media_file:
        # Handle multiple files (pipe-separated)
        files = [f.strip() for f in media_file.split('|') if f.strip()]
        alt_texts = []
        if 'alt_text' in row and row['alt_text']:
            alt_texts = [a.strip() for a in row['alt_text'].split('|')]

        media_items = []
        for i, file in enumerate(files):
            item = {'file': file}
            if i < len(alt_texts) and alt_texts[i]:
                item['alt_text'] = alt_texts[i]
            else:
                item['alt_text'] = f"Image for {row['title']}"
            media_items.append(item)

        post_data['content']['media'] = media_items

    # Add link_url if present (for link posts)
    if 'link_url' in row and row['link_url'].strip():
        post_data['content']['link_url'] = row['link_url'].strip()

    return post_data


def copy_media_files(row, media_folder, post_dir):
    """Copy media files from media folder to post folder."""
    media_file = row.get('media_file', '').strip()
    if not media_file:
        return [], []  # No media for this post

    copied = []
    warnings = []

    # Handle multiple files
    files = [f.strip() for f in media_file.split('|') if f.strip()]

    for file in files:
        source = media_folder / file
        dest = post_dir / file

        if source.exists():
            shutil.copy2(source, dest)
            copied.append(file)
        else:
            warnings.append(f"Media file not found: {file}")

    return copied, warnings


def main():
    parser = argparse.ArgumentParser(
        description='Process batch content submissions from founders'
    )
    parser.add_argument(
        'incoming_folder',
        help='Path to incoming batch folder (e.g. incoming/march-2026)'
    )
    parser.add_argument(
        '--commit',
        action='store_true',
        help='Auto-commit after processing (does not push)'
    )
    parser.add_argument(
        '--keep',
        action='store_true',
        help='Keep incoming folder (don\'t move to processed/)'
    )
    args = parser.parse_args()

    # Setup paths
    repo_root = Path(__file__).parent.parent
    queue_dir = repo_root / 'queue'
    template_dir = repo_root / 'templates'
    accounts_file = repo_root / 'accounts.yaml'
    incoming_dir = repo_root / args.incoming_folder
    processed_dir = repo_root / 'processed'

    # Validate incoming folder structure
    if not incoming_dir.exists():
        print(f"❌ Error: Incoming folder not found: {incoming_dir}")
        print(f"\nMake sure the folder exists and path is correct.")
        sys.exit(1)

    csv_file = incoming_dir / 'posts.csv'
    media_folder = incoming_dir / 'media'

    if not csv_file.exists():
        print(f"❌ Error: posts.csv not found in {incoming_dir}")
        print("\nExpected structure:")
        print("  incoming/batch-name/")
        print("  ├── posts.csv")
        print("  └── media/")
        sys.exit(1)

    if not media_folder.exists():
        print(f"⚠️  Warning: media/ folder not found")
        print(f"   Will look for media files directly in {incoming_dir.name}/")
        media_folder = incoming_dir

    # Load accounts config
    if not accounts_file.exists():
        print(f"❌ Error: accounts.yaml not found at {accounts_file}")
        sys.exit(1)

    with open(accounts_file, encoding='utf-8') as f:
        accounts_config = yaml.safe_load(f)

    # Parse CSV
    print(f"\n📦 Processing batch: {incoming_dir.name}")
    print(f"📄 Reading CSV: {csv_file.relative_to(repo_root)}")
    rows = parse_csv(csv_file)
    print(f"✓ Found {len(rows)} post(s) to process\n")

    # Validate accounts
    print("🔍 Validating accounts...")
    errors = validate_accounts(rows, accounts_config)
    if errors:
        print("\n❌ VALIDATION ERRORS:")
        for err in errors:
            print(f"   {err}")
        print("\nFix these errors in the CSV and try again.")
        sys.exit(1)
    print("✓ All accounts valid\n")

    # Process each row
    created = []
    warnings = []

    print("⚙️  Creating posts...")
    print("=" * 60)

    for i, row in enumerate(rows, 1):
        platform = row['platform'].strip().lower()
        account = row['account'].strip().lower()
        title = row['title'].strip()

        print(f"\n[{i}/{len(rows)}] {platform}/{account} - {title}")

        # Create folder
        try:
            post_dir = create_post_folder(row, queue_dir)
            print(f"   ✓ Created: {post_dir.relative_to(repo_root)}")

            # Generate post.yaml
            post_data = generate_post_yaml(row, template_dir)
            post_file = post_dir / 'post.yaml'
            with open(post_file, 'w', encoding='utf-8') as f:
                yaml.dump(post_data, f, default_flow_style=False,
                          allow_unicode=True, sort_keys=False)
            print(f"   ✓ Generated post.yaml")

            # Copy media
            if row.get('media_file', '').strip():
                copied, warns = copy_media_files(row, media_folder, post_dir)
                if copied:
                    print(f"   ✓ Copied media: {', '.join(copied)}")
                if warns:
                    for w in warns:
                        print(f"   ⚠️  {w}")
                        warnings.append(f"Row {i}: {w}")

            created.append(str(post_dir.relative_to(repo_root)))

        except Exception as e:
            print(f"   ❌ Error: {e}")
            warnings.append(f"Row {i}: {str(e)}")

    # Summary
    print("\n" + "=" * 60)
    print("🎉 BATCH PROCESSING COMPLETE")
    print(f"✓ Created {len(created)} post(s) in queue/")

    if warnings:
        print(f"\n⚠️  {len(warnings)} warning(s):")
        for w in warnings:
            print(f"   {w}")

    # Move to processed/
    if not args.keep:
        batch_name = incoming_dir.name
        processed_dest = processed_dir / batch_name
        processed_dest.parent.mkdir(parents=True, exist_ok=True)

        if processed_dest.exists():
            # Add timestamp if already exists
            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            processed_dest = processed_dir / f"{batch_name}-{timestamp}"

        shutil.move(str(incoming_dir), str(processed_dest))
        print(f"\n✓ Moved batch to: {processed_dest.relative_to(repo_root)}")
    else:
        print(f"\n✓ Kept incoming folder (--keep flag)")

    # Show next steps
    print("\n📋 Next steps:")
    print("   1. Review generated posts: ls -R queue/")
    print("   2. Validate: ./social validate")
    print("   3. Commit and push: git add queue/ && git commit -m 'Add batch posts' && git push")
    print("   4. Notify team: ./social notify-queue")

    # Optional auto-commit
    if args.commit:
        import subprocess
        os.chdir(repo_root)
        subprocess.run(['git', 'add', 'queue/'], check=False)
        result = subprocess.run(
            ['git', 'commit', '-m', f'Process batch: {len(created)} posts from {batch_name}'],
            capture_output=True,
            text=True
        )
        if result.returncode == 0:
            print("\n✓ Changes committed (not pushed)")
        else:
            print("\n⚠️  Commit failed (may be nothing to commit)")


if __name__ == '__main__':
    main()
