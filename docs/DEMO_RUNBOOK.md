# Daily Clips — Team Demo Runbook

A ~15-minute walkthrough of the collection and review workflow, run on **your own machine** (Option A) or the
**standalone Windows machine** (Option B). Commands are PowerShell, run from the repository folder.

---

## The night before (10 minutes)

- [ ] Pick the machine: **A** (your laptop) or **B** (the standalone machine). See setup below.
- [ ] Confirm the machine can reach the news sites: open <https://www.seattletimes.com/sports/seahawks/feed/> in Edge.
- [ ] Optional: run publisher sign-in (`scripts\publisher-signin.ps1`) with the team's subscriptions so The Athletic and paywalled Seattle Times pieces load in full. Skip it if accounts aren't handy; blocked outlets are part of the story.

## Morning of: setup (5 minutes, before people arrive)

### Option A — your own machine

```powershell
cd C:\Users\jorda\Desktop\Projects\dailyClips
git pull
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

Use a **separate demo database** so the demo doesn't mix with your own test runs:

```powershell
$env:DAILYCLIPS_DATA_DIR   = "C:\DailyClipsDemo\Data"
$env:DAILYCLIPS_OUTPUT_DIR = "C:\DailyClipsDemo\Output"
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

(Keep this PowerShell window open — it is the app. Ctrl+C stops it.)

### Option B — the standalone machine (first time)

Needs: Windows 11, Microsoft Edge, Git, **Python 3.12 from python.org** (check "Add py launcher"),
and outbound HTTPS to the news sites, github.com, and pypi.org (for the install step).

The repo is **private**, so the clone asks you to sign in to GitHub (a browser window from Git
Credential Manager). If that machine shouldn't hold your GitHub login, instead download the ZIP from
the repo page on your own machine (Code → Download ZIP), copy it over, and extract to `C:\DailyClips\App`.

```powershell
cd C:\
git clone https://github.com/griffdog02/daily-clips.git C:\DailyClips\App
cd C:\DailyClips\App
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

Point runtime data at the production layout (edit `config\config.yaml`, created by the installer):

```yaml
app:
  data_dir: C:/DailyClips/Data
  output_dir: C:/DailyClips/Output
  log_dir: C:/DailyClips/Logs
  browser_profile_dir: C:/DailyClips/BrowserProfile
```

Then start it:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

> The app listens on `127.0.0.1` only. Present by **screen-sharing that machine** (console or RDP).
> Do not change `bind_host` to let people browse to it from their laptops — HTTPS and access
> rules for that are still an open decision.

### Pre-flight (2 minutes, either option)

0. **Start fresh** so the demo has a full list. Go to **Past editions → Start fresh**, pick a
   **48 hours** look-back, type RESET, and click **Archive & start fresh**. That gives about 40
   articles instead of the handful that arrived overnight. Old data is archived, not deleted.
   Repeat this before each demo during the day.
1. Browser opens to <http://127.0.0.1:8501> showing **"Good morning."**
2. Visit <http://127.0.0.1:8501/health> → `"status": "ok"`.
3. Zoom the browser to ~110–125% so the room can read it.

---

## The demo script

### 1. The problem (30 seconds — no clicking)
"Every weekday morning we visit 17 outlets, decide what's relevant, and then summarize and send.
This app does the collecting and review. Summaries and the Word document happen after we export
the handoff file."

### 2. Collect (1 minute) — **Today** page
- Leave the timeframe on **24 hours** (since 6 AM yesterday) and click **Collect today's coverage**. Point out the live progress ("Checking sources 9 of 17…").
- When done (a minute or two): "It found *N* new articles since 6 AM yesterday and filtered
  *M* out automatically." Expect roughly 10–35 depending on the news day and time.
- Point to the **Sources** strip: a few outlets show as blocked. "They turned the
  app away, even in Edge, so check those by hand or cover them with RSS.app. The app says so instead of pretending there
  was no news."

### 3. Review (4 minutes) — **Review articles**
- The card grid: **amber = needs review, green = included, red = excluded.** Progress bar top right.
- Open an article: clean reading view, original link, byline, warnings (e.g. "Short article").
- Click **Include** → it jumps to the next article automatically.
- On a league-wide or off-topic story, click **Exclude…** → pick a quick reason → excluded.
- Show the keyboard: **I** include, **X** exclude, **← →** move.
- Back to the grid: colors are updating. Open the **Filtered out** tab: Mailbag/Round Up, videos,
  unapproved outlets — "nothing disappears silently; you can override any of these."
- Bulk decisions: tick a few off-topic cards → **Exclude selected** with a reason. Then
  **Select all** → **Include selected** for the rest. "Forty articles in two clicks."

### 4. Export (2 minutes) — **Export**
- Show the counts: included, excluded, filtered out.
- If an included article is missing text, point it out. The export still runs.
- Click **Export for summaries**, then **Download**.
- "This JSON file is what we import next. The artifact already knows which articles were included."

### 5. Close (1 minute)
- Runs entirely on one machine; no passwords stored; nothing is sent automatically.
- Next steps: publisher sign-in for paywalled outlets, RSS.app decision, where the production machine lives.

---

## Backup plans

| Problem | What to do |
| --- | --- |
| No internet / sites unreachable | Stop the app, run `powershell -ExecutionPolicy Bypass -File scripts\demo.ps1`, start the app again, open **Past editions → December 1**. It's a fictional sample edition (no network) that can be reviewed and exported. |
| Collection finds very few articles (quiet news day or second run of the day) | That's expected — coverage starts where the last edition ended. Show **Past editions** to open a fuller earlier edition, or use a fresh demo database (Option A's `DAILYCLIPS_DATA_DIR`) so the first run looks back 24 hours. |
| Export is greyed out | The page says why: an article still needs a decision, or none are included. |
| App window closed by accident | Re-run `scripts\start.ps1`. Everything is saved; reload the page. |
| Port 8501 in use | Another copy is running. Close the other PowerShell window, or change `bind_port` in `config\config.yaml`. |

## Likely questions (short answers)

- **Does it send email?** No. This app collects and reviews. The handoff file is imported next.
- **Does it write summaries?** No. Summaries, themes, the Word document, and the email happen in the Daily Clips artifact after import.
- **What about paywalled outlets?** A dedicated Edge window where PR signs in once with the team's subscriptions. The app never sees passwords.
- **What if an outlet changes its site?** Its row on the Sources page turns red with the reason; the rest of the run continues.
- **Can it run by itself at 6 AM?** Planned: Windows Task Scheduler runs the collection so the articles are waiting when PR arrives.

## After the demo

```powershell
# Stop the app: Ctrl+C in its PowerShell window.
# Optional: discard demo data (Option A only)
Remove-Item -Recurse -Force C:\DailyClipsDemo
```
