/* VacTrack: vaccinations in a Vaccines tab of each patient record
   (#/vaccines/<patient>): every dose with its date, lot, who gave it and where,
   and when the next one is due. Upload a photo of a vaccine card, a SMART
   Health Card or an export (FHIR, C-CDA, HL7, CSV); check what was read, then save. */
(() => {
"use strict";
const { API, S, $, $$, esc, fmtDate, toast, modal, confirmBox, main, mobileHead, handleErr, go, wireDrop, I, initials, patientHead, wirePatientHead } = window.SV;

let INFO = null;
const info = async () => INFO || (INFO = await API.req("GET", "/api/vaccines/info"));
const opt = (map, sel, blank) => `${blank != null ? `<option value="">${esc(blank)}</option>` : ""}${Object.entries(map).map(([k, v]) => `<option value="${esc(k)}" ${k === sel ? "selected" : ""}>${esc(v)}</option>`).join("")}`;
const STATUS = {
  overdue: ["err", "Overdue"], due_soon: ["warn", "Due soon"], scheduled: ["gray", "Scheduled"], complete: ["ok", "Complete"], recorded: ["gray", "On record"],
};
const badge = g => { const [cls, txt] = STATUS[g.status] || STATUS.recorded; return `<span class="badge ${cls}">${txt}</span>`; };
// Whose recommendations drive the reminders: the patient's own pick, or the vault default (Settings).
const schedLabel = (inf, id) => (inf.schedules.find(s => s.id === id) || { label: id }).label;
const schedOptions = (inf, cur) => `<option value="" ${cur.own ? "" : "selected"}>Default: ${esc(schedLabel(inf, inf.default_schedule))}</option>${inf.schedules.map(s => `<option value="${esc(s.id)}" ${cur.own && s.id === cur.id ? "selected" : ""}>${esc(s.label)}</option>`).join("")}`;
const footText = sc => `${sc.id === "card"
  ? "Reminders use only the next-due dates written on cards or typed in."
  : `Reminders use the next-due date on the card when there is one, otherwise the adult recommendations of ${esc(sc.label)}.`} Childhood vaccines follow age in months, so only dates from the card are used for them. Your doctor or pharmacist decides what you need.${(sc.sources || []).length
  ? ` Sources: ${sc.sources.map(x => `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.title)}</a>`).join("; ")}.` : ""}`;
const groupLabel = (inf, id) => (inf.groups.find(g => g.id === id) || { label: id }).label;
const dueText = g => g.next_due ? `${g.status === "overdue" ? "Was due" : "Next due"} <b>${esc(fmtDate(g.next_due))}</b>${g.how === "card" ? ` <span class="small muted">(from the card)</span>` : ""}` : g.status === "complete" ? "Series complete" : "";

// ------------------------------------------------------------------ tab
async function viewVaccines(pid) {
  if (!pid) return pickPatient();
  const [p, d, inf] = await Promise.all([API.req("GET", `/api/patients/${pid}`), API.req("GET", `/api/patients/${pid}/vaccines`), info()]);
  const m = main();
  const sub = S.vaxSub || "groups";
  const next = d.groups.filter(g => g.next_due && g.next_due >= d.today).sort((a, b) => a.next_due.localeCompare(b.next_due))[0];
  const overdue = d.groups.filter(g => g.status === "overdue").length;
  const subs = [["groups", "By vaccine", d.groups.length], ["doses", "All doses", d.doses.length], ["files", "Cards and files", d.imports.length]];
  m.innerHTML = `${mobileHead()}${patientHead(p, "vaccines")}<div id="tabpanel" role="tabpanel" aria-labelledby="tab-vaccines">
  <div class="section-h"><div><h2>Vaccinations</h2><p class="small muted">${[d.doses.length ? `${d.doses.length} ${d.doses.length === 1 ? "dose" : "doses"} recorded` : "Nothing recorded yet", overdue ? `<b>${overdue} overdue</b>` : "", next ? `next due <b>${esc(fmtDate(next.next_due))}</b> (${esc(next.label)})` : ""].filter(Boolean).join(" · ")}</p></div>
    <div class="row">${d.doses.length ? `<a class="btn sm" href="/api/patients/${esc(p.id)}/vaccines/export.csv" download>Export CSV</a>` : ""}
      <button class="btn sm" id="vadd">${I.plus} Add a dose</button>
      <label tabindex="0" role="button" class="btn sm">${I.camera} Photo of a card<input type="file" id="vcam" accept="image/*" capture="environment" hidden></label>
      <button class="btn sm primary" id="vup">${I.upload} Upload records</button></div></div>
  <div class="drop" id="vdrop">${I.syringe}<div><b>Drop a vaccine card or vaccination record here</b><div class="small muted">Read automatically: photos and PDFs of vaccine cards${inf.ocr ? "" : " (photos need OCR on the server)"} and registry printouts, SMART Health Cards (the file, or the QR code on a card), FHIR JSON, C-CDA XML, HL7 and CSV. ZIP files are unpacked. You check everything before it is saved. Nothing leaves this server.</div></div>
    <div class="row" style="justify-content:center"><label tabindex="0" role="button" class="btn sm">Choose files<input type="file" id="vfi" multiple hidden accept=".zip,.pdf,.csv,.tsv,.json,.xml,.txt,.hl7,.smart-health-card,image/*,application/pdf,application/zip"></label></div></div>
  <div id="vprog"></div>
  ${d.drafts.length ? `<div class="note warnnote">${I.warn}<div><b>${d.drafts.length} ${d.drafts.length === 1 ? "upload is" : "uploads are"} waiting for your review.</b> Nothing from ${d.drafts.length === 1 ? "it" : "them"} is in the record until you check and save.
    <div class="row" style="margin-top:8px">${d.drafts.map(x => `<button class="btn sm" data-draft="${esc(x.id)}">Review ${esc((x.filenames || [])[0] || "upload")}${(x.filenames || []).length > 1 ? ` +${x.filenames.length - 1}` : ""}</button>`).join("")}</div></div></div>` : ""}
  <div class="vsched"><label class="f">Follow vaccine recommendations from<select id="vsch">${schedOptions(inf, d.schedule)}</select></label>
    <p class="small muted">${esc(d.schedule.note || "")}${d.age == null && d.schedule.id !== "card" ? " Add a date of birth to see what is recommended at this age." : ""}</p></div>
  ${d.due.length ? `<div class="card vdue"><div class="side-h"><h3>Due now</h3><span class="badge warn">${d.due.length}</span></div>
    <ul>${d.due.map(g => `<li><div><b>${esc(g.label)}</b> ${badge(g)}<div class="small muted">${dueText(g)}${g.last_date ? ` · last dose ${esc(fmtDate(g.last_date))}` : ""}${g.rule ? ` · ${esc(g.rule)}` : ""}</div></div>
      <button class="btn sm" data-record="${esc(g.id)}">${I.plus} Record dose</button></li>`).join("")}</ul></div>` : ""}
  ${(d.recommended || []).length ? `<div class="card vdue vrec"><div class="side-h"><h3>Recommended at ${esc(d.age)} <span class="small muted">(${esc(d.schedule.short)})</span></h3><span class="badge gray">${d.recommended.length}</span></div>
    <p class="small muted">Nothing is on record for these. If one was given, add the dose so reminders can follow it.</p>
    <ul>${d.recommended.map(g => `<li><div><b>${esc(g.label)}</b><div class="small muted">${esc(g.rule || "")}</div></div>
      <button class="btn sm" data-record="${esc(g.id)}">${I.plus} Record dose</button></li>`).join("")}</ul></div>` : ""}
  <div class="seg dsub" role="tablist" aria-label="Vaccinations">${subs.map(([k, l, n]) => `<button type="button" role="tab" aria-selected="${k === sub}" class="${k === sub ? "on" : ""}" data-sub="${k}">${esc(l)} <span class="n">${n}</span></button>`).join("")}</div>
  <div id="vsubpanel">${{ groups: groupsView, doses: dosesView, files: filesView }[sub](d, inf)}</div>
  <p class="small muted vfoot">${footText(d.schedule)}</p></div>`;
  wirePatientHead(p);
  const refresh = () => viewVaccines(pid).catch(handleErr);
  const ctx = { pid, p, d, inf, refresh };
  wireDrop($("#vdrop"), files => upload(ctx, files));
  $("#vup").onclick = () => $("#vfi").click();
  $("#vfi").onchange = e => e.target.files.length && upload(ctx, [...e.target.files]);
  $("#vcam").onchange = e => e.target.files[0] && upload(ctx, [e.target.files[0]]);
  $("#vadd").onclick = () => doseForm(ctx);
  $$("[data-sub]").forEach(b => b.onclick = () => { S.vaxSub = b.dataset.sub; refresh(); });
  $$("[data-draft]").forEach(b => b.onclick = async () => { try { review(ctx, await API.req("GET", `/api/vaccines/${b.dataset.draft}`)); } catch (e) { handleErr(e); } });
  const byId = Object.fromEntries(d.doses.map(x => [x.id, x]));
  $$("[data-edit]").forEach(b => b.onclick = () => doseForm(ctx, byId[b.dataset.edit]));
  $("#vsch").onchange = async e => {
    const v = e.target.value || null;
    try { await API.req("PUT", `/api/patients/${pid}`, { vaccine_schedule: v }); toast(`Reminders now follow ${schedLabel(inf, v || inf.default_schedule)}`); refresh(); } catch (er) { handleErr(er); }
  };
  $$("[data-record]").forEach(b => b.onclick = () => {
    const g = d.groups.find(x => x.id === b.dataset.record);
    doseForm(ctx, null, { vaccine: g && g.last_vaccine, groups: [b.dataset.record], date: new Date().toISOString().slice(0, 10) });
  });
}

async function pickPatient() {
  const list = await API.req("GET", "/api/patients");
  if (list.length === 1) return go("vaccines", list[0].id);
  main().innerHTML = `${mobileHead()}<div class="top"><div><h1>Vaccinations</h1><p class="sub">Vaccinations are kept in each patient's record, next to their scans, labs and dental records. Choose whose to open.</p></div></div>
  <div class="plist">${list.length ? list.map(p => `<a class="card pcard" href="#/vaccines/${esc(p.id)}" data-go="vaccines/${esc(p.id)}"><div class="avatar">${esc(initials(p.name))}</div><div><h3>${esc(p.name)}</h3><div class="meta">${p.date_of_birth ? `<span>${esc(fmtDate(p.date_of_birth))}</span>` : ""}</div></div></a>`).join("")
    : `<div class="card empty" style="grid-column:1/-1">${I.users}<h2>Add a patient first</h2><p>Vaccinations belong to a patient record.</p><a class="btn primary" href="#/patients" data-go="patients">Go to patients</a></div>`}</div>`;
}

// ------------------------------------------------------------------ sub views
function doseLine(x, inf) {
  const where = [x.location, x.given_by].filter(Boolean).join(" · ");
  return `<li><span class="vdate">${esc(fmtDate(x.date))}</span><div><button class="linkish" data-edit="${esc(x.id)}">${esc(x.vaccine)}</button>${x.dose_number ? ` <span class="badge gray">${/^\d+$/.test(x.dose_number) ? "Dose " : ""}${esc(x.dose_number)}</span>` : ""}
    <div class="small muted">${[x.manufacturer, x.lot ? `Lot ${x.lot}` : "", inf.sites[x.site], where].filter(Boolean).map(esc).join(" · ")}</div></div></li>`;
}

function groupsView(d, inf) {
  if (!d.groups.length) return empty();
  const doses = g => d.doses.filter(x => (x.groups || []).includes(g.id));
  return `<div class="vgroups">${d.groups.map(g => `<div class="card vgroup ${g.status}"><div class="vg-h"><div><h3>${esc(g.label)}</h3>${g.rule ? `<div class="small muted">${esc(g.rule)}</div>` : ""}</div>${badge(g)}</div>
    ${dueText(g) ? `<p class="small vg-due">${dueText(g)}</p>` : ""}
    <ul class="vdoses">${doses(g).map(x => doseLine(x, inf)).join("")}</ul></div>`).join("")}</div>`;
}

function dosesView(d, inf) {
  if (!d.doses.length) return empty();
  return `<div class="card scroll"><table class="stk"><thead><tr><th>Date</th><th>Vaccine</th><th>Dose</th><th>Manufacturer</th><th>Lot</th><th>Site</th><th>Given by / where</th><th>Next due</th><th></th></tr></thead><tbody>
  ${d.doses.map(x => `<tr><td data-l="Date" class="nowrap">${esc(fmtDate(x.date))}</td><td data-l="Vaccine"><b>${esc(x.vaccine)}</b><div class="small muted">${esc((x.groups || []).map(g => groupLabel(inf, g)).join(", "))}</div></td>
    <td data-l="Dose">${esc(x.dose_number || "")}</td><td data-l="Manufacturer">${esc(x.manufacturer || "")}</td><td data-l="Lot" class="mono">${esc(x.lot || "")}</td>
    <td data-l="Site">${esc(inf.sites[x.site] || "")}${x.route ? `<div class="small muted">${esc((inf.routes[x.route] || "").replace(/ \(.*\)$/, ""))}</div>` : ""}</td>
    <td data-l="Given by / where">${esc([x.given_by, x.location].filter(Boolean).join(" · "))}</td><td data-l="Next due" class="nowrap">${esc(fmtDate(x.next_due) || "")}</td>
    <td class="num">${x.file_id ? `<a class="btn sm ghost" href="${esc(API.fileUrl(x.file_id))}" target="_blank" rel="noopener">Card</a>` : ""}<button class="btn sm ghost" data-edit="${esc(x.id)}">Edit</button></td></tr>`).join("")}</tbody></table></div>`;
}

function filesView(d) {
  return `<div class="section-h"><h2>Cards and files</h2>${d.docs_study_id ? `<a class="btn sm" href="#/study/${esc(d.docs_study_id)}" data-go="study/${esc(d.docs_study_id)}">${I.file} All originals</a>` : ""}</div>
  ${d.imports.length ? `<div class="stack">${d.imports.map(x => `<div class="card vimp"><div><b>${esc((x.filenames || []).join(", ") || "Upload")}</b><div class="small muted">${[fmtDate((x.created_at || "").slice(0, 10)), x.format, x.summary, x.issuer ? `issued by ${x.issuer}` : ""].filter(Boolean).map(esc).join(" · ")}</div></div>
    <div class="row">${(x.file_ids || []).slice(0, 3).map((f, i) => `<a class="btn sm ghost" href="${esc(API.fileUrl(f))}" target="_blank" rel="noopener">Open${x.file_ids.length > 1 ? " " + (i + 1) : ""}</a>`).join("")}</div></div>`).join("")}</div>`
    : `<div class="card empty">${I.file}<h2>No cards or files yet</h2><p>Photos of vaccine cards and the files you upload are kept here, encrypted, so you can always show the original.</p></div>`}`;
}

function empty() {
  return `<div class="card empty">${I.syringe}<h2>No vaccinations recorded yet</h2><p>Take a photo of a vaccine card, upload a SMART Health Card or a record from your doctor, pharmacy or state registry, or add doses by hand.</p></div>`;
}

// ------------------------------------------------------------------ form
function vaccineList(inf, id) {
  return `<datalist id="${id}">${inf.vaccines.map(v => `<option value="${esc(v.name)}"></option>`).join("")}</datalist>`;
}

function doseForm(ctx, rec, preset = {}) {
  const { pid, inf, refresh } = ctx;
  const v = { ...preset, ...(rec || {}) };
  const val = k => esc(v[k] ?? "");
  const grp = (v.groups || [])[0] || "";
  const body = `<form class="stack" id="vform">
    <div class="grid2"><label class="f">Vaccine<input name="vaccine" list="vlist" value="${val("vaccine")}" required placeholder="Flu, Tdap (Boostrix), COVID-19…" autocomplete="off"></label>
      <label class="f">Protects against<select name="groups"><option value="">Work it out from the name</option>${inf.groups.map(g => `<option value="${esc(g.id)}" ${g.id === grp && rec ? "selected" : ""}>${esc(g.label)}</option>`).join("")}</select></label></div>
    ${vaccineList(inf, "vlist")}
    <div class="grid3"><label class="f">Date given<input type="date" name="date" required value="${val("date")}"></label><label class="f">Dose <span class="hint">1, 2, booster</span><input name="dose_number" value="${val("dose_number")}"></label><label class="f">Lot number<input name="lot" value="${val("lot")}" class="mono" autocapitalize="characters"></label></div>
    <div class="grid3"><label class="f">Manufacturer<input name="manufacturer" value="${val("manufacturer")}"></label><label class="f">Site<select name="site">${opt(inf.sites, v.site, "Not recorded")}</select></label><label class="f">Route<select name="route">${opt(inf.routes, v.route, "Not recorded")}</select></label></div>
    <div class="grid2"><label class="f">Given by<input name="given_by" value="${val("given_by")}" placeholder="Nurse, pharmacist or doctor"></label><label class="f">Where<input name="location" value="${val("location")}" placeholder="Clinic or pharmacy"></label></div>
    <div class="grid2"><label class="f">Next dose due <span class="hint">if written on the card</span><input type="date" name="next_due" value="${val("next_due")}"></label><label class="f">CVX code <span class="hint">optional</span><input name="cvx" value="${val("cvx")}" inputmode="numeric" maxlength="3"></label></div>
    <label class="check"><input type="checkbox" name="series_complete" ${v.series_complete ? "checked" : ""}> No more reminders for this vaccine (series complete)</label>
    <label class="f">Notes <span class="hint">reactions, travel, reason</span><textarea name="notes" rows="2">${val("notes")}</textarea></label>
    <p class="err" id="verr" role="alert"></p></form>`;
  const mm = modal(rec ? "Edit vaccination" : "Add a vaccination", body,
    { footer: `${rec ? `<button class="btn danger" id="vdel">Delete</button><span style="flex:1"></span>` : ""}${rec && rec.file_id ? `<a class="btn" href="${esc(API.fileUrl(rec.file_id))}" target="_blank" rel="noopener">Card</a>` : ""}<button class="btn" data-close>Cancel</button><button class="btn primary" id="vsave">Save</button>` });
  const form = $("#vform", mm.el);
  const save = async e => {
    e && e.preventDefault();
    const b = {};
    [...form.elements].forEach(el => { if (!el.name) return; b[el.name] = el.type === "checkbox" ? el.checked : el.value.trim() || null; });
    if (!b.groups) { if (rec && b.vaccine === rec.vaccine) delete b.groups; else if (preset.groups && b.vaccine === preset.vaccine) b.groups = preset.groups; else delete b.groups; }
    else b.groups = [b.groups];
    if (rec && !b.cvx && b.vaccine !== rec.vaccine) delete b.cvx;  // a new name brings its own code
    const btn = $("#vsave", mm.el); btn.disabled = true;
    try {
      if (rec) await API.req("PUT", `/api/vaccines/${rec.id}`, b); else await API.req("POST", `/api/patients/${pid}/vaccines/dose`, b);
      mm.close(); toast(rec ? "Saved" : "Added"); refresh();
    } catch (er) { $("#verr", mm.el).textContent = er.message; btn.disabled = false; }
  };
  form.onsubmit = save; $("#vsave", mm.el).onclick = save;
  const del = $("#vdel", mm.el);
  if (del) del.onclick = async () => {
    if (!await confirmBox("Delete this vaccination?", "The photo of the card stays under Cards and files.")) return;
    try { await API.req("DELETE", `/api/vaccines/${rec.id}`); mm.close(); toast("Deleted"); refresh(); } catch (er) { handleErr(er); }
  };
}

// ------------------------------------------------------------------ upload + review
// SMART Health Card QR codes are read in the browser where it can (Chrome on
// Android, Edge, Safari 17+ on some devices); only the text goes to the server.
async function readQr(files) {
  if (!("BarcodeDetector" in window)) return [];
  let det;
  try { det = new window.BarcodeDetector({ formats: ["qr_code"] }); } catch { return []; }
  const out = [];
  for (const f of files.filter(f => /^image\//.test(f.type)).slice(0, 6)) {
    try {
      const bmp = await createImageBitmap(f);
      (await det.detect(bmp)).forEach(c => /^shc:\//.test(c.rawValue || "") && out.push(c.rawValue));
      bmp.close && bmp.close();
    } catch { /* not readable: the server still reads the card text */ }
  }
  return out;
}

async function upload(ctx, files) {
  const box = $("#vprog");
  box.innerHTML = `<div class="card qitem"><span class="spin"></span><div><b>${esc(files.map(f => f.name).join(", "))}</b><div class="small muted" id="vpt">Looking for a QR code…</div></div></div>`;
  try {
    const qr = await readQr(files);
    const fd = new FormData();
    files.forEach(f => fd.append("file", f, f.name));
    qr.forEach(t => fd.append("qr", t));
    const t = $("#vpt"); if (t) t.textContent = "Uploading…";
    const rep = await API.upload(`/api/patients/${ctx.pid}/vaccines/import`, fd, f => { const t = $("#vpt"); if (t) t.textContent = f < 1 ? `Uploading ${Math.round(f * 100)}%` : "Reading…"; });
    box.innerHTML = "";
    review(ctx, rep);
  } catch (e) { box.innerHTML = ""; handleErr(e); }
}

async function review(ctx, rep) {
  const inf = ctx.inf || await info();
  let rows = (rep.doses || []).map(r => ({ ...r, include: r.include !== false }));
  const img = (rep.image_ids || [])[0];
  const body = `
    ${(rep.warnings || []).length ? `<div class="note warnnote">${I.warn}<div>${rep.warnings.map(w => `<div>${esc(w)}</div>`).join("")}</div></div>` : ""}
    <div class="vrev">${img ? `<div class="dinv-img"><a href="${esc(API.fileUrl(img))}" target="_blank" rel="noopener"><img src="${esc(API.fileUrl(img))}" alt="The vaccine card you uploaded"></a></div>` : ""}
    <div><p class="small muted">Read from ${esc((rep.filenames || []).join(", ") || "the upload")}${rep.format ? ` (${esc(rep.format)})` : ""}.${rep.parsed_patient && rep.parsed_patient.name ? ` Records are for <b>${esc(rep.parsed_patient.name)}</b>; saving to <b>${esc(ctx.p.name)}</b>.` : ""}</p>
    <p class="small muted">${rep.method === "ocr" ? "Read with OCR: check every row against the card. " : ""}Rows marked <span class="badge warn">check</span> were hard to read. Doses <span class="badge gray">on file</span> are already in the record and are skipped.${!img && (rep.file_ids || [])[0] ? ` <a href="${esc(API.fileUrl(rep.file_ids[0]))}" target="_blank" rel="noopener">Open the original</a>.` : ""}</p></div></div>
    <div class="row" style="justify-content:flex-end;margin:8px 0 6px"><button class="btn sm" id="r_add">${I.plus} Add a row</button></div>
    <div class="scroll"><table class="lrv drv vrv"><thead><tr><th><span class="sr">Keep</span></th><th>Date</th><th>Vaccine</th><th>Dose</th><th>Lot</th><th>Manufacturer</th><th>Where</th><th>Next due</th></tr></thead><tbody id="r_rows"></tbody></table></div>
    ${vaccineList(inf, "rlist")}
    <p class="small lerr" id="r_err" role="alert"></p>`;
  const mm = modal("Review vaccinations", body, { wide: true, footer: `<button class="btn danger" id="r_del">Discard</button><span style="flex:1"></span><button class="btn" data-close>Finish later</button><button class="btn primary" id="r_save">Save</button>` });
  const el = mm.el;
  const count = () => { $("#r_save", el).textContent = `Save ${rows.filter(r => r.include).length} doses`; };
  const draw = () => {
    $("#r_rows", el).innerHTML = rows.map((r, i) => `<tr data-i="${i}" class="${r.include ? "" : "off"} ${r.confidence === "low" ? "low" : ""}">
      <td><input type="checkbox" data-k="include" ${r.include ? "checked" : ""} aria-label="Keep this row"></td>
      <td><input type="date" data-k="date" value="${esc(r.date || "")}" aria-label="Date given"></td>
      <td><input data-k="vaccine" list="rlist" value="${esc(r.vaccine || "")}" aria-label="Vaccine">${r.confidence === "low" ? `<span class="badge warn">check</span>` : ""}${r.on_file ? `<span class="badge gray">on file</span>` : ""}${(r.groups || []).length && r.groups.map(g => groupLabel(inf, g)).join(", ") !== r.vaccine ? `<div class="small muted">${esc(r.groups.map(g => groupLabel(inf, g)).join(", "))}</div>` : ""}</td>
      <td><input data-k="dose_number" value="${esc(r.dose_number || "")}" class="dtiny" aria-label="Dose"></td>
      <td><input data-k="lot" value="${esc(r.lot || "")}" class="lunit mono" aria-label="Lot number"></td>
      <td><input data-k="manufacturer" value="${esc(r.manufacturer || "")}" class="vmid" aria-label="Manufacturer"></td>
      <td><input data-k="location" value="${esc(r.location || r.given_by || "")}" class="vmid" aria-label="Where it was given"></td>
      <td><input type="date" data-k="next_due" value="${esc(r.next_due || "")}" aria-label="Next due"></td></tr>`).join("") || `<tr><td colspan="8" class="muted">Nothing was read. Use “Add a row”, or discard this upload.</td></tr>`;
    count();
  };
  draw();
  $("#r_rows", el).addEventListener("input", e => {
    const tr = e.target.closest("tr[data-i]"); if (!tr) return;
    const r = rows[+tr.dataset.i], k = e.target.dataset.k;
    if (k === "include") { r.include = e.target.checked; tr.classList.toggle("off", !r.include); count(); }
    else {
      r[k] = e.target.value;
      if (k === "vaccine") { delete r.groups; r.cvx = null; }  // worked out again from the new name
      if (k === "location" && r.given_by && !r.location) r.given_by = null;
    }
  });
  $("#r_add", el).onclick = () => { rows.push({ include: true, confidence: "high" }); draw(); const ins = $$("#r_rows input[data-k=date]", el); ins[ins.length - 1].focus(); };
  const payload = () => ({ doses: rows.map(r => { const o = { ...r }; ["date", "next_due", "lot", "dose_number", "manufacturer", "location"].forEach(k => { if (o[k] === "") o[k] = null; }); return o; }) });
  $("#r_save", el).onclick = async () => {
    const b = $("#r_save", el); b.disabled = true;
    try {
      const r = await API.req("PUT", `/api/vaccines/${rep.id}`, { ...payload(), save: true });
      mm.close();
      toast(`Saved ${r.added.doses} ${r.added.doses === 1 ? "dose" : "doses"}${r.added.duplicates ? ` (${r.added.duplicates} already on file)` : ""}`);
      ctx.refresh();
    } catch (e) { $("#r_err", el).textContent = e.message; b.disabled = false; }
  };
  el.addEventListener("click", async e => {
    if (!e.target.closest("[data-close]")) return;
    try { await API.req("PUT", `/api/vaccines/${rep.id}`, { ...payload(), save: false }); } catch {}
    ctx.refresh();
  });
  $("#r_del", el).onclick = async () => {
    if (!await confirmBox("Discard this upload?", "The files you uploaded are deleted from MedVault.", "Discard")) return;
    try { await API.req("DELETE", `/api/vaccines/${rep.id}`); mm.close(); toast("Discarded"); ctx.refresh(); } catch (e) { handleErr(e); }
  };
}

window.SV_VIEWS = { ...(window.SV_VIEWS || {}), vaccines: viewVaccines };
if (S.status && S.route && S.route.name === "vaccines") window.SV.render();
})();
