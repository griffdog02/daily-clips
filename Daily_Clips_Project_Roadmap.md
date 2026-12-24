# Daily Clips App — Project Roadmap

> **Note (Dec 24, 2026):** The collect-and-review plan replaces the AI, summary, theme, Word, and email sections of this roadmap. This app now collects, reviews, and exports a JSON handoff file.

**Owner:** Jordan Griffith  
**Prepared:** December 1, 2026  
**Target:** Develop and test locally, then transfer to a dedicated off-domain Windows machine

## Locked direction

- [x] Build one self-contained local web app, not a cloud service.
- [x] Use **Python + FastAPI + server-rendered HTML/minimal JavaScript**.
- [x] Use **RSS.app** as the discovery layer.
- [x] Use **Playwright with a persistent Microsoft Edge profile** for article retrieval.
- [x] Use **SQLite** for local state and history.
- [x] Keep Microsoft 365, Entra ID, SharePoint, OneDrive, Graph, and on-prem dependencies out of V1.
- [x] Support `manual`, `openai`, and `azure_openai` AI modes behind one provider interface.
- [x] Make manual AI handoff usable on day one; API approval is not a launch blocker.
- [x] Generate the Word document, Constant Contact HTML, plain-text fallback, and processing report locally.
- [x] Keep PR in control of inclusion, duplicate overrides, summary edits, and final generation.

## Decisions to close before the pilot

- [ ] Confirm the final consolidated RSS.app bundle URL.
- [ ] Confirm whether the summary should use **two bullets per article** or preserve the sample document’s five. Build the value as a setting; default to two.
- [ ] Confirm which subscription accounts may be used for Seattle Times, The Athletic, ESPN, and any other restricted sources.
- [ ] Confirm whether the dedicated machine will be reachable from PR workstations over HTTPS or used by RDP/local console.
- [ ] Confirm final AI path: approved OpenAI API project, Azure OpenAI resource, or manual mode for the pilot.
- [ ] Confirm retention: proposed defaults are article bodies for 30 days and logs for 90 days.
- [ ] Confirm the production run time. Start with **6:00 AM Pacific, Monday–Friday**; move to 6:30 AM only after timing tests show sufficient margin.

## Phase 1 — Prepare the local development environment

- [ ] Create a private repository named `daily-clips`.
- [ ] Add Python 3.12, a virtual environment, dependency locking, `.env.example`, and `config.example.yaml`.
- [ ] Add the sample `120126.docx` to a local, non-public test-fixture folder if licensing and content-handling rules permit.
- [ ] Add mock RSS and article HTML fixtures so development does not depend on live websites.
- [ ] Create separate development and production configuration files.
- [ ] Keep credentials, browser profiles, databases, logs, generated documents, and article bodies out of source control.

**Exit check:** The app starts locally, shows a health/status page, creates its SQLite database, and loads configuration without any live credentials.

## Phase 2 — Build the vertical slice first

- [ ] Import a fixture RSS feed.
- [ ] Create one edition and store discovered articles.
- [ ] Extract and clean one fixture article.
- [ ] Show the article in the review UI with include/exclude controls.
- [ ] Export a manual AI prompt package.
- [ ] Import and validate a sample AI JSON response.
- [ ] Generate a basic `.docx`, `.html`, `.txt`, and processing report.
- [ ] Add automated tests for the full fixture flow.

**Exit check:** One command produces a complete sample edition from fixtures without internet access.

## Phase 3 — Implement collection and article processing

- [ ] Track the coverage window from the previous successful run through the current run.
- [ ] Make scheduled runs idempotent; rerunning the same window must not create duplicate records.
- [ ] Add approved-source validation and outlet normalization.
- [ ] Exclude Seahawks.com titles containing `Mailbag` or `Round Up`.
- [ ] Exclude video-only items, podcasts, galleries, live streams, social posts, and passing mentions.
- [ ] Add Playwright/Edge persistent-profile retrieval.
- [ ] Build source-specific extraction adapters only where the generic extractor fails.
- [ ] Detect login pages, truncated bodies, suspiciously short articles, and title mismatches.
- [ ] Distinguish **source checked—no new items** from **source failed**.

**Exit check:** The app can process a controlled sample from every approved source and clearly reports failures.

## Phase 4 — Implement duplicate handling

- [ ] Normalize canonical URLs and headlines.
- [ ] Compare bylines/attributions, opening paragraphs, and body similarity.
- [ ] Prefer the original publisher; prefer AP News for AP-authored stories.
- [ ] Treat independent reporting about the same event as separate coverage.
- [ ] Group likely duplicates for human review and allow overrides.
- [ ] Start with an approximately 85% body-similarity review threshold, then tune with pilot data.

**Exit check:** Known AP reposts are grouped correctly without collapsing independent stories about the same topic.

## Phase 5 — Complete the AI workflow

- [ ] Implement one provider contract for article-level processing and edition-level themes.
- [ ] Manual mode: copy/download prompt, open ChatGPT/Copilot, paste/import JSON.
- [ ] Validate exactly the configured number of bullets for every included article.
- [ ] Validate no more than five themes and no more than two bullets per theme.
- [ ] Validate every excerpt verbatim against the cleaned article text.
- [ ] Add OpenAI and Azure OpenAI providers, but keep them disabled until configured.
- [ ] Log provider, prompt version, model/deployment, duration, token usage when available, and errors—never API keys.
- [ ] Process articles individually or in small batches; generate edition themes from summaries, not all full bodies in one large request.

**Exit check:** Switching `AI_MODE` changes only the provider, not the review or output workflow.

## Phase 6 — Finish PR review and outputs

- [ ] Dashboard: current edition status, counts, warnings, and source health.
- [ ] Review: include/exclude, duplicate groups, editable metadata, clean text, and editable summaries.
- [ ] Outputs: generate/regenerate, download Word, copy rich HTML, download text fallback, and mark complete.
- [ ] Match the sample Word structure: one-column summary first, then one article per new page in a two-column section.
- [ ] Validate that each approved article appears exactly once in the summary and once in the full-text section.
- [ ] Verify HTML paste behavior in Constant Contact; retain `.txt` as fallback.

**Exit check:** PR can complete the process without touching JSON, prompts, the file system, or the command line.

## Phase 7 — Pilot locally

- [ ] Run manually for at least five weekday editions.
- [ ] Include one weekend-to-Monday coverage window.
- [ ] Test a normal 10–20 article day and a synthetic 50-article day.
- [ ] Record run duration, extraction failures, duplicate mistakes, summary edits, and document defects.
- [ ] Validate subscription-session renewal and ensure MFA/CAPTCHA remains human-assisted.
- [ ] Review publisher terms and approved account use before unattended production.
- [ ] Obtain PR sign-off on the UI, two-vs-five bullet setting, output layout, and exceptions report.

**Exit check:** Five consecutive editions are produced successfully, with all known exceptions visible and recoverable.

## Phase 8 — Transfer to the dedicated machine

- [ ] Provision a patched Windows 11 machine and a dedicated least-privilege local service account.
- [ ] Install Python, Microsoft Edge, application dependencies, and browser binaries.
- [ ] Copy the tagged release—not the development working directory—to `C:\DailyClips\App`.
- [ ] Create `Data`, `Output`, `Logs`, `Config`, `Templates`, and `BrowserProfile` directories.
- [ ] Apply production configuration and secrets through Windows Credential Manager or protected environment variables.
- [ ] Sign into subscription sites interactively in the dedicated Edge profile.
- [ ] Restrict inbound firewall access to the PR subnet/application port and IT administration path.
- [ ] Allow only required outbound HTTPS destinations.
- [ ] Configure HTTPS/reverse proxy if PR will access the app over the network.
- [ ] Register app startup and a weekday 6:00 AM Windows Task Scheduler job.
- [ ] Configure nightly backups of the SQLite database, configuration, and templates.
- [ ] Test reboot recovery, scheduled execution, downloads, copy-to-clipboard, and session-expiration messaging.
- [ ] Document rollback to the previous tagged release and database backup.

**Exit check:** The dedicated machine completes a scheduled test run after reboot and PR can review/download outputs from its normal workflow.

## V1 definition of done

- [ ] All approved sources are configurable and source failures are visible.
- [ ] Collection is repeatable and idempotent.
- [ ] Duplicates are suggested, not silently destroyed; reviewers can override them.
- [ ] Manual AI mode works without API credentials.
- [ ] API modes can be enabled by configuration later.
- [ ] Every included article has the required summary bullets and cleaned body text.
- [ ] Word, HTML, text, and processing-report outputs pass automated checks.
- [ ] PR retains final editorial control.
- [ ] The app runs without domain, Microsoft 365, or on-prem dependencies.
- [ ] Installation, backup, recovery, credential renewal, and upgrade steps are documented.
