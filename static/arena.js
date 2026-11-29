/* Twin Arena – ranked, timed simulation (plain JavaScript, no build step).
   The server owns the clock and the score. This page only shows what the server sends. */
"use strict";

const API = (window.TWIN_API || "").replace(/\/+$/, "");
const app = document.getElementById("app");
const params = new URLSearchParams(location.search);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const $ = id => document.getElementById(id);
const sleep = ms => new Promise(r => setTimeout(r, ms));

let INFO = null;          // rules from /api/arena/info
let run = null;           // { runId, token, nickname, league, view, budgetLeft }
let timers = [];
let keyHandler = null;
let clockOffset = 0;      // server time minus this device's time, in seconds
let hofScenario = "health";

const ACTIONS = {};
document.addEventListener("click", e => {
  const el = e.target.closest("[data-act]");
  if (!el || el.disabled) return;
  const fn = ACTIONS[el.dataset.act];
  if (fn) { e.preventDefault(); fn(el.dataset.arg, el); }
});
document.addEventListener("keydown", e => {
  if (!keyHandler || e.target.matches("input, select, textarea") || e.ctrlKey || e.metaKey || e.altKey) return;
  keyHandler(e);
});

function clearTimers() { timers.forEach(t => { clearInterval(t); clearTimeout(t); }); timers = []; keyHandler = null; }
function render(html) { clearTimers(); app.innerHTML = html; window.scrollTo(0, 0); }
function toast(msg) { const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t); setTimeout(() => t.remove(), 2600); }
function serverNow() { return Date.now() / 1000 + clockOffset; }
function syncClock(now) { if (typeof now === "number") clockOffset = now - Date.now() / 1000; }

const store = {
  get(k) { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode: fine */ } },
  del(k) { try { localStorage.removeItem(k); } catch (e) { /* ignore */ } },
};

async function api(path, { method, body, runToken, hostToken, timeout = 20000 } = {}) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeout);
  const headers = { "Content-Type": "application/json" };
  if (runToken) headers["X-Run-Token"] = runToken;
  if (hostToken) headers["X-Host-Token"] = hostToken;
  try {
    const r = await fetch(API + path, { method: method || (body ? "POST" : "GET"), headers, body: body ? JSON.stringify(body) : undefined, signal: ctrl.signal, cache: "no-store" });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(j.error || (j.detail ? "Please check your input." : "Request failed (" + r.status + ")")); e.status = r.status; throw e; }
    return j;
  } catch (e) {
    if (e.name === "AbortError") { const x = new Error("The server is not answering. It may be waking up: try again in a moment."); x.status = 0; throw x; }
    throw e;
  } finally { clearTimeout(t); }
}
const runApi = (path, opts = {}) => api(`/api/arena/runs/${run.runId}${path}`, Object.assign({ runToken: run.token }, opts));

/* ------------------------------------------------------------------ shared pieces */
const SCN_ICON = { health: "♥", city: "▦", factory: "⚙" };
function scenarioName(k) { return INFO && INFO.scenarios[k] ? INFO.scenarios[k].name : k; }
function fmt(n) { return n === null || n === undefined ? "–" : n; }
function signed(n) { return (n > 0 ? "+" : "") + n; }

function hud(k, budgetLeft) {
  const inDesign = !run || run.view.phase === "design";
  const credits = inDesign ? (budgetLeft ?? run.budgetLeft ?? INFO.budget) : k.reserve;
  return `<div class="hud">
    <div class="kpi"><div class="l">${inDesign ? "Budget left" : "Credits"}</div><div class="v" id="k-r" style="color:${credits < 0 ? "var(--bad)" : "var(--amber)"}">${credits}</div></div>
    <div class="kpi"><div class="l">Trust</div><div class="v" id="k-t">${k.trust}</div></div>
    <div class="kpi ${k.legal >= 60 ? "warn" : ""}"><div class="l">Legal risk</div><div class="v" id="k-l">${k.legal}</div></div>
    <div class="kpi"><div class="l">Benefit</div><div class="v" id="k-b">${Math.round(k.benefit)}</div></div>
    <div class="kpi"><div class="l">Accuracy</div><div class="v" id="k-a">${k.accuracy}</div></div>
  </div>`;
}
function progressBar(p) {
  const total = p.total, done = p.answered;
  return `<div class="plabel"><span>Question ${Math.min(done + 1, total)} of ${total}</span>${run.view.phase === "design" ? "<span>Design phase</span>" : `<span>Month ${run.view.kpis.month} of 12</span>`}</div><div class="steps">${Array.from({ length: total }, (_, i) => `<span class="${i < done ? "done" : i === done ? "now" : ""}"></span>`).join("")}</div>`;
}
function monthTrack(month) {
  return `<div class="track">${Array.from({ length: 12 }, (_, i) => `<div class="${i < month ? "done" : ""} ${INFO.incidentMonths.includes(i + 1) ? "inc" : ""}" title="Month ${i + 1}"></div>`).join("")}</div>`;
}
function feed(log) {
  return `<div class="feed">${(log || []).map(l => `<div class="${esc(l.kind)}">${esc(l.text)}</div>`).join("")}</div>`;
}
function srcLink(src) { return src ? ` <a href="${esc(src[1])}" target="_blank" rel="noopener noreferrer">${esc(src[0])}</a>` : ""; }
function errorBox(e, retryAct) {
  return `<div class="error">${esc(e.message)}</div>${retryAct ? `<button class="btn ghost" data-act="${retryAct}">Try again</button>` : ""}`;
}

/* ------------------------------------------------------------------ home */
function home(msg = "") {
  const saved = store.get("arena_run");
  const nick = (store.get("arena_nick") || "");
  const league = (params.get("league") || "").toUpperCase();
  render(`
    <div class="kicker">Ranked mode · ${INFO.seconds} seconds per decision</div>
    <h1>Twin <em>Arena</em></h1>
    <p class="lead">You are the lead developer of a digital twin. Design it on a ${INFO.budget}-credit budget, then run it for ${INFO.months} months of incidents.
      Every decision has a <b>${INFO.seconds}-second clock</b> kept by the server. Highest score wins. Ties go to more credits left, then faster decisions.</p>
    ${saved ? `<div class="panel" style="margin-bottom:16px"><div class="row"><div><b>You have a run in progress</b> <span class="muted">as ${esc(saved.nickname)}</span><div class="small muted">The clock keeps running on the server even when you leave.</div></div><span class="spacer"></span>
      <button class="btn" data-act="resume">Resume</button><button class="btn ghost" data-act="forget">Start fresh</button></div></div>` : ""}
    <div class="grid g2">
      <div class="panel">
        <label for="nick">Your gamer tag</label>
        <input id="nick" maxlength="24" autocomplete="off" spellcheck="false" placeholder="e.g. NeonJurist" value="${esc(nick)}">
        <div style="height:12px"></div>
        <label for="league">League code <span class="muted">(optional: from your host's screen)</span></label>
        <input id="league" maxlength="5" autocomplete="off" spellcheck="false" placeholder="e.g. K7QX2" value="${esc(league)}" style="text-transform:uppercase;letter-spacing:.2em">
        <div style="height:14px"></div>
        <label>Scenario <span class="muted" id="scnote"></span></label>
        <div class="grid g3" id="scen">${Object.entries(INFO.scenarios).map(([k, s], i) => `
          <button class="scen ${i === 0 ? "on" : ""}" data-act="pickScen" data-arg="${k}"><div class="nm">${SCN_ICON[k] || ""} ${esc(s.name)}</div><div class="wh">${esc(s.where)}</div><div class="small">${esc(s.tagline)}</div></button>`).join("")}
        </div>
        <div id="err">${msg ? `<div class="error">${esc(msg)}</div>` : ""}</div>
        <div style="height:14px"></div>
        <button class="btn big" data-act="start" id="startBtn">Enter the arena</button>
        <p class="small muted">We store your gamer tag, your choices, timings and score for up to ${Math.round(INFO.retentionDays)} days. No e-mail, no IP address. You can delete your run when it ends.</p>
      </div>
      <div class="panel">
        <h3>How a run works</h3>
        <ul class="clean">
          <li><b>9 design decisions</b>: data, consent, autonomy, explanations, logs, oversight, security, bias tests, contracts. Each costs credits.</li>
          <li><b>12 months live</b> with <b>8 incidents</b>: sensor faults, "why me?" requests, tempting offers, attacks, audits.</li>
          <li>Each question opens with a <b>${INFO.seconds}-second</b> timer. Miss it and the situation decides for you, with a penalty.</li>
          <li>Answer with the mouse, a tap, or the keys <kbd>1</kbd>–<kbd>4</kbd>. <kbd>Enter</kbd> continues.</li>
          <li>At the end: your score, your rank, and a <b>decision-style profile</b> (speed, risk-taking, consistency under pressure).</li>
        </ul>
        <div class="row" style="margin-top:14px"><button class="btn ghost" data-act="howto">Full rules and scoring</button><a class="btn ghost" href="simulator.html">Practise without a clock</a></div>
      </div>
    </div>`);
  run = null;
  const setLeagueMode = () => {
    const has = $("league").value.trim().length > 0;
    $("scnote").textContent = has ? "(the league host picks the scenario)" : "";
    $("scen").style.opacity = has ? .35 : 1;
  };
  $("league").addEventListener("input", setLeagueMode); setLeagueMode();
  $("nick").addEventListener("keydown", e => { if (e.key === "Enter") ACTIONS.start(); });
  $("league").addEventListener("keydown", e => { if (e.key === "Enter") ACTIONS.start(); });
  if (!nick) $("nick").focus();
}
ACTIONS.home = () => { history.replaceState(null, "", location.pathname); home(); };
ACTIONS.pickScen = k => { document.querySelectorAll(".scen").forEach(b => b.classList.toggle("on", b.dataset.arg === k)); };
ACTIONS.forget = () => { store.del("arena_run"); home(); };
ACTIONS.start = async () => {
  const nickname = $("nick").value.trim(), league = $("league").value.trim().toUpperCase();
  const scenario = (document.querySelector(".scen.on") || {}).dataset?.arg;
  if (nickname.length < 2) { $("err").innerHTML = `<div class="error">Pick a gamer tag with at least 2 letters.</div>`; return; }
  $("startBtn").disabled = true; $("startBtn").innerHTML = `<span class="spinner"></span> Starting…`;
  try {
    const r = await api("/api/arena/runs", { body: { nickname, scenario: league ? null : scenario, league: league || null } });
    store.set("arena_nick", nickname);
    run = { runId: r.runId, token: r.token, nickname: r.view.nickname, league: r.view.league, view: r.view };
    store.set("arena_run", { runId: run.runId, token: run.token, nickname: run.nickname });
    syncClock(r.view.now);
    briefing();
  } catch (e) { $("err").innerHTML = `<div class="error">${esc(e.message)}</div>`; $("startBtn").disabled = false; $("startBtn").textContent = "Enter the arena"; }
};
ACTIONS.resume = async () => {
  const saved = store.get("arena_run");
  if (!saved) return home();
  app.innerHTML = `<p class="muted"><span class="spinner"></span> Loading your run…</p>`;
  try {
    run = Object.assign({}, saved);
    const v = await runApi("");
    adoptView(v); continueRun();
  } catch (e) {
    if (e.status === 404) { store.del("arena_run"); return home("That run no longer exists (runs are deleted after the retention period)."); }
    render(errorBox(e, "resume"));
  }
};
function adoptView(v) {
  run.view = v; run.nickname = v.nickname; run.league = v.league; run.answered = v.progress.answered; syncClock(v.now);
}
function continueRun() {
  const v = run.view;
  if (v.phase === "done") return verdict(v.result, v.rank);
  if (v.pending) return showQuestion(v.pending);
  ready(false);
}

/* ------------------------------------------------------------------ briefing and ready screens */
function briefing() {
  const s = run.view.scenarioInfo;
  render(`<div class="ready">
    <div class="kicker">${run.league ? "League " + esc(run.league) + " · " : ""}Your mission</div>
    <div class="big">${esc(s.name)} <span class="muted">· ${esc(s.where)}</span></div>
    <p class="lead" style="margin:0 auto 16px">${esc(s.tagline)} You have <b>${INFO.budget} credits</b>. Spend them on the design, but keep a reserve: incidents cost credits too, and overspending loses points.</p>
    <p class="muted">${INFO.designQuestions} design decisions, then ${INFO.incidents} incidents. ${INFO.seconds} seconds each. The clock starts when you press Start.</p>
    <button class="btn big" data-act="reveal" id="go">Start the first decision <kbd>Enter</kbd></button>
  </div>`);
  keyHandler = e => { if (e.key === "Enter") ACTIONS.reveal(); };
}
function ready(auto) {
  const v = run.view, design = v.phase === "design";
  const label = design ? `Design decision ${v.progress.design + 1} of ${v.progress.designTotal}` : `Month ${v.kpis.month}: incident`;
  render(`${hud(v.kpis)}${progressBar(v.progress)}${design ? "" : monthTrack(v.kpis.month)}
    <div class="ready panel">
      <div class="kicker">Next up</div>
      <div class="big">${esc(label)}</div>
      <p class="muted">${design ? "Choose a module for your twin." : "Something has happened. You have " + INFO.seconds + " seconds to respond."}</p>
      ${auto ? `<div class="count" id="cd">3</div>` : ""}
      <button class="btn big" data-act="reveal" id="go">${auto ? "Go now" : "Start the clock"} <kbd>Enter</kbd></button>
    </div>`);
  keyHandler = e => { if (e.key === "Enter") ACTIONS.reveal(); };
  if (auto) {
    let n = 3;
    timers.push(setInterval(() => { n -= 1; if ($("cd")) $("cd").textContent = n; if (n <= 0) ACTIONS.reveal(); }, 800));
  }
}
let revealing = false;
ACTIONS.reveal = async () => {
  if (revealing) return; revealing = true;
  clearTimers();
  const btn = $("go"); if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spinner"></span>`; }
  try {
    const r = await runApi("/reveal", { body: {} });
    run.view.kpis = r.kpis; run.view.progress = r.progress; run.view.log = r.log; run.answered = r.progress.answered;
    showQuestion(r.question);
  } catch (e) {
    if (e.status === 400 || e.status === 409) { revealing = false; return ACTIONS.resume(); }
    app.insertAdjacentHTML("beforeend", errorBox(e, "reveal"));
  } finally { revealing = false; }
};

/* ------------------------------------------------------------------ the 25-second question */
const C = 2 * Math.PI * 44;
function showQuestion(q) {
  syncClock(q.now);
  const total = INFO.seconds, design = q.type === "design";
  if (design) run.budgetLeft = q.budgetLeft;
  const items = design ? q.options : q.choices;
  const opts = items.map((o, i) => {
    const off = design && !o.affordable;
    return `<button class="opt" data-act="choose" data-arg="${esc(o.id)}" ${off ? "disabled" : ""} id="o-${esc(o.id)}">
      <span class="k">${i + 1}</span><span><div class="t">${esc(design ? o.t : o.b)}</div><div class="d">${esc(design ? o.d : o.s)}${off ? " · can't afford it and still finish the design" : ""}</div></span>
      ${design ? `<span class="c">${o.cost} cr</span>` : ""}</button>`;
  }).join("");
  render(`${hud(run.view.kpis, design ? q.budgetLeft : undefined)}${progressBar(run.view.progress)}${design ? "" : monthTrack(run.view.kpis.month)}
    <div class="qwrap">
      <div>
        <div class="kicker">${design ? `Design ${q.index + 1} of ${q.total}` : `Month ${q.month} · incident`}</div>
        <div class="qtext">${esc(design ? q.q : q.title)}</div>
        <p class="why">${esc(design ? q.why : q.text)}</p>
        <div class="opts">${opts}</div>
        <div id="qerr"></div>
      </div>
      <div class="ring" id="ring">
        <svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="44" fill="none" stroke="#182340" stroke-width="8"/>
          <circle id="arc" cx="50" cy="50" r="44" fill="none" stroke="#22D3EE" stroke-width="8" stroke-linecap="round" stroke-dasharray="${C}" stroke-dashoffset="0"/></svg>
        <div class="num" id="secs">${total}</div><div class="lbl">seconds</div>
      </div>
    </div>`);
  let sent = false;
  const choose = id => {
    if (sent) return; sent = true; clearTimers();
    document.querySelectorAll(".opt").forEach(b => { b.disabled = true; });
    if (id && $("o-" + id)) $("o-" + id).classList.add("picked");
    submit(id);
  };
  ACTIONS.choose = id => choose(id);
  const tick = () => {
    const rem = q.deadline - serverNow();
    const shown = Math.max(0, Math.ceil(rem));
    if ($("secs")) $("secs").textContent = shown;
    const arc = $("arc");
    if (arc) {
      arc.setAttribute("stroke-dashoffset", String(C * (1 - Math.max(0, rem) / total)));
      arc.setAttribute("stroke", rem <= 4 ? "#F87171" : rem <= 8 ? "#FBBF24" : "#22D3EE");
    }
    const ring = $("ring"); if (ring) { ring.classList.toggle("warn", rem <= 8 && rem > 4); ring.classList.toggle("crit", rem <= 4); }
    if (rem <= 0 && !sent) choose(null);
  };
  tick(); timers.push(setInterval(tick, 100));
  keyHandler = e => {
    const n = parseInt(e.key, 10);
    if (n >= 1 && n <= items.length) { const o = items[n - 1]; if (!(design && !o.affordable)) choose(o.id); }
  };
}
async function submit(choice, attempt = 0) {
  try {
    const r = await runApi("/answer", { body: { choice } });
    run.answered = r.progress.answered;
    run.view.kpis = r.kpis; run.view.phase = r.next; run.view.progress = r.progress; run.view.log = r.log;
    if (r.result) { run.view.result = r.result; run.view.rank = r.rank; }
    afterAnswer(r);
  } catch (e) {
    if (e.status === 409 || e.status === 400) return ACTIONS.resume();      // already answered elsewhere: reload the run
    if (attempt < 2) { await sleep(800); return submit(choice, attempt + 1); }
    $("qerr").innerHTML = `<div class="error">${esc(e.message)}</div><button class="btn ghost" data-act="resume">Reload my run</button>`;
  }
}

/* ------------------------------------------------------------------ after an answer */
function afterAnswer(r) {
  if (r.type === "design") {
    run.budgetLeft = r.budgetLeft;
    if (r.launch) return launch(r);
    if (r.timedOut) {
      render(`${hud(run.view.kpis, r.budgetLeft)}${progressBar(run.view.progress)}
        <div class="panel out bad"><span class="chip bad">TIME'S UP · −${INFO.scoring.timeout_design}</span><h2>The cheapest option was chosen for you: ${esc(r.label)}</h2>
        <p class="muted">Under pressure, a good-enough decision beats no decision.</p><button class="btn" data-act="next" id="go">Continue <kbd>Enter</kbd></button></div>`);
      keyHandler = e => { if (e.key === "Enter") ACTIONS.next(); };
      return;
    }
    toast(`Locked in: ${r.label}`);
    return ready(true);
  }
  outcome(r);
}
ACTIONS.next = () => ready(run.view.phase === "design");

function deltaChips(d, speed) {
  const parts = [["Benefit", d.B, 1], ["Trust", d.T, 1], ["Legal risk", d.L, -1], ["Credits", d.R, 1]].filter(x => x[1]);
  return `<div class="deltas">${parts.map(([n, v, good]) => `<span class="delta ${v * good > 0 ? "up" : "down"}">${n} ${signed(v)}</span>`).join("")}
    ${speed ? `<span class="delta up">Speed bonus +${speed}</span>` : ""}</div>`;
}
function outcome(r) {
  const kind = r.timedOut ? "bad" : r.kind;
  const tag = r.timedOut ? `TIME'S UP · −${INFO.scoring.timeout_incident}` : { good: "GOOD CALL", mixed: "MIXED", bad: "COSTLY" }[kind];
  render(`${hud(run.view.kpis)}${progressBar(run.view.progress)}${monthTrack(run.view.kpis.month)}
    <div class="panel out ${kind}">
      <span class="chip ${kind}">${tag}</span>
      <h2 style="margin-top:8px">${esc(r.title)}</h2>
      <p><b>Your decision:</b> ${esc(r.label)}</p>
      <p>${esc(r.text)}</p>
      ${deltaChips(r.d, r.speedBonus)}
      <div class="lens"><b>The law and the research:</b> ${esc(r.lens)}${srcLink(r.src)}</div>
      <div style="height:14px"></div>
      <button class="btn" data-act="months" id="go">${r.next === "done" ? "See the verdict" : "Run the next months"} <kbd>Enter</kbd></button>
    </div>`);
  run.lastFrames = r.frames; run.lastLog = r.log;
  keyHandler = e => { if (e.key === "Enter") ACTIONS.months(); };
}
ACTIONS.months = () => playMonths(run.lastFrames, run.lastLog);

function launch(r) {
  const flags = r.launch.flags || [];
  const label = { logs: "Decision logs", oversight: "Human oversight", explain: "Explanations", open: "Open model", consent: "Clear consent", dpia: "Impact assessment",
    security: "Security by design", bias: "Bias testing", contract: "Negotiated contract", act: "Acts by itself", advise: "Advises", thirdParty: "Bought-in data" };
  render(`${hud(r.launch)}${progressBar(run.view.progress)}
    <div class="panel"><div class="kicker">Design locked</div><h2>${esc(run.view.scenarioInfo.name)} goes live</h2>
      <p class="muted">Your twin has these features. You start with <b>${r.launch.reserve} credits</b> in reserve.</p>
      <div class="row">${flags.map(f => `<span class="chip cyan">${esc(label[f] || f)}</span>`).join("") || `<span class="muted">No safeguards at all.</span>`}</div>
      <div style="height:14px"></div><button class="btn" data-act="months" id="go">Go live <kbd>Enter</kbd></button></div>`);
  run.lastFrames = r.frames; run.lastLog = r.log;
  keyHandler = e => { if (e.key === "Enter") ACTIONS.months(); };
}

async function playMonths(frames, log) {
  frames = frames || [];
  render(`${hud(frames[0] || run.view.kpis)}${progressBar(run.view.progress)}<div id="trk">${monthTrack((frames[0] || run.view.kpis).month - 1)}</div>
    <div class="panel"><div class="kicker" id="mlabel">Running…</div>${feed(log)}</div>`);
  const token = {}; run.anim = token;
  for (const f of frames) {
    if (run.anim !== token) return;
    const set = (id, v) => { if ($(id)) $(id).textContent = v; };
    set("k-t", f.trust); set("k-l", f.legal); set("k-b", Math.round(f.benefit)); set("k-a", f.accuracy); set("k-r", f.reserve);
    if ($("trk")) $("trk").innerHTML = monthTrack(f.month);
    if ($("mlabel")) $("mlabel").textContent = `Month ${f.month}${f.paused ? " · twin paused" : ""}`;
    await sleep(380);
  }
  if (run.anim !== token) return;
  if (run.view.phase === "done") {
    try { const v = await runApi(""); adoptView(v); } catch (e) { /* use what we have */ }
    return verdict(run.view.result, run.view.rank);
  }
  ready(false);
}

/* ------------------------------------------------------------------ verdict */
function verdict(res, rank) {
  if (!res) return ACTIONS.resume();
  store.del("arena_run");
  const b = res.breakdown, cg = res.cognition, sc = INFO.scoring;
  const rows = [
    ["Outcome", "benefit, trust, low legal risk and ethics", b.outcome],
    ["Credits bonus", `${sc.credit_points} per credit left (max ${sc.credit_cap})`, b.credits],
    ["Overspend", `−${sc.overspend_points} per credit below zero`, b.overspend],
    ["Speed bonus", "fast, good incident decisions", b.speed],
    ["Timeouts", "questions where time ran out", b.timeouts],
  ];
  const stat = (v, l) => `<div class="stat"><div class="v">${v}</div><div class="l">${l}</div></div>`;
  const rk = rank || {};
  render(`
    <div class="grid g2">
      <div class="panel" style="text-align:center">
        <div class="kicker">${esc(res.scenario)} · ${esc(run ? run.nickname : "")}</div>
        <div class="score" id="score">0</div>
        <h2 style="margin:6px 0">${esc(res.title)}</h2>
        <p class="muted">${esc(res.line)}</p>
        <div class="row" style="justify-content:center">
          ${rk.league ? `<span class="chip cyan">League: #${rk.league.rank} of ${rk.league.of}</span>` : ""}
          ${rk.global ? `<span class="chip">All-time: #${rk.global.rank} of ${rk.global.of}</span>` : ""}
          <span class="chip">${res.reserve} credits left</span>
        </div>
      </div>
      <div class="panel"><h3>How your score adds up</h3>
        <table>${rows.map(r => `<tr><td><b>${r[0]}</b><div class="small muted">${r[1]}</div></td><td class="n">${signed(r[2])}</td></tr>`).join("")}
          <tr class="total"><td>Total</td><td class="n">${res.total}</td></tr></table></div>
    </div>
    <div style="height:16px"></div>
    <div class="grid g2">
      <div class="panel"><div class="kicker">Decision-style profile</div><div class="style">${esc(cg.style)}</div><p class="muted">${esc(cg.styleText)}</p>
        <div class="grid g3" style="grid-template-columns:repeat(4,1fr)">
          ${stat(fmt(cg.avgSeconds) + "s", "average decision")}${stat(cg.fastest === null ? "–" : cg.fastest.toFixed(1) + "s", "fastest")}
          ${stat(cg.timeouts, "timeouts")}${stat(cg.impulsive, "answers under 3 s")}
          ${stat(cg.riskTaking + "%", "risky shortcuts")}${stat(cg.consistency === null ? "–" : cg.consistency + "%", "acted on your own design values")}
          ${stat(cg.underPressure === null ? "–" : cg.underPressure + "%", "good calls with < 8 s left")}${stat(cg.slowest === null ? "–" : cg.slowest.toFixed(1) + "s", "slowest")}
        </div><p class="small muted">${esc(cg.note)}</p></div>
      <div class="panel"><div class="kicker">Ethics scorecard</div>
        ${res.ethics.map(([n, v]) => `<div class="row" style="margin:7px 0"><span style="width:120px">${esc(n)}</span><div class="bar" style="flex:1"><div style="width:${v}%"></div></div><b style="width:34px;text-align:right">${v}</b></div>`).join("")}
        <div class="grid g3" style="grid-template-columns:repeat(3,1fr);margin-top:12px">${stat(res.benefit, esc(res.benefitUnit))}${stat(res.trust, "trust")}${stat(res.legal, "legal risk")}</div></div>
    </div>
    <div style="height:16px"></div>
    <div class="grid g2">
      <div class="panel"><h3 style="color:var(--good)">What worked</h3><ul class="clean">${res.goods.map(g => `<li>${esc(g)}</li>`).join("") || "<li class='muted'>Nothing yet.</li>"}</ul>
        <h3 style="color:var(--bad);margin-top:14px">What went wrong</h3><ul class="clean">${res.bads.map(g => `<li>${esc(g)}</li>`).join("") || "<li class='muted'>Nothing. Impressive.</li>"}</ul></div>
      <div class="panel"><h3>What would have helped most</h3>${res.tips.length ? `<ul class="clean">${res.tips.map(t => `<li><b>${esc(t.what)}</b> (${t.cost} credits) ${esc(t.why)} <span class="muted">≈ ${t.points} risk points</span></li>`).join("")}</ul>` : `<p class="muted">No missing safeguards cost you anything.</p>`}
        <div class="row" style="margin-top:16px">
          <button class="btn" data-act="again">Play again</button>
          ${run && run.league ? `<button class="btn ghost" data-act="board" data-arg="${esc(run.league)}">League board</button>` : ""}
          <button class="btn ghost" data-act="hof" data-arg="${esc(run ? run.view.scenario : "health")}">Hall of fame</button>
          <button class="btn ghost" data-act="copy">Copy result</button>
          <button class="btn ghost" data-act="erase">Delete my data</button>
        </div></div>
    </div>`);
  const target = res.total, t0 = performance.now();
  const step = now => { const p = Math.min(1, (now - t0) / 1200); if ($("score")) $("score").textContent = Math.round(target * (1 - Math.pow(1 - p, 3))); if (p < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
  run.copy = `Twin Arena · ${res.scenario} · ${res.total} points · ${res.title} · ${cg.style}` + (rk.league ? ` · league #${rk.league.rank}/${rk.league.of}` : "");
}
ACTIONS.again = () => { run = null; home(); };
ACTIONS.copy = async () => { try { await navigator.clipboard.writeText(run.copy); toast("Copied"); } catch (e) { toast(run.copy); } };
ACTIONS.erase = async () => {
  if (!confirm("Delete this run from the server? Your score disappears from every leaderboard. This cannot be undone.")) return;
  try { await runApi("", { method: "DELETE" }); toast("Your run was deleted."); run = null; home(); } catch (e) { toast(e.message); }
};

/* ------------------------------------------------------------------ how to play */
function howto() {
  const s = INFO.scoring;
  render(`<div class="kicker">Rules</div><h1 style="font-size:clamp(30px,4vw,46px)">How to play and how scoring works</h1>
    <div class="grid g2">
      <div class="panel"><h3>1 · Play</h3><ol class="clean">
        <li>Enter a gamer tag. To compete with your class, type the <b>league code</b> from the host's screen (or scan the QR code).</li>
        <li><b>Design phase:</b> ${INFO.designQuestions} decisions. Each module costs credits from a ${INFO.budget}-credit budget. Options you can't afford are greyed out.</li>
        <li><b>Live phase:</b> the twin runs for ${INFO.months} months. In ${INFO.incidents} of them an incident pops up and you choose how to respond.</li>
        <li>Each question has <b>${INFO.seconds} seconds</b>. The clock starts when you press <i>Start</i>, and it is kept by the server: reloading the page does not stop it.</li>
        <li>Use <kbd>1</kbd>–<kbd>4</kbd> to answer and <kbd>Enter</kbd> to continue.</li>
        <li>At the end you get your score, your rank and your decision-style profile.</li></ol></div>
      <div class="panel"><h3>2 · Score</h3><table>
        <tr><th>Part</th><th>Rule</th><th class="n">Points</th></tr>
        <tr><td><b>Outcome</b></td><td>30% benefit + 25% trust + 30% low legal risk + 15% ethics</td><td class="n">0 to ${s.outcome_max}</td></tr>
        <tr><td><b>Credits bonus</b></td><td>for each credit left at the end</td><td class="n">+${s.credit_points} each, max +${s.credit_cap}</td></tr>
        <tr><td><b>Overspend</b></td><td>for each credit below zero</td><td class="n">−${s.overspend_points} each</td></tr>
        <tr><td><b>Speed bonus</b></td><td>incidents with a <i>good</i> outcome: ${s.speed_max} × time left ÷ ${INFO.seconds}</td><td class="n">up to +${s.speed_max} each</td></tr>
        <tr><td><b>Design timeout</b></td><td>the cheapest option is picked for you</td><td class="n">−${s.timeout_design}</td></tr>
        <tr><td><b>Incident timeout</b></td><td>"you froze": legal risk rises, trust falls</td><td class="n">−${s.timeout_incident}</td></tr>
      </table><p class="small muted">An answer must reach the server within ${INFO.seconds} s plus ${INFO.grace} s for network delay.</p></div>
      <div class="panel"><h3>3 · Win</h3><ol class="clean">
        <li>The <b>highest total</b> wins.</li><li>Tie? <b>More credits left</b> wins.</li><li>Still tied? The <b>faster average decision time</b> wins.</li><li>Still tied? Whoever <b>finished first</b>.</li></ol>
        <p class="muted">The best runs score around 500. Buying every safeguard leaves no reserve for incidents; buying none makes incidents expensive. The best players balance both.</p></div>
      <div class="panel"><h3>4 · Your decision-style profile</h3><ul class="clean">
        <li><b>Average, fastest, slowest decision</b>: how long you took.</li>
        <li><b>Answers under 3 s</b>: possibly impulsive clicks.</li>
        <li><b>Risky shortcuts</b>: share of incident answers with a costly outcome.</li>
        <li><b>Acted on your own design values</b>: for example, you built explanations and then actually explained.</li>
        <li><b>Good calls with &lt; 8 s left</b>: decision quality under time pressure.</li>
        <li>Styles: Calm Strategist, Speed Runner, Lightning Gambler, Careful Guardian, Overthinker, Inconsistent Builder, Balanced Operator.</li></ul>
        <p class="small muted">This profile is a game feature for reflection. It is not a validated psychological test, and it must not be used to grade or judge people.</p></div>
      <div class="panel"><h3>5 · Fair play</h3><ul class="clean">
        <li>The server picks the question, starts the clock and calculates every point. Editing the page changes nothing.</li>
        <li>A question's text is sent only when its clock starts.</li>
        <li>One ranked run per person per league. The host can remove extra runs.</li>
        <li>Want to practise first? Use <a href="simulator.html">practice mode</a> (no clock, not ranked).</li></ul></div>
      <div class="panel"><h3>6 · Your data</h3><ul class="clean">
        <li>Stored: gamer tag, choices, timings, score. Kept up to ${Math.round(INFO.retentionDays)} days.</li>
        <li>Not stored: e-mail, IP address, real name (so don't use your real name as a tag).</li>
        <li>You can delete your run from the verdict screen.</li></ul></div>
    </div>
    <div style="height:16px"></div><button class="btn" data-act="home">Back to the arena</button>`);
}
ACTIONS.howto = () => howto();

/* ------------------------------------------------------------------ hall of fame */
function rankTable(rows, opts = {}) {
  if (!rows.length) return `<p class="muted">No finished runs yet.</p>`;
  return `<table class="lb"><thead><tr><th>#</th><th>Player</th><th class="n">Score</th><th class="n">Credits</th><th class="n">Avg time</th><th>Style</th>${opts.host ? "<th></th>" : ""}</tr></thead><tbody>
    ${rows.map(r => `<tr><td class="rank">${r.rank}</td><td><b>${esc(r.nickname)}</b><div class="small muted">${esc(r.title || "")}</div></td><td class="n"><b>${r.total}</b></td><td class="n">${r.credits}</td><td class="n">${r.avgSeconds}s</td><td>${esc(r.style || "")}</td>
      ${opts.host ? `<td><button class="x" title="Remove from league" data-act="hide" data-arg="${esc(r.runId)}">✕</button></td>` : ""}</tr>`).join("")}</tbody></table>`;
}
async function hof(scn) {
  hofScenario = scn || hofScenario;
  render(`<div class="kicker">All-time</div><h1 style="font-size:clamp(30px,4vw,46px)">Hall of fame</h1>
    <div class="row" style="margin-bottom:14px">${Object.entries(INFO.scenarios).map(([k, s]) => `<button class="btn ${k === hofScenario ? "" : "ghost"}" data-act="hof" data-arg="${k}">${esc(s.name)}</button>`).join("")}</div>
    <div class="panel" id="hofbox"><span class="spinner"></span></div>`);
  try { const r = await api(`/api/arena/leaderboard?scenario=${encodeURIComponent(hofScenario)}`); $("hofbox").innerHTML = rankTable(r.ranking); }
  catch (e) { $("hofbox").innerHTML = errorBox(e); }
}
ACTIONS.hof = k => hof(k);

/* ------------------------------------------------------------------ host a league + projector */
function hostForm(msg = "") {
  render(`<div class="kicker">For teachers and team leads</div><h1 style="font-size:clamp(30px,4vw,46px)">Host a league</h1>
    <p class="lead">Everyone plays the same scenario on their own phone or laptop. Your screen shows the join code, a live leaderboard and the winners' podium.</p>
    <div class="panel" style="max-width:560px">
      <label for="lname">League name</label><input id="lname" maxlength="60" placeholder="e.g. Digital Twins seminar – group B">
      <div style="height:12px"></div>
      <label for="lscn">Scenario (the same for everyone, so the competition is fair)</label>
      <select id="lscn">${Object.entries(INFO.scenarios).map(([k, s]) => `<option value="${k}">${esc(s.name)} – ${esc(s.where)}</option>`).join("")}</select>
      <div id="err">${msg ? `<div class="error">${esc(msg)}</div>` : ""}</div><div style="height:14px"></div>
      ${INFO.persistent ? "" : `<div class="error">Warning: this server has no database (DATABASE_URL is not set). Scores will be lost when the server restarts. See GUIDE.md, step 6.</div>`}
      <button class="btn big" data-act="createLeague" id="mk">Create league</button>
      <p class="small muted">Leagues expire after 12 hours. Open this page 5 minutes before class: a free server needs up to a minute to wake up.</p>
    </div>`);
}
ACTIONS.host = () => hostForm();
ACTIONS.createLeague = async () => {
  const name = $("lname").value.trim(), scenario = $("lscn").value;
  if (name.length < 2) { $("err").innerHTML = `<div class="error">Give the league a name.</div>`; return; }
  $("mk").disabled = true;
  try {
    const r = await api("/api/leagues", { body: { name, scenario } });
    store.set("arena_host_" + r.code, r.hostToken);
    history.replaceState(null, "", "?host=" + r.code);
    projector(r.code);
  } catch (e) { $("err").innerHTML = `<div class="error">${esc(e.message)}</div>`; $("mk").disabled = false; }
};
function joinUrl(code) { return location.origin + location.pathname + "?league=" + encodeURIComponent(code); }
function qr(text, size = 200) {
  try { const q = qrcode(0, "M"); q.addData(text); q.make(); return `<img class="qr" alt="QR code to join the league" src="${q.createDataURL(8, 2)}" width="${size}" height="${size}">`; }
  catch (e) { return ""; }
}
function podium(top) {
  const slot = (r, cls, medal) => r ? `<div class="pod ${cls}"><div class="medal">${medal}</div><div class="who">${esc(r.nickname)}</div><div class="pts">${r.total}</div><div class="small muted">${String(r.credits).replace('-', '−')} credits · ${r.avgSeconds}s avg</div><div class="small">${esc(r.style || "")}</div></div>` : `<div class="pod ${cls}"><div class="muted">–</div></div>`;
  return `<div class="podium">${slot(top[1], "p2", "🥈")}${slot(top[0], "p1", "🥇")}${slot(top[2], "p3", "🥉")}</div>`;
}
async function projector(code, readOnly = false) {
  const token = readOnly ? null : store.get("arena_host_" + code);
  const isHost = !!token;
  render(`<div id="proj"><span class="spinner"></span> Loading league…</div>`);
  let last = "";
  const draw = lg => {
    const key = JSON.stringify(lg.ranking) + JSON.stringify(lg.playing) + lg.closed;
    if (key === last) return; last = key;
    const total = lg.totalQuestions;
    $("proj").innerHTML = `
      <div class="row"><div><div class="kicker">${esc(lg.scenarioName)} league</div><h2 style="margin:2px 0">${esc(lg.name)}</h2></div><span class="spacer"></span>
        ${isHost && !lg.closed ? `<button class="btn mag" data-act="closeLeague" data-arg="${esc(lg.code)}">Close league and crown the winner</button>` : ""}
        ${lg.closed ? `<span class="chip good">FINAL STANDINGS</span>` : `<span class="chip cyan">LIVE</span>`}</div>
      <div style="height:12px"></div>
      <div class="grid" style="grid-template-columns:${lg.closed ? "1fr" : "minmax(260px,330px) 1fr"}">
        ${lg.closed ? "" : `<div class="panel" style="text-align:center"><div class="muted small">Go to</div><div style="font-weight:800;overflow-wrap:anywhere">${esc(location.host + location.pathname)}</div>
          <div class="muted small" style="margin-top:8px">and enter code</div><div class="code">${esc(lg.code)}</div><div style="height:10px"></div>${qr(joinUrl(lg.code))}
          <div class="small muted" style="margin-top:8px">${lg.ranking.length} finished · ${lg.playing.length} playing</div></div>`}
        <div class="panel">${podium(lg.ranking.slice(0, 3))}${rankTable(lg.ranking, { host: isHost })}
          ${lg.playing.length ? `<h3 style="margin-top:16px">Playing now</h3><div class="playing">${lg.playing.map(p => `<div class="p">${esc(p.nickname)}<div class="bar"><div style="width:${Math.round(100 * p.progress / total)}%"></div></div></div>`).join("")}</div>` : ""}</div>
      </div>`;
  };
  const poll = async () => {
    try { draw(await api(`/api/leagues/${encodeURIComponent(code)}`)); }
    catch (e) { if (e.status === 404) { clearTimers(); $("proj").innerHTML = errorBox(e); } }
  };
  await poll(); timers.push(setInterval(poll, 2000));
  ACTIONS.closeLeague = async c => {
    if (!confirm("Close the league? No one can join after this, and the podium becomes final. Runs already in progress can still finish.")) return;
    try { draw(await api(`/api/leagues/${encodeURIComponent(c)}/close`, { body: {}, hostToken: token })); } catch (e) { toast(e.message); }
  };
  ACTIONS.hide = async id => {
    if (!confirm("Remove this run from the league leaderboard?")) return;
    try { last = ""; draw(await api(`/api/leagues/${encodeURIComponent(code)}/hide`, { body: { runId: id }, hostToken: token })); } catch (e) { toast(e.message); }
  };
}
ACTIONS.board = code => { history.replaceState(null, "", "?board=" + code); projector(code, true); };

/* ------------------------------------------------------------------ boot */
(async function boot() {
  for (let i = 0; i < 12; i++) {
    try { INFO = await api("/api/arena/info", { timeout: 15000 }); break; }
    catch (e) {
      if (!API && location.hostname.endsWith("github.io")) {
        app.innerHTML = `<div class="error">Ranked mode needs the game server. Set <code>window.TWIN_API</code> in config.js to your Render address.</div><a class="btn ghost" href="simulator.html">Play practice mode instead</a>`;
        return;
      }
      app.innerHTML = `<p class="muted"><span class="spinner"></span> Waking up the server… attempt ${i + 2} of 12</p>`;
      await sleep(5000);
    }
  }
  if (!INFO) { app.innerHTML = `<div class="error">The game server is not reachable right now.</div>`; return; }
  const host = params.get("host"), board = params.get("board"), view = params.get("view");
  if (host) return projector(host.toUpperCase());
  if (board) return projector(board.toUpperCase(), true);
  if (view === "howto") return howto();
  if (view === "hof") return hof(params.get("scenario") || "health");
  home();
})();
