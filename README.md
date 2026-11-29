# Twin on Trial ⚖️

**An interactive multiplayer game about the legal issues and ethics of digital twins.**
Focus: **responsibility** (who answers when a twin gets it wrong?) and **transparency** (can people see and challenge what it does?).

The host shows the game on a projector. Friends and classmates join on their phones with a room code or a QR code, vote on real-style cases, divide the blame, and see the law behind each answer.

![Host lobby](docs/host-lobby.png)

| Phone: vote | Phone: split the blame | Host: class result + the law |
|---|---|---|
| ![](docs/phone-question.png) | ![](docs/phone-split.png) | ![](docs/host-reveal-split.png) |

---

## New: Digital Twin Ward 7, the 30-minute role-play (`/ward7.html`)

A hospital's digital twin cut a heart patient's medicine one night. Groups of 4 to 6 play the inquiry: twin developer, hospital, night nurse, sensor maker, the patient's daughter and the chair. Each round adds facts (responsibility, then transparency, then bias and a data deal), every role answers a different hard question in writing, and players check their reasoning against the real law with a reveal code. No multiple choice, no server: one self-contained page. Host screen: `/ward7.html#host`.

## Twin Arena, the ranked competition (`/arena.html`)

**25 seconds per decision. Highest score wins.** Everyone plays the same scenario on their own phone; the projector shows a QR code, a live leaderboard and the winners' podium.

- **9 design decisions + 8 incidents**, each with a **25-second clock kept by the server** (reloading the page does not stop it).
- **Score** = outcome (benefit, trust, low legal risk, ethics; up to 600) + credits left + speed bonus for good calls − overspend − timeouts. Ties go to more credits left, then faster decisions.
- **Decision-style profile** at the end: average and fastest decision, timeouts, impulsive answers, risky shortcuts, consistency with your own design, quality under pressure. (A game feature, not a psychological test.)
- **Scores are stored securely in Postgres** (free Neon database): hashed tokens, no e-mail or IP addresses, automatic deletion after 30 days, players can delete their own run.

| Phone: the 25-second clock | Projector: live league | Verdict and profile |
|---|---|---|
| ![](docs/arena-phone-timer.png) | ![](docs/arena-projector.png) | ![](docs/arena-verdict.png) |

**➡ Full step-by-step developer guide (database, security, Render, game day): [GUIDE.md](GUIDE.md)**

**QR code:** the league screen shows one automatically. For a printable poster: `python tools/make_qr_poster.py https://<your-app>.onrender.com/arena.html --league <CODE>`.

---

## Twin Architect, practice mode (`/simulator.html`)

**You are the developer.** Build a digital twin, run it, and defend it.

1. **Build.** Choose a twin: **CardioTwin** (hospital), **CityFlow** (smart city) or **FactoryMind** (factory). Spend 70 credits on 9 design decisions: data scope, consent, autonomy (show / predict / advise / act), transparency, decision logs, human oversight, security, bias testing and contracts. You can't afford everything, and whatever you don't spend is your emergency reserve.
2. **Run.** For 12 simulated months you watch the **physical system and its digital twin side by side**, with a live chart of the real signal against the twin's estimate. Eight incidents arrive: a faulty sensor, a person asking "why me?", a tempting data deal (in the city and factory twins it is a *banned* AI practice), a bias discovery, a cyberattack, a model update, a regulator's audit, and the end of a person's twin. An **evidence log** shows what you will (or won't) be able to prove.
3. **Defend.** The Review Board scores benefit, trust and legal risk, draws your **ethics profile** (privacy, fairness, transparency, accountability, human agency, benefit), gives you a title ("Responsible Twin Architect", "Defendant of the Year"…), and shows **which design choices would have changed the outcome**.

Every incident shows the **legal and ethical lens** and a clickable source: the Product Liability Directive, the AI Act, the GDPR, Dun & Bradstreet, Teller, Burr et al., and Favela & Amon.

| Design studio | Operations | Review Board |
|---|---|---|
| ![](docs/sim-studio.png) | ![](docs/sim-operations.png) | ![](docs/sim-verdict.png) |

`simulator.html` is a single self-contained file. It works offline (double-click it), on GitHub Pages, and on the FastAPI server.

**Classroom idea:** give each group a different twin. Ten minutes later, compare titles and ethics profiles, and discuss who got high benefit *and* low legal risk, and how.

---

## Features

- **Live multiplayer rooms.** Many games can run at the same time, each with its own 4-letter code and QR code.
- **Two kinds of rounds:**
  - **Case questions.** 25 seconds per question; the server rejects late answers. Fast correct answers earn more points (100 + up to 50 bonus).
  - **"Split the blame".** Everyone uses sliders to divide 100% of the responsibility between the parties. The class average is shown as a bar, followed by what the law actually says.
- **14 cases** covering autonomy levels, the "human guarantee", the liability vacuum, the new EU Product Liability Directive, "black box" evidence, SCHUFA, Dun & Bradstreet, counterfeit people, workplace twins and automation bias.
- **A class report at the end** showing the percentage correct per case, for discussion with the professor.
- **Solo mode and classroom mode (no phones).** Both also work on GitHub Pages.
- **Built to be light:** FastAPI back end, plain JavaScript front end, no build step. The live quiz needs no database; the ranked arena stores scores in Postgres (or a local SQLite file when you run it on your laptop).

---

## Run it on your laptop (2 minutes)

```bash
git clone https://github.com/<your-username>/twin-on-trial.git
cd twin-on-trial
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 (quiz) or http://localhost:8000/arena.html (ranked arena). Friends on the same Wi-Fi can join at `http://<your-laptop-ip>:8000`.

Locally, ranked scores go into `data/twin.db` (SQLite). No setup needed.

---

## Put it online so friends can play from anywhere

**GitHub stores the code, and a free host runs the FastAPI server.** GitHub Pages cannot run Python, so it can host only the solo version.

### Option A: Render (free, recommended, about 5 minutes)

This repo already contains `render.yaml`. Full details with screenshots-level steps: [GUIDE.md](GUIDE.md), sections H to J.

1. Create a free Postgres database on https://neon.com and copy its connection string (keep it secret).
2. Push this repo to your GitHub account.
3. Sign in at https://render.com with GitHub.
4. Click **New → Blueprint**, pick your `twin-on-trial` repo, paste the Neon string when Render asks for `DATABASE_URL`, then click **Apply**.
5. After the build, you get a link like `https://twin-on-trial.onrender.com`. Check `/api/health`: it must say `"persistent": true`.

Already deployed before? Add `DATABASE_URL` by hand under your service → **Environment** (Render ignores new secret values in an existing Blueprint).

Every `git push` redeploys automatically.

> **Free-plan note:** the server sleeps after about 15 minutes with no visitors, and the first visit after that takes about a minute to wake it. **Open the site a few minutes before class.** While a game is running, the players' phones keep it awake. Rooms are stored in memory, so a sleep or restart clears old rooms. That's fine for live games. Ranked arena scores are stored in Postgres, so they survive this.

### Option B: any Docker host (Fly.io, Railway, Koyeb, a VPS)

```bash
docker build -t twin-on-trial .
docker run -p 8000:8000 twin-on-trial
```

Use **one** instance with **one** worker, because live-quiz rooms live in memory. Pass `-e DATABASE_URL=...` so ranked scores are stored in Postgres.

### Option C: GitHub Pages (solo and classroom modes only)

1. Go to **Settings → Pages → Source: GitHub Actions**.
2. Push to `main`. The workflow `.github/workflows/pages.yml` publishes the `static/` folder.
3. Optional: to enable live games from the Pages site too, edit `static/config.js`:
   ```js
   window.TWIN_API = "https://twin-on-trial.onrender.com";   // your Render address
   ```

---

## How to run a session (about 8 minutes for the quick game)

1. Open the site on the projector laptop and click **Create a game**.
2. Everyone scans the QR code (or types the room code) and picks a nickname.
3. Click **Start quick (6 cases)** or **Start full (14 cases)**.
4. For each case, wait until the screen says *"everyone is in!"*, click **Reveal answer**, discuss for 30 seconds, then click **Next question**.
5. At the end, use the **Class report** to discuss which cases were hardest.

---

## Change the questions

All the content is in **`static/questions.json`**:

```json
{
  "id": "q3", "type": "choice", "quick": true, "topic": "Responsibility",
  "case": "Short story of the situation...",
  "question": "Who can be held responsible?",
  "options": ["A", "B", "C", "D"],
  "answer": 3,
  "explain": "Why, in plain English.",
  "source": "Burr et al. (2026), AI & Society",
  "url": "https://doi.org/10.1007/s00146-025-02833-6"
}
```

- `"answer": null` turns a question into an **opinion poll** with no right answer.
- `"type": "split"` makes a **split-the-blame** round. The options become the parties.
- `"quick": true` includes the question in the quick game.

Run `pytest` after editing to check that everything still works.

---

## Project structure

```
app/
  game.py        live quiz: rooms, players, scoring (pure Python, tested)
  sim_engine.py  Twin Arena rules: scenarios, incidents, 25-s clock, scoring, decision profile
  db.py          database tables (runs, leagues), hashed tokens, rankings, retention
  security.py    rate limits, nickname cleaning, security headers
  main.py        FastAPI routes + serves the front end
static/
  index.html     single-page app shell (live quiz)
  arena.html     Twin Arena: ranked mode, league projector, hall of fame (+ arena.js, arena.css)
  simulator.html Twin Architect practice mode (self-contained)
  app.js         host, player, solo and classroom views (plain JS)
  style.css      styles
  questions.json all cases, answers, explanations and sources
  config.js      optional address of the API (for GitHub Pages)
  vendor/qrcode.js  QR code generator (MIT)
tests/test_game.py  tests/test_arena.py
GUIDE.md  render.yaml  Dockerfile  .env.example  .github/workflows/{tests,pages}.yml
```

### API

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/api/health` | anyone | server check |
| POST | `/api/rooms` | host | create a room → `{code, hostToken}` |
| POST | `/api/rooms/{code}/join` | player | `{name}` → `{pid}` |
| GET | `/api/rooms/{code}/state?pid=` | all | current state (host sends `X-Host-Token`) |
| POST | `/api/rooms/{code}/answer` | player | `{pid, choice}` or `{pid, split:[...]}` |
| POST | `/api/rooms/{code}/control` | host | `{action: start/reveal/leaderboard/next/end/lobby, quick}` |

The arena and league endpoints (`/api/arena/...`, `/api/leagues/...`) are listed in [GUIDE.md, section Z](GUIDE.md#z-reference-api-settings-files).

Interactive API docs: `/docs` (FastAPI Swagger UI).

**Design choice:** clients poll the server once a second instead of using WebSockets. That keeps working on free hosting, where WebSocket connections can be dropped, and it is plenty for a class of 100+ players.

---

## Sources behind the answers

- Teller, M. (2021). Legal aspects related to digital twin. *Phil. Trans. R. Soc. A*, 379(2207), 20210023. https://doi.org/10.1098/rsta.2021.0023
- Burr, C. D. et al. (2026). Realising the digital twin. *AI & Society*. https://doi.org/10.1007/s00146-025-02833-6
- Favela, L. H. & Amon, M. J. (2023). The ethics of human digital twins. IEEE DTPI 2023. https://doi.org/10.1109/DTPI59677.2023.10365409
- University of Bath IPR (2026). Who is accountable when a digital twin gets it wrong? https://www.bath.ac.uk/publications/who-is-accountable-when-a-digital-twin-gets-it-wrong/
- Directive (EU) 2024/2853 on liability for defective products. https://eur-lex.europa.eu/eli/dir/2024/2853/oj
- Regulation (EU) 2024/1689 (AI Act). https://eur-lex.europa.eu/eli/reg/2024/1689/oj
- CJEU C-634/21 *SCHUFA* (2023). https://curia.europa.eu/juris/liste.jsf?num=C-634/21
- CJEU C-203/22 *Dun & Bradstreet Austria* (2025). https://curia.europa.eu/juris/liste.jsf?num=C-203/22

*Educational project. Not legal advice.* Code: MIT License.
