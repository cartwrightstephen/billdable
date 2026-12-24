// Jobs, Compliance (Siteline comparison, items 7 and 8): the company's documents (certificates of
// insurance, W-9s, licenses, bonds, DBE certifications, certified payroll) with their expiry
// dates and files, what each client needs on file, and each open job's lien deadlines for its
// state (Georgia only so far). The server works it all out (compliance.py, liens.py) and answers
// GET /api/compliance; reminders before a document expires and before a lien deadline come round
// on the Dashboard's To do (reminders.py, kind "compliance").
// complianceSendWarningHtml is the soft gate the pay app page shows above Approve & send: the
// client needs a certificate of insurance and the one on file has expired. It never blocks.
import { esc, unesc, escDeep, fmtDate } from "../format.js";
import { askConfirm } from "../dom.js";
import { postUnlessWaiverOut } from "./waiversigned.js";
import { field, formErrorLine, formValues, clearForm, formDraft, tickBox, keptFileInput, chosenFile, stillOn, draftValue } from "../forms.js";
import { readJson, sendFile, setNetBanner, ALREADY } from "../net.js";
import { state, me, currentView, formOpen, onSessionEnd } from "../state.js";
import { post, runAction, render, toast, can, moreDetails, dayHeader, tapped, showRefused, TRY_AGAIN } from "../app-core.js";

let data = null;        // GET /api/compliance, escaped (escDeep)
let loadedFor = null;   // the state it was asked for: a change answers with a new state, so it is asked again
let asking = null;      // the one on its way
let sent = 0, had = 0;  // the saves made here, numbered as they were tapped, and the last one whose answer is in data
let failedAt = 0;       // when it last couldn't be loaded, 0 once it was: the page offers Try again

onSessionEnd(() => { data = null; loadedFor = null; failedAt = 0; shown.clear(); });
const RETRY_MS = 2000;   // a redraw this soon after a failure doesn't ask again; coming back to the page does

export async function loadCompliance(force = false) {
  if (!me || (!force && (asking || loadedFor === state || Date.now() - failedAt < RETRY_MS))) return;
  if (asking) { await asking; if (loadedFor === state) return; }   // it may have been asked before the change
  await (asking = ask());
}
async function ask() {
  let ok = false;
  const asked = state;
  try {
    const res = await fetch("/api/compliance", { headers: dayHeader() });
    if (res.ok) {
      data = escDeep(await readJson(res));
      loadedFor = asked;
      ok = true;
      failedAt = 0;
      if (currentView === "compliance" || currentView === "payapp-detail") render();
    }
  } catch (_) { setNetBanner(true); }
  finally { asking = null; }
  if (!ok) { failedAt = Date.now(); if (currentView === "compliance") render(); }
}

// Every change made here: its answer carries the page's data (took). One that comes after a later change's
// answer doesn't have that one in it, so the page asks again. What may follow the save is post's (app-core.js).
async function save(path, body, opts, how = post) {
  const n = ++sent, anchor = opts && opts.anchor || tapped(), here = stillOn(), r = await how(path, body, { ...opts, ownRefusal: true });
  if (r && r.status === 409 && !r.data.first_saved) loadedFor = null;   // it may be what someone else saved: "Open the page again" reads it again
  if (r && r.status === 409 && r.mine && !r.asked) {
    // A try before this one was saved: the page is read again first, as drawing it would take the reason away.
    if (r.data.first_saved) { await loadCompliance(true); if (opts && opts.first && here()) { opts.first(); render(); } }
    if (here() && !(opts && opts.formKey && Object.keys(r.data.fields || {}).length)) showRefused(r.data, anchor);
  }
  if (!r || !r.ok) return r;
  if (n > had) { had = n; took(r.data); render(); } else await loadCompliance(true);
  return r;
}

// A change's answer carries the page's data (server.py ctx.reply["compliance"]).
function took(reply) {
  if (reply && reply.compliance) { data = escDeep(reply.compliance); loadedFor = state; }
}

// The soft gate on the pay app page: warnings only, from the last answer (asked for again when stale).
export function complianceSendWarningHtml(job) {
  if (loadedFor !== state) loadCompliance();
  const warnings = data && data.warnings ? data.warnings[job.id] || [] : [];
  if (!warnings.length) return "";
  return `<div class="notice compliance-warning" role="note"><strong>Insurance certificate</strong>
    ${warnings.map(w => `<div>${w}</div>`).join("")}
    <div class="sub">You can still send. Upload the current certificate on <button class="linkish tall" data-action="nav" data-view="compliance">Jobs, Compliance</button>.</div></div>`;
}

const DOC_PILL = {
  current: ["green", "Current"], expiring: ["amber", "Expires soon"], expired: ["red", "Expired"],
  no_expiry: ["", "No expiry"], needs_check: ["amber", "Needs checking"], replaced: ["", "Replaced"],
};
const LIEN_PILL = {
  done: ["green", "Done"], skipped: ["", "Not doing"], not_needed: ["", "Not needed"], waiting: ["", "Needs a date"],
  passed: ["red", "Passed"], due_soon: ["amber", "Due soon"], upcoming: ["", "Upcoming"],
};
const REQ_PILL = { met: ["green", "On file"], expired: ["red", "Expired"], missing: ["red", "Missing"], needs_check: ["amber", "Needs checking"] };
const pill = (map, key, extra = "") => { const [tone, words] = map[key] || ["", key]; return `<span class="pill ${tone}">${words}${extra}</span>`; };

function payerOptions(blank) {
  return [["", blank]].concat((state.payers || []).map(p => [unesc(p.id), unesc(p.name)]));
}
function jobOptions(blank) {
  return [["", blank]].concat(state.jobs.filter(j => !j.closed).map(j => [unesc(j.id), unesc(j.name)]));
}

// ---------- documents ----------

// A DBE certification: 49 CFR 26.111 has every firm rechecked, so the paper on file doesn't settle it.
function checkHtml(d, edit) {
  const f = `cdoc-check-${d.id}`;
  return `${d.checked_on ? "" : `<div class="sub">Every DBE firm is being rechecked (49 CFR 26.111). Certifiers are due to finish by Dec 24, 2026, and some may have more time. Ask yours whether the recheck is done and the firm is still certified.</div>`}
    ${edit ? `<div class="compliance-check" data-form-key="${f}">${field({ form: f, name: "checked_on", id: `${f}-on`, label: "Day the certifier confirmed it", type: "date", value: unesc(d.checked_on || "") })}
      <button class="btn small secondary" data-action="compliance-doc-checked" data-id="${d.id}">${d.checked_on ? "Save" : "Still certified"}</button>${d.checked_on ? `
      <button class="btn small secondary" data-action="toggle-form" data-form="${f}">Cancel</button>` : ""}</div>` : ""}`;
}

// Once it is confirmed: the day, by whom, and the way to correct it or take it back.
function checkedHtml(d, edit) {
  const f = `cdoc-check-${d.id}`, holder = `the check of ${d.type_label}${d.issuer ? `, ${d.issuer}` : ""}`;
  return `<div class="sub">Confirmed with the certifier ${fmtDate(d.checked_on)}${d.checked_by ? `, ${d.checked_by}` : ""}</div>${!edit ? "" : formOpen[f] ? checkHtml(d, edit)
    : `<div class="form-inline" data-form-key="undo-${f}"><button class="btn small secondary" data-action="toggle-form" data-form="${f}" aria-label="Change ${holder}">Change</button>
      <button class="btn small secondary" data-action="compliance-doc-unchecked" data-id="${d.id}" aria-label="Undo ${holder}">Undo</button></div>`}`;
}

function docRow(d, edit) {
  const days = d.days_left == null ? "" : d.days_left < 0 ? "" : ` (${d.days_left} day${d.days_left === 1 ? "" : "s"})`;
  const who = [d.holder, d.issuer].filter(Boolean).join(" · ");
  // A W-9 or certified payroll takes "See payroll and sensitive documents" to open (the server refuses it otherwise).
  const fileLink = !d.file_id ? `<span class="sub">No file yet</span>`
    : d.sensitive && !can("sensitive_docs") ? `<span class="sub">On file (private)</span>`
    : `<a href="/api/compliance/docs/${d.id}/file" target="_blank" rel="noopener">Open file</a>`;
  return `<tr>
    <td><strong>${d.type_label}</strong>${d.sensitive ? ` <span class="pill">Private</span>` : ""}${d.payer ? `<div class="sub">For ${d.payer}${d.additional_insured ? ", additional insured" : ""}</div>` : ""}${who ? `<div class="sub">${who}</div>` : ""}${d.number ? `<div class="sub">No. ${d.number}</div>` : ""}</td>
    <td>${d.effective_on ? fmtDate(d.effective_on) : "—"}</td>
    <td>${d.expires_on ? fmtDate(d.expires_on) : "—"}</td>
    <td>${pill(DOC_PILL, d.status, d.status === "expiring" ? days : "")}${d.checked_on ? checkedHtml(d, edit) : ""}${d.status === "needs_check" ? checkHtml(d, edit) : ""}</td>
    <td>${fileLink}${edit ? `<div class="compliance-upload" data-form-key="cfile-${d.id}">${keptFileInput({ name: "file", id: `cdoc-file-${d.id}`, attrs: `aria-label="File for ${d.type_label}" accept=".pdf,.png,.jpg,.jpeg,.heic,.doc,.docx"` })}
      <button class="btn small secondary" data-action="compliance-upload" data-id="${d.id}">${d.file_id ? "Replace file" : "Upload file"}</button>
      <button class="btn small secondary" data-action="compliance-delete-doc" data-id="${d.id}">Delete</button></div>` : ""}</td>
  </tr>`;
}

function addDocForm() {
  const f = "cdoc-new";
  const types = (data.types || []).map(t => [unesc(t.key), unesc(t.label)]);
  return `<details class="compliance-add" data-more="cdoc-add"${moreDetails["cdoc-add"] ? " open" : ""}><summary>Add a document</summary>
    <div data-form-key="${f}">${formErrorLine(f)}
    <div class="form-grid">
      ${field({ form: f, name: "type", id: "cdoc-type", label: "Kind", options: types, required: true })}
      ${field({ form: f, name: "holder", id: "cdoc-holder", label: "Holder", help: "Who it is for: your company, or the insured named on it." })}
      ${field({ form: f, name: "issuer", id: "cdoc-issuer", label: "Issued by", help: "The insurer, surety, state board or agency." })}
      ${field({ form: f, name: "number", id: "cdoc-number", label: "Policy, license or bond number", help: "Not for a W-9 or certified payroll: upload the file. Never a Social Security or tax ID number." })}
      ${field({ form: f, name: "effective_on", id: "cdoc-effective", label: "Effective", type: "date" })}
      ${field({ form: f, name: "expires_on", id: "cdoc-expires", label: "Expires", type: "date" })}
      ${field({ form: f, name: "payer_id", id: "cdoc-payer", label: "For a client", options: payerOptions("Every client (the company's own)") })}
      ${field({ form: f, name: "job_id", id: "cdoc-job", label: "For a job", options: jobOptions("Every job") })}
      <div class="field"><label class="terms-check">${tickBox({ form: f, name: "additional_insured", id: "cdoc-ai", label: "Names the client as additional insured (a COI)" })}</label></div>
      <div class="field"><label for="cdoc-file">File</label>${keptFileInput({ name: "file", id: "cdoc-file", attrs: 'accept=".pdf,.png,.jpg,.jpeg,.heic,.doc,.docx"' })}<span class="sub field-help">A W-9 or certified payroll opens only for people who can see payroll and sensitive documents.</span></div>
    </div>
    <button class="btn" data-action="compliance-add-doc">Save document</button></div></details>`;
}

function docsCard(edit) {
  const docs = data.docs || [];
  return `<div class="card" id="compliance-docs"><h2>Company documents</h2>
    <p class="sub">Certificates of insurance, W-9s, licenses, bonds and certifications. Reminders come ${(data.remind_days || []).join(", ")} days before one expires, on the Dashboard's To do.</p>
    ${docs.length ? `<div class="table-wrap"><table class="compliance-table"><tr><th>Document</th><th>Effective</th><th>Expires</th><th>Status</th><th>File</th></tr>
      ${docs.map(d => docRow(d, edit)).join("")}</table></div>` : `<p class="sub">No documents yet.</p>`}
    ${edit ? addDocForm() : ""}
  </div>`;
}

// ---------- what clients need ----------

function reqsCard(edit) {
  const f = "creq-new";
  const reqs = data.requirements || [];
  const types = (data.types || []).map(t => [unesc(t.key), unesc(t.label)]);
  return `<div class="card" id="compliance-requirements"><h2>What clients need on file</h2>
    <p class="sub">When a client needs a certificate of insurance and the one on file has expired, its pay apps show a warning before they go. Sending isn't stopped.</p>
    ${reqs.length ? `<div class="table-wrap"><table class="compliance-table"><tr><th>Client</th><th>Needs</th><th>Status</th><th></th></tr>
      ${reqs.map(r => `<tr><td>${r.payer}${r.job_id ? `<div class="sub">${(state.jobs.find(j => j.id === r.job_id) || {}).name || ""}</div>` : ""}</td>
        <td>${r.type_label}${r.additional_insured ? ", naming them as additional insured" : ""}${r.note ? `<div class="sub">${r.note}</div>` : ""}</td>
        <td>${pill(REQ_PILL, r.status)}</td>
        <td>${edit ? `<button class="btn small secondary" data-action="compliance-delete-req" data-id="${r.id}">Remove</button>` : ""}</td></tr>`).join("")}
      </table></div>` : `<p class="sub">None noted yet.</p>`}
    ${edit ? `<details data-more="creq-add"${moreDetails["creq-add"] ? " open" : ""}><summary>Add what a client needs</summary>
      <div data-form-key="${f}">${formErrorLine(f)}<div class="form-grid">
        ${field({ form: f, name: "payer_id", id: "creq-payer", label: "Client", options: payerOptions("Pick a client"), required: true })}
        ${field({ form: f, name: "type", id: "creq-type", label: "Needs", options: types, required: true })}
        ${field({ form: f, name: "job_id", id: "creq-job", label: "Only for a job", options: jobOptions("Every job for this client") })}
        ${field({ form: f, name: "note", id: "creq-note", label: "Note", placeholder: "Limits, wording on the certificate…" })}
        <div class="field"><label class="terms-check">${tickBox({ form: f, name: "additional_insured", id: "creq-ai", label: "Must name them as additional insured" })}</label></div>
      </div><button class="btn" data-action="compliance-add-req">Save</button></div></details>` : ""}
  </div>`;
}

function settingsCard() {
  const f = "csettings";
  return `<details class="card" data-more="csettings"${moreDetails.csettings ? " open" : ""}><summary><strong>When reminders come</strong></summary>
    <div data-form-key="${f}">${formErrorLine(f)}
    ${field({ form: f, name: "remind_days", id: "cset-days", label: "Days before a document expires or a lien deadline", value: unesc((data.remind_days || []).join(", ")), help: "Up to five numbers, like 30, 14, 3." })}
    <button class="btn small" data-action="compliance-settings">Save</button></div></details>`;
}

// ---------- lien deadlines ----------

function deadlineRow(j, r, edit) {
  const extra = r.status === "done" && r.done_on ? ` ${fmtDate(r.done_on)}` : "";
  const when = r.file_by ? `<strong>${fmtDate(r.file_by)}</strong>${r.moved ? `<div class="sub">The statute's last day is ${fmtDate(r.last_day)}: ${fmtDate(r.counted)} falls on a weekend or holiday.</div>` : ""}` : "—";
  // A step that waits on an earlier one (the copy to the owner waits for the filed lien) has nothing to mark yet.
  const doneable = ["due_soon", "upcoming", "passed"].includes(r.status) || (r.status === "waiting" && r.note);
  // Each waiver's affidavit is its own: its buttons say which (r.waiver), and one typed here can be ended here.
  const at = `data-job="${j.job_id}" data-key="${r.key}"${r.waiver ? ` data-waiver="${r.waiver}"` : ""}`, id = `lien-done-${j.job_id}-${r.key}${r.waiver ? `-${r.waiver.replace(/[^\w-]/g, "-")}` : ""}`;
  const row = `row-${id}`;   // each row is a form of its own: its save touches nothing typed in another
  const about = r.about ? `, ${r.about}` : "";
  return `<tr${r.waiver ? ` data-waiver-row="${r.waiver}"` : ""}>
    <td><strong>${r.label}</strong>${r.about ? `<div><strong>${r.about}</strong></div>` : ""}<div class="sub">${r.cite}</div>${r.help ? `<div class="sub">${r.help}</div>` : ""}${r.note ? `<div class="sub">${r.note}</div>` : ""}</td>
    <td>${when}${r.from_on ? `<div class="sub">From ${r.from}${r.waiver ? "" : ","} ${fmtDate(r.from_on)}</div>` : ""}</td>
    <td>${pill(LIEN_PILL, r.status, extra)}</td>
    <td>${edit ? (r.status === "done" || r.status === "skipped"
      ? `<div data-form-key="${row}">${formErrorLine(row)}<button class="btn small secondary" data-action="compliance-lien-undo" ${at} aria-label="Undo${about}">Undo</button></div>`
      : doneable ? `<div class="compliance-done" data-form-key="${row}">${formErrorLine(row)}<input type="date" id="${id}" data-field="done_on" value="${esc(draftValue(row, "done_on"))}" aria-label="Day ${r.label} was done${about}">
          <button class="btn small secondary" data-action="compliance-lien-done" ${at}>Done on</button>
          <button class="btn small secondary" data-action="compliance-lien-skip" ${at}>Not doing</button>${r.typed ? `
          <button class="btn small secondary" data-action="compliance-waiver-ended" ${at}>Paid or given back</button>` : ""}</div>` : "") : ""}</td>
  </tr>`;
}

// Who hired you: short choices a phone shows whole ("Hired by the owner"), with what each means,
// and what the client's type gives, in the line under it (Nov 27 hunt: the choice was cut off). It and
// who owns the property are the same answers the job page's Georgia prompt pay asks (jobowner.py).
const SHORT_TIER = (words) => String(words).replace(/\s*\([^)]*\)\s*$/, "");
function tierField(f, j, saved) {
  const tiers = (data.tiers || []).map(t => [unesc(t[0]), unesc(t[1])]);
  const fromClient = (tiers.find(t => t[0] === unesc(j.tier || "")) || [, unesc(j.tier || "")])[1];
  const picked = tiers.find(t => t[0] === unesc(saved.tier || ""));
  const help = picked ? picked[1] + "." : fromClient ? `From the client's type: ${fromClient}.` : "";
  return field({ form: f, name: "tier", id: `${f}-tier`, label: "Who hired you", value: unesc(saved.tier || ""), help,
    options: [["", "From the client's type"]].concat(tiers.map(([k, w]) => [k, SHORT_TIER(w)])) });
}

function ownerField(f, j, saved) {
  const owners = (data.owners || []).map(o => [unesc(o[0]), unesc(o[1])]);
  const known = j.public && !j.owner ? "A public owner: say which kind" : j.owner === "private" && !saved.owner ? "From the client's type: a private owner" : "Not sure yet";
  return field({ form: f, name: "owner", id: `${f}-owner`, label: "Who owns the property", value: unesc(saved.owner || ""), options: [["", known], ...owners],
    help: "The client who hired you may not own it. A contractor can hire you for a city or school job." });
}

// Nobody has said who owns it: the dates stay, and the question is asked. On public property the
// payment bond's checklist stands where the lien dates were.
const askOwnerHtml = (j) => !j.ask_owner || j.public ? "" : `<p class="notice lien-owner-ask" role="note"><strong>Who owns the property?</strong> These dates are for private property. A public job (a city, a county, a school, the state or the federal government) has no lien to file. If you aren't sure, ask your client, and keep to these dates until you know.</p>`;
function bondHtml(j, edit) {
  if (!j.public) return "";
  const id = `bond-${j.job_id}`;
  return `<div class="lien-bond" id="${id}" data-form-key="${id}"><h3>Public job: the payment bond</h3>
    <p class="sub">${j.bond_note || ""}</p>
    ${!j.owner ? `<p class="sub">Say below which kind of public owner it is.</p>` : ""}
    <ul class="plain-list">${(j.bond || []).map(b => `<li><label class="terms-check"><input type="checkbox" id="${id}-${b.key}" data-bond-step data-job="${j.job_id}" data-key="${b.key}"${b.done ? " checked" : ""}${edit ? "" : " disabled"}> ${b.text}</label></li>`).join("")}</ul></div>`;
}

// A record after the work was marked done (compliance.py _furnishing): the earlier date stays until
// someone says what the visit was for.
function laterWorkHtml(j, edit) {
  const later = j.later_records || [];
  if (!later.length || j.public) return "";
  const said = { contract: "Work under the contract", repair: "A repair or warranty visit" };
  const button = (r, as) => `<button class="btn small secondary" data-action="compliance-later-work" data-job="${j.job_id}" data-record="${r.id}" data-as="${as}">${as ? said[as] : "Change"}</button>`;
  const e = j.earlier_lien;
  return `<div class="notice lien-later" role="note"><strong>Work recorded after the job was marked done</strong>
    <p class="sub">A later repair or warranty visit may not count as your last day of work, so the lien date stays on the earlier day until you say what the visit was for. The earlier date is the safer one to file by.</p>
    <ul class="plain-list">${later.map(r => `<li><div>${fmtDate(r.day)}${r.text ? `: ${r.text}` : ""}</div><div class="form-inline" data-form-key="later-${r.id}">${r.as ? `<span class="sub">${said[r.as]}, said by ${r.by}.</span>${edit ? button(r, "") : ""}`
      : edit ? button(r, "contract") + button(r, "repair") : `<span class="sub">Someone who can edit jobs needs to say what it was for.</span>`}</div></li>`).join("")}</ul>
    ${e ? `<p><strong>Before the later visit, the lien was to be filed by ${fmtDate(e.file_by)}</strong> (last work ${fmtDate(e.last_on)}). File by that day if you can.</p>` : ""}</div>`;
}

// What each box of a job's form was showing when something was typed in it, and which save of the answers that was
// (turn). Kept while anything is typed: the page is drawn again with newer answers (another row saved, one lost), and a
// save says what the person was looking at, so the same tap again is the same save.
const shown = new Map();
const BOXES = ["state", "tier", "owner", "first_furnished_on", "last_furnished_on", "noc_filed_on", "contest_received_on", "waiver_signed_on"];
function noteShown(f, saved) {
  const was = shown.get(f), typed = formDraft[f] || {}, now = { turn: was && Object.keys(typed).length ? was.turn : saved.turn || 0 };
  for (const k of BOXES) now[k] = was && typed[k] != null ? was[k] : unesc(saved[k] || "");
  shown.set(f, now);
}

export function jobLienCard(j, edit) {
  const f = `lien-${j.job_id}`;
  const i = j.inputs || {};
  const saved = j.saved || {};
  noteShown(f, saved);
  const dueSoon = (j.deadlines || []).filter(r => r.status === "due_soon").length;
  const lastWords = { saved: "typed in", job_record: "the latest job record", work_done: "the day the work was marked done" }[j.last_from] || "";
  const form = edit ? `<div data-form-key="${f}">${formErrorLine(f)}<div class="form-grid">
      ${field({ form: f, name: "state", id: `${f}-state`, label: "State", value: unesc(saved.state || ""), placeholder: unesc(j.state || "GA"), help: j.state ? `From the job's address: ${unesc(j.state)}. Type another to change it.` : "The job's address names no state.", rule: "state" })}
      ${tierField(f, j, saved)}
      ${ownerField(f, j, saved)}
      ${field({ form: f, name: "first_furnished_on", id: `${f}-first`, label: "First work or materials", type: "date", value: unesc(saved.first_furnished_on || ""), help: i.first_furnished_on && !saved.first_furnished_on ? `Blank uses the job's start, ${unesc(fmtDate(i.first_furnished_on))}.` : "" })}
      ${field({ form: f, name: "last_furnished_on", id: `${f}-last`, label: "Last work or materials", type: "date", value: unesc(saved.last_furnished_on || ""), help: i.last_furnished_on && !saved.last_furnished_on ? `Blank uses ${lastWords}, ${unesc(fmtDate(i.last_furnished_on))}.` : "Blank uses the latest job record." })}
      ${field({ form: f, name: "noc_filed_on", id: `${f}-noc`, label: "Notice of Commencement filed", type: "date", value: unesc(saved.noc_filed_on || ""), help: "If the owner or contractor filed one. Ask the contractor for a copy." })}
      ${field({ form: f, name: "contest_received_on", id: `${f}-contest`, label: "Notice of contest received", type: "date", value: unesc(saved.contest_received_on || "") })}
      ${field({ form: f, name: "waiver_signed_on", id: `${f}-waiver`, label: "Waiver signed, not paid", type: "date", value: unesc(saved.waiver_signed_on || ""), help: "The date on a waiver no pay app here is about. For one that went with a pay app, say so on that pay app." })}
      ${saved.waiver_signed_on ? `<div class="field"><label class="terms-check">${tickBox({ form: f, name: "waiver_another", id: `${f}-another`, label: `This is another waiver: keep the one dated ${unesc(fmtDate(saved.waiver_signed_on))} too` })}</label></div>` : ""}
    </div><button class="btn small" data-action="compliance-lien-save" data-job="${j.job_id}">Save dates</button></div>` : "";
  // The day to file by is the server's one sentence (liens.affidavit_day_words), as on the To Do.
  const clocks = (j.waiver_clocks || []).length ? `<div class="sub waiver-clocks">Waivers out with the client, still unpaid:<ul class="plain-list">${j.waiver_clocks.map(c => `<li>${c.what}${c.pulled_back ? " (pulled back)" : ""}, ${c.went || "sent"} ${fmtDate(c.sent_on)}, takes effect ${fmtDate(c.takes_effect)} unless you file an affidavit of nonpayment. ${c.words || ""}${c.date_known === false ? " Sooner if the date on the waiver is earlier: enter it on the pay app." : ""}</li>`).join("")}</ul></div>` : "";
  const ended = (j.typed_ended || []).map(t => `<p class="sub" data-form-key="ended-${j.job_id}-${t.waiver}">Waiver dated ${fmtDate(t.dated_on)}: paid or given back, recorded by ${t.by}. ${edit ? `<button class="btn small secondary" data-action="compliance-waiver-ended" data-back="1" data-job="${j.job_id}" data-waiver="${t.waiver}">Undo</button>` : ""}</p>`).join("");
  const shown = (j.deadlines || []).filter(r => !r.public);
  const body = !j.supported
    ? `<p class="sub">${j.state ? `Lien deadlines for ${j.state} aren't in Duracash yet.` : "Add the job's state to see its lien deadlines."} Only Georgia so far.</p>`
    : `<p class="sub">${j.state_name}, ${j.statute}; days counted under ${j.counting}. ${j.waiver_note}</p>${askOwnerHtml(j)}${bondHtml(j, edit)}${clocks}${laterWorkHtml(j, edit)}
      ${shown.length ? `<div class="table-wrap"><table class="compliance-table"><tr><th>Deadline</th><th>File by</th><th>Status</th><th></th></tr>
      ${shown.map(r => deadlineRow(j, r, edit)).join("")}</table></div>` : ""}${ended}`;
  return `<details class="card compliance-job" data-more="lien-${j.job_id}"${moreDetails[`lien-${j.job_id}`] ? " open" : ""}>
    <summary><strong>${j.job}</strong> ${j.closed ? `<span class="sub">Finished, with a waiver still out.</span> ` : ""}${j.state ? `<span class="sub">${j.state}</span>` : ""} ${dueSoon ? `<span class="pill amber">${dueSoon} due soon</span>` : ""}</summary>
    ${body}${form}</details>`;
}

function liensSection(edit) {
  const jobs = data.jobs || [];
  return `<h2 class="section-title" id="compliance-liens">Lien deadlines</h2>
    <p class="notice compliance-legal" role="note">${data.not_legal_advice}</p>
    ${jobs.length ? jobs.map(j => jobLienCard(j, edit)).join("") : `<p class="sub">No open jobs.</p>`}`;
}

export const views = {
  compliance() {
    if (loadedFor !== state) loadCompliance();
    const head = `<div class="job-head"><div><h1>Compliance</h1></div></div>`;
    if (!data) return `${head}<div class="card">${failedAt ? TRY_AGAIN('data-action="compliance-retry"') : `<p class="sub">Loading…</p>`}</div>`;
    const edit = can("company");
    return `${head}${docsCard(edit)}${reqsCard(edit)}${edit ? settingsCard() : ""}${liensSection(can("manage_jobs"))}`;
  },
};

// ---------- actions ----------

// The waiver date box, sent only when it was changed or is another waiver, with the date it was showing: a
// page opened before someone else's save can't delete or change a waiver it never showed (set_job_liens).
export function waiverBox(typed, shown) {
  if (!("waiver_signed_on" in typed) || (typed.waiver_signed_on === shown && !typed.waiver_another)) return {};
  return { waiver_signed_on: typed.waiver_signed_on, waiver_was: shown, ...(typed.waiver_another ? { waiver_another: true } : {}) };
}

// seen: which save of these answers the page was showing, so the same tap after they changed is another save, not the
// one before sent again (sends.js).
const checksOf = (el) => (data.docs || []).find(d => d.id === el.dataset.id)?.checks || 0;   // how many times it was confirmed or taken back
const savedOf = (el) => (data.jobs || []).find(x => x.job_id === unesc(el.dataset.job))?.saved || {};
const liensAt = (el) => `/api/compliance/liens/${encodeURIComponent(unesc(el.dataset.job))}`;
// Save dates: only the boxes that were changed, each with what it was showing (was), so nothing someone else saved
// since goes blank, and the server can refuse a box changed on both sides (compliance.py _merge).
export function lienBody(typed, was) {
  const changed = BOXES.filter(k => k !== "waiver_signed_on" && k in typed && typed[k] !== was[k]), pick = (from) => Object.fromEntries(changed.map(k => [k, from[k]]));
  return { seen: was.turn, ...pick(typed), was: pick(was), ...waiverBox(typed, was.waiver_signed_on) };
}
async function saveLiens(el) {
  const key = `lien-${unesc(el.dataset.job)}`;
  // Its first try was saved. When the waiver in the box is what it saved, the box and "another waiver" start over. A waiver
  // typed since is not in, and stays typed with its tick, as the other dates do: one too many shows, one lost doesn't.
  const before = (shown.get(key) || {}).waiver_signed_on;
  const first = () => {
    const now = unesc(savedOf(el).waiver_signed_on || ""), typed = formDraft[key] || {};
    if (now !== before && typed.waiver_signed_on === now) for (const k of ["waiver_signed_on", "waiver_another"]) delete typed[k];
    shown.delete(key);
  };
  const body = lienBody(formValues(key), shown.get(key)), r = await save(liensAt(el), body, { formKey: key, anchor: el, first }, postUnlessWaiverOut);
  // What was typed here while it was going is over the person's own save, which they know of: not one made elsewhere.
  const was = r && r.ok && shown.get(key);
  if (was) for (const k of BOXES) if (k in body) was[k] = body[k];
  return r;
}
// One row's button, or one step of the bond checklist: only that goes (row: the server keeps all else as it is saved),
// so what is typed in the boxes below stays typed, and two rows marked one after the other are both kept.
const saveRow = (el, change) => save(liensAt(el), { row: true, seen: savedOf(el).turn || 0, ...change }, { anchor: el, formKey: el.closest("[data-form-key]").dataset.formKey });
const mark = (el, change) => saveRow(el, el.dataset.waiver ? { affidavit: { waiver: unesc(el.dataset.waiver), ...change } } : { mark: { key: unesc(el.dataset.key), ...change } });

// A step ticked on the bond checklist. A change, not a data-action: that click is taken over, and the tick with it.
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("change", (e) => {
  const el = e.target;
  if (!el || !el.dataset || el.dataset.bondStep === undefined) return;
  const on = el.checked;
  runAction(async () => {
    const r = await saveRow(el, { bond_step: { key: unesc(el.dataset.key), on } });
    if (!r || !r.ok) el.checked = !on;   // not saved: as it was
  }, el);
});

export const actions = {
  "compliance-retry": () => { failedAt = 0; loadCompliance(true); render(); },
  "compliance-add-doc": async () => {
    const f = "cdoc-new";
    const body = formValues(f);
    body.additional_insured = !!body.additional_insured;
    const file = chosenFile(f, "file");   // read before the save, which forgets the form
    // The form is empty and shut from here on, so the next document can be typed while this one's file goes up.
    const r = await save("/api/compliance/docs", body, { formKey: f, said: file ? "Saved. Sending its file…" : "Saved", then: () => { moreDetails["cdoc-add"] = false; } });
    if (!r || !r.ok) return;
    if (file) {
      const up = await sendFile(`/api/compliance/docs/${encodeURIComponent(r.data.doc_id)}/file`, file, file.name);
      if (!up.ok) { toast(`${body.holder ? `The document for ${body.holder} is saved` : "The document is saved"}, but its file didn't upload: ${up.data.error || "Try again."}`); await loadCompliance(true); return; }
      took(up.data);
      toast(`${file.name} uploaded.`);
    }
    render();
  },
  "compliance-upload": async (el) => {
    const form = `cfile-${el.dataset.id}`;
    const file = chosenFile(form, "file");
    if (!file) { toast("Choose the file first."); document.getElementById(`cdoc-file-${el.dataset.id}`)?.focus(); return; }
    const here = stillOn(form), r = await sendFile(`/api/compliance/docs/${encodeURIComponent(unesc(el.dataset.id))}/file`, file, file.name);
    if (!r.ok) { toast(r.data.error || "The file didn't upload."); return; }
    if (here()) clearForm(form);
    took(r.data);
    toast(r.data.repeated ? ALREADY : "Uploaded");
    render();
  },
  "compliance-delete-doc": async (el) => {
    if (!(await askConfirm("Delete this document and its file? This can't be undone.", "Delete", true))) return;
    await save(`/api/compliance/docs/${encodeURIComponent(unesc(el.dataset.id))}/delete`, {});
  },
  "compliance-add-req": async () => {
    const f = "creq-new";
    const body = formValues(f);
    body.additional_insured = !!body.additional_insured;
    await save("/api/compliance/requirements", body, { formKey: f, then: () => { moreDetails["creq-add"] = false; } });
  },
  "compliance-delete-req": async (el) => {
    await save(`/api/compliance/requirements/${encodeURIComponent(unesc(el.dataset.id))}/delete`, {});
  },
  "compliance-settings": async () => {
    const f = "csettings";
    const days = String(formValues(f).remind_days || "").split(/[,\s]+/).filter(Boolean);
    await save("/api/compliance/settings", { remind_days: days }, { formKey: f });
  },
  "compliance-doc-checked": async (el) => {
    const f = `cdoc-check-${el.dataset.id}`;
    await save(`/api/compliance/docs/${encodeURIComponent(unesc(el.dataset.id))}/checked`, { ...formValues(f), seen: checksOf(el) }, { formKey: f, close: f, anchor: el });
  },
  "compliance-doc-unchecked": (el) => save(`/api/compliance/docs/${encodeURIComponent(unesc(el.dataset.id))}/checked`, { undo: true, seen: checksOf(el) }, { anchor: el, formKey: `undo-cdoc-check-${el.dataset.id}` }),
  "compliance-lien-save": (el) => saveLiens(el),
  "compliance-later-work": (el) => saveRow(el, { later_work: { [unesc(el.dataset.record)]: el.dataset.as } }),
  "compliance-waiver-ended": (el) => mark(el, { ended: !el.dataset.back }),
  "compliance-lien-done": (el) => {
    const day = el.parentElement.querySelector('input[type="date"]')?.value || "";
    if (!day) { toast("Enter the day it was done."); return null; }
    return mark(el, { filed_on: day });
  },
  "compliance-lien-skip": (el) => mark(el, { skip: true }),
  "compliance-lien-undo": (el) => mark(el, { undo: true }),
};
