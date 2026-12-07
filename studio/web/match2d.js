/* Match page tabs (stats table, 2D replay, rounds, kills, clutches, duels, opening kills, heatmap)
   and the 2D replay player that the Super montaj page also uses. Everything comes from the demo itself. */

let ST = null, CUR = null, mTab = "main", tblSub = "main", tblSort = null, RP = null;
const TABS = [["main","Umumiy"],["table","Jadval"],["replay","2D replay"],["rounds","Raundlar"],["kills","Killar"],
  ["clutch","Klatchlar"],["duels","Duellar"],["entry","Birinchi killar"],["heat","Issiqlik xaritasi"]];
const SIDE_C = {CT:"#5fa8ff", T:"#f0a830"};
const REASON = {t_killed:"T'lar qirildi", ct_killed:"CT'lar qirildi", bomb_exploded:"Bomba portladi",
  bomb_defused:"Bomba zararsizlantirildi", target_saved:"Vaqt tugadi", time_ran_out:"Vaqt tugadi",
  terrorists_surrender:"T taslim bo'ldi", ct_surrender:"CT taslim bo'ldi"};
const REASON_IC = r => /exploded/.test(r) ? "💥" : /defused/.test(r) ? "✂" : /saved|time/.test(r) ? "⏱" : "☠";
const BUY = {pistol:"Pistolet", eco:"Eko", force:"Force", full:"To'liq xarid"};

function resetMatchTabs(path){
  CUR = path; ST = null; mTab = "main"; RP?.stop(); RP = null;
  drawTabs(); $("#tabMain").hidden = false; $("#tabOther").hidden = true;
}

function drawTabs(){
  $("#mTabs").innerHTML = TABS.map(([k, n]) => `<button class="${k===mTab?"on":""}" data-t="${k}">${n}</button>`).join("");
  $$("#mTabs button").forEach(b => b.onclick = () => showTab(b.dataset.t));
}

async function showTab(t, arg){
  mTab = t; drawTabs(); RP?.stop();
  $("#tabMain").hidden = t !== "main"; $("#tabOther").hidden = t === "main";
  if (t === "main") return;
  const box = $("#tabOther");
  if (!ST){
    box.innerHTML = `<div class="empty">Statistika hisoblanmoqda...</div>`;
    try { ST = await api("/api/stats", {path: CUR}); }
    catch(e){ box.innerHTML = `<div class="empty">Xato: ${esc(e.message)}</div>`; return; }
    if (mTab !== t) return;
  }
  ({table:drawTable, replay:drawReplayTab, rounds:drawRoundsTab, kills:drawKillsTab, clutch:drawClutchTab,
    duels:drawDuelsTab, entry:drawEntryTab, heat:drawHeatTab})[t](box, arg);
}

const PN = sid => (ST.players.find(p => p.steamid === sid) || {}).name || "?";
const PT = sid => (ST.players.find(p => p.steamid === sid) || {}).team;
const pname = sid => `<span class="pn ${sid===S.my_steamid?"me":""}">${esc(PN(sid))}</span>`;
const teamHead = k => `<span class="tname">${esc(ST.teams[k].name)}</span> <b class="${ST.teams[k].score > ST.teams[k==="a"?"b":"a"].score ? "win" : "loss"}">${ST.teams[k].score}</b>`;

/* ---------------------------------------------------------------- table */
const COLS = {
  main: [["k","K"],["d","D"],["a","A"],["diff","+/-"],["kd","K/D"],["kpr","KPR"],["adr","ADR"],["hs","HS"],["hsp","HS%"],["kast","KAST"],["rating","Reyting"]],
  shoot: [["k","K"],["hs","HS"],["hsp","HS%"],["acc","Aniqlik %"],["shots","O'q"],["hits","Tegdi"],["wallbang","Devor orqali"],["noscope","Noscope"],["smoke","Tutun orqali"],["awp_k","AWP/Scout"],["m2","2K"],["m3","3K"],["m4","4K"],["m5","ACE"]],
  entry: [["fk","Birinchi kill"],["fd","Birinchi o'lim"],["fkt","FK T"],["fkct","FK CT"],["cl","Klatch"],["trade_k","Trade kill"],["traded_d","Trade qilindi"],["survived","Tirik qoldi"]],
  tact: [["a","Assist"],["flash_a","Flash assist"],["flashed","Ko'r qildi"],["util_dmg","Granata zarari"],["plants","Bomba qo'ydi"],["defuses","Zararsizladi"],["dmg","Jami zarar"]],
};
const SUBS = [["main","Umumiy"],["shoot","Otishma"],["entry","Klatch va kirish"],["tact","Taktika"]];
function cell(p, k){
  if (/^m\d$/.test(k)) return p.multi[+k[1]] || 0;
  if (k === "fkt") return `${p.fk_t}:${p.fd_t}`;
  if (k === "fkct") return `${p.fk_ct}:${p.fd_ct}`;
  if (k === "cl") return `${p.clutch_w}/${p.clutch_p}`;
  if (k === "kast" || k === "hsp" || k === "acc") return p[k] + "%";
  if (k === "diff") return `<span class="${p.diff>0?"good":p.diff<0?"bad":""}">${p.diff>0?"+":""}${p.diff}</span>`;
  if (k === "rating") return `<span class="rt ${p.rating>=1.1?"good":p.rating<0.9?"bad":""}">${p.rating.toFixed(2)}</span>`;
  return p[k];
}
const sortVal = (p, k) => /^m\d$/.test(k) ? p.multi[+k[1]] : k === "fkt" ? p.fk_t - p.fd_t : k === "fkct" ? p.fk_ct - p.fd_ct : k === "cl" ? p.clutch_w : p[k];

function drawTable(box){
  const cols = COLS[tblSub];
  const sortK = tblSort && cols.some(c => c[0] === tblSort) ? tblSort : (tblSub === "main" ? "rating" : cols[0][0]);
  const one = tm => {
    const ps = ST.players.filter(p => p.team === tm).sort((x, y) => sortVal(y, sortK) - sortVal(x, sortK));
    return `<div class="stbl"><table><thead><tr><th class="l">${teamHead(tm)}</th>${cols.map(([k, n]) => `<th data-s="${k}" class="${k===sortK?"on":""}">${n}</th>`).join("")}</tr></thead>
      <tbody>${ps.map(p => `<tr class="${p.steamid===S.my_steamid?"me":""}"><td class="l"><img class="av" src="/media/avatar/${p.steamid}" onerror="this.style.visibility='hidden'">${esc(p.name)}</td>${cols.map(([k]) => `<td>${cell(p, k)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  };
  box.innerHTML = `<div class="pills">${SUBS.map(([k, n]) => `<span class="pill ${k===tblSub?"on":""}" data-sub="${k}">${n}</span>`).join("")}</div>
    ${one("a")}${one("b")}
    <div class="muted small">Reyting: HLTV 2.0 ga yaqin hisob (asl formula ochiq emas). KAST: kill, assist, tirik qolgan yoki trade qilingan raundlar ulushi.</div>`;
  $$("[data-sub]").forEach(e => e.onclick = () => { tblSub = e.dataset.sub; tblSort = null; drawTable(box); });
  $$(".stbl th[data-s]").forEach(e => e.onclick = () => { tblSort = e.dataset.s; drawTable(box); });
}

/* ---------------------------------------------------------------- rounds */
function roundStrip(onClick, sel){
  return `<div class="rstrip">${ST.rounds.map(r => `<div class="rb ${r.win_team} ${r.n===sel?"on":""}" data-r="${r.n}" title="${esc(REASON[r.reason]||r.reason)}">
    <i>${REASON_IC(r.reason)}</i><span>${r.n}</span></div>`).join("")}</div>`;
}
function killLine(k, opts = {}){
  const ic = [k.hs && "HS", k.wall && "devor", k.noscope && "noscope", k.smoke && "tutun", k.blind && "ko'r", k.trade && "trade"].filter(Boolean);
  return `<div class="kl ${k.att===S.my_steamid?"mine":""} ${k.vic===S.my_steamid?"died":""}">
    ${opts.round ? `<span class="muted">R${k.round}</span>` : ""}<span class="muted">${mmss(Math.max(0, k.t))}</span>
    <span style="color:${SIDE_C[k.att_side]||"#aaa"}">${esc(PN(k.att) || "dunyo")}</span>
    <span class="wp">${esc(k.weapon)}</span>${ic.map(t => `<span class="tag">${t}</span>`).join("")}
    <span style="color:${SIDE_C[k.vic_side]||"#aaa"}">${esc(PN(k.vic))}</span>${k.tk ? '<span class="tag bad">o\'ziniki</span>' : ""}
    ${opts.go ? `<button class="btn ghost" data-go="${k.round}" data-f="${k.tick}">2D ▸</button>` : ""}</div>`;
}
function bindGo(box){
  [...box.querySelectorAll("[data-go]")].forEach(b => b.onclick = e => { e.stopPropagation(); showTab("replay", {round:+b.dataset.go, tick:+b.dataset.f ? +b.dataset.f - 4*64 : 0}); });
}
let selRound = 1;
function drawRoundsTab(box){
  const r = ST.rounds[selRound - 1];
  const kills = r.kills.map(i => ST.kills[i]);
  const tm = k => `<div class="rteam"><div>${teamHead(k)} <span class="muted">${k===r.win_team?"· yutdi":""}</span></div>
      <div class="muted small">${k==="a" ? r.a_side : (r.a_side==="CT" ? "T" : "CT")} · ${BUY[r["buy_"+k]]||"-"} · jihoz $${(r["equip_"+k]||0).toLocaleString()} · pul $${(r["cash_"+k]||0).toLocaleString()}</div></div>`;
  box.innerHTML = roundStrip(null, selRound) + `
    <div class="rcard"><div class="rhead"><h3>Raund ${r.n} · ${r.score[0]}:${r.score[1]}</h3>
      <span>${REASON_IC(r.reason)} <span>${esc(REASON[r.reason] || r.reason)}</span>${r.plant ? `<span> · bomba ${r.plant.site} nuqtada</span>` : ""}</span>
      <button class="btn" data-go="${r.n}" data-f="0">2D'da ko'rish ▸</button></div>
      <div class="rteams">${tm("a")}${tm("b")}</div>
      <div class="kfeed">${kills.map(k => killLine(k, {go:true})).join("") || '<div class="muted">Kill yo\'q</div>'}</div></div>`;
  [...box.querySelectorAll(".rb")].forEach(b => b.onclick = () => { selRound = +b.dataset.r; drawRoundsTab(box); });
  bindGo(box);
}

/* ---------------------------------------------------------------- kills */
let kfP = "", kfR = "";
function drawKillsTab(box){
  const ks = ST.kills.filter(k => (!kfP || k.att === kfP || k.vic === kfP) && (!kfR || k.round === +kfR));
  box.innerHTML = `<div class="frow"><select id="kfP"><option value="">Barcha o'yinchilar</option>${ST.players.map(p => `<option value="${p.steamid}" ${p.steamid===kfP?"selected":""}>${esc(p.name)}</option>`).join("")}</select>
    <select id="kfR"><option value="">Barcha raundlar</option>${ST.rounds.map(r => `<option ${String(r.n)===kfR?"selected":""}>${r.n}</option>`).join("")}</select>
    <span class="muted">${ks.length} kill</span></div><div class="kfeed">${ks.map(k => killLine(k, {round:true, go:true})).join("")}</div>`;
  $("#kfP").onchange = e => { kfP = e.target.value; drawKillsTab(box); };
  $("#kfR").onchange = e => { kfR = e.target.value; drawKillsTab(box); };
  bindGo(box);
}

/* ---------------------------------------------------------------- clutches */
function drawClutchTab(box){
  const cs = ST.clutches.slice().sort((x, y) => x.vs - y.vs || x.round - y.round);
  const by = {};
  cs.forEach(c => { const b = by[c.steamid] ||= {w:0, p:0}; b.p++; b.w += c.won; });
  box.innerHTML = `<div class="cards">${Object.entries(by).sort((x, y) => y[1].w - x[1].w || y[1].p - x[1].p).map(([s, b]) =>
      `<div class="mini"><b>${pname(s)}</b><span class="big ${b.w?"good":""}">${b.w}/${b.p}</span><span class="muted small">yutilgan / jami</span></div>`).join("")}</div>
    <table class="ltbl"><thead><tr><th>Raund</th><th>O'yinchi</th><th>Holat</th><th>Tomon</th><th>Kill</th><th>Natija</th><th></th></tr></thead><tbody>
    ${cs.map(c => `<tr class="${c.steamid===S.my_steamid?"me":""}"><td>${c.round}</td><td>${pname(c.steamid)}</td><td><b>1v${c.vs}</b></td>
      <td style="color:${SIDE_C[c.side]}">${c.side}</td><td>${c.kills}</td><td class="${c.won?"good":"bad"}">${c.won?"Yutdi":"Yutqazdi"}</td>
      <td><button class="btn ghost" data-go="${c.round}" data-f="${c.tick}">2D ▸</button></td></tr>`).join("")}</tbody></table>
    ${cs.length ? "" : '<div class="empty">Bu matchda klatch bo\'lmagan</div>'}`;
  bindGo(box);
}

/* ---------------------------------------------------------------- duels */
function drawDuelsTab(box){
  const A_ = ST.players.filter(p => p.team === "a"), B_ = ST.players.filter(p => p.team === "b");
  const d = (x, y) => (ST.duels[x] || {})[y] || 0;
  box.innerHTML = `<div class="muted small" style="margin-bottom:10px">Har katak: qatordagi o'yinchi ustundagini necha marta o'ldirdi : ustundagi qatordagini necha marta o'ldirdi.</div>
    <div class="stbl"><table class="duel"><thead><tr><th class="l">${teamHead("a")} \\ ${teamHead("b")}</th>${B_.map(p => `<th>${esc(p.name)}</th>`).join("")}</tr></thead>
    <tbody>${A_.map(a => `<tr class="${a.steamid===S.my_steamid?"me":""}"><td class="l">${esc(a.name)}</td>${B_.map(b => { const x = d(a.steamid, b.steamid), y = d(b.steamid, a.steamid);
      return `<td class="${x>y?"good":x<y?"bad":"muted"} ${b.steamid===S.my_steamid?"mecol":""}">${x}:${y}</td>`; }).join("")}</tr>`).join("")}</tbody></table></div>`;
}

/* ---------------------------------------------------------------- opening kills */
function drawEntryTab(box){
  const won = {a:[0,0], b:[0,0]};
  ST.openings.forEach(o => { const k = ST.kills[o.kill]; const tm = PT(k.att); if (!tm) return; won[tm][1]++; won[tm][0] += o.won; });
  const ps = ST.players.slice().sort((x, y) => (y.fk - y.fd) - (x.fk - x.fd) || y.fk - x.fk);
  box.innerHTML = `<div class="cards">${["a","b"].map(t => `<div class="mini"><b>${esc(ST.teams[t].name)}</b>
      <span class="big">${won[t][1]}</span><span class="muted small">birinchi kill · shundan ${won[t][0]} raund yutildi (${won[t][1] ? Math.round(100*won[t][0]/won[t][1]) : 0}%)</span></div>`).join("")}</div>
    <table class="ltbl"><thead><tr><th>O'yinchi</th><th>Birinchi kill</th><th>Birinchi o'lim</th><th>Muvaffaqiyat</th><th>T tomonda</th><th>CT tomonda</th></tr></thead><tbody>
    ${ps.map(p => `<tr class="${p.steamid===S.my_steamid?"me":""}"><td>${pname(p.steamid)}</td><td class="good">${p.fk}</td><td class="bad">${p.fd}</td>
      <td>${p.fk + p.fd ? Math.round(100*p.fk/(p.fk+p.fd)) + "%" : "-"}</td><td>${p.fk_t}:${p.fd_t}</td><td>${p.fk_ct}:${p.fd_ct}</td></tr>`).join("")}</tbody></table>
    <h3 style="margin-top:20px">Har raunddagi birinchi kill</h3>
    <div class="kfeed">${ST.openings.map(o => killLine(ST.kills[o.kill], {round:true, go:true}) .replace('class="kl', `class="kl ${o.won?"":"lost"}`)).join("")}</div>`;
  bindGo(box);
}

/* ---------------------------------------------------------------- heatmap */
let hmP = "", hmWhat = "kills", hmSide = "", hmStyle = "heat";
const radarImg = mp => { const i = new Image(); i.src = `/media/radar/${mp}.png`; return i; };
function toPx(m, x, y, size){ return [(x - m.pos_x) / m.scale * size / 1024, (m.pos_y - y) / m.scale * size / 1024]; }

function drawHeatTab(box){
  if (!ST.radar){ box.innerHTML = `<div class="empty">Bu xarita uchun radar rasmi topilmadi (CS2 fayllarida yo'q).</div>`; return; }
  if (!hmP) hmP = ST.players.some(p => p.steamid === S.my_steamid) ? S.my_steamid : "all";
  box.innerHTML = `<div class="frow"><select id="hmP"><option value="all">Barcha o'yinchilar</option>${ST.players.map(p => `<option value="${p.steamid}" ${p.steamid===hmP?"selected":""}>${esc(p.name)}</option>`).join("")}</select>
    <select id="hmW"><option value="kills">Kill qilgan joyi</option><option value="deaths">O'lgan joyi</option><option value="victims">Qurbonlar turgan joy</option></select>
    <select id="hmS"><option value="">Ikkala tomon</option><option>T</option><option>CT</option></select>
    <select id="hmY"><option value="heat">Issiqlik</option><option value="dots">Nuqtalar</option></select><span class="muted" id="hmN"></span></div>
    <div class="radarbox"><canvas id="hmC" width="1024" height="1024"></canvas></div>`;
  $("#hmW").value = hmWhat; $("#hmS").value = hmSide; $("#hmY").value = hmStyle;
  $("#hmP").onchange = e => { hmP = e.target.value; paint(); };
  $("#hmW").onchange = e => { hmWhat = e.target.value; paint(); };
  $("#hmS").onchange = e => { hmSide = e.target.value; paint(); };
  $("#hmY").onchange = e => { hmStyle = e.target.value; paint(); };
  const img = radarImg(ST.map), c = $("#hmC"), g = c.getContext("2d");
  const paint = () => {
    const all = hmP === "all";
    const pts = ST.kills.filter(k => !k.tk && k.att).filter(k => {
      if (hmWhat === "deaths") return (all || k.vic === hmP) && (!hmSide || k.vic_side === hmSide);
      return (all || k.att === hmP) && (!hmSide || k.att_side === hmSide);
    }).map(k => hmWhat === "kills" ? [k.ax, k.ay, k] : [k.vx, k.vy, k]);
    $("#hmN").textContent = `${pts.length} nuqta`;
    g.clearRect(0, 0, 1024, 1024); g.globalAlpha = 0.85; g.drawImage(img, 0, 0, 1024, 1024); g.globalAlpha = 1;
    if (hmStyle === "dots"){
      pts.forEach(([x, y, k]) => { const [px, py] = toPx(ST.radar, x, y, 1024);
        g.beginPath(); g.arc(px, py, 7, 0, 7); g.fillStyle = hmWhat === "deaths" ? "#ff5470" : (k.hs ? "#00e5a0" : "#ffd166"); g.fill();
        g.lineWidth = 2; g.strokeStyle = "#000a"; g.stroke(); });
      return;
    }
    const o = document.createElement("canvas"); o.width = o.height = 1024; const og = o.getContext("2d");
    pts.forEach(([x, y]) => { const [px, py] = toPx(ST.radar, x, y, 1024);
      const gr = og.createRadialGradient(px, py, 0, px, py, 46); gr.addColorStop(0, "rgba(0,0,0,0.35)"); gr.addColorStop(1, "rgba(0,0,0,0)");
      og.fillStyle = gr; og.fillRect(px - 46, py - 46, 92, 92); });
    const id = og.getImageData(0, 0, 1024, 1024), d = id.data;
    for (let i = 0; i < d.length; i += 4){
      const a = d[i+3] / 255; if (!a) continue;
      const t = Math.min(1, a * 1.6);
      d[i] = 255 * Math.min(1, t * 2); d[i+1] = 255 * Math.max(0, Math.min(1, t < .5 ? t * 1.6 : 1.6 - t * 1.4)); d[i+2] = 255 * Math.max(0, 0.6 - t);
      d[i+3] = Math.min(230, 70 + 200 * t);
    }
    og.putImageData(id, 0, 0); g.drawImage(o, 0, 0);
  };
  if (img.complete) paint(); else img.onload = paint;
}

/* ---------------------------------------------------------------- 2D replay */
let rpRound = 1;
function drawReplayTab(box, arg){
  if (!ST.radar){ box.innerHTML = `<div class="empty">Bu xarita uchun radar rasmi topilmadi (CS2 fayllarida yo'q).</div>`; return; }
  if (arg?.round) rpRound = arg.round;
  box.innerHTML = roundStrip(null, rpRound) + `<div id="rpHost"></div>`;
  [...box.querySelectorAll(".rb")].forEach(b => b.onclick = () => { rpRound = +b.dataset.r; drawReplayTab(box); });
  openReplay($("#rpHost"), CUR, rpRound, arg?.tick ? {startTick: arg.tick} : {}, ST);
}

async function openReplay(host, path, round, opt = {}, st = null){
  host.innerHTML = `<div class="empty">2D replay tayyorlanmoqda...</div>`;
  let R;
  try { R = await api("/api/replay", {path, round}); } catch(e){ host.innerHTML = `<div class="empty">Xato: ${esc(e.message)}</div>`; return; }
  if (!host.isConnected) return;
  RP?.stop(); RP = new Replay(host, R, opt);
  return RP;
}

class Replay {
  constructor(host, R, opt){
    this.R = R; this.opt = opt; this.speed = 1; this.playing = true; this.last = 0;
    const n = Object.values(R.frames)[0]?.length || 1; this.n = n;
    this.f = opt.startTick ? Math.max(0, (opt.startTick - R.t0) / R.step) : R.freeze_f;
    this.endF = opt.endTick ? Math.min(n - 1, (opt.endTick - R.t0) / R.step) : n - 1;
    this.name = Object.fromEntries(R.players.map(p => [p.steamid, p.name]));
    this.side = Object.fromEntries(R.players.map(p => [p.steamid, p.side]));
    host.innerHTML = `<div class="rp"><div class="radarbox"><canvas width="1024" height="1024"></canvas></div>
      <div class="rpside"><div class="rpclock"><b class="rpt">0:00</b><span class="muted">Raund ${R.round}</span></div><div class="rpplayers"></div><div class="kfeed rpfeed"></div></div>
      <div class="rpctl"><button class="btn rpplay">⏸</button><input type="range" class="rpseek" min="0" max="${n-1}" step="0.1">
      <select class="rpspd"><option value="0.5">0.5x</option><option value="1" selected>1x</option><option value="2">2x</option><option value="4">4x</option></select></div>
      <div class="rpmarks">${R.kills.map(k => `<i style="left:${100*k.f/(n-1)}%;background:${SIDE_C[k.att_side]||"#aaa"}" title="${esc(this.name[k.att]||"")} → ${esc(this.name[k.vic]||"")}"></i>`).join("")}</div></div>`;
    this.el = host.querySelector(".rp"); this.c = this.el.querySelector("canvas"); this.g = this.c.getContext("2d");
    this.img = radarImg(R.map);
    if (R.radar?.lower){ this.low = new Image(); this.low.src = `/media/radar/${R.map}_lower.png`; }
    this.el.querySelector(".rpplay").onclick = () => { this.playing = !this.playing; if (this.playing && this.f >= this.endF) this.f = R.freeze_f; this.ui(); };
    this.el.querySelector(".rpseek").oninput = e => { this.f = +e.target.value; this.draw(); };
    this.el.querySelector(".rpspd").onchange = e => this.speed = +e.target.value;
    this.loop = t => { if (this.dead) return;
      const dt = this.last ? Math.min(0.1, (t - this.last) / 1000) : 0; this.last = t;
      if (this.playing){ this.f += dt * R.rate * this.speed; if (this.f >= this.endF){ this.f = this.endF; this.playing = false; this.ui(); } }
      this.draw(); requestAnimationFrame(this.loop); };
    this.ui(); requestAnimationFrame(this.loop);
  }
  stop(){ this.dead = true; }
  ui(){ this.el.querySelector(".rpplay").textContent = this.playing ? "⏸" : "▶"; }
  P(x, y){ return toPx(this.R.radar, x, y, 1024); }
  pos(sid){
    const fr = this.R.frames[sid], i = Math.floor(this.f), a = fr[i], b = fr[Math.min(i + 1, this.n - 1)];
    if (!a) return null; if (!b) return a;
    const t = this.f - i, yaw = a[3] + (((b[3] - a[3] + 540) % 360) - 180) * t;
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2], yaw, a[4], a[5]];
  }
  draw(){
    const {g, R} = this, f = this.f, m = R.radar;
    g.clearRect(0, 0, 1024, 1024); g.drawImage(this.img, 0, 0, 1024, 1024);
    const lowZ = m.lower_below ?? -1e9;
    // smokes, fire, flashes
    R.effects.forEach(e => { if (f < e.f || f > e.f + e.len) return; const [x, y] = this.P(e.x, e.y);
      const fade = Math.min(1, (e.f + e.len - f) / 8);
      g.beginPath();
      if (e.kind === "smoke"){ g.arc(x, y, 144 / m.scale, 0, 7); g.fillStyle = `rgba(200,205,215,${0.75*fade})`; }
      else if (e.kind === "fire"){ g.arc(x, y, 110 / m.scale, 0, 7); g.fillStyle = `rgba(255,110,40,${0.55*fade})`; }
      else if (e.kind === "flash"){ g.arc(x, y, 60 / m.scale, 0, 7); g.fillStyle = `rgba(255,255,255,${0.9*fade})`; }
      else { g.arc(x, y, 70 / m.scale, 0, 7); g.fillStyle = `rgba(255,220,60,${0.7*fade})`; }
      g.fill(); });
    // grenades in flight
    R.grenades.forEach(gr => { const pts = gr.path.filter(p => p[0] <= f && p[0] > f - 24); if (!pts.length || f - pts[pts.length-1][0] > 1.5) return;
      g.beginPath(); pts.forEach((p, i) => { const [x, y] = this.P(p[1], p[2]); i ? g.lineTo(x, y) : g.moveTo(x, y); });
      g.strokeStyle = "#ffffffaa"; g.lineWidth = 2; g.setLineDash([4, 4]); g.stroke(); g.setLineDash([]);
      const [x, y] = this.P(pts[pts.length-1][1], pts[pts.length-1][2]); g.beginPath(); g.arc(x, y, 5, 0, 7); g.fillStyle = "#fff"; g.fill(); });
    // bomb
    if (R.bomb && f >= R.bomb.f){ const [x, y] = this.P(R.bomb.x, R.bomb.y);
      g.font = "bold 30px Segoe UI Emoji"; g.textAlign = "center"; g.textBaseline = "middle";
      g.fillStyle = (Math.floor(f / 4) % 2) ? "#ff5470" : "#fff"; g.fillText("💣", x, y); }
    // deaths so far
    R.kills.forEach(k => { if (k.f > f) return; const [x, y] = this.P(k.vx, k.vy);
      g.strokeStyle = SIDE_C[k.vic_side] || "#aaa"; g.lineWidth = 4; g.beginPath(); g.moveTo(x-8, y-8); g.lineTo(x+8, y+8); g.moveTo(x+8, y-8); g.lineTo(x-8, y+8); g.stroke();
      if (f - k.f < 6 && k.att){ const [ax, ay] = this.P(k.ax, k.ay); g.strokeStyle = "#fff"; g.lineWidth = 2; g.beginPath(); g.moveTo(ax, ay); g.lineTo(x, y); g.stroke(); } });
    // players
    const rows = [];
    R.players.forEach(p => { const q = this.pos(p.steamid); rows.push([p, q]); if (!q) return;
      const [x, y] = this.P(q[0], q[1]), col = SIDE_C[p.side], me = p.steamid === S.my_steamid, low = q[2] < lowZ;
      g.globalAlpha = low ? 0.55 : 1;
      const a = -q[3] * Math.PI / 180;
      g.beginPath(); g.moveTo(x, y); g.arc(x, y, 34, a - 0.35, a + 0.35); g.closePath(); g.fillStyle = col + "33"; g.fill();
      g.beginPath(); g.arc(x, y, me ? 13 : 11, 0, 7); g.fillStyle = col; g.fill(); g.lineWidth = me ? 4 : 2.5; g.strokeStyle = me ? "#fff" : "#000"; g.stroke();
      g.font = "bold 19px Segoe UI"; g.textAlign = "center"; g.textBaseline = "bottom"; g.lineWidth = 4; g.strokeStyle = "#000c";
      const label = (this.name[p.steamid] || "").slice(0, 12); g.strokeText(label, x, y - 15); g.fillStyle = "#fff"; g.fillText(label, x, y - 15);
      g.globalAlpha = 1; });
    // side panel
    const t = (f - R.freeze_f) / R.rate;
    this.el.querySelector(".rpt").textContent = t < 0 ? "0:00" : mmss(t);
    const seek = this.el.querySelector(".rpseek"); if (document.activeElement !== seek) seek.value = f;
    const key = Math.floor(f);
    if (key !== this._key){ this._key = key;
      this.el.querySelector(".rpplayers").innerHTML = ["CT", "T"].map(sd => rows.filter(([p]) => p.side === sd).map(([p, q]) =>
        `<div class="rpp ${q?"":"dead"} ${p.steamid===S.my_steamid?"me":""}"><i style="background:${SIDE_C[sd]}"></i><span>${esc(p.name)}</span>
          <span class="muted small">${q ? esc((R.weapons[q[5]]||"").replace(/^knife.*/i,"Pichoq")) : ""}</span>
          <b class="hp"><u style="width:${q?q[4]:0}%"></u></b></div>`).join("")).join("<hr>");
      this.el.querySelector(".rpfeed").innerHTML = R.kills.filter(k => k.f <= f).slice(-6).map(k =>
        `<div class="kl small"><span style="color:${SIDE_C[k.att_side]||"#aaa"}">${esc(this.name[k.att]||"dunyo")}</span><span class="wp">${esc(k.weapon)}</span>${k.hs?'<span class="tag">HS</span>':""}<span style="color:${SIDE_C[k.vic_side]}">${esc(this.name[k.vic]||"")}</span></div>`).join("");
    }
  }
}

/* a kill from the Super montaj pool: 5 s 2D preview in a modal */
async function preview2D(k){
  showModal(`<div class="mhead"><h2 style="margin:0">2D · ${esc(k.weapon)} → ${esc(k.victim)}</h2><button class="btn" onclick="closeModal()">✕</button></div>
    <div style="padding:0 22px 22px" id="p2d"></div>`);
  await openReplay($("#p2d"), k.demo, k.round, {startTick: k.tick - 4 * 64, endTick: k.tick + 1.5 * 64});
}
