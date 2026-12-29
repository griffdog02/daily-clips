# Daily Clips

A small local web app that collects and reviews the PR team's weekday Daily Clips:

1. **Collect.** The app checks all 17 approved outlets for new Seahawks coverage and reads each article.
2. **Review.** PR includes or excludes each article from a color-coded card grid.
3. **Export.** PR downloads `Daily Clips Handoff - YYYY-MM-DD.json` and imports it into the Daily Clips artifact, where summaries, themes, the Word document, and the Constant Contact email are finished.

Everything runs on this computer: no cloud services, M365, or stored passwords.

Presenting it? See [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md).

## Requirements

- Windows 11 with **Microsoft Edge** (already installed on Windows 11)
- **Python 3.12** (`py -3.12 --version` should work; install from python.org with the *py launcher* option)

## Setup

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

This creates `.venv`, installs pinned dependencies from `requirements.lock`, and copies the example
config to `config\config.yaml` and `config\sources.yaml` if they don't exist. It then creates or
upgrades the database in `.runtime\data`. Re-run it after pulling changes. If your
`config\sources.yaml` is older than the example, it prints a warning.

Older `config.yaml` files may still contain `ai:`, `outputs:`, and summary keys under `processing:`.
This version ignores those keys and logs one warning so the app still starts.

## Daily use

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

This opens <http://127.0.0.1:8501>. **Today** shows a single next step:

| You see | What to do |
| --- | --- |
| *Good morning. Today's coverage hasn't been collected yet.* | Pick how far to **look back**, then **Collect today's coverage** (progress is shown live) |
| *31 articles to review.* | **Start reviewing.** Amber cards need a decision. Open one, read it, click **Include** or **Exclude…** (with a quick reason). The next article opens automatically. Keys: `I` include, `X` exclude, `←`/`→` move. |
| *Ready to export.* | Open **Export**, check the counts, then **Export for summaries**. Download `Daily Clips Handoff - YYYY-MM-DD.json` and import it in the Daily Clips artifact. |

**Timeframe.** Each choice starts at 6 AM Pacific and runs up to the moment you click Collect. *24 hours*
(the default) starts at 6 AM the previous day, *48 hours* at 6 AM two days before, then *72 hours* and
*1 week*. Mondays preselect 72 hours to cover the weekend. The start hour is `schedule.run_time` in `config.yaml`.

Notes:

- Stories you already included or excluded in an earlier edition aren't asked again, even though
  timeframes overlap. Stories left undecided come back.
- Nothing disappears silently. Items filtered by a rule (Mailbag/Round Up, video, unapproved
  outlet, already in a previous edition) are under **Filtered out**, each with its reason. Open one
  to include it anyway.
- Export only runs after every article has a decision and at least one article is included.
  Included articles with missing text still export; the file records the error so the text can be
  pasted later.
- Changing a decision or collecting a late story after an export marks the handoff *out of date*
  until you export again.
- **Check for new articles again** on the Today page adds late stories and keeps your decisions. Pick a longer
  timeframe there to reach further back; a shorter one never removes anything.
- **Deciding several at once:** tick the checkboxes on the cards (or **Select all**), then use
  **Include selected** or **Exclude selected**, with a reason, in the bar above the grid. It works
  on every tab, including *Filtered out*.

## Starting fresh (demos and training)

To run the morning flow again from scratch:
- In the app, go to **Past editions → Start fresh** (also linked in the footer).
- Or run `powershell -ExecutionPolicy Bypass -File scripts\reset-demo.ps1 -LookbackHours 48`.

What happens:
- The database is **archived first** to `.runtime\data\archive\`, then cleared.
- Settings, sources, publisher sign-in and exported files are kept.
- The timeframe you pick is preselected for the next **Collect today's coverage**. 48 hours typically
  gives about 40 articles.

To bring old data back, stop the app and copy an archived `.db` file over
`.runtime\data\dailyclips.db`.

## Sources and how collection works

The **Sources** page shows each outlet's last check: *OK*, *OK - nothing new*, *Blocked*, or
*Failed*, with a plain-language reason.

For each outlet in `config\sources.yaml`, the app reads its RSS feed and/or its Seahawks section
page. League-wide feeds such as ESPN, CBS and PFT are filtered to items that mention the Seahawks
or Seattle. For section pages, a headline that names neither is kept if the article itself mentions
them at least twice. Results go into the app's own RSS bundle at <http://127.0.0.1:8501/feeds/bundle.xml>.
The edition is then built by reading that bundle, the same way it would read an **RSS.app** feed.

**Switching to RSS.app later** means setting `rss.mode: rss_app` and `rss.bundle_url` in
`config\config.yaml`. To try a feed without changing anything, use **Sources → Test an RSS.app
(or any) feed URL**. It shows how every item would be mapped and filtered, and saves nothing.

Collection is deliberately polite:

- It identifies itself honestly.
- It honors each site's `robots.txt`.
- It spaces requests to each site.
- It never bypasses paywalls.

When the live check was run on 2026-12-02, four outlets refused automated requests: Seattle Sports
Station (403), AP News (403), USA Today (402) and Seahawks Wire (402). They show as *Blocked* until
Edge or RSS.app covers them.

**Free outlets that refuse the app** need no account. When an outlet turns down the plain request, or its
page is built by scripts, the app opens it in Edge in the background, with or without a sign-in. If the
outlet publishes the full story in its own feed (Seattle Sports does), that text is used directly. If Edge
is refused too, the outlet shows as *Blocked* and should be checked by hand that day. The app stops asking
a site after three refusals in a row.

### Publisher sign-in (paid subscriptions)

Some outlets (The Athletic, Seattle Times, ESPN) show full articles only to subscribers. To use the team's subscriptions:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\publisher-signin.ps1
```

You can also use **Sources → Open sign-in window**. Either way, a separate Edge window opens with a
tab for each subscription outlet. Sign in normally (including MFA), then close the window. Afterward, any article
that hits a paywall, login page or block is retried automatically in that signed-in Edge, in the
background.

Security:

- The app never sees or stores passwords.
- Edge keeps its own session cookies in a dedicated profile folder
  (`app.browser_profile_dir`, default `.runtime\browser-profile`). The folder is git-ignored and
  protected by the Windows account.
- The profile is separate from anyone's personal Edge profile.
- MFA and CAPTCHAs are always completed by a person.
- On the production machine, point `app.browser_profile_dir` at `C:\DailyClips\BrowserProfile`
  under the dedicated service account.

## Command line

```powershell
powershell -ExecutionPolicy Bypass -File scripts\collect.ps1
powershell -ExecutionPolicy Bypass -File scripts\collect.ps1 -FeedUrl "https://rss.app/feeds/XXXX.xml"
.venv\Scripts\python -m app.jobs.run_edition --live --date 2026-12-02
.venv\Scripts\python -m app.jobs.run_edition --date 2026-12-02 --export
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
```

- `collect.ps1` runs today's live collection. For another timeframe, use
  `.venv\Scripts\python -m app.jobs.run_edition --live --lookback 48`.
- `collect.ps1 -FeedUrl …` ingests an RSS.app (or any) feed instead.
- `--export` writes the handoff file after review.
- `demo.ps1` runs the offline fixture demo (fictional data, no network): import, include remaining articles, then export.

## Tests

```powershell
powershell -ExecutionPolicy Bypass -File scripts\test.ps1
```

All tests run offline. A fake web (`tests\live_support.py`) stands in for publishers: feeds, section
pages, paywalls, 403s, robots.txt, and a fake signed-in browser.

## Configuration

| What | Where | In Git? |
| --- | --- | --- |
| Settings (paths, collection behavior) | `config\config.yaml` | No (the example is) |
| Outlets, feeds, section pages, keyword filters, title exclusions | `config\sources.yaml` | No (the example is) |
| Per-machine overrides | `.env` (prefix `DAILYCLIPS_`) | No |
| Database, bundle, outputs, logs, Edge profile | `.runtime\` (dev) or `C:\DailyClips\...` (prod) | No |

## Development notes

- After changing models, run `.venv\Scripts\alembic revision --autogenerate -m "describe change"`.
  A test fails if the models and migrations drift apart.
- The app binds to `127.0.0.1` only. Don't expose it on a network until the HTTPS and access
  decisions are made.
- Never commit `.env`, `config\*.yaml`, `.runtime\`, article text, real handoff files, or the real sample `.docx`.
