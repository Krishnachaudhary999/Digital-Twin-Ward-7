# Twin Arena: the A-to-Z developer guide

How to store the game data securely, host it on Render, and run a ranked class competition with a 25-second clock on every question.

**What you get at the end**

- A public web address, for example `https://twin-on-trial.onrender.com/arena.html`.
- Players compete on their phones. Every question has a **25-second limit**. The **highest score wins**; ties go to **more credits left**, then **faster decisions**.
- Each player gets a **decision-style profile**: speed, risk-taking, consistency, and decision quality under time pressure.
- Scores are stored in a **real Postgres database** (Neon, free), so they survive restarts.
- The host has a **projector screen**: join code, QR code, live leaderboard and a winners' podium.

**Time needed:** about 45 minutes the first time.
**Cost:** 0. Everything below uses free plans. No credit card is needed for Neon.

---

## Contents

- [A. The big picture](#a-the-big-picture)
- [B. What you need](#b-what-you-need)
- [C. Run it on your laptop](#c-run-it-on-your-laptop)
- [D. How the code is organised](#d-how-the-code-is-organised)
- [E. How to play (for players)](#e-how-to-play-for-players)
- [F. Scoring and how the winner is chosen](#f-scoring-and-how-the-winner-is-chosen)
- [G. The decision-style profile](#g-the-decision-style-profile)
- [H. Create the database on Neon](#h-create-the-database-on-neon)
- [I. Put the code on GitHub](#i-put-the-code-on-github)
- [J. Deploy on Render](#j-deploy-on-render)
- [K. Security: what is protected, and what is not](#k-security-what-is-protected-and-what-is-not)
- [L. Game day checklist](#l-game-day-checklist)
- [M. Maintenance: backups, resets, monitoring](#m-maintenance-backups-resets-monitoring)
- [N. Troubleshooting](#n-troubleshooting)
- [O. Change and extend the game](#o-change-and-extend-the-game)
- [Z. Reference: API, settings, files](#z-reference-api-settings-files)

---

## A. The big picture

```
 Player phones / laptops                     Render (free web service)                 Neon (free Postgres)
 ┌──────────────────────┐   HTTPS (JSON)   ┌─────────────────────────────┐   SSL    ┌──────────────────────┐
 │ arena.html + arena.js│ ───────────────▶ │ FastAPI  (app/main.py)      │ ───────▶ │ tables: runs, leagues│
 │ shows what the server│ ◀─────────────── │ game rules (sim_engine.py)  │ ◀─────── │ (nicknames, choices, │
 │ sends, nothing more  │                  │ 25-s clock + all scoring    │          │  timings, scores)    │
 └──────────────────────┘                  └─────────────────────────────┘          └──────────────────────┘
 Projector: arena.html?host=CODE  (polls the league board every 2 s)
```

**Three rules that make it fair and safe**

1. **The server owns the clock.** When a player presses *Start*, the server records the time and only then sends the question. An answer that arrives after 25 s (plus 1.5 s for network delay) counts as a timeout, whatever the page says.
2. **The server calculates every point.** The browser only displays results. Editing the page or the JavaScript changes nothing.
3. **Secrets never go into Git.** The database password lives only in Render's environment settings.

**Where data lives**

| Data | Where | How long |
|---|---|---|
| Ranked runs and leagues | Neon Postgres | 30 days (setting `RETENTION_DAYS`) |
| Live-quiz rooms (`index.html`) | Server memory | Until the server restarts |
| Practice mode (`simulator.html`) | The player's own browser | Until they clear it |

> **Why not Render's own free Postgres?** It expires 30 days after creation. Neon's free plan has no time limit.
> **Why not a file (SQLite) on Render?** Render's free disk is wiped on every restart, deploy and spin-down, so all scores would disappear.

---

## B. What you need

**Accounts (all free)**

- **GitHub**: stores your code.
- **Render**: runs the Python server. Sign in with GitHub.
- **Neon**: hosts the database. Sign in with GitHub or Google.

**On your laptop**

- **Python 3.12** (3.11 to 3.13 work). Check: `python --version`.
- **Git**. Check: `git --version`.
- A code editor, for example VS Code.

---

## C. Run it on your laptop

```bash
git clone https://github.com/<your-username>/twin-on-trial.git
cd twin-on-trial
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt    # app + test tools
pytest -q                              # all 27 tests should pass
uvicorn app.main:app --reload --port 8000
```

Open:

- `http://localhost:8000/arena.html`: ranked arena
- `http://localhost:8000/`: live quiz
- `http://localhost:8000/simulator.html`: practice mode (no clock)
- `http://localhost:8000/docs`: interactive API documentation

**No database setup is needed locally.** Without `DATABASE_URL`, the app creates `data/twin.db` (SQLite). The `data/` folder is in `.gitignore`, so it is never committed.

**Try a league on one laptop:** open `arena.html` → *Host a league* in one window, and the join link in two private windows.

**Friends on the same Wi-Fi** can join at `http://<your-laptop-ip>:8000/arena.html` if you start uvicorn with `--host 0.0.0.0`.

---

## D. How the code is organised

```
app/
  sim_engine.py   game rules: scenarios, modules, incidents, 25-s clock, scoring, decision profile
  db.py           database tables (runs, leagues), hashed tokens, rankings, data retention
  security.py     rate limits, client IP, nickname cleaning, security headers
  main.py         FastAPI routes for the quiz, the arena and leagues
  game.py         live-quiz rooms (in memory, 25 s per question)
static/
  arena.html / arena.js / arena.css   ranked arena, projector screen, hall of fame
  simulator.html                      practice mode (runs fully in the browser)
  index.html / app.js / style.css     live quiz
  config.js                           API address, only for GitHub Pages hosting
tests/            pytest: engine rules, clock, storage, leagues, security
render.yaml       Render Blueprint (one-click deploy)
.env.example      every setting, explained (copy to .env locally; never commit .env)
```

**What happens in one question (the 25-second loop)**

1. The player presses **Start the clock** → `POST /api/arena/runs/{id}/reveal`.
2. The server saves `asked_at = now`, then returns the question with `deadline = now + 25` and its own clock time `now`.
3. The browser works out the difference between its clock and the server's clock, so the countdown is correct even if the phone's clock is wrong.
4. The player clicks an option (or presses `1` to `4`) → `POST /api/arena/runs/{id}/answer`.
5. The server checks the time. If it is late, it applies the timeout rule. Then it applies the consequences, moves the months forward, saves the run and returns the outcome.
6. If the page is reloaded, `GET /api/arena/runs/{id}` returns the same open question with the **same deadline**. Reloading never resets the clock.

**Why polling and not WebSockets?** Render's free plan can drop long-lived connections. The arena only talks to the server when the player acts, and the projector asks for the leaderboard every 2 seconds. That is simple and reliable for a class of 60.

**Why one worker?** Live-quiz rooms live in memory, and the rate limiter counts requests in memory. Ranked runs would work with more workers, because they use the database with version checks.

---

## E. How to play (for players)

The same text is in the game under **How to play**.

1. **Join.** Open the link, type a gamer tag (not your real name), and type the league code from the big screen, or scan the QR code.
2. **Design phase (9 questions).** Build your digital twin with a **70-credit budget**: data, consent, autonomy, explanations, logs, human oversight, security, bias tests and contracts. Each option shows its cost. Options you can't afford are greyed out.
3. **Live phase (8 incidents).** Your twin runs for 12 months. In 8 of them, something happens: a sensor fault, a "why me?" request, a tempting data deal, unequal accuracy, a cyberattack, a model update, a regulator audit, the end of a twin. You choose how to respond.
4. **The clock.** Each question has **25 seconds**, shown as a ring that turns amber at 8 s and red at 4 s. It starts when you press *Start*. If time runs out, the game decides for you, with a penalty.
5. **Controls.** Click or tap an option, or press `1` to `4`. `Enter` continues.
6. **The end.** You see your score, your rank in the league and the all-time hall of fame, your decision-style profile, and what would have helped most.

**Strategy tips for players**

- Buying every safeguard leaves no reserve for incidents. Buying none makes incidents expensive. Balance both.
- Speed bonuses go only to **good** decisions. A fast bad decision earns nothing.
- Don't freeze. A timeout costs much more than a mediocre answer.

---

## F. Scoring and how the winner is chosen

All numbers live in one place: `SCORING` in `app/sim_engine.py`.

| Part | Rule | Points |
|---|---|---|
| **Outcome** | 30% benefit + 25% trust + 30% (100 − legal risk) + 15% ethics average, scaled to 600 | 0 to 600 |
| **Credits bonus** | Each credit left at the end | +3 each, up to +60 |
| **Overspend** | Each credit below zero (incidents can push you below zero) | −6 each, up to −150 |
| **Speed bonus** | Incidents with a **good** outcome: 10 × seconds left ÷ 25 | Up to +10 each (+80 total) |
| **Design timeout** | The cheapest option is chosen for you | −15 |
| **Incident timeout** | "You froze": legal risk +12 (more for a harmful fault, an attack or an audit), trust −8 | −30 |

**Total = outcome + credits bonus + overspend + speed bonus + timeouts** (never below 0).

**Winner rule (in this order)**

1. Highest total.
2. More credits left.
3. Faster average decision time.
4. Whoever finished first.

**Worked example**

- Outcome 0.83 × 600 = **498**
- 5 credits left × 3 = **+15**
- Good incident decisions answered with 20, 15 and 18 s left: 8 + 6 + 7 = **+21**
- One incident timeout: **−30**
- **Total = 504**

**Balance check.** We played all 2,890 designs that fit the 70-credit budget, with sensible incident answers given in 5 seconds:

- The best runs score about **490 to 505**. Many different designs reach that level, so there is no single "correct" build to copy.
- All of the top 30 designs use **clear consent** and **explanations**, and 22 of 30 use **trained human oversight**.
- Hoarding credits (spending 20 or less) tops out around **390**. An acting twin without real oversight tops out around **470**.
- Weak spot to know about: decision logs and negotiated contracts rarely pay off when a player answers every incident well, because they matter most when things go wrong. That is realistic (they work like insurance), but it is worth discussing in class.

**Titles** (shown with the score, not used for ranking): Responsible Twin Architect, Promising with gaps, Ethical but Idle, Black Box Builder, Defendant of the Year, Back to the drawing board.

---

## G. The decision-style profile

Measured from the timings and choices the server recorded:

| Measure | Meaning |
|---|---|
| Average, fastest, slowest decision | Time from *Start* to answer |
| Timeouts | Questions where time ran out |
| Answers under 3 s | Possibly impulsive clicks |
| Risky shortcuts | Share of incident answers with a costly outcome |
| Acted on your own design values | For example, you built explanations, then actually explained when asked |
| Good calls with < 8 s left | Decision quality under time pressure |

**Styles:** Calm Strategist, Speed Runner, Lightning Gambler, Careful Guardian, Overthinker, Inconsistent Builder, Balanced Operator.

> **Be honest about what this is.** It is a game feature for reflection and discussion. It is **not** a validated psychological test. Do not use it to grade, rank or judge people outside the game. There is a good class discussion here: a system that profiles people's decisions under pressure is exactly the kind of tool the AI Act and the GDPR care about.

---

## H. Create the database on Neon

1. Go to **neon.com** and sign up (no card needed).
2. Click **New project**.
   - Name: `twin-arena`.
   - **Region: choose the one closest to your Render region.** For Finland or most of Europe: **AWS Europe Central 1 (Frankfurt)**, and pick **Frankfurt** on Render too. The same region keeps every database call fast.
3. Open **Dashboard → Connect**.
4. **Turn "Connection pooling" off** and copy the connection string. It looks like:
   ```
   postgresql://neondb_owner:********@ep-cool-name-123456.eu-central-1.aws.neon.tech/neondb?sslmode=require
   ```
   Why the direct (non-pooled) string: the app already keeps its own small pool of 5 connections, and a direct connection avoids prepared-statement problems with an external pooler.
5. **Treat this string as a password.** Don't paste it into chat, e-mail, screenshots or code.
6. **Test it from your laptop** (optional but recommended):
   ```bash
   # macOS / Linux
   export DATABASE_URL='postgresql://...your string...'
   # Windows PowerShell
   $env:DATABASE_URL='postgresql://...your string...'

   uvicorn app.main:app --port 8000
   ```
   Open `http://localhost:8000/api/health/db`. You should see `{"ok": true, "database": "postgres"}`. The tables are created automatically on first start.

**Free plan limits (checked November 2026):** 1 GB of storage per project, 100 compute hours (CU-hours) per project per month, and the database sleeps after 5 minutes without queries and wakes in a few hundred milliseconds. 100 CU-hours is about 400 hours of the smallest compute, which is far more than a course needs.

**Why the health check does not use the database:** Render calls `/api/health` constantly. If that call touched Neon, the database would never sleep and would use up the free compute hours. That is why there is a separate `/api/health/db` for manual checks.

---

## I. Put the code on GitHub

```bash
cd twin-on-trial
git status                    # .env and data/ must NOT appear in the list
git add .
git commit -m "Add Twin Arena ranked mode with Postgres storage"
git push
```

New repository? Create an empty one on github.com first, then:

```bash
git init -b main
git add .
git commit -m "Twin on Trial + Twin Arena"
git remote add origin https://github.com/<your-username>/twin-on-trial.git
git push -u origin main
```

**Check that no secret was committed:**

```bash
git grep -n "neon.tech" || echo "OK: no database address in the code"
```

If a connection string was ever pushed: **reset the password in Neon** (Dashboard → Roles → Reset password). Deleting the commit is not enough, because Git history and forks keep it.

GitHub Actions runs the tests on every push, on both SQLite and Postgres (`.github/workflows/tests.yml`).

---

## J. Deploy on Render

### J1. New service (first time)

1. Sign in at **render.com** with GitHub.
2. Optional, for Europe: in `render.yaml`, remove the `#` before `region: frankfurt` and push. The region cannot be changed later.
3. Click **New → Blueprint** and pick your `twin-on-trial` repository.
4. Render reads `render.yaml` and asks for **DATABASE_URL**. Paste the Neon string. It is stored as a secret, never in Git.
5. Click **Apply**. The first build takes 2 to 4 minutes.
6. Render also creates a random **ADMIN_TOKEN**. You can see it under *Environment* if you ever need to delete a run.

### J2. Service that already exists (you deployed the quiz before)

Render ignores `sync: false` values when it updates an existing Blueprint, so add the secret by hand:

1. Open your service → **Environment** → **Add environment variable**.
2. Key `DATABASE_URL`, value: the Neon string. Click **Save, rebuild, and deploy**.
3. Optionally add `ADMIN_TOKEN` with a long random value, for example the output of `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

### J3. Check the deployment

| Open | You should see |
|---|---|
| `https://<your-app>.onrender.com/api/health` | `"database": "postgres"` and `"persistent": true` |
| `https://<your-app>.onrender.com/api/health/db` | `{"ok": true, ...}` |
| `https://<your-app>.onrender.com/arena.html` | The arena home page |

If `persistent` is `false`, the app is running without a database and scores will be lost. The host page also shows a red warning. Add `DATABASE_URL` (step J2).

**After that, every `git push` to `main` deploys automatically.**

**Free plan facts (checked November 2026):** the service sleeps after 15 minutes without visitors, and the first visit then takes about a minute. Render can restart a free service at any time. You get 750 free instance hours per month. Ranked runs survive all of this because they are in Neon. Live-quiz rooms do not, because they are in memory.

---

## K. Security: what is protected, and what is not

**What the code already does**

| Risk | Protection | Where |
|---|---|---|
| Cheating on time or points | Server-side clock, server-side scoring, question text sent only when its clock starts | `sim_engine.py` |
| Answering twice, or two tabs at once | Each save checks a version number; a second answer is rejected | `db.py` `save_run` |
| Stealing a run or a league | Random 192-bit tokens; the database stores only SHA-256 hashes; constant-time comparison | `db.py` |
| Leaked database password | Only in Render's environment; `.env` and `data/` are git-ignored | `render.yaml`, `.gitignore` |
| Data sniffing | HTTPS on Render (automatic) and SSL to Neon (`sslmode=require`); HSTS header | Render, Neon, `main.py` |
| Script spam and floods | Per-IP limits for all API calls and for creating runs, leagues and rooms, plus a per-run limit | `security.py` |
| Malicious nicknames (XSS) | Nicknames cleaned on the server, and all text escaped in the browser | `security.py`, `arena.js` |
| Click-jacking and injected scripts | Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`, `no-referrer` | `security.py` |
| Bad input | Strict request models (Pydantic): lengths, allowed values | `main.py` |
| Error messages leaking secrets | Generic errors; the DB check reports only the error type | `main.py` |
| Keeping data too long | Runs older than `RETENTION_DAYS` are deleted automatically | `db.py` |
| Right to erasure | Players can delete their own run from the verdict screen | `DELETE /api/arena/runs/{id}` |
| Personal data | No e-mail, no IP address, no real name is stored; IPs are used only in memory for rate limits | `db.py`, `security.py` |
| Running as root | The Docker image runs as an unprivileged user | `Dockerfile` |

**What is NOT protected (be aware)**

- **No login.** Anyone with the league code can join under any nickname, and one person can play several runs. The host can remove extra runs with the ✕ on the projector. For a graded competition you would need accounts, for example university single sign-on.
- **Rate limits are approximate.** A whole class on university Wi-Fi often shares one public IP, so the limits are generous: 3,000 API calls a minute and 90 new runs per 10 minutes per IP, plus 120 calls a minute per run. Tested: 60 players behind one IP finished with a median response of 6.5 ms. The limits stop scripts, not a determined attacker.
- **Practice mode content is public.** Players can study the scenarios in `simulator.html` before a league. That is intended: it is a learning game. The clock still applies in ranked mode.
- **The rules are open source.** Anyone can read how scoring works. That is fine, because the server enforces it.
- **GDPR.** If you run this with real students in the EU, you (or your university) decide what data is collected, so you are responsible for it. Tell players what is stored (the home page does), keep retention short, and tell them to use a gamer tag, not their real name.

---

## L. Game day checklist

**The day before**

- [ ] Open `/api/health`: `persistent` must be `true`.
- [ ] Play one full run yourself, on a phone.
- [ ] Decide the scenario: CardioTwin (health), CityFlow (city) or FactoryMind (factory).

**5 minutes before class**

- [ ] Open `https://<your-app>.onrender.com/arena.html` to wake the server (it can take a minute).
- [ ] Click **Host a league**, type a name, pick the scenario, **Create league**.
- [ ] Put the projector screen up: code, QR code and live leaderboard.

**Printed QR poster (optional).** The league screen already shows a QR code. For a paper poster:

```bash
pip install segno pillow
python tools/make_qr_poster.py https://<your-app>.onrender.com/arena.html --league <CODE>
```

It writes `qr-poster.png` (A4) and `qr-code.png` (for slides). Scan it with your own phone before class.

**During class (about 12 minutes)**

1. Students scan the QR code, type a gamer tag, and press **Enter the arena**.
2. 2 minutes: explain the rules (25 s, budget, the winner rule). The *How to play* page is a good slide.
3. 8 to 10 minutes: everyone plays. The projector shows who is playing and their progress.
4. Click **Close league and crown the winner**. The podium becomes final. Runs already in progress can still finish.

**Debrief (10 minutes)**

- Compare the top 3: what did they buy, and what did they skip?
- Look at the profiles: did fast players make worse calls? Who acted against their own design values?
- Pick one incident (for example "Why me?") and discuss the law behind it: GDPR Art. 22 and the Dun & Bradstreet judgment.

---

## M. Maintenance: backups, resets, monitoring

**Watch your free limits**

- Neon: Dashboard → Usage (compute hours and storage).
- Render: Dashboard → Billing → Free instance hours.

**Back up the database** (needs a local `pg_dump` of the same or newer major version as the Neon database):

```bash
pg_dump "$DATABASE_URL" > backup-$(date +%F).sql
```

Neon also keeps a short restore window (6 hours on the free plan).

**Look at the data**

```bash
psql "$DATABASE_URL" -c "select nickname, scenario, total, title, style from runs where finished order by total desc limit 10;"
```

**Reset the hall of fame** (deletes all ranked runs; this cannot be undone):

```bash
psql "$DATABASE_URL" -c "delete from runs;"
```

**Delete one run** (you need `ADMIN_TOKEN` from Render → Environment):

```bash
curl -X DELETE -H "X-Admin-Token: <ADMIN_TOKEN>" https://<your-app>.onrender.com/api/admin/runs/<runId>
```

**Rotate secrets** at the end of the course: reset the Neon password, update `DATABASE_URL` on Render, and change `ADMIN_TOKEN`.

---

## N. Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| Page says "Waking up the server…" for a minute | Render free plan was asleep | Normal. Open the site 5 minutes before class. |
| `/api/health` shows `"persistent": false` | `DATABASE_URL` is not set | Step J2. |
| `/api/health/db` returns 503 `OperationalError` | Wrong string, wrong password, or missing `sslmode=require` | Copy the string again from Neon → Connect. |
| Build fails on Render with `psycopg` errors | Old `requirements.txt` | Make sure it lists `psycopg[binary]` and `sqlalchemy`. |
| "That answer was already received" | Two tabs, or a double tap | The page reloads the run automatically. Use one tab. |
| Everyone gets "Too many requests" | Very large class behind one IP | Raise the numbers in `LIMITS` in `app/security.py`. |
| League code "not found" | It expired (12 h) or was mistyped | Create a new league. Codes never use 0/O or 1/I. |
| The timer seems wrong on one phone | Phone clock is off | Not a problem: the page corrects it using the server clock. |
| Scores vanished after a deploy | Running without a database | Add `DATABASE_URL`, then play again. Lost scores can't be recovered. |
| Ranked mode on GitHub Pages shows an error | Pages can't run Python | Set `window.TWIN_API` in `static/config.js` to your Render address, and set `ALLOWED_ORIGINS` on Render to your Pages address. |

---

## O. Change and extend the game

**Change the scoring:** edit `SCORING` in `app/sim_engine.py`, run `pytest -q`, push. The *How to play* page reads the numbers from the server, so it updates by itself.

**Change the time limit:** `QUESTION_SECONDS` in `app/sim_engine.py` (arena) and `TIME_LIMIT` in `app/game.py` (quiz).

**Add an incident:**

1. Add its month to `SCHEDULE`.
2. Write its text and choices in `build_incident()`.
3. Write the consequences of each choice in `resolve()`, with a legal "lens" and a source from `SRC`.
4. Add a test in `tests/test_arena.py`.

**Add a scenario:** copy one entry in `SCENARIOS` and change the texts.

**Ideas for later**

- University login (OAuth/OIDC) for graded competitions.
- WebSockets for an instant projector update (needs a paid plan to be reliable).
- Team mode: groups play one run together.
- Export a league to CSV for the course page.

---

## Z. Reference: API, settings, files

**Arena API**

| Method | Path | Auth | What it does |
|---|---|---|---|
| GET | `/api/arena/info` | none | Rules, scoring numbers, scenarios |
| POST | `/api/arena/runs` | none | `{nickname, scenario, league}` → `{runId, token, view}` |
| GET | `/api/arena/runs/{id}` | `X-Run-Token` | Current state, open question with its deadline, or the final result |
| POST | `/api/arena/runs/{id}/reveal` | `X-Run-Token` | Show the next question and start its 25-s clock |
| POST | `/api/arena/runs/{id}/answer` | `X-Run-Token` | `{choice}` (or `null` when time is up) → outcome, months, result |
| DELETE | `/api/arena/runs/{id}` | `X-Run-Token` | Delete your own run |
| GET | `/api/arena/leaderboard?scenario=` | none | Hall of fame, top 20 |
| POST | `/api/leagues` | none | `{name, scenario}` → `{code, hostToken}` |
| GET | `/api/leagues/{code}` | none | Ranking and who is playing |
| POST | `/api/leagues/{code}/close` | `X-Host-Token` | Close the league and freeze the podium |
| POST | `/api/leagues/{code}/hide` | `X-Host-Token` | `{runId}`: remove a run from the league board |
| DELETE | `/api/admin/runs/{id}` | `X-Admin-Token` | Delete any run (only if `ADMIN_TOKEN` is set) |
| GET | `/api/health` | none | Server check (no database call) |
| GET | `/api/health/db` | none | Database check |

**Settings (environment variables)**

| Name | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | empty → SQLite file | Neon Postgres connection string. **Secret.** |
| `ADMIN_TOKEN` | empty → admin API off | Lets you delete any run. **Secret.** |
| `RETENTION_DAYS` | 30 | Runs older than this are deleted |
| `LEAGUE_HOURS` | 12 | How long a league code works |
| `ALLOWED_ORIGINS` | `*` | Only matters if the front end is hosted somewhere else |
| `TRUSTED_PROXY_HOPS` | 1 | Proxies that append to `X-Forwarded-For` (Render: 1) |

**Database tables**

- `leagues`: code, name, scenario, host token hash, closed, created, expires.
- `runs`: id, token hash, nickname, scenario, league code, full game state (JSON), version, phase, progress, total, credits left, average decision time, title, style, finished, hidden, timestamps.

---

**Sources for the hosting facts in this guide**

- Neon free plan limits: https://neon.com/faqs/free-plan-limits-and-quotas
- Render free instances: https://render.com/docs/free
- Render Blueprint `sync: false` and `generateValue`: https://render.com/docs/blueprint-spec

*Educational project. Not legal advice.*
