/* Vitals: blood pressure, pulse, SpO2 and temperature readings in a Vitals tab
   of each patient record (#/vitals/<patient>). Add a reading by hand, see the
   latest of each with its range, and follow each one over time. */
(() => {
"use strict";
const { API, S, $, $$, esc, fmtDate, toast, modal, confirmBox, main, mobileHead, handleErr, go, I, initials, patientHead, wirePatientHead } = window.SV;

let INFO = null;
const info = async () => INFO || (INFO = await API.req("GET", "/api/vitals/info"));
const opt = (map, sel, blank) => `${blank != null ? `<option value="">${esc(blank)}</option>` : ""}${Object.entries(map).map(([k, v]) => `<option value="${esc(k)}" ${k === sel ? "selected" : ""}>${esc(v)}</option>`).join("")}`;
const TONE_ICON = { ok: "", warn: "▲ ", err: "▲ " };
// A label always carries its word (and a glyph when out of range), never color alone.
const lvl = (map, k) => k && map[k] ? `<span class="badge ${map[k].tone}">${k === "low" || k === "very_low" ? (map[k].tone === "ok" ? "" : "▼ ") : TONE_ICON[map[k].tone]}${esc(map[k].label)}</span>` : "";
const fmtWhen = s => s ? `${fmtDate(s.slice(0, 10))}${s.length > 10 ? ` ${s.slice(11, 16)}` : ""}` : "";
// A daily average (a watch or ring overnight) has a date, not a time.
const whenOf = r => r.kind === "daily" ? `${fmtDate(r.taken_at.slice(0, 10))} · daily average${r.app ? ` · ${r.app}` : ""}` : fmtWhen(r.taken_at);
const RANGES = [["7", "7 days"], ["30", "30 days"], ["90", "90 days"], ["365", "1 year"], ["all", "All"]];

// Temperatures show in the unit you pick (kept on this device); the first time,
// the unit of the latest reading, else °F for US English and °C elsewhere.
function tempUnit(d) {
  const saved = localStorage.getItem("mv.tempUnit");
  if (saved === "C" || saved === "F") return saved;
  const t = d && d.latest && d.latest.temp;
  if (t && t.temp_unit) return t.temp_unit;
  return /^en-US/i.test(navigator.language || "") ? "F" : "C";
}
const tempOf = (r, u) => r.temp_c == null ? null : u === "F" ? r.temp_f : r.temp_c;
const fmtTemp = (v, u) => v == null ? "" : `${(+v).toFixed(1)} °${u}`;

// ------------------------------------------------------------------ chart
// One chart per measure (never two scales on one chart). Blood pressure is the
// only one with two lines; both are mmHg, so they share the axis, each named
// at its end and in the legend. Lines are 2px, points 9px across; points out
// of the normal range turn red and get ▲/▼, so it never rests on color alone.
// Hover or focus snaps to the nearest reading and shows every value in it.
function chartSvg(spec, { w = 560, h = 220 } = {}) {
  const { series, band, refs = [], fmt = v => String(+v.toFixed(1)), floor, ceil } = spec;
  const all = series.flatMap(s => s.pts);
  if (!all.length) return "";
  const ts = [...new Set(all.map(p => p.t))].sort((a, b) => a - b);
  let ymin = Math.min(...all.map(p => p.v)), ymax = Math.max(...all.map(p => p.v));
  if (band) { ymin = Math.min(ymin, band[0]); ymax = Math.max(ymax, band[1]); }
  refs.forEach(r => { ymin = Math.min(ymin, r.v); ymax = Math.max(ymax, r.v); });
  const pad = (ymax - ymin) * 0.1 || 2;
  ymin -= pad; ymax += pad;
  if (floor != null) ymin = Math.max(ymin, floor);
  if (ceil != null) ymax = Math.min(ymax, ceil);
  const m = { l: 44, r: series.length > 1 ? 70 : 16, t: 14, b: 30 };
  let t0 = ts[0], t1 = ts[ts.length - 1];
  if (t0 === t1) { t0 -= 864e5; t1 += 864e5; }
  const X = v => m.l + (v - t0) / (t1 - t0) * (w - m.l - m.r);
  const Y = v => m.t + (1 - (v - ymin) / (ymax - ymin)) * (h - m.t - m.b);
  // Round tick steps (1, 2, 5, 10, 20...) between the padded ends.
  const raw = (ymax - ymin) / 5, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map(k => k * mag).find(k => k >= raw);
  const ticks = []; for (let v = Math.ceil(ymin / step) * step; v <= ymax + 1e-9; v += step) ticks.push(+v.toFixed(6));
  const xt = [];
  const span = t1 - t0, dayFmt = t => { const d = new Date(t); return span < 2.5 * 864e5 ? `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}` : fmtDate(d.toISOString().slice(0, 10)); };
  const nx = w < 480 ? 1 : 3;  // a phone has room for the first and last date only
  for (let i = 0; i <= nx; i++) xt.push(t0 + (t1 - t0) * i / nx);
  const bandSvg = band ? `<rect class="lband" x="${m.l}" width="${w - m.l - m.r}" y="${Y(Math.min(band[1], ymax))}" height="${Math.max(0, Y(Math.max(band[0], ymin)) - Y(Math.min(band[1], ymax)))}"/>` : "";
  // Many readings: smaller points and no ▲/▼ (they would bury the line); the
  // labels are still in the tooltip and the table.
  const dense = Math.max(...series.map(s => s.pts.length)) > 45, pr = dense ? 2.5 : 4.5;
  const lines = series.map(s => {
    const path = s.pts.map((p, i) => `${i ? "L" : "M"}${X(p.t).toFixed(1)},${Y(p.v).toFixed(1)}`).join("");
    const last = s.pts[s.pts.length - 1];
    return `<path class="lline ${s.cls || ""}" d="${path}"/>
      ${series.length > 1 && last ? `<text class="vend" x="${X(last.t) + 8}" y="${Y(last.v) + 4}">${esc(s.label)}</text>` : ""}
      ${s.pts.map(p => `<circle class="lpt ${s.cls || ""} ${p.out ? "out" : ""}" cx="${X(p.t).toFixed(1)}" cy="${Y(p.v).toFixed(1)}" r="${pr}" data-t="${p.t}"/>${p.out && !dense ? `<text class="lglyph" x="${X(p.t)}" y="${Y(p.v) + (p.out > 0 ? -10 : 18)}" text-anchor="middle">${p.out > 0 ? "▲" : "▼"}</text>` : ""}`).join("")}`;
  }).join("");
  const label = `${series.map(s => s.label).join(" and ")} over time; every reading is in the table below`;
  return `<svg class="lchart vchart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(label)}">
    ${ticks.map(v => `<line class="lgl" x1="${m.l}" x2="${w - m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text class="lax" x="${m.l - 8}" y="${Y(v) + 4}" text-anchor="end">${fmt(v)}</text>`).join("")}
    ${bandSvg}
    ${refs.filter(r => r.v > ymin && r.v < ymax).map(r => `<line class="vref" x1="${m.l}" x2="${w - m.r}" y1="${Y(r.v)}" y2="${Y(r.v)}"><title>${esc(r.label)}</title></line>`).join("")}
    ${xt.map((v, i) => `<text class="lax" x="${X(v)}" y="${h - 8}" text-anchor="${i === 0 ? "start" : i === xt.length - 1 ? "end" : "middle"}">${esc(dayFmt(v))}</text>`).join("")}
    <line class="lcross" y1="${m.t}" y2="${h - m.b}" x1="-10" x2="-10"/>
    ${lines}
    ${ts.map((t, i) => `<rect class="vhit" x="${(i ? (X(ts[i - 1]) + X(t)) / 2 : m.l).toFixed(1)}" width="${Math.max(1, ((i < ts.length - 1 ? (X(t) + X(ts[i + 1])) / 2 : w - m.r) - (i ? (X(ts[i - 1]) + X(t)) / 2 : m.l))).toFixed(1)}" y="${m.t}" height="${h - m.t - m.b}" data-t="${t}" tabindex="0"/>`).join("")}
  </svg>`;
}

function wireChart(box, spec, tipFor) {
  const svg = $("svg", box); if (!svg) return;
  const tip = document.createElement("div"); tip.className = "ltip"; box.appendChild(tip);
  const cross = $(".lcross", svg);
  const show = t => {
    const pts = $$(`.lpt[data-t="${t}"]`, svg);
    if (!pts.length) return;
    const x = +pts[0].getAttribute("cx"), y = Math.min(...pts.map(c => +c.getAttribute("cy")));
    cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.classList.add("on");
    $$(".lpt", svg).forEach(c => c.classList.toggle("hl", c.dataset.t === String(t)));
    tip.innerHTML = tipFor(+t);
    const r = svg.getBoundingClientRect(), k = r.width / svg.viewBox.baseVal.width;
    tip.style.left = Math.min(r.width - 170, Math.max(0, x * k - 70)) + "px";
    tip.style.top = Math.max(0, y * k - 84) + "px";
    tip.classList.add("on");
  };
  const hide = () => { tip.classList.remove("on"); cross.classList.remove("on"); $$(".lpt", svg).forEach(c => c.classList.remove("hl")); };
  $$(".vhit", svg).forEach(h => {
    h.addEventListener("pointerenter", () => show(h.dataset.t));
    h.addEventListener("focus", () => show(h.dataset.t));
    h.addEventListener("blur", hide);
  });
  svg.addEventListener("pointerleave", hide);
}

// ------------------------------------------------------------------ tab
async function viewVitals(pid) {
  if (!pid) return pickPatient();
  const [p, d, inf] = await Promise.all([API.req("GET", `/api/patients/${pid}`), API.req("GET", `/api/patients/${pid}/vitals`), info()]);
  const m = main();
  const u = tempUnit(d);
  const range = S.vitRange || "90";
  const L = d.latest, a = d.avg30;
  const rs = d.readings;
  const tile = (cls, title, val, unit, badge, r, extra = "") => `<div class="card vtile ${cls}"><div class="small muted">${esc(title)}</div>
    ${r ? `<div class="vval">${val}<span class="vunit">${esc(unit)}</span></div><div>${badge}</div><div class="small muted">${esc(whenOf(r))}${extra}</div>`
      : `<div class="vval none">–</div><div class="small muted">No reading yet</div>`}</div>`;
  m.innerHTML = `${mobileHead()}${patientHead(p, "vitals")}<div id="tabpanel" role="tabpanel" aria-labelledby="tab-vitals">
  <div class="section-h"><div><h2>Vitals</h2><p class="small muted">${rs.length ? `${rs.length} ${rs.length === 1 ? "reading" : "readings"} · last ${esc(fmtWhen(rs[0].taken_at))}` : "Nothing recorded yet"}</p></div>
    <div class="row">${rs.length ? `<a class="btn sm" href="/api/patients/${esc(p.id)}/vitals/export.csv" download>Export CSV</a>` : ""}
      <div class="seg vunitseg" role="group" aria-label="Temperature unit">${["F", "C"].map(x => `<button type="button" data-unit="${x}" class="${x === u ? "on" : ""}" aria-pressed="${x === u}">°${x}</button>`).join("")}</div>
      <button class="btn sm" id="vtimp">${I.upload} Import</button>
      <button class="btn sm primary" id="vtadd">${I.plus} Add reading</button></div></div>
  ${d.alerts.length ? `<div class="note warnnote">${I.warn}<div><b>Latest out of range: ${esc(d.alerts.join(", "))}.</b> One reading is not a diagnosis; take it again, and call your doctor if it stays out of range or you feel unwell.</div></div>` : ""}
  <div class="vtiles">
    ${tile("bp", "Blood pressure", L.bp ? `${L.bp.systolic}/${L.bp.diastolic}` : "", "mmHg", lvl(inf.bp_categories, L.bp && L.bp.bp_category), L.bp,
      a.bp_count > 1 ? ` · 30-day average ${Math.round(a.systolic)}/${Math.round(a.diastolic)}` : "")}
    ${tile("pulse", L.pulse && L.pulse.kind === "daily" ? "Resting pulse" : "Pulse", L.pulse ? L.pulse.pulse : "", "bpm", lvl(inf.pulse_levels, L.pulse && L.pulse.pulse_level), L.pulse)}
    ${tile("spo2", "SpO2 (oxygen)", L.spo2 ? L.spo2.spo2 : "", "%", lvl(inf.spo2_levels, L.spo2 && L.spo2.spo2_level), L.spo2)}
    ${tile("temp", "Temperature", L.temp ? (+tempOf(L.temp, u)).toFixed(1) : "", `°${u}`, lvl(inf.temp_levels, L.temp && L.temp.temp_level), L.temp,
      L.temp && L.temp.temp_site ? ` · ${inf.temp_sites[L.temp.temp_site]}` : "")}
  </div>
  ${rs.length ? `<div class="section-h vcharts-h"><h2>Over time</h2><div class="seg" role="group" aria-label="Time range">${RANGES.map(([k, l]) => `<button type="button" data-range="${k}" class="${k === range ? "on" : ""}" aria-pressed="${k === range}">${l}</button>`).join("")}</div></div>
  <div class="vcharts" id="vcharts"></div>
  <div class="section-h"><h2>All readings</h2></div>${table(S.vitAll ? rs : rs.slice(0, 40), inf, u)}
  ${rs.length > 40 && !S.vitAll ? `<div class="row" style="justify-content:center;margin-top:10px"><button class="btn sm" id="vtmore">Show all ${rs.length} readings</button></div>` : ""}` : empty()}
  <p class="small muted vfoot">Ranges are for adults at rest: blood pressure ${esc(inf.ranges.bp)} (American Heart Association, 2025). SpO2: ${esc(inf.ranges.spo2)}. Temperature: ${esc(inf.ranges.temp)}. Pulse: ${esc(inf.ranges.pulse)}. Your doctor may set different targets for you.</p></div>`;
  wirePatientHead(p);
  const refresh = () => viewVitals(pid).catch(handleErr);
  const ctx = { pid, inf, refresh, u };
  $("#vtadd").onclick = () => readingForm(ctx);
  $("#vtimp").onclick = () => importDialog(ctx);
  $$("[data-unit]").forEach(b => b.onclick = () => { localStorage.setItem("mv.tempUnit", b.dataset.unit); refresh(); });
  $$("[data-range]").forEach(b => b.onclick = () => { S.vitRange = b.dataset.range; refresh(); });
  const more = $("#vtmore"); if (more) more.onclick = () => { S.vitAll = true; refresh(); };
  const byId = Object.fromEntries(rs.map(x => [x.id, x]));
  $$("[data-vedit]").forEach(b => b.onclick = () => readingForm(ctx, byId[b.dataset.vedit]));
  if (rs.length) drawCharts($("#vcharts"), rs, inf, u, range);
}

function drawCharts(box, readings, inf, u, range) {
  const now = Date.now();
  const tOf = r => new Date(r.taken_at).getTime();
  const inRange = readings.filter(r => range === "all" || tOf(r) >= now - (+range) * 864e5).slice().reverse();
  const byT = {}; inRange.forEach(r => (byT[tOf(r)] = byT[tOf(r)] || r));
  const pts = (k, out, get = r => r[k]) => inRange.filter(r => get(r) != null).map(r => ({ t: tOf(r), v: +get(r), out: out(r) }));
  const bpOut = r => ["stage2", "severe"].includes(r.bp_category) ? 1 : r.bp_category === "low" ? -1 : 0;
  const w = Math.round(Math.max(320, Math.min(620, (box.clientWidth || innerWidth) / (innerWidth > 980 ? 2 : 1) - 34)));
  const h = innerWidth < 600 ? 190 : 220;
  const charts = [
    { id: "bp", title: "Blood pressure", unit: "mmHg", spec: { series: [
        { label: "Systolic", cls: "sys", pts: pts("systolic", bpOut) },
        { label: "Diastolic", cls: "dia", pts: pts("diastolic", bpOut) }],
      refs: [{ v: 130, label: "130 stage 1" }, { v: 80, label: "80 stage 1" }], floor: 0 }, legend: true },
    { id: "pulse", title: "Pulse", unit: "bpm", spec: { series: [{ label: "Pulse", pts: pts("pulse", r => r.pulse_level === "high" ? 1 : r.pulse_level === "low" ? -1 : 0) }], band: [60, 100], floor: 0 } },
    { id: "spo2", title: "SpO2", unit: "%", spec: { series: [{ label: "SpO2", pts: pts("spo2", r => r.spo2_level !== "normal" ? -1 : 0) }], band: [95, 100], ceil: 100.5 } },
    { id: "temp", title: "Temperature", unit: `°${u}`, spec: { series: [{ label: "Temperature", pts: pts("temp", r => ["fever", "high_fever"].includes(r.temp_level) ? 1 : r.temp_level === "low" ? -1 : 0, r => tempOf(r, u)) }],
      band: u === "F" ? [95, 99.3] : [35, 37.4], refs: [{ v: u === "F" ? 100.4 : 38, label: `Fever ${u === "F" ? "100.4" : "38.0"}` }], fmt: v => v.toFixed(1) } },
  ];
  box.innerHTML = charts.map(c => {
    const n = c.spec.series[0].pts.length;
    return `<div class="card vchartcard" data-chart="${c.id}"><div class="vch"><h3>${esc(c.title)} <span class="small muted">${esc(c.unit)}</span></h3>
      ${c.legend ? `<div class="vlegend small"><span><i class="vsw sys"></i>Systolic</span><span><i class="vsw dia"></i>Diastolic</span><span><i class="vsw ref"></i>130/80</span></div>`
        : `<div class="vlegend small">${c.spec.band ? `<span><i class="vsw band"></i>Normal range</span>` : ""}${c.id === "temp" ? `<span><i class="vsw ref"></i>Fever</span>` : ""}</div>`}</div>
      <div class="lchartbox">${n ? chartSvg(c.spec, { w, h }) : `<p class="small muted vnone">No ${esc(c.title.toLowerCase())} readings ${range === "all" ? "yet" : "in this time range"}.</p>`}</div></div>`;
  }).join("");
  const tip = t => {
    const r = byT[t]; if (!r) return "";
    const rows = [];
    if (r.systolic != null) rows.push(`<b>${r.systolic}/${r.diastolic}</b> mmHg ${lvl(inf.bp_categories, r.bp_category)}`);
    if (r.pulse != null) rows.push(`Pulse ${r.pulse} bpm`);
    if (r.spo2 != null) rows.push(`SpO2 ${r.spo2}% ${r.spo2_level !== "normal" ? lvl(inf.spo2_levels, r.spo2_level) : ""}`);
    if (r.temp_c != null) rows.push(`${esc(fmtTemp(tempOf(r, u), u))} ${r.temp_level !== "normal" ? lvl(inf.temp_levels, r.temp_level) : ""}`);
    return `<div class="small muted">${esc(r.kind === "daily" ? `${fmtDate(r.taken_at.slice(0, 10))} · daily average` : fmtWhen(r.taken_at))}</div>${rows.map(x => `<div class="small">${x}</div>`).join("")}`;
  };
  charts.forEach(c => { const el = $(`[data-chart="${c.id}"] .lchartbox`, box); if (el) wireChart(el, c.spec, tip); });
}

function table(rs, inf, u) {
  return `<div class="card scroll"><table class="stk vtable"><thead><tr><th>When</th><th>Blood pressure</th><th>Pulse</th><th>SpO2</th><th>Temperature</th><th>Notes</th><th></th></tr></thead><tbody>
  ${rs.map(r => `<tr><td data-l="When" class="nowrap">${esc(r.kind === "daily" ? fmtDate(r.taken_at.slice(0, 10)) : fmtWhen(r.taken_at))}${srcLine(r, inf)}</td>
    <td data-l="Blood pressure">${r.systolic != null ? `<b class="num">${r.systolic}/${r.diastolic}</b> ${lvl(inf.bp_categories, r.bp_category)}${r.arm || r.position ? `<div class="small muted">${esc([inf.arms[r.arm], inf.positions[r.position]].filter(Boolean).join(" · "))}</div>` : ""}` : ""}</td>
    <td data-l="Pulse">${r.pulse != null ? `<span class="num">${r.pulse}</span> ${r.pulse_level !== "normal" ? lvl(inf.pulse_levels, r.pulse_level) : ""}${r.kind === "daily" ? `<div class="small muted">resting</div>` : ""}` : ""}</td>
    <td data-l="SpO2">${r.spo2 != null ? `<span class="num">${r.spo2}%</span> ${r.spo2_level !== "normal" ? lvl(inf.spo2_levels, r.spo2_level) : ""}${r.spo2_min != null ? `<div class="small muted">lowest ${r.spo2_min}%</div>` : ""}` : ""}</td>
    <td data-l="Temperature">${r.temp_c != null ? `<span class="num">${esc(fmtTemp(tempOf(r, u), u))}</span> ${r.temp_level !== "normal" ? lvl(inf.temp_levels, r.temp_level) : ""}${r.temp_site ? `<div class="small muted">${esc(inf.temp_sites[r.temp_site])}</div>` : ""}` : ""}</td>
    <td data-l="Notes" class="small">${esc(r.notes || "")}</td>
    <td class="num"><button class="btn sm ghost" data-vedit="${esc(r.id)}">Edit</button></td></tr>`).join("")}</tbody></table></div>`;
}

// Where an imported reading came from: "Daily average · Oura via Health Connect".
function srcLine(r, inf) {
  if (!r.source || r.source === "manual") return "";
  const via = r.source === "apple_health_export" ? "Apple Health" : (inf.sources || {})[r.source] || "";
  const who = r.app && r.app !== via ? `${r.app} via ${via}` : via;
  const dev = r.device && !(r.app || "").includes(r.device) ? r.device : "";
  return `<div class="small muted vsrc">${r.kind === "daily" ? "Daily average · " : ""}${esc([who, dev].filter(Boolean).join(" · "))}</div>`;
}

function empty() {
  return `<div class="card empty">${I.heart}<h2>No vitals recorded yet</h2><p>Add blood pressure from a home cuff, oxygen from a pulse oximeter or a temperature, and see how they change over time.
    Or bring them in from a watch, ring or health app with <b>Import</b>.</p></div>`;
}

async function pickPatient() {
  const list = await API.req("GET", "/api/patients");
  if (list.length === 1) return go("vitals", list[0].id);
  main().innerHTML = `${mobileHead()}<div class="top"><div><h1>Vitals</h1><p class="sub">Vitals are kept in each patient's record, next to their scans, labs and vaccinations. Choose whose to open.</p></div></div>
  <div class="plist">${list.length ? list.map(p => `<a class="card pcard" href="#/vitals/${esc(p.id)}" data-go="vitals/${esc(p.id)}"><div class="avatar">${esc(initials(p.name))}</div><div><h3>${esc(p.name)}</h3><div class="meta">${p.date_of_birth ? `<span>${esc(fmtDate(p.date_of_birth))}</span>` : ""}</div></div></a>`).join("")
    : `<div class="card empty" style="grid-column:1/-1">${I.users}<h2>Add a patient first</h2><p>Vitals belong to a patient record.</p><a class="btn primary" href="#/patients" data-go="patients">Go to patients</a></div>`}</div>`;
}

// ------------------------------------------------------------------ import
// Watches, rings and apps: a file here (Apple Health export, CSV), or the
// phone app's Health Connect sync. Nothing is saved until the review is confirmed.
const n = (k, one, many) => `${k.toLocaleString()} ${k === 1 ? one : many}`;

async function importDialog(ctx) {
  const { pid, refresh } = ctx;
  const imps = await API.req("GET", `/api/patients/${pid}/vitals/imports`);
  const body = `<div class="stack vimp" id="vimp">
    <section><h3>From a file</h3>
      <label class="drop vdrop" tabindex="0"><input type="file" id="vifile" accept=".zip,.xml,.csv,.tsv,.txt,application/zip,text/csv,text/xml" hidden>
        ${I.upload}<div><b>Choose a file</b><div class="small muted">Apple Health export.zip, or a CSV</div></div></label>
      <details class="small"><summary>Apple Watch, iPhone and apps that sync to Apple Health</summary>
        <p>In the Health app on the iPhone, tap your picture, then <b>Export All Health Data</b>, and save or send export.zip to this computer. Blood pressure, blood oxygen, body temperature and resting heart rate are read; steps, workouts and everything else are skipped.</p></details>
      <details class="small"><summary>CSV from a cuff, an app or a spreadsheet</summary>
        <p>Omron Connect, Withings, Qardio and most apps can export CSV. The first row should name the columns, such as Date, Time, Systolic, Diastolic, Pulse, SpO2 and Temperature. MedVault's own Export CSV works too.</p></details>
    </section>
    <section><h3>From your phone</h3>
      <p class="small"><b>Android:</b> in the MedVault app, open this patient and choose <b>Health Connect</b> in the menu. It syncs what Samsung Health (Galaxy Watch, Galaxy Ring), Fitbit and Pixel Watch, Garmin Connect, Oura, Ultrahuman, RingConn, Withings, Omron and other apps share with Health Connect.</p>
      <p class="small"><b>iPhone:</b> use the Apple Health export above.</p>
    </section>
    <p class="small muted">What is kept: every blood pressure and body temperature reading; SpO2 spot checks, or one daily average when a watch or ring measures all night; resting heart rate once a day. The same data imported twice is only added once.</p>
    ${imps.length ? `<section><h3>Imported</h3><div class="vimplist">${imps.map(x => `<div class="row vimprow"><div><b>${esc(x.id.startsWith("sync-") ? `${x.source_label} sync` : x.name || x.source_label)}</b>
      <div class="small muted">${esc(n(x.readings, "reading", "readings"))} · ${esc(fmtDate((x.first || "").slice(0, 10)))}${x.last && x.last.slice(0, 10) !== (x.first || "").slice(0, 10) ? ` to ${esc(fmtDate(x.last.slice(0, 10)))}` : ""}${x.imported_at ? ` · imported ${esc(fmtDate(x.imported_at.slice(0, 10)))}` : ""}</div></div>
      <button class="btn sm ghost danger" data-undo="${esc(x.id)}">Remove</button></div>`).join("")}</div></section>` : ""}
    <p class="err" id="vierr" role="alert"></p></div>`;
  const mm = modal("Import vitals", body, { wide: true });
  const input = $("#vifile", mm.el);
  $(".vdrop", mm.el).onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } };
  const drop = $(".vdrop", mm.el);
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); if (e.dataTransfer.files[0]) send(e.dataTransfer.files[0]); };
  input.onchange = () => input.files[0] && send(input.files[0]);
  async function send(file) {
    const box = $("#vimp", mm.el);
    box.innerHTML = `<div class="card qitem"><span class="spin"></span><div><b>${esc(file.name)}</b><div class="small muted" id="vipt">Uploading…</div></div></div>`;
    const fd = new FormData(); fd.append("file", file, file.name);
    try {
      const r = await API.upload(`/api/patients/${pid}/vitals/import`, fd, f => { const t = $("#vipt", mm.el); if (t) t.textContent = f < 1 ? `Uploading ${Math.round(f * 100)}%` : "Reading the file…"; });
      review(r);
    } catch (er) { mm.close(); handleErr(er); }
  }
  function review(r) {
    const s = r.summary, res = r.result;
    const parts = [s.bp && n(s.bp, "blood pressure reading", "blood pressure readings"), s.spo2 && n(s.spo2, "SpO2 value", "SpO2 values"), s.pulse && n(s.pulse, "pulse value", "pulse values"), s.temp && n(s.temp, "temperature", "temperatures")].filter(Boolean);
    const known = res.unchanged + res.duplicate + res.ignored;
    $("#vimp", mm.el).innerHTML = `<div class="stack">
      <p><b>${esc(r.name)}</b> · ${esc(r.source_label)}</p>
      <div class="card vimpsum"><div class="vimpnum"><b>${esc(n(res.added, "new reading", "new readings"))}</b> to add</div>
        <div class="small muted">${esc(parts.join(", "))}${s.daily ? `, as ${esc(n(s.daily, "daily value", "daily values"))} from watches and rings` : ""} · ${esc(fmtDate(s.first.slice(0, 10)))} to ${esc(fmtDate(s.last.slice(0, 10)))}</div>
        ${known ? `<div class="small muted">${esc(n(known, "reading is", "readings are"))} already in MedVault or were deleted before, and stay as they are.</div>` : ""}
        ${res.updated ? `<div class="small muted">${esc(n(res.updated, "reading", "readings"))} changed since the last import and will be updated.</div>` : ""}
        ${res.invalid ? `<div class="small warn">${esc(n(res.invalid, "row", "rows"))} could not be read and will be skipped${res.errors[0] ? `, such as ${esc(res.errors[0].taken_at || "")}: ${esc(res.errors[0].error)}` : ""}.</div>` : ""}</div>
      ${s.apps.length ? `<div><h3>From</h3><ul class="small vimpapps">${s.apps.map(a => `<li>${esc(a.name)} <span class="muted">· ${esc(n(a.readings, "reading", "readings"))}</span></li>`).join("")}</ul></div>` : ""}
      <p class="err" id="vierr" role="alert"></p>
      <div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="viok" ${res.added + res.updated ? "" : "disabled"}>${res.added + res.updated ? `Import ${esc(n(res.added + res.updated, "reading", "readings"))}` : "Nothing new to import"}</button></div></div>`;
    $("#viok", mm.el).onclick = async e => {
      e.target.disabled = true;
      try {
        const d = await API.req("POST", `/api/patients/${pid}/vitals/import/${r.token}`);
        mm.close(); toast(`Imported ${n(d.added + d.updated, "reading", "readings")}`); refresh();
      } catch (er) { $("#vierr", mm.el).textContent = er.message; e.target.disabled = false; }
    };
  }
  $$("[data-undo]", mm.el).forEach(b => b.onclick = async () => {
    const x = imps.find(i => i.id === b.dataset.undo);
    const sync = x.id.startsWith("sync-");
    if (!await confirmBox(`Remove ${n(x.readings, "reading", "readings")}?`, sync
      ? `Every reading the ${esc(x.source_label)} sync added is removed. If the sync is still on in the phone app, it adds them back on its next run; turn it off there first.`
      : `Every reading this import added is removed, including any you edited since. Existing backups keep their copy.`, "Remove")) return;
    try { await API.req("DELETE", `/api/patients/${pid}/vitals/imports/${x.id}`); mm.close(); toast("Removed"); refresh(); } catch (er) { handleErr(er); }
  });
}

// ------------------------------------------------------------------ form
function localNow() {
  const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

function readingForm(ctx, rec) {
  const { pid, inf, refresh, u } = ctx;
  const v = rec || {};
  const val = k => esc(v[k] ?? "");
  const tu = rec && rec.temp_unit ? rec.temp_unit : u;
  const tv = rec && rec.temp_c != null ? (tu === "F" ? rec.temp_f : rec.temp_c) : "";
  const body = `<form class="stack" id="vtform">
    <label class="f">When<input type="datetime-local" name="taken_at" required value="${esc(v.taken_at || localNow())}" max="${esc(localNow().slice(0, 10))}T23:59"></label>
    <fieldset class="vfs"><legend>Blood pressure</legend>
      <div class="grid3"><label class="f">Systolic <span class="hint">top number</span><input name="systolic" inputmode="numeric" pattern="[0-9]*" value="${val("systolic")}" placeholder="120 mmHg"></label>
        <label class="f">Diastolic <span class="hint">bottom number</span><input name="diastolic" inputmode="numeric" pattern="[0-9]*" value="${val("diastolic")}" placeholder="80 mmHg"></label>
        <label class="f">Pulse <span class="hint">beats a minute</span><input name="pulse" inputmode="numeric" pattern="[0-9]*" value="${val("pulse")}" placeholder="70"></label></div>
      <div class="grid2"><label class="f">Arm<select name="arm">${opt(inf.arms, v.arm, "Not recorded")}</select></label><label class="f">Position<select name="position">${opt(inf.positions, v.position, "Not recorded")}</select></label></div></fieldset>
    <fieldset class="vfs"><legend>Oxygen and temperature</legend>
      <div class="grid3"><label class="f">SpO2 <span class="hint">oxygen, %</span><input name="spo2" inputmode="numeric" pattern="[0-9]*" value="${val("spo2")}" placeholder="98"></label>
        <label class="f">Temperature <span class="hint">°F or °C</span><span class="vtin"><input name="temp" inputmode="decimal" value="${esc(tv ?? "")}" placeholder="${tu === "F" ? "98.6" : "37.0"}"><select name="temp_unit" aria-label="Unit"><option value="F" ${tu === "F" ? "selected" : ""}>°F</option><option value="C" ${tu === "C" ? "selected" : ""}>°C</option></select></span></label>
        <label class="f">Taken in <span class="hint">optional</span><select name="temp_site">${opt(inf.temp_sites, v.temp_site, "Not recorded")}</select></label></div></fieldset>
    <label class="f">Notes <span class="hint">how you felt, medication, device</span><textarea name="notes" rows="2">${val("notes")}</textarea></label>
    <p class="small muted">Fill in what you measured; the rest can stay empty.</p>
    <p class="err" id="vterr" role="alert"></p></form>`;
  const mm = modal(rec ? "Edit reading" : "Add a reading", body,
    { footer: `${rec ? `<button class="btn danger" id="vtdel">Delete</button><span style="flex:1"></span>` : ""}<button class="btn" data-close>Cancel</button><button class="btn primary" id="vtsave">Save</button>` });
  const form = $("#vtform", mm.el);
  const save = async e => {
    e && e.preventDefault();
    const b = {};
    [...form.elements].forEach(el => { if (el.name) b[el.name] = el.value.trim() || null; });
    if (!b.temp) delete b.temp_unit;
    if (!b.temp && !(rec && rec.temp_c != null)) delete b.temp;
    const btn = $("#vtsave", mm.el); btn.disabled = true;
    try {
      if (rec) await API.req("PUT", `/api/vitals/${rec.id}`, b); else await API.req("POST", `/api/patients/${pid}/vitals`, b);
      mm.close(); toast(rec ? "Saved" : "Added"); refresh();
    } catch (er) { $("#vterr", mm.el).textContent = er.message; btn.disabled = false; }
  };
  form.onsubmit = save; $("#vtsave", mm.el).onclick = save;
  const del = $("#vtdel", mm.el);
  if (del) del.onclick = async () => {
    if (!await confirmBox("Delete this reading?", `The reading from ${esc(fmtWhen(rec.taken_at))} is removed. Existing backups keep their copy.`)) return;
    try { await API.req("DELETE", `/api/vitals/${rec.id}`); mm.close(); toast("Deleted"); refresh(); } catch (er) { handleErr(er); }
  };
}

window.SV_VIEWS = { ...(window.SV_VIEWS || {}), vitals: viewVitals };
if (S.status && S.route && S.route.name === "vitals") window.SV.render();
})();
