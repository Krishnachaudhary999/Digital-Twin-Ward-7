/* Twin on Trial – front end (plain JavaScript, no build step). */
"use strict";

const API = (window.TWIN_API || "").replace(/\/+$/, "");
const LETTERS = ["A", "B", "C", "D", "E", "F"];
const app = document.getElementById("app");
const params = new URLSearchParams(location.search);

let CONTENT = null, QBYID = {}, LIVE = false;
let pollTimer = null, tickTimer = null, serverCheck = null;

/* ---------- small helpers ---------- */
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const render = html => { app.innerHTML = html; };
const $ = id => document.getElementById(id);
function stopLoops() { clearInterval(pollTimer); clearInterval(tickTimer); pollTimer = tickTimer = null; }
function setRoomTag(code) { $("roomtag").innerHTML = code ? `<span class="roomtag">${esc(code)}</span>` : ""; }

async function api(path, { body, token, timeout = 8000 } = {}) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeout);
  const headers = { "Content-Type": "application/json" };
  if (token) headers["X-Host-Token"] = token;
  try {
    const r = await fetch(API + path, { method: body ? "POST" : "GET", headers, body: body ? JSON.stringify(body) : undefined, signal: ctrl.signal });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(j.error || (j.detail && "Please check your input.") || "Request failed (" + r.status + ")"); e.status = r.status; throw e; }
    return j;
  } finally { clearTimeout(t); }
}

function joinUrl(code) { return location.origin + location.pathname + "?room=" + encodeURIComponent(code); }
function qrImg(text, size = 220) {
  try {
    const qr = qrcode(0, "M"); qr.addData(text); qr.make();
    return `<img class="qr" alt="QR code to join the game" src="${qr.createDataURL(8, 2)}" width="${size}" height="${size}">`;
  } catch (e) { return ""; }
}
function sources() {
  const seen = new Map();
  CONTENT.questions.forEach(q => { if (!seen.has(q.url)) seen.set(q.url, q.source.split(", Art")[0]); });
  return `<ul class="refs">${[...seen].map(([url, name]) => `<li>${esc(name)}: <a href="${esc(url)}" target="_blank" rel="noopener">${esc(url)}</a></li>`).join("")}</ul>`;
}
function takeaways() { return `<div class="take">${CONTENT.takeaways.map((t, i) => `<div><b>${i + 1}</b>${esc(t)}</div>`).join("")}</div>`; }

/* ---------- shared question pieces ---------- */
function head(q, i, n, compact = false) {
  const poll = q.type === "split" || q.answer === null;
  return `<div class="row"><span class="kicker">Question ${i + 1} of ${n}</span><span class="chip ${poll ? "amber" : ""}">${esc(q.topic)}${q.type === "split" ? " · split the blame" : ""}</span></div>
    <div class="progress"><div style="width:${Math.round(100 * (i + 1) / n)}%"></div></div>
    ${compact ? "" : `<div class="case">${esc(q.case)}</div>`}<div class="question">${esc(q.question)}</div>`;
}
function opt(q, i, cls = "", right = "", tag = "div", click = "") {
  return `<${tag} class="opt ${cls}" ${click}><div class="bar"></div><span class="letter" style="background:var(--o${i})">${LETTERS[i]}</span><span class="txt">${esc(q.options[i])}</span>${right}</${tag}>`;
}
function explain(q) {
  const label = q.type === "split" ? "What the law says." : q.answer === null ? "Poll result." : `Answer: ${LETTERS[q.answer]}.`;
  return `<div class="explain"><b>${label}</b> ${esc(q.explain)}<div class="src">Source: <a href="${esc(q.url)}" target="_blank" rel="noopener">${esc(q.source)}</a></div></div>`;
}
function stackBar(q, values, title) {
  const total = values.reduce((a, b) => a + b, 0);
  if (!total) return `<p class="muted">No answers yet.</p>`;
  return `${title ? `<div class="kicker">${esc(title)}</div>` : ""}<div class="stack">${values.map((v, i) => `<div style="flex:0 0 ${v}%;background:var(--o${i})" title="${esc(q.options[i])}: ${v}%">${v >= 8 ? Math.round(v) + "%" : ""}</div>`).join("")}</div>`;
}
function splitResults(q, values, title) {
  return stackBar(q, values, title) + `<div class="opts">${q.options.map((_, i) => opt(q, i, "", `<span class="count">${Math.round(values[i] || 0)}%</span>`)).join("")}</div>`;
}
function choiceReveal(q, counts, mine) {
  const total = (counts || []).reduce((a, b) => a + b, 0) || 1;
  const html = `<div class="opts">${q.options.map((_, i) => {
    let cls = q.answer === null ? "" : (i === q.answer ? "correct" : "wrong");
    if (mine === i) cls += " mine";
    const right = counts ? `<span class="count">${counts[i] || 0}</span>` : (i === q.answer ? `<span class="count">✓</span>` : "");
    return opt(q, i, cls, right);
  }).join("")}</div>`;
  if (counts) requestAnimationFrame(() => document.querySelectorAll(".opt .bar").forEach((b, i) => { b.style.width = Math.round(100 * (counts[i] || 0) / total) + "%"; }));
  return html;
}
function splitInput(q, idPrefix, onSubmit, buttonLabel = "Submit my split") {
  const n = q.options.length, start = Math.round(100 / n);
  setTimeout(() => updateSplit(idPrefix, n), 0);
  return `<div class="split">${q.options.map((o, i) => `<div class="party"><div class="top"><span class="letter" style="width:32px;height:32px;border-radius:8px;display:inline-flex;align-items:center;justify-content:center;color:#fff;background:var(--o${i})">${LETTERS[i]}</span>${esc(o)}<span class="pct" id="${idPrefix}p${i}">${start}%</span></div>
    <input type="range" min="0" max="100" value="${start}" id="${idPrefix}r${i}" aria-label="${esc(o)}" oninput="updateSplit('${idPrefix}',${n})"></div>`).join("")}
    <div id="${idPrefix}bar"></div>
    <div><button class="btn" onclick="${onSubmit}">${esc(buttonLabel)}</button> <span class="muted">Sliders are scaled to add up to 100%.</span></div></div>`;
}
function readSplit(idPrefix, n) { return Array.from({ length: n }, (_, i) => Number($(idPrefix + "r" + i).value)); }
function updateSplit(idPrefix, n) {
  const vals = readSplit(idPrefix, n), total = vals.reduce((a, b) => a + b, 0) || 1;
  vals.forEach((v, i) => { const el = $(idPrefix + "p" + i); if (el) el.textContent = Math.round(100 * v / total) + "%"; });
}
window.updateSplit = updateSplit;

/* ---------- HOME ---------- */
function viewHome() {
  stopLoops(); setRoomTag("");
  const liveCards = LIVE ? `
    <div class="card"><h3>Host a live game</h3><p>Show it on the projector. Everyone joins with a room code or QR code and plays on their phone.</p><button class="btn" onclick="createRoom()">Create a game</button></div>
    <div class="card"><h3>Join a game</h3><p>Got a room code from the host? Enter it here.</p>
      <form onsubmit="event.preventDefault(); go('join', { room: $('homeCode').value })" class="row"><input type="text" class="code" id="homeCode" maxlength="4" placeholder="CODE" autocomplete="off"><button class="btn" type="submit">Join</button></form></div>` :
    `<div class="card"><h3>Live games</h3><p id="srvmsg"><span class="spinner"></span> Connecting to the game server… (a free server can take up to a minute to wake up)</p></div>`;
  render(`<div class="kicker">Interactive game · ${CONTENT.questions.length} cases</div>
    <h1>${esc(CONTENT.title)}</h1>
    <p class="lead">${esc(CONTENT.subtitle)}. Decide who is responsible when a digital twin gets it wrong, what the law says, and when people can challenge it.</p>
    <div class="cards">${liveCards}
      <div class="card" style="border:2px solid var(--amber);background:#0A0F1E;color:#E8EEFF"><h3>New: Twin Arena (ranked)</h3><p style="color:#B9C3E3">Compete with your class: 25 seconds per decision, live leaderboard and podium, and a decision-style profile at the end.</p><a class="btn amber" href="arena.html">Enter the arena</a></div>
      <div class="card" style="border:2px solid #0F766E"><h3>New: Digital Twin Ward 7 (role-play)</h3><p>A 30-minute class inquiry: a hospital's digital twin harmed a patient. Everyone plays a party, argues, and checks the law. No multiple choice.</p><a class="btn" href="ward7.html">Open Ward 7</a> <a class="btn alt" href="ward7.html#host">Host screen</a></div>
      <div class="card"><h3>Twin Architect (practice)</h3><p>Be the developer. Build a twin on a budget, run it for 12 months through real incidents, then defend it before the Review Board. No clock.</p><a class="btn alt" href="simulator.html">Open the simulation</a></div>
      <div class="card"><h3>Play solo</h3><p>Go through the cases at your own pace and read the legal explanation after each one.</p><button class="btn alt" onclick="go('solo')">Play solo</button></div>
      <div class="card"><h3>Classroom (no phones)</h3><p>Projector mode without a network: the class votes by raising hands, you reveal the answers.</p><button class="btn alt" onclick="go('classroom')">Open</button></div>
    </div>
    <h2 style="margin-top:28px">How a live game works</h2>
    <div class="take"><div><b>1</b>The host creates a game and shows the room code and QR code.</div><div><b>2</b>Players join on their phones and pick a nickname.</div><div><b>3</b>For each case, players vote. In "split the blame" rounds they divide 100% of the responsibility.</div><div><b>4</b>The host reveals the answer, the class result and the legal source. Fast correct answers score more.</div></div>`);
}

const NO_SERVER = !API && /\.github\.io$/i.test(location.hostname);   // plain GitHub Pages: no back end
async function checkServer(onReady) {
  clearInterval(serverCheck);
  if (NO_SERVER) {
    const m = $("srvmsg");
    if (m) m.innerHTML = "This copy runs on GitHub Pages, so live games are off. Solo and Classroom modes work. (To enable live games, set the server address in config.js.)";
    return;
  }
  const tryOnce = async () => {
    try { await api("/api/health", { timeout: 6000 }); LIVE = true; clearInterval(serverCheck); onReady && onReady(); return true; }
    catch (e) { return false; }
  };
  if (await tryOnce()) return;
  let tries = 0;
  serverCheck = setInterval(async () => {
    tries++;
    if (await tryOnce()) return;
    if (tries >= 18) {
      clearInterval(serverCheck);
      const m = $("srvmsg");
      if (m) m.innerHTML = "No game server found. Solo and Classroom modes still work. To host live games, see the README.";
    }
  }, 5000);
}

/* ---------- SOURCES ---------- */
function viewSources() {
  stopLoops();
  render(`<div class="kicker">Sources</div><h2>Where the answers come from</h2><p class="lead">Every answer in the game is based on these sources.</p>${sources()}
    <p class="muted">Educational game. Not legal advice.</p><button class="btn alt" onclick="go('home')">Back</button>`);
}

/* ---------- HOST (live) ---------- */
let host = null;   // { code, token, state, fetchedAt, lastKey }
async function createRoom() {
  try {
    const r = await api("/api/rooms", { body: {} });
    sessionStorage.setItem("twin_host_" + r.code, r.hostToken);
    go("host", { room: r.code });
  } catch (e) { alert("Could not create a game: " + e.message); }
}
function viewHost(code) {
  stopLoops();
  const token = sessionStorage.getItem("twin_host_" + code);
  if (!token) return go("join", { room: code });
  host = { code, token, state: null, fetchedAt: 0, lastKey: "", fails: 0 };
  setRoomTag(code);
  const poll = async () => {
    try { host.state = await api(`/api/rooms/${code}/state`, { token }); host.fetchedAt = Date.now(); host.fails = 0; hostRender(); }
    catch (e) {
      host.fails++;
      if (e.status === 404) { stopLoops(); render(`<div class="error">This game no longer exists (the server may have restarted).</div><button class="btn" onclick="createRoom()">Create a new game</button>`); }
    }
  };
  poll(); pollTimer = setInterval(poll, 1000); tickTimer = setInterval(tick, 250);
}
async function hostDo(action, extra = {}) {
  if (classroom) return classroomDo(action, extra);
  try { host.state = await api(`/api/rooms/${host.code}/control`, { body: Object.assign({ action }, extra), token: host.token }); host.fetchedAt = Date.now(); host.lastKey = ""; hostRender(); }
  catch (e) { alert(e.message); }
}
window.hostDo = hostDo;
function remaining(s, fetchedAt) {
  if (!s || !s.openedAt) return s ? s.timeLimit : 0;
  const elapsed = (s.now - s.openedAt) + (Date.now() - fetchedAt) / 1000;
  return Math.max(0, Math.ceil(s.timeLimit - elapsed));
}
function tick() {
  const el = $("timer"), ctx = classroom || host;
  if (!el || !ctx || !ctx.state || ctx.state.phase !== "question") return;
  const r = remaining(ctx.state, ctx.fetchedAt);
  el.textContent = r > 0 ? r + "s" : "Time!"; el.classList.toggle("low", r <= 10);
}
function lb(rows) {
  if (!rows || !rows.length) return `<p class="muted">No players yet.</p>`;
  return `<ol class="lb">${rows.map((r, i) => `<li><span class="pos">${i + 1}</span><span class="nm">${esc(r.name)}</span><span class="sc">${r.score}</span></li>`).join("")}</ol>`;
}
function hostRender() {
  const ctx = classroom || host, s = ctx.state, live = !classroom;
  if (!s) return;
  const key = s.phase + ":" + s.index;
  if (key === ctx.lastKey) return hostUpdate(s);
  ctx.lastKey = key;
  const q = s.qid ? QBYID[s.qid] : null;
  const nextLabel = s.index + 1 < s.total ? "Next question →" : "Finish";
  if (s.phase === "lobby") {
    render(`<div class="kicker">${live ? "Live game · host screen" : "Classroom mode · no phones needed"}</div>
      <h1>${esc(CONTENT.title)}</h1>
      ${live ? `<div class="joinbox">${qrImg(joinUrl(s.code))}<div><div class="muted">Scan the QR code, or go to</div><div class="url">${esc(location.host + location.pathname)}</div><div class="muted" style="margin-top:8px">and enter the room code</div><div class="codebig">${esc(s.code)}</div></div></div>
        <div><b id="pcount">${s.players}</b> players joined</div><div class="names" id="names"></div>`
        : `<p class="lead">${esc(CONTENT.subtitle)}</p><div class="notice">The class votes by raising hands for A, B, C or D. For "split the blame" rounds, ask a few people how they would split it, then reveal.</div>`}
      <div class="hostbar"><span class="stat">Choose the game length</span>
        <button class="btn" onclick="hostDo('start',{quick:true})">Start quick (${CONTENT.questions.filter(q => q.quick).length} cases)</button>
        <button class="btn alt" onclick="hostDo('start',{quick:false})">Start full (${CONTENT.questions.length} cases)</button></div>`);
    return hostUpdate(s);
  }
  if (s.phase === "question") {
    render(`${head(q, s.index, s.total)}
      ${q.type === "split" ? `<div class="opts">${q.options.map((_, i) => opt(q, i)).join("")}</div><p class="muted">Players drag sliders to divide 100% of the responsibility.</p>` : `<div class="opts">${q.options.map((_, i) => opt(q, i)).join("")}</div>`}
      <div class="hostbar"><span class="stat" id="astat">${live ? "" : "Hands up: A, B, C or D?"}</span><span class="timer" id="timer"></span>
        <button class="btn amber" onclick="hostDo('reveal')">Reveal answer</button></div>`);
    tick(); return hostUpdate(s);
  }
  if (s.phase === "reveal") {
    const res = s.results || {};
    const body = q.type === "split"
      ? (live ? splitResults(q, res.average || [], `Class average (${res.count || 0} answers)`) : `<div class="opts">${q.options.map((_, i) => opt(q, i)).join("")}</div>`)
      : choiceReveal(q, live ? res.counts : null);
    return render(`${head(q, s.index, s.total, true)}${body}${explain(q)}
      <div class="hostbar"><span class="stat">${live ? (res.count || 0) + " answers" : ""}</span>
        ${live ? `<button class="btn alt" onclick="hostDo('leaderboard')">Leaderboard</button>` : ""}
        <button class="btn" onclick="hostDo('next')">${nextLabel}</button></div>`);
  }
  if (s.phase === "leaderboard") {
    return render(`<div class="kicker">After question ${s.index + 1} of ${s.total}</div><h2>Leaderboard</h2>${lb(s.leaderboard)}
      <div class="hostbar"><span class="stat"></span><button class="btn" onclick="hostDo('next')">${nextLabel}</button></div>`);
  }
  if (s.phase === "end") {
    const report = (s.report || []).map((r, i) => {
      const qq = QBYID[r.qid];
      return `<tr><td>${i + 1}</td><td>${esc(qq.question)}</td><td>${r.answers}</td><td>${r.correctPct === null ? `<span class="chip amber">${qq.type === "split" ? "split" : "poll"}</span>` : `<div class="row"><div class="meter" style="flex:1"><div style="width:${r.correctPct}%"></div></div><b>${r.correctPct}%</b></div>`}</td></tr>`;
    }).join("");
    return render(`<div class="kicker">Game over</div><h1>Thanks for playing!</h1>
      <div class="two"><div>${live ? `<h2>Final ranking</h2>${lb((s.leaderboard || []).slice(0, 5))}` : ""}<h2>Five things to remember</h2>${takeaways()}</div>
      <div>${live ? `<h2>Class report</h2><p class="muted">Which cases were hardest? Use this to start the discussion.</p><table class="report"><tr><th>#</th><th>Case</th><th>Answers</th><th>Correct</th></tr>${report}</table>` : ""}</div></div>
      <div class="hostbar"><span class="stat"></span><button class="btn alt" onclick="go('sources')">Sources</button><button class="btn" onclick="hostDo('lobby')">Play again</button></div>`);
  }
}
function hostUpdate(s) {
  if (classroom) return;
  const pc = $("pcount"); if (pc) pc.textContent = s.players;
  const nm = $("names"); if (nm && s.names) nm.innerHTML = s.names.map(n => `<span>${esc(n)}</span>`).join("");
  const st = $("astat");
  if (st) { st.textContent = `${s.answered} / ${s.players} answered`; st.classList.toggle("all", s.players > 0 && s.answered >= s.players); if (s.players > 0 && s.answered >= s.players) st.textContent += " · everyone is in!"; }
}

/* ---------- CLASSROOM (offline host) ---------- */
let classroom = null;
function viewClassroom() {
  stopLoops(); setRoomTag("");
  classroom = { state: { phase: "lobby", index: -1, total: 0, timeLimit: 25 }, order: [], lastKey: "", fetchedAt: Date.now() };
  hostRender(); tickTimer = setInterval(tick, 250);
}
function classroomDo(action, extra) {
  const c = classroom, s = c.state;
  if (action === "start") { c.order = CONTENT.questions.filter(q => q.quick || !extra.quick).map(q => q.id); s.index = 0; s.phase = "question"; }
  else if (action === "reveal") s.phase = "reveal";
  else if (action === "next") { if (s.index + 1 < c.order.length) { s.index++; s.phase = "question"; } else s.phase = "end"; }
  else if (action === "lobby") { s.phase = "lobby"; s.index = -1; }
  s.total = c.order.length; s.qid = c.order[s.index]; s.openedAt = Date.now() / 1000; s.now = s.openedAt; c.fetchedAt = Date.now();
  c.lastKey = ""; hostRender();
}

/* ---------- JOIN + PLAYER ---------- */
function viewJoin(code, msg) {
  stopLoops(); setRoomTag("");
  code = (code || "").toUpperCase();
  render(`<div class="phone"><div class="kicker">Join a live game</div><h2>${esc(CONTENT.title)}</h2>
    ${msg ? `<div class="notice">${esc(msg)}</div>` : ""}
    ${!LIVE ? `<div class="notice" id="srvnote"><span class="spinner"></span> Connecting to the game server… (a free server can take up to a minute to wake up)</div>` : ""}
    <form onsubmit="event.preventDefault(); doJoin();">
      <label class="muted">Room code</label><br><input type="text" class="code" id="jcode" maxlength="4" value="${esc(code)}" placeholder="CODE" autocomplete="off" required><br><br>
      <label class="muted">Your nickname (shown on the leaderboard)</label><br><input type="text" id="jname" maxlength="24" placeholder="Nickname" autocomplete="off" required>
      <div style="margin-top:14px"><button class="btn" type="submit">Join game</button></div>
      <div id="jerr"></div></form></div>`);
  setTimeout(() => { const f = code ? $("jname") : $("jcode"); if (f) f.focus(); }, 30);
}
async function doJoin() {
  const code = $("jcode").value.trim().toUpperCase(), name = $("jname").value.trim();
  if (!code || !name) return;
  try {
    const r = await api(`/api/rooms/${code}/join`, { body: { name } });
    localStorage.setItem("twin_pid_" + r.code, r.pid);
    go("play", { room: r.code });
  } catch (e) { $("jerr").innerHTML = `<div class="error">${esc(e.message)}</div>`; }
}
window.doJoin = doJoin;

let player = null;
function viewPlay(code) {
  stopLoops(); setRoomTag(code);
  const pid = localStorage.getItem("twin_pid_" + code);
  if (!pid) return viewJoin(code);
  player = { code, pid, state: null, lastKey: "" };
  const poll = async () => {
    try {
      player.state = await api(`/api/rooms/${code}/state?pid=${encodeURIComponent(pid)}`); player.fetchedAt = Date.now();
      if (player.state.you === null) { localStorage.removeItem("twin_pid_" + code); return viewJoin(code, "Please join again."); }
      playRender();
    } catch (e) { if (e.status === 404) { localStorage.removeItem("twin_pid_" + code); viewJoin("", "That game has ended or the code is wrong."); } }
  };
  poll(); pollTimer = setInterval(poll, 1000); tickTimer = setInterval(playerTick, 250);
}
function playerTick() {
  const el = $("ptimer"); if (!el || !player || !player.state || player.state.phase !== "question") return;
  const r = remaining(player.state, player.fetchedAt);
  el.textContent = r > 0 ? r + "s" : "Time's up"; el.classList.toggle("low", r <= 8);
  if (r <= 0) document.querySelectorAll("#app .opts button, #app .split button").forEach(b => b.disabled = true);
}
async function sendAnswer(payload) {
  try {
    await api(`/api/rooms/${player.code}/answer`, { body: Object.assign({ pid: player.pid }, payload) });
    player.state.you.answered = true; player.state.you.choice = payload.choice ?? null; player.lastKey = ""; playRender();
  } catch (e) { alert(e.message); }
}
window.pickChoice = i => sendAnswer({ choice: i });
window.sendSplit = () => { const q = QBYID[player.state.qid]; sendAnswer({ split: readSplit("pl", q.options.length) }); };
function playRender() {
  const s = player.state, you = s.you, key = [s.phase, s.index, you.answered].join(":");
  if (key === player.lastKey) return;
  player.lastKey = key;
  const top = `<div class="row"><span class="chip">${esc(you.name)}</span><span class="muted">${you.score} points</span></div>`;
  const q = s.qid ? QBYID[s.qid] : null;
  let body = "";
  if (s.phase === "lobby") body = `<div class="big">You're in!</div><p class="lead">Waiting for the host to start. Look at the big screen.</p>`;
  else if (s.phase === "question") {
    if (you.answered) body = `<div class="kicker">Question ${s.index + 1} of ${s.total}</div><div class="big">${q.type === "split" ? "Split sent" : "Answer locked: " + LETTERS[you.choice]}</div><p class="lead">Wait for the reveal on the big screen.</p>`;
    else if (q.type === "split") body = `<div class="row"><div class="kicker">Question ${s.index + 1} of ${s.total} · split the blame</div><div id="ptimer" class="timer">${remaining(s, player.fetchedAt)}s</div></div><p>${esc(q.case)}</p><div class="question" style="font-size:22px">${esc(q.question)}</div>${splitInput(q, "pl", "sendSplit()")}`;
    else body = `<div class="row"><div class="kicker">Question ${s.index + 1} of ${s.total}</div><div id="ptimer" class="timer">${remaining(s, player.fetchedAt)}s</div></div><div class="question" style="font-size:22px">${esc(q.question)}</div>
      <div class="opts">${q.options.map((_, i) => opt(q, i, "", "", "button", `onclick="pickChoice(${i})"`)).join("")}</div>`;
  } else if (s.phase === "reveal") {
    let box;
    if (q.type === "split") box = `<div class="result poll"><div class="big">Split received</div>${you.gained ? "+" + you.gained + " points" : ""}</div>${you.split ? stackBar(q, you.split, "Your split") : ""}${stackBar(q, (s.results || {}).average || [], "Class average")}`;
    else if (q.answer === null) box = `<div class="result poll"><div class="big">Thanks for voting</div>${you.gained ? "+" + you.gained + " points" : ""}</div>`;
    else if (!you.answered) box = `<div class="result bad"><div class="big">No answer</div>The answer was ${LETTERS[q.answer]}.</div>`;
    else if (you.choice === q.answer) box = `<div class="result ok"><div class="big">Correct!</div>+${you.gained} points</div>`;
    else box = `<div class="result bad"><div class="big">Not quite</div>The answer was ${LETTERS[q.answer]}: ${esc(q.options[q.answer])}</div>`;
    body = `${box}<p>${esc(q.explain)}</p><p class="muted">You are #${you.rank} of ${s.players}.</p>`;
  } else if (s.phase === "leaderboard") body = `<div class="big">#${you.rank}</div><p class="lead">of ${s.players} players. Next question coming up.</p>`;
  else if (s.phase === "end") body = `<div class="kicker">Game over</div><div class="big">#${you.rank} · ${you.score} points</div><h2>Five things to remember</h2>${takeaways()}<button class="btn alt" onclick="go('sources')">Sources</button>`;
  render(`<div class="phone">${top}${body}</div>`);
}

/* ---------- SOLO ---------- */
let solo = null;
function viewSolo() {
  stopLoops(); setRoomTag("");
  render(`<div class="kicker">Solo mode</div><h2>Choose your game</h2><p class="lead">Answer each case, then read what the law says.</p>
    <div class="row"><button class="btn" onclick="soloStart(true)">Quick (${CONTENT.questions.filter(q => q.quick).length} cases)</button><button class="btn alt" onclick="soloStart(false)">Full (${CONTENT.questions.length} cases)</button></div>`);
}
window.soloStart = quick => { solo = { list: CONTENT.questions.filter(q => q.quick || !quick), i: 0, right: 0, scored: 0, picked: null, split: null }; soloRender(); };
window.soloPick = i => { const q = solo.list[solo.i]; solo.picked = i; if (q.answer !== null) { solo.scored++; if (i === q.answer) solo.right++; } soloRender(); };
window.soloSplit = () => { const q = solo.list[solo.i]; const v = readSplit("so", q.options.length), t = v.reduce((a, b) => a + b, 0) || 1; solo.split = v.map(x => Math.round(1000 * x / t) / 10); solo.picked = -1; soloRender(); };
window.soloNext = () => { solo.i++; solo.picked = null; solo.split = null; solo.i < solo.list.length ? soloRender() : soloEnd(); };
function soloRender() {
  const q = solo.list[solo.i], n = solo.list.length, done = solo.picked !== null;
  let body;
  if (q.type === "split") body = done ? stackBar(q, solo.split, "Your split") + `<div class="opts">${q.options.map((_, i) => opt(q, i, "", `<span class="count">${Math.round(solo.split[i])}%</span>`)).join("")}</div>` : splitInput(q, "so", "soloSplit()", "Show what the law says");
  else body = done ? choiceReveal(q, null, solo.picked) : `<div class="opts">${q.options.map((_, i) => opt(q, i, "", "", "button", `onclick="soloPick(${i})"`)).join("")}</div>`;
  render(`${head(q, solo.i, n)}${body}${done ? explain(q) : ""}
    ${done ? `<div class="hostbar"><span class="stat">${solo.right} correct so far</span><button class="btn" onclick="soloNext()">${solo.i + 1 < n ? "Next case →" : "See results"}</button></div>` : ""}`);
  window.scrollTo(0, 0);
}
function soloEnd() {
  render(`<div class="kicker">Finished</div><div class="big">${solo.right} / ${solo.scored} correct</div>
    <h2>Five things to remember</h2>${takeaways()}<h2>Sources</h2>${sources()}
    <div class="row"><button class="btn" onclick="go('solo')">Play again</button><button class="btn alt" onclick="go('home')">Home</button></div>`);
}

/* ---------- ROUTER ---------- */
function go(view, opts = {}) {
  stopLoops(); classroom = null;
  const u = new URL(location.href);
  u.search = "";
  if (opts.room) u.searchParams.set("room", String(opts.room).toUpperCase());
  if (view !== "home" && view !== "join" && view !== "play") u.searchParams.set("v", view);
  if (view === "host") u.searchParams.set("v", "host");
  history.replaceState(null, "", u);
  const room = (opts.room || "").toUpperCase();
  ({
    home: viewHome, sources: viewSources, solo: viewSolo, classroom: viewClassroom,
    host: () => viewHost(room), join: () => viewJoin(room), play: () => viewPlay(room),
  }[view] || viewHome)();
}
window.go = go; window.createRoom = createRoom;

(async function init() {
  try { CONTENT = await (await fetch("questions.json", { cache: "no-store" })).json(); }
  catch (e) { return render(`<div class="error">Could not load questions.json. If you opened the file directly, start a local server (see README).</div>`); }
  CONTENT.questions.forEach(q => { QBYID[q.id] = q; });
  const room = (params.get("room") || "").toUpperCase(), v = params.get("v");
  const route = () => {
    if (v === "host" && room) return go("host", { room });
    if (room) return go(localStorage.getItem("twin_pid_" + room) ? "play" : "join", { room });
    if (v && ["solo", "classroom", "sources"].includes(v)) return go(v);
    go("home");
  };
  // Show the page at once; live features appear as soon as the server answers.
  route();
  checkServer(() => {
    if ($("srvmsg")) viewHome();                  // home page: show the live-game cards
    const note = $("srvnote"); if (note) note.remove();
  });
})();
