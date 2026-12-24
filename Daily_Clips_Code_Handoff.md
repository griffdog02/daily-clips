# Daily Clips App — Implementation Handoff for Code

> **Note (Dec 24, 2026):** The collect-and-review plan replaces the AI, summary, theme, Word, and email sections of this handoff. This app now collects, reviews, and exports `Daily Clips Handoff - YYYY-MM-DD.json`.

**Prepared for:** Copilot Code / coding agent  
**Project owner:** Jordan Griffith  
**Prepared:** December 1, 2026  
**Delivery model:** Develop and test on the owner’s Windows machine, then deploy to a dedicated off-domain Windows 11 machine

## 1. Mission

Build a small, self-contained web application that turns the PR team’s weekday Daily Clips process into a review-and-approve workflow.

The app must:

1. Discover new Seahawks coverage from a consolidated RSS.app feed.
2. Retrieve and clean full article text from approved sources.
3. Exclude non-qualifying media and previously processed items.
4. identify likely syndicated duplicates while preserving independent reporting.
5. Support AI-generated per-article summaries and edition-level themes.
6. Let PR review, edit, include/exclude, and override duplicate decisions.
7. Generate the formatted Daily Clips Word document and Constant Contact content.
8. Run locally with no dependency on the Seahawks domain, on-prem systems, Microsoft 365, Entra ID, Graph, SharePoint, or OneDrive.

This is not an email-sending system. PR will continue to paste prepared content into Constant Contact and send it manually.

## 2. Product principles

- **Simple over sophisticated:** a few server-rendered pages are preferred over a large SPA.
- **Human review is mandatory:** automation proposes; PR decides.
- **Deterministic where possible:** scheduling, article counts, URL tracking, Word layout, validation, and file generation must be code—not AI decisions.
- **AI is replaceable:** manual, OpenAI, and Azure OpenAI modes must use the same internal contract.
- **Failures are explicit:** “source failed” must never appear as “no articles found.”
- **No silent data loss:** duplicate candidates and exclusions remain reviewable.
- **Portable deployment:** one repository, one SQLite database, one configuration directory, and repeatable PowerShell install/start scripts.

## 3. V1 constraints and non-goals

### Constraints

- Target OS: Windows 11.
- Runtime: Python 3.12 or a compatible organization-approved version.
- App framework: FastAPI + Jinja2/server-rendered HTML + minimal JavaScript.
- Browser retrieval: Playwright using a persistent Microsoft Edge profile.
- Database: SQLite.
- Scheduling: Windows Task Scheduler.
- Discovery: one consolidated RSS.app bundle, with source metadata mapped in local configuration.
- Normal day: 10–20 articles; design and test for 50.
- Production machine is off-domain but has controlled outbound internet access.

### Non-goals for V1

- No automatic Constant Contact sending.
- No M365 or Graph integration.
- No Entra SSO.
- No cloud database or container platform.
- No local LLM.
- No automation of MFA, CAPTCHA, or paywall bypass.
- No broad admin portal; source settings may initially be configuration-driven.
- No attempt to reproduce website styling, images, video, or galleries.

## 4. Daily user flow

1. At the configured weekday time—default 6:00 AM Pacific—the scheduled runner creates or resumes the day’s edition.
2. It imports feed items since the previous successful run. Monday therefore includes items published since Friday’s successful run.
3. It filters items, retrieves article text, cleans it, and flags extraction/authentication issues.
4. It identifies likely duplicate groups and selects a proposed original.
5. It prepares AI content:
   - In manual mode, PR exports/copies a prompt package and imports validated JSON.
   - In API mode, the configured provider generates the same JSON automatically.
6. PR opens the app, reviews source failures, articles, duplicate groups, cleaned text, summaries, and themes.
7. PR changes inclusion decisions or edits content as needed.
8. PR selects **Generate Daily Clips**.
9. The app generates:
   - `Daily Clips - YYYY-MM-DD.docx`
   - `Daily Clips - YYYY-MM-DD.html`
   - `Daily Clips - YYYY-MM-DD.txt`
   - `Processing Report - YYYY-MM-DD.txt`
10. PR downloads the Word file, copies the rendered HTML or text into Constant Contact, and marks the edition complete.

## 5. Recommended architecture

```text
RSS.app bundle ───────────────┐
Approved news sites ──────────┼─> FastAPI application on Windows
Persistent Edge profile ──────┘        │
                                       ├─ Feed/import service
                                       ├─ Playwright extraction service
                                       ├─ Cleanup/filter service
                                       ├─ Duplicate service
                                       ├─ AI provider interface
                                       ├─ Review UI
                                       ├─ DOCX/HTML/TXT generator
                                       └─ SQLite + local files
```

### Suggested libraries

- `fastapi`, `uvicorn`, `jinja2`, `python-multipart`
- `sqlalchemy`, `alembic`
- `pydantic`, `pydantic-settings`
- `httpx`, `feedparser`
- `playwright`
- `beautifulsoup4` and a main-text extractor such as `trafilatura`; use source adapters when generic extraction is insufficient
- `rapidfuzz` for title similarity; use normalized text/shingling or an equivalent deterministic body-similarity method
- `python-docx` plus targeted Open XML helpers where its high-level API does not expose section columns reliably
- `openai` only behind provider adapters
- `keyring` or a Windows Credential Manager wrapper for production secrets
- `pytest`, `pytest-asyncio`, `respx`, and Playwright test tooling

Do not add React unless the server-rendered approach proves inadequate.

## 6. Proposed repository

```text
daily-clips/
├── app/
│   ├── main.py
│   ├── settings.py
│   ├── db.py
│   ├── models/
│   │   ├── edition.py
│   │   ├── source.py
│   │   ├── article.py
│   │   ├── duplicate.py
│   │   └── artifact.py
│   ├── routes/
│   │   ├── dashboard.py
│   │   ├── review.py
│   │   ├── articles.py
│   │   ├── ai.py
│   │   └── outputs.py
│   ├── services/
│   │   ├── feeds.py
│   │   ├── retrieval.py
│   │   ├── extractors.py
│   │   ├── cleanup.py
│   │   ├── relevance.py
│   │   ├── dedupe.py
│   │   ├── ai/
│   │   │   ├── base.py
│   │   │   ├── manual.py
│   │   │   ├── openai_provider.py
│   │   │   ├── azure_openai_provider.py
│   │   │   └── validation.py
│   │   ├── documents.py
│   │   ├── constant_contact.py
│   │   └── retention.py
│   ├── jobs/
│   │   ├── run_edition.py
│   │   └── cleanup_old_data.py
│   ├── templates/
│   └── static/
├── prompts/
│   ├── article_summary_v1.txt
│   └── edition_themes_v1.txt
├── config/
│   ├── config.example.yaml
│   └── sources.example.yaml
├── scripts/
│   ├── install.ps1
│   ├── start.ps1
│   ├── run-scheduled.ps1
│   ├── backup.ps1
│   └── restore.ps1
├── tests/
│   ├── fixtures/
│   ├── unit/
│   ├── integration/
│   └── document/
├── migrations/
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

## 7. Local directory layout

Production defaults:

```text
C:\DailyClips\
├── App\
├── Config\
├── Data\dailyclips.db
├── Output\YYYY-MM-DD\
├── Logs\
├── Templates\
└── BrowserProfile\
```

All paths must be configurable so local development can use a repository-local `.runtime` directory.

Never commit `.env`, credentials, database files, browser profiles, logs, generated documents, copyrighted article bodies, or production configuration.

## 8. Core data model

A lightweight relational model is sufficient.

### `sources`

- `id`
- `name`
- `feed_name` or feed match rule
- `canonical_domains`
- `active`
- `priority`
- `requires_auth`
- `republisher_hint`
- `excluded_title_patterns`
- `last_checked_at`
- `last_success_at`
- `last_error`

### `editions`

- `id`
- `run_date`
- `coverage_start`
- `coverage_end`
- `status`: `created`, `collecting`, `needs_attention`, `ready_for_ai`, `ready_for_review`, `generated`, `complete`, `failed`
- `started_at`, `completed_at`
- aggregate counts
- `reviewed_by` as optional free text/local user identifier

### `articles`

- `id`, `edition_id`, `source_id`
- feed URL, resolved URL, canonical URL
- title, subtitle, author, outlet, published timestamp, discovered timestamp
- cleaned body text and body hash
- retrieval status, extraction status, AI status
- `included` and `exclusion_reason`
- warnings JSON
- article-level summary bullets
- reviewer edits and timestamps

### `duplicate_links`

- article ID
- proposed original article ID
- title score, opening-paragraph score, body score
- reason codes such as `same_canonical`, `ap_attribution`, `high_body_similarity`
- reviewer override and notes

### `edition_themes`

- edition ID
- ordered theme title
- up to two bullets
- reviewed flag

### `artifacts`

- edition ID
- type: `docx`, `html`, `txt`, `report`, `ai_prompt`, `ai_response`
- local path, checksum, created timestamp, generator version

Store full article bodies only as long as needed for regeneration. Default retention: 30 days. Preserve URLs, metadata, summaries, hashes, and duplicate history after body deletion.

## 9. Configuration

Use YAML for non-secret operational configuration and environment/Credential Manager for secrets.

Example:

```yaml
app:
  timezone: America/Los_Angeles
  bind_host: 127.0.0.1
  bind_port: 8501
  data_dir: C:/DailyClips/Data
  output_dir: C:/DailyClips/Output
  browser_profile_dir: C:/DailyClips/BrowserProfile

schedule:
  weekdays_only: true
  run_time: "06:00"

processing:
  max_articles_per_run: 75
  summary_bullets_per_article: 2
  max_themes: 5
  max_bullets_per_theme: 2
  suspicious_short_body_words: 250
  duplicate_body_review_threshold: 0.85
  article_body_retention_days: 30
  log_retention_days: 90

ai:
  mode: manual # manual | openai | azure_openai
  prompt_version: v1
  request_timeout_seconds: 120

rss:
  bundle_url: ""
```

The sample Word document uses five bullets per article, while the intended automated workflow has been described as two. Keep this configurable and default to two until PR confirms otherwise.

## 10. Approved source configuration

Support the following approved source set. Do not hard-code behavior into route handlers; represent it in configuration and extraction adapters.

1. Seattle Times — `https://www.seattletimes.com/sports/seahawks/`
2. The Athletic — `https://www.nytimes.com/athletic/nfl/team/seahawks/`
3. Seattle Sports Station — `https://sports.mynorthwest.com/nfl/seattle-seahawks`
4. Seahawks.com — `https://www.seahawks.com/`
5. AP News NFL — `https://apnews.com/hub/nfl`
6. ESPN — `https://www.espn.com/nfl/team/_/name/sea/seattle-seahawks`
7. NBC Sports — `https://www.nbcsports.com/nfl/seattle-seahawks`
8. USA Today — `https://www.usatoday.com/sports/nfl/seattle-seahawks`
9. Seahawks Wire — `https://seahawkswire.usatoday.com/`
10. CBS Sports — `https://www.cbssports.com/nfl/teams/SEA/seattle-seahawks/`
11. Fox Sports — `https://foxsports.com/nfl/seattle-seahawks-team`
12. Hawk Blogger — `https://www.hawkblogger.com/`
13. KOMO 4 — `https://komonews.com/sports/seahawks`
14. FOX 13 Seattle — `https://www.fox13seattle.com/tag/nfl/seahawks`
15. KING 5 — `https://www.king5.com/seahawks`
16. Emerald City Spectrum — `https://www.emeraldcityspectrum.com/seattle-seahawks`
17. KJR / The Gregg Bell Show — `https://933kjr.iheart.com/featured/the-gregg-bell-show/`

Seattle Sports Station, USA Today, and KING 5 should carry a republisher hint because they may repost AP content. That hint is a duplicate signal, not an automatic exclusion.

Seahawks.com source configuration must include case-insensitive title exclusions for `Mailbag` and `Round Up`.

## 11. Collection and extraction pipeline

Implement the run as resumable stages. Persist stage outcomes so a failed item can be retried without restarting the edition.

1. Determine coverage start from the last successful edition; use configured run time only for the first run.
2. Fetch and parse RSS.app feed.
3. Normalize source, title, URL, timestamps, and author where available.
4. Reject unapproved sources and exact previously processed canonical URLs.
5. Apply obvious deterministic exclusions.
6. Retrieve the final page with Playwright and the persistent Edge profile.
7. Extract main article content; retain headline, subheadline, byline, publication date, dateline, paragraphs, meaningful subheads, quotes, lists, and statistics.
8. Remove navigation, ads, newsletter prompts, subscription marketing, recommendations, social controls, comments, galleries, video-player text, cookie notices, footers, and unrelated captions.
9. Validate extraction and add warnings.
10. Compute normalized text hashes and duplicate features.
11. Run relevance/summary processing through the selected AI mode or queue the article for manual AI.
12. Mark the edition ready for review only when every item has either succeeded or has an explicit recoverable failure.

### Extraction warnings

Flag at least:

- body under approximately 250 words unless the item is known to be a short report
- login/subscription page detected
- title mismatch between feed and page
- no byline or date when expected
- newsletter/subscription text remains
- body appears truncated
- browser timeout, HTTP error, or anti-automation challenge

Provide **Open login page on Daily Clips workstation** for expired sessions. Do not store or automate passwords unless a publisher-supported flow requires it. Never automate MFA or CAPTCHA.

## 12. Inclusion rules

Include substantive reporting, commentary, or analysis about:

- the Seattle Seahawks organization
- current players or coaches
- games, opponents, injuries, transactions, roster moves, preparation, or business developments
- league-wide stories where Seattle is a meaningful part of the article

Exclude:

- passing mentions
- Seahawks.com `Mailbag` or `Round Up`
- video-only items
- podcasts
- galleries
- live streams
- social posts
- unapproved outlets
- previously processed articles
- confirmed syndicated duplicates

Keep exclusions visible in the edition with a reason and allow a reviewer to override them.

## 13. Duplicate logic

Use a layered, explainable approach:

1. Exact canonical URL or redirect-equivalent URL.
2. Same byline/attribution, especially Associated Press.
3. Normalized headline similarity.
4. Opening-paragraph similarity.
5. Whole-body similarity.

Proposed priority:

1. Original publisher.
2. AP News for AP-authored content.
3. One approved repost if the original is unavailable.
4. Keep a repost separately when it contains meaningful original local reporting.

An approximately 0.85 body-similarity score is a starting review threshold, not a permanent fact. Tune it with pilot data.

Do not collapse independent stories simply because they discuss the same event. The UI should show each duplicate group, proposed original, scores/reason, and reviewer controls.

## 14. AI provider contract

Define a provider interface with equivalent behavior for:

- `ManualAIProvider`
- `OpenAIProvider`
- `AzureOpenAIProvider`

### Stage A — per article

Input:

- stable article ID
- title, outlet, author, published date
- cleaned body text

Output:

- relevance decision and reason
- exactly the configured number of concise summary bullets
- zero or more candidate impactful excerpts

### Stage B — per edition

Input only the included article titles, outlets, article summary bullets, and brief verified excerpt candidates. Do not send all full article bodies again.

Output:

- up to five primary themes
- up to two bullets per theme
- selected excerpt references

### Manual mode

Buttons/actions:

- **Copy AI Prompt**
- **Download AI Package**
- **Open ChatGPT**
- **Open Copilot**
- **Paste/Import AI Response**

The package must include instructions, stable article IDs, required schema, and cleaned text. The importer must reject malformed responses and report errors by article.

Minimum response shape:

```json
{
  "articleSummaries": [
    {
      "articleId": 1047,
      "relevant": true,
      "reason": "Substantive Seahawks reporting",
      "bullets": [
        "First concise key point.",
        "Second concise key point."
      ],
      "excerptCandidates": ["Exact quote from the body"]
    }
  ],
  "primaryThemes": [
    {
      "theme": "Quarterback decision",
      "bullets": [
        "First cross-article point.",
        "Second cross-article point."
      ]
    }
  ]
}
```

Validate:

- no unknown or duplicate article IDs
- every required included article is present
- exact configured bullet count
- theme and bullet limits
- every excerpt exists verbatim in the stored body
- field lengths and types

### API modes

- Read keys/endpoints from protected settings, never YAML committed to the repository.
- Use structured JSON output with the same schema as manual mode.
- Retry only safe transient failures with bounded exponential backoff.
- Record provider, model/deployment, prompt version, latency, token usage when returned, and error category.
- Never log API keys or full prompts containing article bodies in ordinary application logs.

## 15. UI scope

### Dashboard `/`

- today’s edition and status
- sources checked/failed
- articles found/included/excluded
- duplicate candidates
- warnings
- run/retry controls
- link to review

### Review `/review/{edition_id}`

- edition themes editor
- included and excluded article lists
- filters by source/status/warning
- duplicate groups
- per-article include toggle and summary editor
- save changes immediately or with an explicit reliable Save action

### Article `/article/{article_id}`

- original link
- metadata
- cleaned body text
- extraction warnings
- summary bullets
- duplicate relationship and scores
- retry retrieval/extraction

### AI `/edition/{edition_id}/ai`

- provider mode/status
- generate/export prompt package
- import response and show validation errors
- regenerate selected articles only

### Outputs `/edition/{edition_id}/outputs`

- generate/regenerate
- download DOCX
- copy rendered HTML to clipboard
- download HTML/TXT/report
- mark complete

Use accessible controls, visible status text, and server-side validation. The app should remain usable even if JavaScript clipboard access is unavailable.

## 16. Output requirements

### Word document

The supplied sample establishes the basic structure:

1. A one-column `CLIPS SUMMARY – <date>` section.
2. Every included article listed with title, byline/outlet, and summary bullets.
3. Full articles after the summary.
4. Each article starts on a new page in a new two-column section.
5. Each article includes outlet/date, title, byline, and cleaned body.
6. Text fills the left column before the right column.
7. Meaningful article subheads, quotes, lists, and statistics are preserved.

Default to two bullets per article, but honor `summary_bullets_per_article` because the sample uses five.

Implement column settings with a next-page section break per article. Use Open XML helpers if necessary. Do not rely on Word being installed.

Programmatic validation must verify:

- every included article appears exactly once in the summary and once in full text
- no excluded article appears
- article order is consistent in both sections
- summary bullet counts are correct
- every full article begins in a two-column section on a new page
- required metadata is present
- output can be opened by a DOCX parser without corruption

Keep a document fixture test and, during development, visually compare a generated sample against `120126.docx`.

### Constant Contact HTML

Generate visually plain semantic HTML with:

- date/title
- primary themes and bullets
- optional impactful excerpts
- articles grouped by outlet
- linked article titles

Provide a copy-to-clipboard action using rich HTML when supported. Never add tracking or send email.

### Text fallback

Same logical content, but place each URL on its own line after the title.

### Processing report

Include:

- coverage window and duration
- sources checked, failed, and returned no items
- discovered/included/excluded counts
- every exclusion reason
- duplicate groups and kept originals
- extraction/authentication warnings
- AI validation/provider errors
- generated artifact names and checksums

## 17. Scheduling, idempotency, and recovery

Provide CLI entry points such as:

```powershell
python -m app.jobs.run_edition --scheduled
python -m app.jobs.run_edition --date 2026-12-01 --resume
python -m app.jobs.cleanup_old_data
```

Requirements:

- Use an application lock to prevent overlapping runs.
- A rerun of the same edition must update/resume, not duplicate.
- Advance the “previous successful run” watermark only after a successful collection stage.
- Preserve partial results after failure.
- Support retrying one source or article.
- Log structured events with run/edition/article IDs.
- Configure Task Scheduler through a documented PowerShell script.

## 18. Security and deployment

### Development

- Bind to `127.0.0.1` by default.
- Use fixture content before live sources.
- Keep the production browser profile and secrets off the developer account/repository.

### Dedicated machine

- Use a dedicated least-privilege local Windows account.
- Patch Windows, Python, Edge, and dependencies.
- Encrypt the disk and protect backups according to organizational policy.
- Restrict inbound access to the PR subnet/application port and IT administration path.
- If accessed over the network, place HTTPS/reverse proxy in front of Uvicorn; do not expose a development server broadly.
- Allow outbound HTTPS only to approved news sites, RSS.app, the configured AI endpoint, OS/browser update services, and approved package/update endpoints.
- Store API secrets in Windows Credential Manager or protected environment variables.
- Do not log article bodies unnecessarily.
- Provide health/status endpoints without exposing secrets or copyrighted content.

### Transfer process

1. Tag a tested release.
2. Export a dependency lock/wheel bundle as needed.
3. Copy the release to `C:\DailyClips\App`.
4. Run `install.ps1` under the dedicated service account.
5. Apply production configuration and secrets.
6. Initialize/migrate SQLite.
7. Log into restricted publishers interactively in the persistent Edge profile.
8. Run fixture smoke tests, then one live attended run.
9. Configure startup and scheduled jobs.
10. Test reboot, backup, restore, rollback, network access, and downloads.

## 19. Test plan and acceptance criteria

### Unit tests

- URL/title normalization
- source mapping
- title/media exclusions
- cleanup rules
- body-length/login-page warnings
- duplicate scoring and priority
- AI response validation
- retention logic
- output naming

### Integration tests

- RSS fixture to persisted edition
- Playwright fixture pages to cleaned bodies
- manual prompt export/import
- API providers with mocked HTTP responses
- review edits to regenerated artifacts
- interrupted run and resume
- duplicate rerun/idempotency

### Document tests

- DOCX opens and has expected sections
- summary/article counts match approved records
- new-page/two-column article sections
- two- and five-bullet configurations
- 1-, 20-, and 50-article editions
- long article and article with subheads/lists/quotes

### Pilot acceptance

- Five consecutive weekday runs succeed, including Monday coverage.
- A synthetic 50-article run completes without corruption or lost state.
- All failures are visible and recoverable.
- PR can finish without command-line or file-system access.
- No API is required in manual AI mode.
- The app can be installed on a clean Windows machine using the documented scripts.

## 20. Recommended build sequence

### Milestone 1 — Fixture-driven vertical slice

Create the repository, settings, database, one dashboard/review page, manual AI import/export, and basic output generators. Use only fixtures.

### Milestone 2 — Live collection

Add RSS.app import, Playwright persistent-profile retrieval, cleanup, warnings, and source adapters.

### Milestone 3 — Dedupe and review

Add duplicate scoring/groups, override controls, polished review workflow, and source-health reporting.

### Milestone 4 — Production outputs

Match the sample Word structure; finish HTML/TXT/report generation and automated document validation.

### Milestone 5 — API providers

Add OpenAI and Azure OpenAI adapters without changing the manual workflow or core schema.

### Milestone 6 — Windows deployment

Add install, start, schedule, backup, restore, retention, health checks, and release/rollback documentation.

Do not begin by writing 17 brittle scrapers. First prove the end-to-end fixture flow and the Word layout, then add live sources incrementally.

## 21. First prompt to give Code

Copy the following into the coding agent:

> Build Milestone 1 of the Daily Clips app described in this handoff. Use Python 3.12, FastAPI, Jinja2, minimal JavaScript, SQLAlchemy/Alembic, SQLite, Pydantic settings, python-docx, and pytest. Do not add React, cloud services, M365 integration, or live scraping yet. Create a fixture-driven vertical slice that imports a sample RSS file, creates an edition, stores two fixture articles, presents include/exclude and editable summary controls, exports a manual AI prompt package, imports and validates a JSON AI response, and generates DOCX/HTML/TXT/processing-report artifacts. The DOCX must have a one-column summary followed by one new-page two-column section per included article. Add PowerShell start/install scripts, `.env.example`, example YAML configuration, migrations, tests, and a README with exact Windows setup/run commands. Keep runtime data and secrets out of Git. At completion, report the file tree, commands run, tests passed, design decisions, and remaining Milestone 2 work.

After Milestone 1 passes, give Code one milestone at a time. Require tests and a working local demo before moving forward.

## 22. Open decisions for the owner

These are intentionally configuration or deployment decisions, not blockers for the scaffold:

1. Two vs. five summary bullets per article.
2. Final RSS.app bundle URL and feed field mapping.
3. Which publisher accounts/terms support unattended retrieval.
4. Manual-only pilot vs. OpenAI/Azure OpenAI API availability.
5. Local console/RDP use vs. PR workstation access over HTTPS.
6. Production hostname, certificate, port, and firewall scope.
7. Final retention and backup destination.
8. Who owns session renewal and morning exception handling.

Until those are resolved, build safe defaults, clear configuration, and visible failure states rather than assumptions.
