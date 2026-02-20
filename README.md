# Social Content Scheduler

Multi-platform social media scheduling system. Content creators submit posts via CSV, a manager reviews and schedules them via Publer using a simple CLI.

**Platforms supported:** LinkedIn, Twitter/X, Instagram, Facebook, YouTube, TikTok

---

## How It Works

```
incoming/ (CSV batch upload) → social process → queue/ → social schedule → Publer → Live
```

---

## For Content Creators: Submitting Content

### 3-Step Process

**Step 1: Create a batch folder**

Name it something like `march-batch-2026` and put inside:
- `posts.csv` — your content spreadsheet
- `media/` — all images/videos referenced in the CSV

**Step 2: Fill out the spreadsheet**

| date | platform | account | title | type | text | media_file | notes |
|------|----------|---------|-------|------|------|------------|-------|
| 2026-02-17 | linkedin | founder-1 | Product Insight | photo | Our take on SaaS pricing... | chart.png | Pair with blog |
| 2026-02-19 | linkedin | company | Milestone | status | Hit 1000 customers! | | Celebrate |

Export as CSV, save as `posts.csv`.

**Step 3: Upload to GitHub**

- Navigate to the `incoming/` folder in this repo
- Click "Add file" → "Upload files"
- Drag your whole batch folder into the upload area
- Commit and notify the social media manager

---

## CSV Column Reference

| Column | Required | Description | Example |
|--------|----------|-------------|---------|
| `date` | Yes | Post date (YYYY-MM-DD) | `2026-02-17` |
| `platform` | Yes | `linkedin`, `twitter`, `instagram`, `facebook`, `youtube`, `tiktok` | `linkedin` |
| `account` | Yes | `company`, `founder-1`, `founder-2`, `member-1`, `member-2` | `founder-1` |
| `title` | Yes | Internal name (not public) | `Q1 Pricing Insight` |
| `type` | Yes | `status`, `photo`, `video`, `carousel`, `pdf`, `poll`, `link`, `thread` | `photo` |
| `text` | Yes | Post copy | `We pay $2.1M for software...` |
| `media_file` | No | Filename from `media/` folder | `pricing-chart.png` |
| `notes` | No | Notes for the manager | `Pair with blog post` |
| `creator` | No | Submitter name | `founder-1` |
| `link_url` | No | URL for link-type posts | `https://example.com/blog` |
| `alt_text` | No | Image description for accessibility | `Chart showing pricing tiers` |

### Valid Platform & Account Combinations

| Platform | Valid Accounts |
|----------|---------------|
| `linkedin` | `company`, `founder-1`, `founder-2`, `member-1`, `member-2` |
| `twitter` | `company`, `founder-1` |
| `instagram` | `company` |
| `facebook` | `company` |
| `youtube` | `company` |
| `tiktok` | `company` |

**Note:** Account names are case-insensitive. See `accounts.yaml` for Publer account ID mapping.

**Download example:** `templates/csv-example.csv`

---

## Content Writing Guidelines

### Use Proper Spacing

#### Good (readable):
```
We pay $2.1 million for software annually.

The number that surprised everyone? $700,000 extra just for automation.

This feature has existed since 2011. It costs vendors almost nothing to offer.
But they charge 3x for it. Because they can.

#SaaS #ITAdmin #Pricing
```

#### Bad (cramped):
```
We pay $2.1 million for software annually. The number that surprised everyone? $700,000 extra just for automation. This feature has existed since 2011. #SaaS #ITAdmin
```

### Spacing Rules

1. One blank line between paragraphs
2. Short paragraphs — 1–3 sentences max
3. Hashtags at the end, after a blank line

### Character Limits by Platform

| Platform | Max | Recommended |
|----------|-----|-------------|
| LinkedIn (personal) | 3,000 | 800–1,200 |
| LinkedIn (company) | 700 | 400–600 |
| Twitter/X | 280 | 200–250 |
| Instagram | 2,200 | 125–150 |
| Facebook | 63,206 | 40–80 |
| TikTok | 4,000 | 150–300 |
| YouTube | 5,000 | 200–300 |

### Content Types

| `type` | Description | Requires media? |
|--------|-------------|-----------------|
| `status` | Text-only | No |
| `photo` | Single image | Yes — 1 image |
| `video` | Video post | Yes — 1 video |
| `carousel` | Swipeable images | Yes — 2–10 images |
| `pdf` | PDF carousel (LinkedIn) | Yes — 1 PDF |
| `poll` | Poll | No |
| `link` | Link preview card | No |
| `thread` | Twitter thread | No |

### Hashtag Guidelines

Less is more — hashtags now act as SEO keywords, not discovery tools.

| Platform | Count | Example |
|----------|-------|---------|
| LinkedIn | 3–5 | `#SaaS #ITAdmin #Automation` |
| Twitter/X | 1–2 | `#SaaS #Tech` |
| Instagram | 3–5 | `#Tech #SaaS #ITAdmin` |
| TikTok | 3–5 | Mix trending + niche |
| Facebook | 0–2 | Minimal impact |

---

## Media Specs

### Images

| Platform | Size | Format | Max Size |
|----------|------|--------|----------|
| LinkedIn | 1200×1200 or 1200×628 | JPG, PNG | 5 MB |
| Twitter/X | 1600×900 or 1080×1080 | JPG, PNG | 5 MB |
| Instagram (feed) | 1080×1350 | JPG, PNG | 8 MB |
| Facebook | 1080×1350 | JPG, PNG | 30 MB |

### Videos

| Platform | Resolution | Max Duration | Max Size |
|----------|-----------|-------------|----------|
| LinkedIn | 1920×1080 | 10 min | 4 GB |
| Twitter/X | 1920×1080 | 2:20 | 512 MB |
| Instagram Reels | 1080×1920 | 90 sec | 4 GB |
| TikTok | 1080×1920 | 10 min | 4 GB |
| YouTube Shorts | 1080×1920 | 60 sec | — |

### Carousels

Use pipe `|` to separate multiple files:

```csv
media_file,alt_text
"slide-01.png|slide-02.png|slide-03.png","Slide 1|Slide 2|Slide 3"
```

---

## Best Posting Times (UTC)

| Platform | Best Days | Best Times |
|----------|----------|------------|
| LinkedIn | Tue, Wed, Thu | 13–15:00, 17:00 |
| Twitter/X | Tue–Fri | 15–18:00 |
| Instagram | Tue, Wed, Thu | 16–19:00 |
| TikTok | Mon–Thu | 22–02:00 |
| YouTube | Tue–Fri | 17–20:00 |

---

## For the Social Media Manager

### Setup

```bash
pip install -e .
cp accounts.yaml.example accounts.yaml  # fill in Publer account IDs
export PUBLER_API_KEY=your_key
export SLACK_WEBHOOK_URL=your_webhook  # optional
```

### Daily Workflow

```bash
./social pull          # Pull latest from GitHub
./social status        # See what's queued
./social validate      # Check formatting
./social preview       # Dry run — see what will be scheduled
./social schedule      # Schedule all posts in Publer
./social push          # Push changes back to GitHub
```

### Processing a Batch Submission

```bash
./social pull
./social process incoming/march-batch-2026
./social validate
./social push
./social notify-queue  # Notify team
```

### Other Commands

```bash
./social accounts              # List connected Publer accounts
./social check-live            # Check for published posts
./social notify-queue          # Send queue summary to Slack
./social incoming-alert        # Alert on new incoming/ batches
./social schedule <path>       # Schedule one specific post
```

---

## Repository Structure

```
social-content-scheduler/
├── incoming/          # Drop batch folders here
├── processed/         # Auto-archived after processing
├── queue/             # Posts waiting to be scheduled
│   ├── linkedin/
│   │   ├── company/
│   │   ├── founder-1/
│   │   ├── founder-2/
│   │   ├── member-1/
│   │   └── member-2/
│   ├── twitter/
│   ├── instagram/
│   ├── facebook/
│   ├── youtube/
│   └── tiktok/
├── scheduled/         # Posts scheduled in Publer
├── templates/
│   └── csv-example.csv
├── scripts/
│   ├── schedule.py
│   ├── process_batch.py
│   ├── check_live.py
│   └── notify_queue.py
├── accounts.yaml      # Publer account ID mapping
└── social             # Main CLI tool
```

---

## Tips for Content Creators

1. **Batch your content** — Submit 2–4 weeks at a time
2. **Blank lines between paragraphs** — Critical for readability
3. **Write strong hooks** — First sentence determines engagement
4. **Name files clearly** — `pricing-chart.png` not `IMG_1234.png`
5. **Check character limits** — LinkedIn personal = 3,000, company = 700
6. **Use carousels on LinkedIn** — Highest engagement format
7. **Keep hashtags to 3–5** — No generic ones
8. **Founder posts get 5–6x more reach** than company pages
9. **Reply to every comment** — Boosts reach 20–30%
10. **Consistency beats frequency** — 20+ weeks consistent = 450% more engagement
