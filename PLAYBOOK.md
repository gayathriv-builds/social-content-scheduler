# Social Content Scheduler — Playbook

## What This Does

Multi-platform social media scheduling system for teams. Content creators submit posts via CSV batches, a social media manager reviews and schedules them via Publer using a simple CLI. Supports LinkedIn, Twitter/X, Instagram, Facebook, YouTube, and TikTok.

---

## How It Works

```
Content creator uploads CSV + media → incoming/
        ↓
./social process incoming/batch-name
        ↓
process_batch.py: reads CSV, creates YAML post files in queue/{platform}/{account}/
        ↓
./social validate  (check formatting)
./social preview   (dry run — see what will be scheduled)
./social schedule  (pushes posts to Publer via API)
        ↓
Publer publishes on target dates at optimal times
        ↓
./social check-live  (detect published posts, share to Slack)
```

---

## File Map

| File | Purpose |
|------|---------|
| `social` | Main CLI bash script — your primary interface |
| `accounts.yaml` | Maps `platform/account` slugs → Publer account IDs |
| `schedule.yaml` | Optimal posting time slots per platform |
| `scripts/schedule.py` | Schedules YAML posts to Publer via API |
| `scripts/process_batch.py` | Converts incoming CSV batches → YAML post files |
| `scripts/check_live.py` | Detects published posts, shares links to Slack |
| `scripts/notify_queue.py` | Sends queue summary to Slack |
| `scripts/incoming_alert.py` | Alerts when new batches appear in `incoming/` |
| `scripts/clear_scheduled.py` | Cancels scheduled posts in Publer |
| `scripts/collect_metrics.py` | Fetches engagement metrics from Publer |
| `scripts/report.py` | Generates weekly performance report |
| `scripts/update_schedule.py` | Updates `schedule.yaml` from Publer analytics |
| `.env` | Environment variables (copy from `.env.example`) |
| `templates/` | YAML templates for each post type |
| `templates/csv-example.csv` | Example CSV for content creators |
| `incoming/` | Drop batch folders here |
| `queue/` | Posts waiting to be scheduled (organized by platform/account) |
| `scheduled/` | Posts that have been scheduled in Publer |

---

## Setup From Scratch

### Step 1: Install Dependencies

```bash
pip install -e .
# or:
pip install requests pyyaml python-dateutil
```

### Step 2: Connect Accounts in Publer

1. Go to [app.publer.com](https://app.publer.com) → **Settings → Social Accounts**
2. Connect each social account (LinkedIn, Twitter, Instagram, etc.)
3. Note your **Workspace ID** from the Publer URL or Settings page

### Step 3: Get Publer API Key

1. Publer → Settings → **API** → Generate API key
2. Keep this for the `.env` file

### Step 4: Fetch Account IDs

```bash
cp .env.example .env
# Fill in PUBLER_API_KEY and PUBLER_WORKSPACE_ID
source .env

./social accounts
```

This lists all connected accounts with their Publer IDs. Example output:
```
  My Company LinkedIn     | linkedin     | ID: abc123
  Founder LinkedIn        | linkedin     | ID: def456
  Company Twitter         | twitter      | ID: ghi789
```

### Step 5: Fill in accounts.yaml

```yaml
workspace_id: "your_workspace_id_here"

folders:
  linkedin:
    company: "abc123"
    founder-1: "def456"
    founder-2: "CONNECT_IN_PUBLER"   # not connected yet

  twitter:
    company: "ghi789"
    founder-1: "CONNECT_IN_PUBLER"
```

Leave `"CONNECT_IN_PUBLER"` for accounts not yet connected.

### Step 6: Configure Environment

```bash
cp .env.example .env
```

Edit `.env`:
```
PUBLER_API_KEY=your_publer_api_key
PUBLER_WORKSPACE_ID=your_workspace_id
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...   # optional
```

### Step 7: Test

```bash
source .env
./social status    # should show empty queues
./social accounts  # should list connected accounts
```

---

## Daily Workflow

```bash
./social pull          # Pull latest from GitHub
./social status        # See what's queued
./social validate      # Check post formatting
./social preview       # Dry run — see what will post and when
./social schedule      # Push posts to Publer (for real)
./social push          # Commit and push changes to GitHub
```

---

## Processing a Content Batch

### Content Creator Side
1. Create a folder: `march-batch-2026/`
2. Inside it, add `posts.csv` and a `media/` folder with image/video files
3. Upload the whole folder to `incoming/` in this repo
4. Notify the social media manager

### CSV Format

```csv
date,platform,account,title,type,text,media_file,notes,creator,link_url,alt_text
2026-03-01,linkedin,founder-1,My Post,photo,"Post text here

#Hashtags",chart.png,Notes for manager,founder-1,,Alt text for image
2026-03-02,linkedin,company,Text Post,status,"Text only post",,,,
2026-03-05,twitter,founder-1,Thread,thread,"Tweet 1
---
Tweet 2
---
Tweet 3",,Manual thread,,
```

### Manager Side

```bash
./social pull
./social process incoming/march-batch-2026
./social validate
./social preview
./social schedule
./social push
./social notify-queue   # send summary to Slack
```

---

## Valid Account Slugs

| Slug | Represents |
|------|-----------|
| `company` | Company social account |
| `founder-1` | First founder |
| `founder-2` | Second founder |
| `member-1` | Team member 1 |
| `member-2` | Team member 2 |

Add more by: (1) connecting in Publer, (2) adding to `accounts.yaml`, (3) creating `queue/{platform}/new-slug/` and `scheduled/{platform}/new-slug/` folders.

---

## Post Types Reference

| `type` | Description | `media_file` needed? |
|--------|-------------|---------------------|
| `status` | Text-only | No |
| `photo` | Single image | Yes — 1 image |
| `video` | Video | Yes — 1 video |
| `carousel` | Multiple images | Yes — pipe-separated: `img1.jpg\|img2.jpg` |
| `pdf` | PDF carousel (LinkedIn) | Yes — 1 PDF |
| `poll` | Poll question | No |
| `link` | Link preview card | No (use `link_url` column) |
| `thread` | Twitter/X thread | No — separate tweets with `---` |

---

## Key Learnings & Gotchas

### Publer API
- Base URL: `https://app.publer.com/api/v1/`
- Auth: `Authorization: Bearer-API YOUR_KEY` (not standard Bearer)
- Workspace ID header: `Publer-Workspace-ID: YOUR_WORKSPACE_ID` — required on most endpoints
- Account IDs must be fetched AFTER connecting accounts in Publer dashboard
- Free Publer tier has limits — check their pricing for team/automation use

### The `social` CLI
- The script detects its own location using `$(dirname "$(readlink -f "$0")")` — fully portable
- Always `source .env` before running, OR keep `.env` in the repo root (the script loads it automatically)
- The `pull` command also runs `incoming_alert.py` — shows if new batches are waiting
- `preview` never calls Publer API — safe to run anytime

### Queue Folder Structure
Posts in `queue/` are organized as:
```
queue/
  linkedin/
    company/
      2026-03-01_my-post-title/
        post.yaml         ← the post definition
        media/            ← any media files
```
After scheduling, the folder moves to `scheduled/` with the same structure.

### accounts.yaml vs .env
- `accounts.yaml`: maps human-readable slugs → Publer account IDs (commit to git)
- `.env`: API keys and secrets (never commit — in .gitignore)
- `PUBLER_WORKSPACE_ID` must be in BOTH (accounts.yaml for reference, .env for the CLI)

### Content Guidelines That Matter
- LinkedIn personal posts get **5–6x more reach** than company page posts
- Carousels/PDFs are highest engagement on LinkedIn (45% engagement rate)
- Post text in CSV: use actual newlines in the CSV cell, not `\n` — the scripts handle multi-line cells
- Hashtags: 3–5 max, at end of post after a blank line. More than 10 hurts reach.
- Schedule LinkedIn posts Tue–Thu 8am–12pm for best results

### Common Errors

| Error | Fix |
|-------|-----|
| `Account not found in accounts.yaml` | Check slug spelling; update accounts.yaml with Publer ID |
| `401 Unauthorized` from Publer | Check PUBLER_API_KEY in .env; key may have expired |
| `Post failed validation` | Run `./social validate` to see which field is wrong |
| `Workspace ID missing` | Set PUBLER_WORKSPACE_ID in .env |
| `CSV parse error` | Check for unescaped quotes in text column — wrap entire cell in double quotes |

---

## When Replicating on a New Machine

1. Clone the repo
2. `pip install -e .`
3. Copy `.env.example` → `.env` and fill in your keys
4. Connect your social accounts in Publer
5. Run `./social accounts` → copy IDs into `accounts.yaml`
6. Test with `./social status` and `./social validate`
7. Start processing batches

**Key difference from original setup:** `accounts.yaml` will have different Publer account IDs because they're specific to your Publer workspace. Everything else (folder structure, scripts, CLI) works identically.
