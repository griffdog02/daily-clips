# Daily Clips — Team Demo Runbook

A ~15-minute walkthrough of the morning workflow, run on **your own machine** (Option A) or the
**standalone Windows machine** (Option B). Commands are PowerShell, run from the repository folder.

---

## The night before (10 minutes)

- [ ] Pick the machine: **A** (your laptop) or **B** (the standalone machine). See setup below.
- [ ] Confirm the machine can reach the news sites: open <https://www.seattletimes.com/sports/seahawks/feed/> in Edge.
- [ ] Confirm ChatGPT or Copilot opens in the browser you'll present from (work policy can block these — see "If ChatGPT/Copilot is blocked").
- [ ] Optional: run publisher sign-in (`scripts\publisher-signin.ps1`) with the team's subscriptions so The Athletic and paywalled Seattle Times pieces load in full. Skip it if accounts aren't handy; blocked outlets are part of the story.
- [ ] Close Word if a previous Daily Clips `.docx` is open (regenerating can't overwrite an open file).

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
and outbound HTTPS to the news sites, ChatGPT/Copilot, github.com, and pypi.org (for the install step).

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
"Every weekday morning we visit 17 outlets, decide what's relevant, summarize it, and build a Word
doc plus a Constant Contact email by hand. This app does the collecting and formatting; PR keeps
every editorial decision."

### 2. Collect (1 minute) — **Today** page
- Click **Collect today's coverage**. Point out the live progress ("Checking sources 9 of 17…").
- When done (about 30 seconds): "It found *N* new articles since the last edition and filtered
  *M* out automatically." Expect roughly 10–35 depending on the news day and time.
- Point to the **Sources** strip: a few outlets show as blocked. "They refuse automated requests —
  that's what publisher sign-in or RSS.app solves. The app says so instead of pretending there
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

### 4. Summaries (4 minutes) — **Summaries**
- **Local-AI version (`ai.mode: local`):** once every article is reviewed, click the big
  **Start generating summaries** button. Only included articles are drafted, in the background,
  so you can open finished ones while the rest are still being written. Skip the ChatGPT steps below.
- "The AI drafts; we approve." Long days are split into parts so each fits in one chat message.
- Click **Copy** on Part 1 → **Open ChatGPT** (or Copilot) → paste → send → copy the full answer.
- Paste into box 3 → **Check & import**. Point out it says how many still need summaries.
- Show the safety net: edit one bullet so it's wrong (e.g. delete a bullet) *in the pasted text*
  before importing on a second part — the app rejects it with a plain explanation and changes nothing.
- For the remaining parts, either repeat, or open an article and type two bullets by hand
  ("you can always write or edit them yourself").
- Key themes: **Copy key-themes prompt** → paste into the AI → paste the answer back.

### 5. Create & send (3 minutes) — **Create & send**
- Checklist turns green → **Create Daily Clips**.
- Open the **Word document**: one-column summary first, then each article on its own page in two
  columns — same structure as today's manual doc.
- **Copy email** → paste into a Constant Contact draft (or a blank Outlook email) to show formatting.
- Open the **Processing report**: what was checked, filtered, blocked, and why.
- **Mark today's clips as done** → back on Today: "Today's clips are done."

### 6. Close (1 minute)
- Runs entirely on one machine; no passwords stored; nothing is sent automatically.
- Next steps: publisher sign-in for paywalled outlets, RSS.app decision, two vs. five bullets,
  where the production machine lives.

---

## Backup plans

| Problem | What to do |
| --- | --- |
| No internet / sites unreachable | Stop the app, run `powershell -ExecutionPolicy Bypass -File scripts\demo.ps1`, start the app again, open **Past editions → December 1**. It's a complete fictional sample edition (no network). |
| ChatGPT/Copilot blocked on the demo machine | Do the Summaries step on your own phone/laptop and paste the answer back via the shared screen, or write two bullets by hand for a few articles and include/exclude the rest to keep the edition small. |
| Collection finds very few articles (quiet news day or second run of the day) | That's expected — coverage starts where the last edition ended. Show **Past editions** to open a fuller earlier edition, or use a fresh demo database (Option A's `DAILYCLIPS_DATA_DIR`) so the first run looks back 24 hours. |
| "Create Daily Clips" is greyed out | The checklist says why: an article still needs a decision or a summary. Click the link next to the item. |
| Word file won't regenerate | Close the `.docx` in Word, then click **Re-create Daily Clips**. |
| App window closed by accident | Re-run `scripts\start.ps1`. Everything is saved; reload the page. |
| Port 8501 in use | Another copy is running. Close the other PowerShell window, or change `bind_port` in `config\config.yaml`. |

## Likely questions (short answers)

- **Does it send email?** No. PR pastes into Constant Contact and sends, as today.
- **Is the AI making decisions?** No. It drafts bullets; every article and bullet is approved by PR,
  and quotes are checked word-for-word against the article.
- **What about paywalled outlets?** A dedicated Edge window where PR signs in once with the team's
  subscriptions. The app never sees passwords.
- **What if an outlet changes its site?** Its row on the Sources page turns red with the reason;
  the rest of the run continues.
- **Can it run by itself at 6 AM?** Planned: Windows Task Scheduler runs the collection so the
  articles are waiting when PR arrives.

## After the demo

```powershell
# Stop the app: Ctrl+C in its PowerShell window.
# Optional: discard demo data (Option A only)
Remove-Item -Recurse -Force C:\DailyClipsDemo
```
