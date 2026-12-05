/* DentalVault: dentists, visits, procedures, restorations (fillings, crowns...)
   and invoices, in a Dental tab of each patient record (#/dental/<patient>).
   Upload what the dental office gave you (ZIP, PDF, CSV, FHIR JSON, C-CDA XML,
   X-rays) or scan an invoice; check what was read, then save. */
(() => {
"use strict";
const { API, S, $, $$, esc, fmtDate, toast, modal, confirmBox, main, mobileHead, handleErr, go, wireDrop, I, initials, patientHead, wirePatientHead } = window.SV;

let INFO = null;
const info = async () => INFO || (INFO = await API.req("GET", "/api/dental/info"));
const money = v => v == null || v === "" ? "" : (v < 0 ? "−" : "") + "$" + Math.abs(+v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const opt = (map, sel, blank) => `${blank != null ? `<option value="">${esc(blank)}</option>` : ""}${Object.entries(map).map(([k, v]) => `<option value="${esc(k)}" ${k === sel ? "selected" : ""}>${esc(v)}</option>`).join("")}`;
const dname = d => d ? (d.name || d.practice || "Dentist") : "";
// Each restoration type gets a short mark as well as a color, so the chart never relies on color alone.
const RMARK = { filling: "F", crown: "C", root_canal: "RC", bridge: "B", implant: "I", veneer: "V", inlay_onlay: "IN", post_core: "P", sealant: "S", extraction: "X", denture: "D", other: "•" };
const UPPER = Array.from({ length: 16 }, (_, i) => String(i + 1));
const LOWER = Array.from({ length: 16 }, (_, i) => String(32 - i));
const PRIMARY_UP = "ABCDEFGHIJ".split(""), PRIMARY_LO = "TSRQPONMLK".split("");

// ------------------------------------------------------------------ tab
async function viewDental(pid) {
  if (!pid) return pickPatient();
  const [p, d, inf] = await Promise.all([API.req("GET", `/api/patients/${pid}`), API.req("GET", `/api/patients/${pid}/dental`), info()]);
  const m = main();
  const dent = Object.fromEntries(d.dentists.map(x => [x.id, x]));
  const sub = S.dentalSub || "chart";
  const planned = d.procedures.filter(x => x.status === "planned");
  const lastVisit = d.visits[0];
  const subs = [["chart", "Tooth chart", d.restorations.length], ["visits", "Visits", d.visits.length], ["procedures", "Procedures", d.procedures.length], ["invoices", "Invoices", d.invoices.length], ["dentists", "Dentists", d.dentists.length], ["xrays", "X-rays", d.xray_studies.length]];
  m.innerHTML = `${mobileHead()}${patientHead(p, "dental")}<div id="tabpanel" role="tabpanel" aria-labelledby="tab-dental">
  <div class="section-h"><div><h2>Dental records</h2><p class="small muted">${[lastVisit ? `Last visit ${esc(fmtDate(lastVisit.date))}` : "No visits yet", d.next_visit ? `next visit <b>${esc(fmtDate(d.next_visit))}</b>` : "", d.dentists[0] ? esc(dname(d.dentists[0])) : ""].filter(Boolean).join(" · ")}</p></div>
    <div class="row">${d.procedures.length ? `<a class="btn sm" href="/api/patients/${esc(p.id)}/dental/export.csv" download>Export CSV</a>` : ""}
      <button class="btn sm" id="dadd">${I.plus} Add by hand</button>
      <label tabindex="0" role="button" class="btn sm">${I.camera} Scan invoice<input type="file" id="dinv" accept="image/*,application/pdf,.pdf" hidden></label>
      <button class="btn sm primary" id="dup">${I.upload} Upload from dentist</button></div></div>
  <div class="drop" id="ddrop">${I.tooth}<div><b>Drop the file from your dentist here</b><div class="small muted">ZIP exports are unpacked. Read automatically: PDF treatment histories, ledgers and statements${inf.ocr ? ", photos and scans of them" : ""}, CSV spreadsheets, FHIR JSON and C-CDA XML. X-ray images and DICOM are kept for the viewer. You check everything before it is saved. Nothing leaves this server.</div></div>
    <div class="row" style="justify-content:center"><label tabindex="0" role="button" class="btn sm">Choose files<input type="file" id="dfi" multiple hidden accept=".zip,.pdf,.csv,.tsv,.json,.xml,.txt,.dcm,image/*,application/pdf,application/zip"></label>
    <label tabindex="0" role="button" class="btn sm">${I.camera} Photo of an invoice<input type="file" id="dcam" accept="image/*" capture="environment" hidden></label></div></div>
  <div id="dprog"></div>
  ${d.drafts.length ? `<div class="note warnnote">${I.warn}<div><b>${d.drafts.length} ${d.drafts.length === 1 ? "upload is" : "uploads are"} waiting for your review.</b> Nothing from ${d.drafts.length === 1 ? "it" : "them"} is in the records until you check and save.
    <div class="row" style="margin-top:8px">${d.drafts.map(x => `<button class="btn sm" data-draft="${esc(x.id)}">${x.kind === "invoice" ? `Review invoice${x.date ? " · " + esc(fmtDate(x.date)) : ""}` : `Review ${esc((x.filenames || [])[0] || "import")}${(x.filenames || []).length > 1 ? ` +${x.filenames.length - 1}` : ""}`}</button>`).join("")}</div></div></div>` : ""}
  ${planned.length ? `<div class="card dplan"><div class="side-h"><h3>Planned treatment</h3><span class="badge warn">${planned.length}</span></div>
    <ul>${planned.map(x => `<li><button class="linkish" data-edit="${esc(x.id)}">${esc(x.description || x.code)}</button>${x.tooth ? ` <span class="badge gray">#${esc(x.tooth)}</span>` : ""} <span class="small muted">${[x.code, money(x.fee), x.date ? fmtDate(x.date) : ""].filter(Boolean).map(esc).join(" · ")}</span></li>`).join("")}</ul></div>` : ""}
  <div class="seg dsub" role="tablist" aria-label="Dental records">${subs.map(([k, l, n]) => `<button type="button" role="tab" aria-selected="${k === sub}" class="${k === sub ? "on" : ""}" data-sub="${k}">${esc(l)} <span class="n">${n}</span></button>`).join("")}</div>
  <div id="dsubpanel">${{ chart: chartView, visits: visitsView, procedures: procsView, invoices: invoicesView, dentists: dentistsView, xrays: xraysView }[sub](d, dent, inf)}</div></div>`;
  wirePatientHead(p);
  const refresh = () => viewDental(pid).catch(handleErr);
  const ctx = { pid, p, d, dent, inf, refresh };
  wireDrop($("#ddrop"), files => uploadExport(ctx, files));
  $("#dup").onclick = () => $("#dfi").click();
  $("#dfi").onchange = e => e.target.files.length && uploadExport(ctx, [...e.target.files]);
  $("#dcam").onchange = e => e.target.files[0] && scanInvoice(ctx, e.target.files[0]);
  $("#dinv").onchange = e => e.target.files[0] && scanInvoice(ctx, e.target.files[0]);
  $("#dadd").onclick = () => addMenu(ctx);
  $$("[data-sub]").forEach(b => b.onclick = () => { S.dentalSub = b.dataset.sub; refresh(); });
  $$("[data-draft]").forEach(b => b.onclick = async () => { try { const r = await API.req("GET", `/api/dental/${b.dataset.draft}`); r.kind === "invoice" ? reviewInvoice(ctx, r) : reviewImport(ctx, r); } catch (e) { handleErr(e); } });
  const all = Object.fromEntries([...d.dentists, ...d.visits, ...d.procedures, ...d.restorations, ...d.invoices].map(x => [x.id, x]));
  $$("[data-edit]").forEach(b => b.onclick = () => { const r = all[b.dataset.edit]; r.kind === "invoice" ? reviewInvoice(ctx, r) : recordForm(ctx, r.kind, r); });
  $$("[data-tooth]").forEach(b => b.onclick = () => toothModal(ctx, b.dataset.tooth));
  $$("[data-new]").forEach(b => b.onclick = () => recordForm(ctx, b.dataset.new, null, b.dataset.visit ? { visit_id: b.dataset.visit, date: b.dataset.date } : {}));
}

async function pickPatient() {
  const list = await API.req("GET", "/api/patients");
  if (list.length === 1) return go("dental", list[0].id);
  main().innerHTML = `${mobileHead()}<div class="top"><div><h1>Dental records</h1><p class="sub">Dental records are kept in each patient's record, next to their scans and labs. Choose whose to open.</p></div></div>
  <div class="plist">${list.length ? list.map(p => `<a class="card pcard" href="#/dental/${esc(p.id)}" data-go="dental/${esc(p.id)}"><div class="avatar">${esc(initials(p.name))}</div><div><h3>${esc(p.name)}</h3><div class="meta">${p.date_of_birth ? `<span>${esc(fmtDate(p.date_of_birth))}</span>` : ""}</div></div></a>`).join("")
    : `<div class="card empty" style="grid-column:1/-1">${I.users}<h2>Add a patient first</h2><p>Dental records belong to a patient record.</p><a class="btn primary" href="#/patients" data-go="patients">Go to patients</a></div>`}</div>`;
}

// ------------------------------------------------------------------ sub views
function chartView(d, dent, inf) {
  const cur = d.restorations.filter(r => r.status === "current");
  const byTooth = {};
  cur.forEach(r => (r.teeth && r.teeth.length ? r.teeth : [r.tooth]).forEach(t => t && (byTooth[t] = byTooth[t] || []).push(r)));
  const planned = {};
  d.procedures.filter(x => x.status === "planned" && x.tooth).forEach(x => planned[x.tooth] = true);
  const tooth = (t, lower) => {
    const rs = byTooth[t] || [];
    const missing = rs.some(r => r.type === "extraction") && !rs.some(r => r.type === "implant" || r.type === "bridge");
    const marks = [...new Set(rs.filter(r => r.type !== "extraction").map(r => r.type))];
    const label = `Tooth ${t}${missing ? ", missing" : ""}${marks.length ? ": " + marks.map(k => inf.restoration_types[k]).join(", ") : ""}${planned[t] ? ", treatment planned" : ""}`;
    return `<button class="tooth ${lower ? "lo" : ""} ${missing ? "missing" : ""} ${rs.length ? "has" : ""}" data-tooth="${esc(t)}" aria-label="${esc(label)}" title="${esc(label)}">
      <span class="tn">${esc(t)}</span><span class="tm">${marks.map(k => `<i class="rt-${k}">${RMARK[k] || "•"}</i>`).join("")}${missing ? `<i class="rt-extraction">X</i>` : ""}</span>${planned[t] ? `<span class="tp" aria-hidden="true"></span>` : ""}</button>`;
  };
  const primaries = Object.keys(byTooth).filter(t => /^[A-T]$/.test(t));
  const used = [...new Set(cur.map(r => r.type))];
  return `<div class="card dchart"><div class="side-h"><h3>Tooth chart</h3><span class="small muted">Universal numbering, as if facing the patient. Select a tooth for its history.</span></div>
    <div class="jaw" aria-label="Upper teeth">${UPPER.map(t => tooth(t)).join("")}</div>
    <div class="jaw" aria-label="Lower teeth">${LOWER.map(t => tooth(t, true)).join("")}</div>
    ${primaries.length ? `<p class="small muted" style="margin:10px 0 4px">Baby teeth</p><div class="jaw prim">${[...PRIMARY_UP, ...PRIMARY_LO].filter(t => byTooth[t]).map(t => tooth(t)).join("")}</div>` : ""}
    <div class="dlegend small">${used.length ? used.map(k => `<span><i class="rt-${k}">${RMARK[k]}</i> ${esc(inf.restoration_types[k])}</span>`).join("") : `<span class="muted">No fillings, crowns or other work recorded yet.</span>`}${Object.keys(planned).length ? `<span><span class="tp static"></span> Treatment planned</span>` : ""}</div></div>
  <div class="section-h"><h2>Fillings, crowns and other work</h2><button class="btn sm" data-new="restoration">${I.plus} Add</button></div>
  ${d.restorations.length ? `<div class="card scroll"><table class="stk"><thead><tr><th>Tooth</th><th>What</th><th>Material</th><th>Placed</th><th>Dentist</th><th>Status</th><th></th></tr></thead><tbody>
    ${d.restorations.map(r => `<tr><td data-l="Tooth"><b>${esc(r.teeth && r.teeth.length ? r.teeth.join(", ") : r.tooth || "")}</b>${r.surfaces ? ` <span class="small muted">${esc(r.surfaces)}</span>` : ""}</td>
      <td data-l="What"><i class="rt rt-${esc(r.type)}">${RMARK[r.type] || "•"}</i> ${esc(inf.restoration_types[r.type] || r.type)}</td><td data-l="Material">${esc(inf.materials[r.material] || "")}</td>
      <td data-l="Placed">${esc(fmtDate(r.date))}</td><td data-l="Dentist">${esc(dname(dent[r.dentist_id]))}</td>
      <td data-l="Status">${r.status === "current" && r.type === "extraction" ? `<span class="badge gray">Tooth missing</span>` : r.status === "current" ? `<span class="badge ok">${esc(inf.restoration_status.current)}</span>` : `<span class="badge gray">${esc(inf.restoration_status[r.status] || r.status)}</span>`}</td>
      <td class="num"><button class="btn sm ghost" data-edit="${esc(r.id)}">Edit</button></td></tr>`).join("")}</tbody></table></div>`
    : `<div class="card empty">${I.tooth}<h2>Nothing on the chart yet</h2><p>Upload the records from your dentist and fillings, crowns, root canals and implants are added from the procedure codes. Or add them by hand.</p></div>`}`;
}

function visitsView(d, dent, inf) {
  const byVisit = {};
  d.procedures.forEach(x => x.visit_id && (byVisit[x.visit_id] = byVisit[x.visit_id] || []).push(x));
  return `<div class="section-h"><h2>Visits</h2><button class="btn sm" data-new="visit">${I.plus} Add visit</button></div>
  ${d.visits.length ? `<div class="dvisits">${d.visits.map(v => {
    const ps = byVisit[v.id] || [];
    const fee = ps.reduce((a, x) => a + (x.fee || 0), 0);
    return `<div class="card dvisit"><div class="dv-date"><b>${esc(fmtDate(v.date))}</b><span class="small muted">${esc(inf.visit_types[v.type] || "")}</span></div>
      <div><div class="row" style="justify-content:space-between"><div><b>${esc(v.reason || inf.visit_types[v.type] || "Visit")}</b>${dent[v.dentist_id] ? `<div class="small muted">${esc(dname(dent[v.dentist_id]))}${dent[v.dentist_id].practice && dent[v.dentist_id].name ? " · " + esc(dent[v.dentist_id].practice) : ""}</div>` : ""}</div>
        <div class="row" style="gap:6px">${fee ? `<span class="small muted">${money(fee)}</span>` : ""}<button class="btn sm ghost" data-new="procedure" data-visit="${esc(v.id)}" data-date="${esc(v.date)}">${I.plus} Procedure</button><button class="btn sm ghost" data-edit="${esc(v.id)}">Edit</button></div></div>
      ${ps.length ? `<ul class="dprocs">${ps.map(x => `<li><span class="code">${esc(x.code || "")}</span><button class="linkish" data-edit="${esc(x.id)}">${esc(x.description || "")}</button>${x.tooth ? ` <span class="badge gray">#${esc(x.tooth)}${x.surfaces ? " " + esc(x.surfaces) : ""}</span>` : ""}${x.fee != null ? ` <span class="small muted">${money(x.fee)}</span>` : ""}</li>`).join("")}</ul>` : ""}
      ${v.notes ? `<p class="small muted" style="white-space:pre-wrap;margin-top:6px">${esc(v.notes)}</p>` : ""}${v.next_visit ? `<p class="small" style="margin-top:6px">Next visit: <b>${esc(fmtDate(v.next_visit))}</b></p>` : ""}</div></div>`;
  }).join("")}</div>` : `<div class="card empty">${I.tooth}<h2>No visits yet</h2><p>Visits are created from the dates in your dentist's records, or add them by hand.</p></div>`}`;
}

function procsView(d, dent, inf) {
  const cats = Object.fromEntries(inf.categories.map(c => [c.id, c.label]));
  return `<div class="section-h"><h2>Procedures</h2><button class="btn sm" data-new="procedure">${I.plus} Add procedure</button></div>
  ${d.procedures.length ? `<div class="card scroll"><table class="stk"><thead><tr><th>Date</th><th>Code</th><th>Procedure</th><th>Tooth</th><th>Status</th><th style="text-align:right">Fee</th><th></th></tr></thead><tbody>
  ${d.procedures.map(x => `<tr><td data-l="Date" class="nowrap">${esc(fmtDate(x.date))}</td><td data-l="Code" class="mono">${esc(x.code || "")}</td>
    <td data-l="Procedure">${esc(x.description || "")}${x.category ? `<div class="small muted">${esc(cats[x.category] || "")}</div>` : ""}</td>
    <td data-l="Tooth">${esc(x.tooth || "")}${x.surfaces ? ` <span class="small muted">${esc(x.surfaces)}</span>` : ""}</td>
    <td data-l="Status">${x.status === "completed" ? `<span class="badge ok">Done</span>` : x.status === "planned" ? `<span class="badge warn">Planned</span>` : `<span class="badge gray">${esc(inf.procedure_status[x.status] || x.status)}</span>`}</td>
    <td data-l="Fee" class="num">${money(x.fee)}</td><td class="num"><button class="btn sm ghost" data-edit="${esc(x.id)}">Edit</button></td></tr>`).join("")}</tbody></table></div>`
    : `<div class="card empty">${I.tooth}<h2>No procedures yet</h2><p>Upload your treatment history from the dentist, or add procedures by hand.</p></div>`}`;
}

function invoicesView(d, dent) {
  const t = d.totals;
  return `<div class="section-h"><h2>Invoices</h2><div class="row"><button class="btn sm" data-new="invoice">${I.plus} Add by hand</button></div></div>
  ${d.invoices.length ? `<div class="kpis">${[["Billed", t.billed], ["Insurance paid", t.insurance], ["Your portion", t.patient], ["You paid", t.paid]].map(([l, v]) => `<div class="card kpi"><div class="l">${l}</div><div class="v">${money(v)}</div></div>`).join("")}</div>
  <div class="card scroll" style="margin-top:12px"><table class="stk"><thead><tr><th>Date</th><th>Dentist</th><th>Invoice</th><th style="text-align:right">Total</th><th style="text-align:right">Insurance</th><th style="text-align:right">Your portion</th><th style="text-align:right">Paid</th><th></th></tr></thead><tbody>
  ${d.invoices.map(x => `<tr><td data-l="Date" class="nowrap">${esc(fmtDate(x.date))}</td><td data-l="Dentist">${esc(dname(dent[x.dentist_id]))}</td><td data-l="Invoice">${esc(x.invoice_number || "")}</td>
    <td data-l="Total" class="num">${money(x.total)}</td><td data-l="Insurance" class="num">${money(x.insurance_paid)}</td><td data-l="Your portion" class="num">${money(x.patient_due)}</td><td data-l="Paid" class="num">${money(x.paid)}${x.paid_date ? `<div class="small muted">${esc(fmtDate(x.paid_date))}</div>` : ""}</td>
    <td class="num">${x.file_id ? `<a class="btn sm ghost" href="${esc(API.fileUrl(x.file_id))}" target="_blank" rel="noopener">Original</a>` : ""}<button class="btn sm ghost" data-edit="${esc(x.id)}">Edit</button></td></tr>`).join("")}</tbody></table></div>`
    : `<div class="card empty">${I.camera}<h2>No invoices yet</h2><p>Use “Scan invoice” to take a photo or choose a PDF. The date, amounts and procedures are read for you to check.</p></div>`}`;
}

function dentistsView(d, dent, inf) {
  return `<div class="section-h"><h2>Dentists</h2><button class="btn sm" data-new="dentist">${I.plus} Add dentist</button></div>
  ${d.dentists.length ? `<div class="ddentists">${d.dentists.map(x => `<div class="card ddentist ${x.former ? "former" : ""}"><div class="avatar">${esc(initials(x.name || x.practice || "?"))}</div>
    <div><h3>${esc(x.name || x.practice)}</h3>${x.name && x.practice ? `<div class="small">${esc(x.practice)}</div>` : ""}
    <div class="row" style="gap:6px;margin:6px 0">${x.specialty ? `<span class="badge gray">${esc(inf.specialties[x.specialty] || x.specialty)}</span>` : ""}${x.primary ? `<span class="badge ok">Main dentist</span>` : ""}${x.former ? `<span class="badge gray">Former</span>` : ""}</div>
    <div class="small stack" style="gap:2px">${x.phone ? `<a href="tel:${esc(x.phone.replace(/[^\d+]/g, ""))}">${esc(x.phone)}</a>` : ""}${x.email ? `<a href="mailto:${esc(x.email)}">${esc(x.email)}</a>` : ""}${x.address ? `<span class="muted">${esc(x.address)}</span>` : ""}${x.website ? `<a href="${esc(/^https?:\/\//.test(x.website) ? x.website : "https://" + x.website)}" target="_blank" rel="noopener noreferrer">${esc(x.website)}</a>` : ""}${x.npi ? `<span class="muted">NPI ${esc(x.npi)}</span>` : ""}</div>
    ${x.notes ? `<p class="small muted" style="white-space:pre-wrap;margin-top:6px">${esc(x.notes)}</p>` : ""}</div>
    <button class="btn sm ghost" data-edit="${esc(x.id)}">Edit</button></div>`).join("")}</div>`
    : `<div class="card empty">${I.users}<h2>No dentists yet</h2><p>Add your dentist's name, practice and phone number, or upload their records and the details are read from them.</p></div>`}`;
}

function xraysView(d) {
  return `<div class="section-h"><h2>Dental X-rays</h2>${d.docs_study_id ? `<a class="btn sm" href="#/study/${esc(d.docs_study_id)}" data-go="study/${esc(d.docs_study_id)}">${I.file} Original files from the dentist</a>` : ""}</div>
  ${d.xray_studies.length ? `<div class="stack">${d.xray_studies.map(s => `<a class="card study" href="#/study/${esc(s.id)}" data-go="study/${esc(s.id)}"><div class="date"><b>${esc(fmtDate(s.study_date) || "Undated")}</b></div><div><h3>${esc(s.title)}</h3><div class="small muted">${[s.facility, `${s.file_count} ${s.file_count === 1 ? "image" : "images"}`].filter(Boolean).map(esc).join(" · ")}</div></div></a>`).join("")}</div>`
    : `<div class="card empty">${I.scan}<h2>No dental X-rays yet</h2><p>X-ray images inside a ZIP from your dentist are kept here and open in the viewer. They also appear under Scans.</p></div>`}`;
}

// ------------------------------------------------------------------ one tooth
function toothModal(ctx, t) {
  const { d, dent, inf } = ctx;
  const rs = d.restorations.filter(r => r.tooth === t || (r.teeth || []).includes(t));
  const ps = d.procedures.filter(x => x.tooth === t);
  const mm = modal(`Tooth ${t}`, `
    <h3 style="margin:0 0 8px">Fillings, crowns and other work</h3>
    ${rs.length ? `<ul class="dlist">${rs.map(r => `<li><i class="rt rt-${esc(r.type)}">${RMARK[r.type] || "•"}</i><div><b>${esc(inf.restoration_types[r.type] || r.type)}</b>${r.surfaces ? ` · ${esc(r.surfaces)}` : ""}${r.material ? ` · ${esc(inf.materials[r.material] || r.material)}` : ""}
      <div class="small muted">${[r.date ? "placed " + fmtDate(r.date) : "", dname(dent[r.dentist_id]), inf.restoration_status[r.status]].filter(Boolean).map(esc).join(" · ")}</div></div><button class="btn sm ghost" data-redit="${esc(r.id)}">Edit</button></li>`).join("")}</ul>` : `<p class="small muted">None recorded.</p>`}
    <h3 style="margin:16px 0 8px">Procedures</h3>
    ${ps.length ? `<ul class="dlist">${ps.map(x => `<li><span class="code">${esc(x.code || "")}</span><div>${esc(x.description || "")}${x.surfaces ? ` · ${esc(x.surfaces)}` : ""}<div class="small muted">${[fmtDate(x.date), inf.procedure_status[x.status], money(x.fee)].filter(Boolean).map(esc).join(" · ")}</div></div><button class="btn sm ghost" data-redit="${esc(x.id)}">Edit</button></li>`).join("")}</ul>` : `<p class="small muted">None recorded.</p>`}`,
    { footer: `<button class="btn" id="tadd">${I.plus} Add work on this tooth</button><button class="btn primary" data-close>Close</button>` });
  const all = Object.fromEntries([...rs, ...ps].map(x => [x.id, x]));
  $$("[data-redit]", mm.el).forEach(b => b.onclick = () => { mm.close(); const r = all[b.dataset.redit]; recordForm(ctx, r.kind, r); });
  $("#tadd", mm.el).onclick = () => { mm.close(); recordForm(ctx, "restoration", null, { tooth: t }); };
}

// ------------------------------------------------------------------ forms
function addMenu(ctx) {
  const mm = modal("Add to dental records", `<div class="stack" style="gap:8px">
    ${[["dentist", I.users, "Dentist", "Name, practice, phone and address"], ["visit", I.tooth, "Visit", "A checkup, cleaning or treatment appointment"], ["procedure", I.note, "Procedure", "Something done or planned, with its code, tooth and fee"],
      ["restoration", I.tooth, "Filling, crown or other work", "What is on a tooth now: fillings, crowns, root canals, implants, bridges"], ["invoice", I.file, "Invoice", "Type in an invoice (use Scan invoice to read one)"]]
      .map(([k, ic, l, h]) => `<button class="card dpick" data-k="${k}">${ic}<span><b>${l}</b><span class="small muted">${h}</span></span></button>`).join("")}</div>`);
  $$("[data-k]", mm.el).forEach(b => b.onclick = () => { mm.close(); recordForm(ctx, b.dataset.k); });
}

const TITLES = { dentist: "dentist", visit: "visit", procedure: "procedure", restoration: "filling, crown or other work", invoice: "invoice" };

function recordForm(ctx, kind, rec, preset = {}) {
  const { pid, d, inf, refresh } = ctx;
  const v = { ...preset, ...(rec || {}) };
  const dsel = `<label class="f">Dentist<select name="dentist_id"><option value="">Not set</option>${d.dentists.map(x => `<option value="${esc(x.id)}" ${x.id === v.dentist_id ? "selected" : ""}>${esc(dname(x))}</option>`).join("")}</select></label>`;
  const val = k => esc(v[k] ?? "");
  const F = {
    dentist: `<div class="grid2"><label class="f">Name<input name="name" value="${val("name")}" placeholder="Dr. Maria Lopez"></label><label class="f">Practice<input name="practice" value="${val("practice")}"></label></div>
      <div class="grid2"><label class="f">Specialty<select name="specialty">${opt(inf.specialties, v.specialty || "general")}</select></label><label class="f">Phone<input name="phone" type="tel" value="${val("phone")}"></label></div>
      <div class="grid2"><label class="f">Email<input name="email" type="email" value="${val("email")}"></label><label class="f">Website<input name="website" value="${val("website")}"></label></div>
      <label class="f">Address<input name="address" value="${val("address")}"></label>
      <div class="grid2"><label class="f">NPI <span class="hint">optional</span><input name="npi" value="${val("npi")}" inputmode="numeric"></label><div class="stack" style="gap:6px;align-self:end"><label class="check"><input type="checkbox" name="primary" ${v.primary ? "checked" : ""}> Main dentist</label><label class="check"><input type="checkbox" name="former" ${v.former ? "checked" : ""}> No longer going here</label></div></div>
      <label class="f">Notes<textarea name="notes" rows="3">${val("notes")}</textarea></label>`,
    visit: `<div class="grid2"><label class="f">Date<input type="date" name="date" required value="${val("date")}"></label><label class="f">Type<select name="type">${opt(inf.visit_types, v.type || "checkup")}</select></label></div>
      ${dsel}<label class="f">Reason<input name="reason" value="${val("reason")}" placeholder="Six-month checkup"></label>
      <label class="f">Next visit <span class="hint">if one was booked</span><input type="date" name="next_visit" value="${val("next_visit")}"></label>
      <label class="f">Notes<textarea name="notes" rows="3">${val("notes")}</textarea></label>`,
    procedure: `<div class="grid2"><label class="f">Date<input type="date" name="date" value="${val("date")}"></label><label class="f">Status<select name="status">${opt(inf.procedure_status, v.status || "completed")}</select></label></div>
      <div class="grid2"><label class="f">Code <span class="hint">CDT, like D2392</span><input name="code" list="dcodes" value="${val("code")}" autocomplete="off" class="mono"></label><label class="f">Description<input name="description" value="${val("description")}"></label></div>
      <datalist id="dcodes">${inf.codes.map(c => `<option value="${esc(c.code)}">${esc(c.label)}</option>`).join("")}</datalist>
      <div class="grid2"><label class="f">Tooth <span class="hint">1-32 or A-T</span><input name="tooth" value="${val("tooth")}" maxlength="3"></label><label class="f">Surfaces <span class="hint">M O D B L F I</span><input name="surfaces" value="${val("surfaces")}" maxlength="5" autocapitalize="characters"></label></div>
      <div class="grid3"><label class="f">Fee<input name="fee" inputmode="decimal" value="${val("fee")}"></label><label class="f">Insurance paid<input name="insurance_paid" inputmode="decimal" value="${val("insurance_paid")}"></label><label class="f">You paid<input name="patient_paid" inputmode="decimal" value="${val("patient_paid")}"></label></div>
      <div class="grid2">${dsel}<label class="f">Visit<select name="visit_id"><option value="">None</option>${d.visits.map(x => `<option value="${esc(x.id)}" ${x.id === v.visit_id ? "selected" : ""}>${esc(fmtDate(x.date))} · ${esc(x.reason || inf.visit_types[x.type] || "")}</option>`).join("")}</select></label></div>
      ${rec ? "" : `<label class="check"><input type="checkbox" name="add_restoration" checked> Add fillings, crowns and similar work to the tooth chart</label>`}
      <label class="f">Notes<textarea name="notes" rows="2">${val("notes")}</textarea></label>`,
    restoration: `<div class="grid2"><label class="f">What<select name="type" required>${opt(inf.restoration_types, v.type, "Choose…")}</select></label><label class="f">Material<select name="material">${opt(inf.materials, v.material, "Not known")}</select></label></div>
      <div class="grid3"><label class="f">Tooth<input name="tooth" value="${val("tooth")}" maxlength="3"></label><label class="f">Surfaces<input name="surfaces" value="${val("surfaces")}" maxlength="5"></label><label class="f">Teeth <span class="hint">bridges</span><input name="teeth" value="${esc((v.teeth || []).join(", "))}" placeholder="3, 4, 5"></label></div>
      <div class="grid2"><label class="f">Placed<input type="date" name="date" value="${val("date")}"></label><label class="f">Status<select name="status">${opt(inf.restoration_status, v.status || "current")}</select></label></div>
      ${dsel}<label class="f">Notes <span class="hint">warranty, shade, lab</span><textarea name="notes" rows="2">${val("notes")}</textarea></label>`,
    invoice: `<div class="grid2"><label class="f">Date<input type="date" name="date" required value="${val("date")}"></label><label class="f">Invoice number<input name="invoice_number" value="${val("invoice_number")}"></label></div>${dsel}
      <div class="grid3"><label class="f">Total<input name="total" inputmode="decimal" value="${val("total")}"></label><label class="f">Insurance paid<input name="insurance_paid" inputmode="decimal" value="${val("insurance_paid")}"></label><label class="f">Your portion<input name="patient_due" inputmode="decimal" value="${val("patient_due")}"></label></div>
      <div class="grid2"><label class="f">You paid<input name="paid" inputmode="decimal" value="${val("paid")}"></label><label class="f">Paid on<input type="date" name="paid_date" value="${val("paid_date")}"></label></div>
      <label class="f">Notes<textarea name="notes" rows="2">${val("notes")}</textarea></label>`,
  }[kind];
  const mm = modal(`${rec ? "Edit" : "Add"} ${TITLES[kind]}`, `<form class="stack" id="dform">${F}<p class="err" id="derr" role="alert"></p></form>`,
    { footer: `${rec ? `<button class="btn danger" id="ddel">Delete</button><span style="flex:1"></span>` : ""}<button class="btn" data-close>Cancel</button><button class="btn primary" id="dsave">Save</button>` });
  const form = $("#dform", mm.el);
  const code = form.elements.code;
  if (code) code.addEventListener("change", () => { const c = inf.codes.find(x => x.code === code.value.trim().toUpperCase()); if (c && !form.elements.description.value) form.elements.description.value = c.label; });
  const save = async e => {
    e && e.preventDefault();
    const body = {};
    [...form.elements].forEach(el => { if (!el.name) return; body[el.name] = el.type === "checkbox" ? el.checked : el.value.trim() || null; });
    const b = $("#dsave", mm.el); b.disabled = true;
    try {
      if (rec) await API.req("PUT", `/api/dental/${rec.id}`, body); else await API.req("POST", `/api/patients/${pid}/dental/${kind}`, body);
      mm.close(); toast(rec ? "Saved" : "Added"); refresh();
    } catch (er) { $("#derr", mm.el).textContent = er.message; b.disabled = false; }
  };
  form.onsubmit = save; $("#dsave", mm.el).onclick = save;
  const del = $("#ddel", mm.el);
  if (del) del.onclick = async () => {
    if (!await confirmBox(`Delete this ${TITLES[kind]}?`, kind === "invoice" ? "The scanned invoice is deleted too." : kind === "visit" ? "Its procedures stay in the history." : "This cannot be undone.")) return;
    try { await API.req("DELETE", `/api/dental/${rec.id}`); mm.close(); toast("Deleted"); refresh(); } catch (er) { handleErr(er); }
  };
}

// ------------------------------------------------------------------ upload + review
async function sendFiles(url, files, label) {
  const box = $("#dprog");
  box.innerHTML = `<div class="card qitem"><span class="spin"></span><div><b>${esc(files.map(f => f.name).join(", "))}</b><div class="small muted" id="dpt">Uploading…</div></div></div>`;
  const fd = new FormData(); files.forEach(f => fd.append("file", f, f.name));
  try {
    return await API.upload(url, fd, f => { const t = $("#dpt"); if (t) t.textContent = f < 1 ? `Uploading ${Math.round(f * 100)}%` : label; });
  } finally { box.innerHTML = ""; }
}

async function uploadExport(ctx, files) {
  // A single photo or image is most likely an invoice someone photographed.
  if (files.length === 1 && /^image\//.test(files[0].type) && !/x-?ray|bw|pano|fmx|ceph|pa_/i.test(files[0].name)) {
    if (await confirmBox("Is this an invoice?", "Photos of invoices are read for dates, amounts and procedures. Choose “Records” for a treatment history or an X-ray.", "Invoice", false)) return scanInvoice(ctx, files[0]);
  }
  try { reviewImport(ctx, await sendFiles(`/api/patients/${ctx.pid}/dental/import`, files, "Unpacking and reading…")); } catch (e) { handleErr(e); }
}

async function scanInvoice(ctx, file) {
  try { reviewInvoice(ctx, await sendFiles(`/api/patients/${ctx.pid}/dental/invoices/scan`, [file], "Reading the invoice…")); } catch (e) { handleErr(e); }
}

function dentistChooser(ctx, guess, matchId, name) {
  const { d } = ctx;
  const has = guess && (guess.name || guess.practice);
  return `<fieldset class="dwho"><legend>Dentist</legend>
    <select id="${name}_sel">${d.dentists.map(x => `<option value="${esc(x.id)}" ${x.id === matchId ? "selected" : ""}>${esc(dname(x))}</option>`).join("")}
      ${has ? `<option value="__new" ${matchId ? "" : "selected"}>New: ${esc(guess.name || guess.practice)}</option>` : ""}<option value="" ${!has && !matchId ? "selected" : ""}>Don't set a dentist</option></select>
    ${has ? `<div class="grid3 dnew" id="${name}_new"><label class="f">Name<input data-g="name" value="${esc(guess.name || "")}"></label><label class="f">Practice<input data-g="practice" value="${esc(guess.practice || "")}"></label><label class="f">Phone<input data-g="phone" value="${esc(guess.phone || "")}"></label></div>` : ""}</fieldset>`;
}
function dentistValue(el, name, guess) {
  const s = $(`#${name}_sel`, el).value;
  if (s !== "__new") return s || null;
  const g = { ...guess };
  $$(`#${name}_new [data-g]`, el).forEach(i => g[i.dataset.g] = i.value.trim() || null);
  return g;
}
function wireChooser(el, name) {
  const s = $(`#${name}_sel`, el), n = $(`#${name}_new`, el);
  if (!s || !n) return;
  const upd = () => n.hidden = s.value !== "__new";
  s.onchange = upd; upd();
}

async function reviewImport(ctx, rep) {
  const inf = ctx.inf || await info();
  let rows = (rep.procedures || []).map(r => ({ ...r, include: r.include !== false }));
  const body = `
    ${(rep.warnings || []).length ? `<div class="note warnnote">${I.warn}<div>${rep.warnings.map(w => `<div>${esc(w)}</div>`).join("")}</div></div>` : ""}
    <p class="small muted">Read from ${esc((rep.filenames || []).join(", ") || "the upload")}${rep.format ? ` (${esc(rep.format)})` : ""}${rep.image_count ? `. ${rep.image_count} ${rep.image_count === 1 ? "image was" : "images were"} added to Dental X-rays` : ""}.${rep.parsed_patient && rep.parsed_patient.name ? ` Records are for <b>${esc(rep.parsed_patient.name)}</b>; saving to <b>${esc(ctx.p.name)}</b>.` : ""}</p>
    ${dentistChooser(ctx, rep.dentist, rep.dentist_match, "imp")}
    <div class="row" style="justify-content:space-between;margin:12px 0 6px"><span class="small muted">${rep.method === "ocr" ? "Read with OCR: check every row. " : ""}Rows marked <span class="badge warn">check</span> were hard to read. Procedures already on file are skipped when you save.${(rep.file_ids || [])[0] ? ` <a href="${esc(API.fileUrl(rep.file_ids[0]))}" target="_blank" rel="noopener">Open the original</a>.` : ""}</span>
      <button class="btn sm" id="i_add">${I.plus} Add a row</button></div>
    <div class="scroll"><table class="lrv drv"><thead><tr><th><span class="sr">Keep</span></th><th>Date</th><th>Code</th><th>Procedure</th><th>Tooth</th><th>Surf.</th><th>Status</th><th>Fee</th></tr></thead><tbody id="i_rows"></tbody></table></div>
    <label class="check small" style="margin-top:10px"><input type="checkbox" id="i_rest" checked> Add fillings, crowns, root canals and other work to the tooth chart</label>
    <p class="small lerr" id="i_err" role="alert"></p>`;
  const mm = modal("Review records from your dentist", body, { wide: true, footer: `<button class="btn danger" id="i_del">Discard</button><span style="flex:1"></span><button class="btn" data-close>Finish later</button><button class="btn primary" id="i_save">Save</button>` });
  const el = mm.el;
  wireChooser(el, "imp");
  const draw = () => {
    $("#i_rows", el).innerHTML = rows.map((r, i) => `<tr data-i="${i}" class="${r.include ? "" : "off"} ${r.confidence === "low" ? "low" : ""}">
      <td><input type="checkbox" data-k="include" ${r.include ? "checked" : ""} aria-label="Keep this row"></td>
      <td><input type="date" data-k="date" value="${esc(r.date || "")}" aria-label="Date"></td>
      <td><input data-k="code" value="${esc(r.code || "")}" class="lunit mono" list="icodes" aria-label="Code"></td>
      <td><input data-k="description" value="${esc(r.description || "")}" aria-label="Procedure">${r.confidence === "low" ? `<span class="badge warn">check</span>` : ""}${r.restoration ? `<div class="small muted">${esc(inf.restoration_types[r.restoration] || "")}</div>` : ""}</td>
      <td><input data-k="tooth" value="${esc(r.tooth || "")}" class="dtiny" aria-label="Tooth"></td>
      <td><input data-k="surfaces" value="${esc(r.surfaces || "")}" class="dtiny" aria-label="Surfaces"></td>
      <td><select data-k="status" aria-label="Status">${opt(inf.procedure_status, r.status || "completed")}</select></td>
      <td><input data-k="fee" value="${esc(r.fee ?? "")}" class="lnum" inputmode="decimal" aria-label="Fee"></td></tr>`).join("") || `<tr><td colspan="8" class="muted">Nothing was read. Use “Add a row”, or discard this upload.</td></tr>`;
    $("#i_save", el).textContent = `Save ${rows.filter(r => r.include).length} procedures`;
  };
  el.insertAdjacentHTML("beforeend", `<datalist id="icodes">${inf.codes.map(c => `<option value="${esc(c.code)}">${esc(c.label)}</option>`).join("")}</datalist>`);
  draw();
  $("#i_rows", el).addEventListener("input", e => {
    const tr = e.target.closest("tr[data-i]"); if (!tr) return;
    const r = rows[+tr.dataset.i], k = e.target.dataset.k;
    if (k === "include") { r.include = e.target.checked; tr.classList.toggle("off", !r.include); $("#i_save", el).textContent = `Save ${rows.filter(r => r.include).length} procedures`; }
    else r[k] = e.target.value;
  });
  $("#i_add", el).onclick = () => { rows.push({ include: true, status: "completed", confidence: "high" }); draw(); const ins = $$("#i_rows input[data-k=date]", el); ins[ins.length - 1].focus(); };
  const payload = () => ({ procedures: rows.map(r => ({ ...r, fee: r.fee === "" ? null : r.fee })), dentist: dentistValue(el, "imp", rep.dentist), make_restorations: $("#i_rest", el).checked });
  $("#i_save", el).onclick = async () => {
    const b = $("#i_save", el); b.disabled = true;
    try {
      const r = await API.req("PUT", `/api/dental/${rep.id}`, { ...payload(), save: true });
      mm.close();
      const a = r.added;
      toast(`Saved ${a.procedures} procedures, ${a.visits} visits${a.restorations ? `, ${a.restorations} on the tooth chart` : ""}${a.duplicates ? ` (${a.duplicates} already on file)` : ""}`);
      ctx.refresh();
    } catch (e) { $("#i_err", el).textContent = e.message; b.disabled = false; }
  };
  el.addEventListener("click", async e => {
    if (!e.target.closest("[data-close]")) return;
    try { await API.req("PUT", `/api/dental/${rep.id}`, { ...payload(), save: false }); } catch {}
    ctx.refresh();
  });
  $("#i_del", el).onclick = async () => {
    if (!await confirmBox("Discard this upload?", "The files you uploaded are deleted from MedVault. X-ray images stay under Scans.", "Discard")) return;
    try { await API.req("DELETE", `/api/dental/${rep.id}`); mm.close(); toast("Discarded"); ctx.refresh(); } catch (e) { handleErr(e); }
  };
}

async function reviewInvoice(ctx, inv) {
  const inf = ctx.inf || await info();
  const draft = inv.status === "draft";
  let items = (inv.items || []).map(r => ({ ...r, include: true }));
  const mv = k => esc(inv[k] ?? "");
  const body = `
    ${(inv.warnings || []).length ? `<div class="note warnnote">${I.warn}<div>${inv.warnings.map(w => `<div>${esc(w)}</div>`).join("")}</div></div>` : ""}
    <div class="dinv">${inv.file_id ? `<div class="dinv-img"><a href="${esc(API.fileUrl(inv.file_id))}" target="_blank" rel="noopener">${/\.pdf$/i.test(inv.filename || "") ? `${I.pdf}<span>Open the invoice</span>` : `<img src="${esc(API.fileUrl(inv.file_id))}" alt="The scanned invoice">`}</a></div>` : ""}
    <div class="stack">
      <div class="grid2"><label class="f">Date<input type="date" id="v_date" value="${mv("date")}" required></label><label class="f">Invoice number<input id="v_num" value="${mv("invoice_number")}"></label></div>
      ${draft ? dentistChooser(ctx, inv.dentist_guess, inv.dentist_id, "inv") : `<label class="f">Dentist<select id="v_dent"><option value="">Not set</option>${ctx.d.dentists.map(x => `<option value="${esc(x.id)}" ${x.id === inv.dentist_id ? "selected" : ""}>${esc(dname(x))}</option>`).join("")}</select></label>`}
      <div class="grid3"><label class="f">Total<input id="v_total" inputmode="decimal" value="${mv("total")}"></label><label class="f">Insurance paid<input id="v_ins" inputmode="decimal" value="${mv("insurance_paid")}"></label><label class="f">Adjustments<input id="v_adj" inputmode="decimal" value="${mv("adjustments")}"></label></div>
      <div class="grid3"><label class="f">Your portion<input id="v_due" inputmode="decimal" value="${mv("patient_due")}"></label><label class="f">You paid<input id="v_paid" inputmode="decimal" value="${mv("paid")}"></label><label class="f">Paid on<input type="date" id="v_pdate" value="${mv("paid_date")}"></label></div>
    </div></div>
    <div class="row" style="justify-content:space-between;margin:14px 0 6px"><b>Lines on the invoice</b><button class="btn sm" id="v_add">${I.plus} Add a line</button></div>
    <div class="scroll"><table class="lrv drv"><thead><tr><th><span class="sr">Keep</span></th><th>Code</th><th>Description</th><th>Tooth</th><th>Fee</th></tr></thead><tbody id="v_rows"></tbody></table></div>
    ${draft ? `<label class="check small" style="margin-top:10px"><input type="checkbox" id="v_proc" checked> Also add these to the procedure history and tooth chart (anything already on file is skipped)</label>` : ""}
    <label class="f" style="margin-top:10px">Notes<textarea id="v_notes" rows="2">${mv("notes")}</textarea></label>
    <p class="small lerr" id="v_err" role="alert"></p>`;
  const mm = modal(draft ? "Review invoice" : "Edit invoice", body, { wide: true, footer: `<button class="btn danger" id="v_del">${draft ? "Discard" : "Delete"}</button><span style="flex:1"></span><button class="btn" data-close>${draft ? "Finish later" : "Cancel"}</button><button class="btn primary" id="v_save">Save invoice</button>` });
  const el = mm.el;
  if (draft) wireChooser(el, "inv");
  const draw = () => {
    $("#v_rows", el).innerHTML = items.map((r, i) => `<tr data-i="${i}" class="${r.include ? "" : "off"}"><td><input type="checkbox" data-k="include" ${r.include ? "checked" : ""} aria-label="Keep this line"></td>
      <td><input data-k="code" value="${esc(r.code || "")}" class="lunit mono" aria-label="Code"></td><td><input data-k="description" value="${esc(r.description || "")}" aria-label="Description"></td>
      <td><input data-k="tooth" value="${esc(r.tooth || "")}" class="dtiny" aria-label="Tooth"></td><td><input data-k="fee" value="${esc(r.fee ?? "")}" class="lnum" inputmode="decimal" aria-label="Fee"></td></tr>`).join("") || `<tr><td colspan="5" class="muted">No lines read. They are optional.</td></tr>`;
  };
  draw();
  $("#v_rows", el).addEventListener("input", e => { const tr = e.target.closest("tr[data-i]"); if (!tr) return; const r = items[+tr.dataset.i], k = e.target.dataset.k; if (k === "include") { r.include = e.target.checked; tr.classList.toggle("off", !r.include); } else r[k] = e.target.value; });
  $("#v_add", el).onclick = () => { items.push({ include: true }); draw(); };
  const n = id => { const v = $(id, el).value.trim(); return v === "" ? null : v; };
  const payload = () => {
    const b = { date: n("#v_date"), invoice_number: n("#v_num"), total: n("#v_total"), insurance_paid: n("#v_ins"), adjustments: n("#v_adj"), patient_due: n("#v_due"), paid: n("#v_paid"), paid_date: n("#v_pdate"), notes: n("#v_notes"),
      items: items.filter(r => r.include && (r.code || r.description)).map(r => ({ code: r.code || null, description: r.description || null, tooth: r.tooth || null, surfaces: r.surfaces || null, fee: r.fee === "" ? null : r.fee, date: r.date || null })) };
    if (draft) { const dv = dentistValue(el, "inv", inv.dentist_guess); if (dv && typeof dv === "object") b.dentist = dv; else b.dentist_id = dv; }
    else b.dentist_id = $("#v_dent", el).value || null;
    return b;
  };
  $("#v_save", el).onclick = async () => {
    const b = $("#v_save", el); b.disabled = true;
    try {
      const r = await API.req("PUT", `/api/dental/${inv.id}`, { ...payload(), save: true, add_procedures: draft && $("#v_proc", el).checked });
      mm.close(); toast(r.added ? `Invoice saved, ${r.added.procedures} procedures added` : "Invoice saved"); S.dentalSub = "invoices"; ctx.refresh();
    } catch (e) { $("#v_err", el).textContent = e.message; b.disabled = false; }
  };
  if (draft) el.addEventListener("click", async e => {
    if (!e.target.closest("[data-close]")) return;
    try { const p = payload(); delete p.dentist; await API.req("PUT", `/api/dental/${inv.id}`, p); } catch {}
    ctx.refresh();
  });
  $("#v_del", el).onclick = async () => {
    if (!await confirmBox(draft ? "Discard this invoice?" : "Delete this invoice?", "The scanned invoice is deleted too.", draft ? "Discard" : "Delete")) return;
    try { await API.req("DELETE", `/api/dental/${inv.id}`); mm.close(); toast(draft ? "Discarded" : "Deleted"); ctx.refresh(); } catch (e) { handleErr(e); }
  };
}

window.SV_VIEWS = { ...(window.SV_VIEWS || {}), dental: viewDental };
if (S.status && S.route && S.route.name === "dental") window.SV.render();
})();
