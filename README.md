# Daily Clips

A small local web app that turns the PR team's weekday Daily Clips into a short morning routine:

1. **Collect.** The app checks all 17 approved outlets for new Seahawks coverage and reads each article.
2. **Review.** PR includes or excludes each article from a color-coded card grid.
3. **Summaries.** Copy a prompt into ChatGPT/Copilot and paste the answer back. The app checks every bullet and quote.
4. **Create & send.** Download the Word document, copy the email for Constant Contact, and mark it done.

Everything runs on this computer: no cloud services, M365, or stored passwords.

Presenting it? See [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md).

## Requirements

- Windows 11 with **Microsoft Edge** (already installed on Windows 11)
- **Python 3.12** (`py -3.12 --version` should work; install from python.org with the *py launcher* option)
- Word does **not** need to be installed

## Setup

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

This creates `.venv`, installs pinned dependencies from `requirements.lock`, and copies the example
config to `config\config.yaml` and `config\sources.yaml` if they don't exist. It then creates or
upgrades the database in `.runtime\data`. Re-run it after pulling changes. If your
`config\sources.yaml` is older than the example, it prints a warning.

## Daily use

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

This opens <http://127.0.0.1:8501>. **Today** shows a single next step:

| You see | What to do |
| --- | --- |
| *Good morning. Today's coverage hasn't been collected yet.* | **Collect today's coverage** (about 30 seconds; progress is shown live) |
| *31 articles to review.* | **Start reviewing.** Amber cards need a decision. Open one, read it, click **Include** or **Exclude…** (with a quick reason). The next article opens automatically. Keys: `I` include, `X` exclude, `←`/`→` move. |
| *Time for summaries.* | Copy **Part 1** of the prompt, paste it into ChatGPT or Copilot, and paste the answer into box 3. Repeat for each part. Long days are split into parts so each fits in one chat message. Then optionally copy the short **key-themes** prompt the same way. |
| *Ready to create the Daily Clips.* | **Create Daily Clips**, download the Word document, click **Copy email** and paste into Constant Contact, then **Mark today's clips as done**. |

Notes:

- Nothing disappears silently. Items filtered by a rule (Mailbag/Round Up, video, unapproved
  outlet, already in a previous edition) are under **Filtered out**, each with its reason. Open one
  to include it anyway.
- Changing anything after creating the files marks them *needs refresh* until you re-create them.
- **Check for new articles again** on the Today page adds late stories and keeps your decisions.
- **Deciding several at once:** tick the checkboxes on the cards (or **Select all**), then use
  **Include selected** or **Exclude selected**, with a reason, in the bar above the grid. It works
  on every tab, including *Filtered out*.

## Starting fresh (demos and training)

To run the morning flow again from scratch:
- In the app, go to **Past editions → Start fresh** (also linked in the footer).
- Or run `powershell -ExecutionPolicy Bypass -File scripts\reset-demo.ps1 -LookbackHours 48`.

What happens:
- The database is **archived first** to `.runtime\data\archive\`, then cleared.
- Settings, sources, publisher sign-in and generated files are kept.
- The next **Collect today's coverage** looks back 24, 48, 72 or 168 hours, your choice. A
  48-hour look-back typically gives about 40 articles.

To bring old data back, stop the app and copy an archived `.db` file over
`.runtime\data\dailyclips.db`.

## Local AI summaries (optional, no AI account needed)

Instead of copying prompts into ChatGPT/Copilot, the app can draft summaries with a free
open-source model running **on this computer** via [Ollama](https://ollama.com). Article text never
leaves the machine.

One-time setup:

```powershell
winget install --id Ollama.Ollama -e
ollama pull qwen3:4b
```

Then set `ai.mode: local` in `config\config.yaml`. Once every article has an include or exclude
decision, open the Summaries step and click **Start generating summaries**. Only the articles you
included are drafted, so nothing is spent on ones you drop. (Until review is finished the button is
greyed out with a link back to the review.) Drafts appear one by one and are tagged *AI draft* until
you edit them.

- Every draft passes the same checks as a pasted answer: exact bullet count, length limits, and
  valid output. Bad replies are retried once, then listed for you to write by hand.
- Quotes are taken word-for-word from the article itself, not from the model.
- The model never overwrites a summary you wrote, and never excludes an article. If it thinks an
  article isn't relevant, it flags it for you.
- High-stakes claims the article doesn't make (season-ending, fired, traded, suspended…) and
  names that never appear in the article trigger one automatic retry. If they persist, the article
  shows a "please check" note.

### Comparing models

Any model you've downloaded with `ollama pull` appears in the **Model** dropdown on the Summaries
step. `ai.local.model` in `config\config.yaml` is the default.

- **Draft N missing summaries with <model>** fills articles that have no summary yet.
- **Re-draft N unedited with <model>** re-writes AI summaries you haven't touched with the chosen
  model. Your edited summaries are never changed.
- Every model's draft is kept. On an article's page, **AI drafts by model** shows them side by
  side. **Use this draft** switches between them, and **Draft with this model** adds another.
- The per-model table (articles drafted, in use, rewritten by you, average seconds) is the data
  for choosing a model. From the command line, use
  `.venv\Scripts\python -m app.jobs.run_edition --summarize --model qwen3:8b [--redraft]`.
- If Ollama isn't running, the page says so and the copy/paste flow still works (under
  *Or use ChatGPT / Copilot instead*).

## Sources and how collection works

The **Sources** page shows each outlet's last check: *OK*, *OK - nothing new*, *Blocked*, or
*Failed*, with a plain-language reason.

For each outlet in `config\sources.yaml`, the app reads its RSS feed and/or its Seahawks section
page. League-wide feeds such as ESPN, CBS and PFT are filtered to items that mention the Seahawks
or Seattle. Results go into the app's own RSS bundle at <http://127.0.0.1:8501/feeds/bundle.xml>.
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
publisher sign-in or RSS.app covers them.

### Publisher sign-in (paid subscriptions)

Some outlets (The Athletic, Seattle Times, ESPN) show full articles only to subscribers, and some
block automated requests. To use the team's subscriptions:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\publisher-signin.ps1
```

You can also use **Sources → Open sign-in window**. Either way, a separate Edge window opens with a
tab for each outlet. Sign in normally (including MFA), then close the window. Afterward, any article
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
.venv\Scripts\python -m app.jobs.run_edition --date 2026-12-02 --ai-response "C:\path\answer.json" --generate
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
```

- `collect.ps1` runs today's live collection.
- `collect.ps1 -FeedUrl …` ingests an RSS.app (or any) feed instead.
- `demo.ps1` runs the offline fixture demo (fictional data, no network).

## Tests

```powershell
powershell -ExecutionPolicy Bypass -File scripts\test.ps1
```

All tests run offline. A fake web (`tests\live_support.py`) stands in for publishers: feeds, section
pages, paywalls, 403s, robots.txt, and a fake signed-in browser.

## Configuration

| What | Where | In Git? |
| --- | --- | --- |
| Settings (paths, bullets per article, prompt size, collection behavior) | `config\config.yaml` | No (the example is) |
| Outlets, feeds, section pages, keyword filters, title exclusions | `config\sources.yaml` | No (the example is) |
| Secrets and per-machine overrides | `.env` (prefix `DAILYCLIPS_`) | No |
| Database, bundle, outputs, logs, Edge profile | `.runtime\` (dev) or `C:\DailyClips\...` (prod) | No |

Bullets per article default to `2` (`processing.summary_bullets_per_article`). Set `5` to match the
sample document.

## Development notes

- After changing models, run `.venv\Scripts\alembic revision --autogenerate -m "describe change"`.
  A test fails if the models and migrations drift apart.
- The app binds to `127.0.0.1` only. Don't expose it on a network until the HTTPS and access
  decisions are made.
- Never commit `.env`, `config\*.yaml`, `.runtime\`, article text, or the real sample `.docx`.
