# Amazon + Google SDE job tracker

Checks amazon.jobs and Google Careers every 15 minutes on GitHub Actions and
sends a Telegram message to your phone when a new job appears. Your PC doesn't
need to be on. It keeps two watch lists:

- 🆕 **SDE**: SDE I / SDE II / SDE intern (Amazon), Software Engineer II / III / intern (Google).
- 🎓 **Fresher**: every other entry-level job, any title (analyst, data engineer, support,
  operations, associate, trainee, intern...).
  - Amazon: titles like Intern / Graduate / Trainee / "Engineer I", or jobs whose basic
    qualifications ask for at most 1 year of experience.
  - Google: everything Google labels "Early" career or "Intern & apprentice".

| File | What it is |
|---|---|
| `tracker.py` | The checker (Python standard library only, nothing to install) |
| `config.json` | What to watch: countries, search terms, title filters |
| `.github/workflows/track.yml` | Runs the checker every 15 minutes |
| `seen.json` | Created automatically. Jobs already alerted, so you never get the same one twice |
| `JOBS.md` | Created automatically. **Every currently open matching job** with links, newest first. Open it on GitHub anytime |

---

## Setup (about 15 minutes)

### 1. Create a Telegram bot
1. In Telegram, open **@BotFather**, send `/newbot`, and follow the prompts.
2. BotFather gives you a **bot token** like `123456789:AAH...`. Keep it private.
3. Open your new bot's chat and send it any message (e.g. `hi`).
4. In a browser, open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates`
   and find `"chat":{"id":123456789,...`. That number is your **chat ID**.

### 2. Put this folder on GitHub
1. Create a new **public** repository on github.com (e.g. `job-tracker`), with no README.
   *Public = unlimited free Actions minutes. A private repo only gets 2,000 min/month,
   so it would need the schedule changed to every 30 minutes (`*/30`).*
2. From this folder:
   ```powershell
   git init -b main
   ```
   ```powershell
   git add tracker.py config.json README.md .gitignore .github
   ```
   *Add only these files. `git add .` would also upload anything else in the folder
   (spreadsheets, PDFs...) to a public repo.*
   ```powershell
   git commit -m "Job tracker"
   ```
   ```powershell
   git remote add origin https://github.com/<your-username>/job-tracker.git
   ```
   ```powershell
   git push -u origin main
   ```

### 3. Add your Telegram secrets
In the repo: **Settings → Secrets and variables → Actions → New repository secret**
- `TELEGRAM_BOT_TOKEN` = the bot token
- `TELEGRAM_CHAT_ID` = the chat ID

Secrets are encrypted and never shown in logs, even in a public repo.

### 4. Allow the workflow to save its progress
**Settings → Actions → General → Workflow permissions → Read and write permissions → Save.**

### 5. Start it
**Actions** tab → **Job tracker** → **Run workflow**.
Within a few minutes you should get four Telegram messages like
*"✅ Job tracker is now watching Amazon SDE jobs: 168 already open."*
(Amazon's site is slow, so each run takes 2–4 minutes.)
The first run only records what's already open. From then on you only hear about **new** jobs.

---

## Changing what it watches (`config.json`)

- **Amazon countries**: `"countries": ["IND"]` uses 3-letter codes (`USA`, `IND`, `CAN`, `GBR`, `IRL`, `DEU`...).
  Use several, e.g. `["IND", "USA"]`, or `[]` for anywhere.
- **Google locations**: `"locations": ["India"]`. Country or city names as typed on the Google Careers site,
  e.g. `["Bengaluru, Karnataka, India", "Hyderabad, Telangana, India"]`, or `[]` for anywhere.
- **Google levels**: `EARLY` = Software Engineer II (≈ SDE I), `MID` = Software Engineer III (≈ SDE II),
  `INTERN_AND_APPRENTICE` = internships.
- **Title filters**: `title_include` / `title_exclude` / `title_keywords` are case-insensitive regular expressions.
  The defaults drop Senior, Staff, Principal, Lead, Manager, SDE III and PhD roles.
  Remove `"phd"` from an exclude list if you want PhD internships.
- **Fresher list**: set `"enabled": false` under `fresher` to turn it off. For Amazon,
  `max_years_experience` (default 1) is the most experience a fresher job may ask for.
  Expect more alerts from this list. Amazon India posts lots of entry-level operations
  and support roles. To mute a kind of job, add a word from its title to the fresher `title_exclude`
  (e.g. `"warehouse"`, `"customer service"`).
- Turning a list on for the first time never floods you: the jobs already open are recorded silently
  and you get one "now watching" message.

Commit and push config changes. The next run uses them, and only jobs not seen before are alerted.

## Testing on your PC (optional)
```powershell
python tracker.py
```
Without the Telegram variables it prints messages instead of sending them.
If you test locally, delete the `seen.json` it creates before pushing,
so the first GitHub run can send its "watching" confirmation.

## Troubleshooting
- **No messages at all:** check the Actions tab for a red run and open its log. Recheck the two secrets.
- **"failed 4 runs in a row" message:** Amazon or Google changed their site or blocked the request.
  The tracker keeps retrying. The parsing code in `tracker.py` may need an update.
- **Runs are late:** GitHub often starts scheduled runs 5–15 minutes late, especially at the top of the hour. That's normal.
- **Schedule stopped:** GitHub pauses schedules in repos with no activity for 60 days. The tracker updates
  `seen.json` daily to prevent this. If it ever pauses, re-enable it on the Actions tab.
