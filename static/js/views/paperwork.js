// Money, Paperwork: what goes with each pay app and the closeout paperwork, and the paperwork
// part of a pay app's Review & send (beforeYouSendHtml). A pay app's supporting documents are on
// its own page (supportingDocsHtml); closeout's, with no pay app, keep the page here.
import { esc, unesc, money, words, fmtDate, INVOICE_WORDS } from "../format.js";
import { RECORD_KINDS, isBlocked, coBlockers, WAIVER_KINDS, waiverKindLabel, waiverStageText, GA_WAIVER_TAKES_EFFECT } from "../jobs.js";
import { US_STATES } from "../validate.js";
import { pathFor } from "../routes.js";
import { askConfirm } from "../dom.js";
import { draftValue, formValues } from "../forms.js";
import { termText } from "../terms.js";
import { state, me, currentJobId, currentDetailId, formOpen, onSessionEnd } from "../state.js";
import { may, can, perms, render, toast, post, load, backButton, emptyState, nav, fileLink, mayOpenFile, notSaved } from "../app-core.js";
import { docusignWaiver } from "./docusign.js";
import { waiverSaidFields, waiverSaidBody, waiverSignedCardHtml, lastSaid } from "./waiversigned.js";
import { nameOf } from "../savenames.js";

const DRAFT = ["draft", "awaiting_approval"];
// What was typed in a reason box, kept when the page is drawn again under it (a signature just saved).
const typedReason = (key) => esc(draftValue(key, "reason", ""));
const IMAGE = /\.(jpe?g|png|gif|webp)$/i;

// The job-record kind for a file taken for a paperwork item: the first kind the item takes
// (the server's accepts_kinds), else Other.
function recordKindFor(item) {
  const kinds = (item.accepts_kinds || []).map(unesc);
  if (kinds.length) return kinds[0];
  return RECORD_KINDS[unesc(item.kind || "")] && !["note", "daily"].includes(item.kind) ? item.kind : "other";
}

function filesById() {
  return Object.fromEntries(((state && state.files) || []).map(f => [f.id, f]));
}

// A record's files as links, photos as small pictures (M3).
export function recordFileLinks(rec, files = filesById()) {
  return (rec.file_ids || []).map(fid => {
    const f = files[fid];
    if (!f) return "";
    const pic = IMAGE.test(unesc(f.name || "")) && mayOpenFile(f.id) ? `<img class="thumb" src="/api/files/${f.id}" alt="" loading="lazy">` : "";
    return fileLink(f.id, f.name, "file-link", `${pic}${f.name}`);
  }).filter(Boolean).join(" ");
}

// The type a waiver record is (domain.record_waiver_kind): the one kept on it, else its label.
export function recordWaiverKind(rec) {
  const said = unesc(rec.waiver_kind || "");
  if (WAIVER_KINDS[said]) return said;
  const label = unesc(rec.label || "");
  const m = label.match(/\b(un)?conditional\b/i);
  if (!m) return "";
  return `${m[1] ? "unconditional" : "conditional"}_${/final/i.test(label) ? "final" : "progress"}`;
}

// The unconditional waivers going out with a draft where it needs the conditional one, as the
// server finds them (domain.unconditional_waivers_attached): someone said so, or it is typed so.
export function unconditionalAttached(j, inv) {
  return inv.unconditional_attached || [];
}

// Who answers which waiver a file is: someone who can send pay apps, and on the closeout documents
// (the retainage request) whoever can ask for retainage; the server refuses anyone else.
const mayAnswer = (closeout) => may("waiver-answer") || (!!closeout && can("ask_retainage"));

// What the page says when the app has no pick to make: nothing read, or no clear reading.
function couldntTell(both, what = "which one this is") {
  return `<p class="sub app-unsure">${both ? "It has both a conditional and an unconditional waiver in it, so the app" : "The app"} couldn't tell ${what}.</p>`;
}

// "Is this a lien waiver?" (the Nov 6 redesign): a file going out that reads as one, or is filed as
// a waiver, not on a waiver item. Three buttons, the one the app read first and filled in; when it
// read none, none is filled in and the page says so.
export function waiverQuestionHtml(j, rows, closeout = false) {
  if (!rows || !rows.length) return "";
  const answers = (guess) => [["no", "No"], ["conditional", "Yes, conditional"], ["unconditional", "Yes, unconditional"]]
    .map(([v, l]) => ({ v, l, picked: !!unesc(guess || "") && v === unesc(guess) }));
  const may_ = mayAnswer(closeout);
  return `<div class="send-warnings doc-warning waiver-questions" role="alert">
    <h3>Is this a lien waiver?</h3>
    <ul class="plain-list attach-list">${rows.map(r => `<li><span><strong>${r.label}</strong></span>
      ${(r.file_ids || []).map((fid, n) => fileLink(fid, (r.file_names || [])[n] || "file", "btn small secondary", `Open ${(r.file_names || [])[n] || "file"}`)).join(" ")}
      ${unesc(r.guess || "") ? "" : couldntTell(r.both)}
      ${may_ ? `<span class="form-inline answer-row">${answers(r.guess).map(a => `<button class="btn small${a.picked ? "" : " secondary"}" data-action="waiver-answer" data-id="${j.id}" data-rec="${r.record_id}" data-answer="${a.v}" data-files="${(r.file_ids || []).join(" ")}"${a.picked ? ` aria-current="true"` : ""}>${a.l}</button>`).join("")}</span>` : ""}</li>`).join("")}</ul>
    ${may_ ? "" : `<p class="sub">Someone who can send pay apps answers this.</p>`}
  </div>`;
}

// "What <client> needs to pay" (M5): the client playbook's rules, read only, with a link to the Client playbook.
export function clientNeedsHtml(j, heading = "h2") {
  const p = j.payer || {};
  const row = (label, value) => value ? `<div class="money-row"><span class="label">${label}</span><span>${value}</span></div>` : "";
  return `<div class="client-needs">
    <${heading}>What ${p.name || "the client"} needs to pay</${heading}>
    ${row("Who approves", p.approver)}
    ${row("Supporting documents they ask for", p.no_paperwork ? "Nothing" : (p.packet || "Nothing listed"))}
    ${row("They send it back when", p.rejects_when)}
    ${row("Pay apps due by", p.payapp_due_day ? `day ${p.payapp_due_day} of the month` : "")}
    ${row("Payment terms", p.payment_terms_days ? `${p.payment_terms_days} days` : "")}
    ${row("Also email (CC)", p.copy)}
    <p class="sub"><button class="linkish tall" data-action="nav" data-view="playbook">${can("company") ? "Change in the Client playbook" : "Open Client playbook"}</button></p>
  </div>`;
}

// The lien waiver forms by state (M22), from the server's helper/waiver_forms.json. Fetched once.
let forms = null, formsAsked = false;
const pickedState = {};
function waiverForms() {
  if (!forms && !formsAsked && typeof fetch === "function") {
    formsAsked = true;
    fetch("/api/waiver-forms").then(r => r.ok ? r.json() : null).then(d => { if (d) { forms = d; render(); } }).catch(() => { formsAsked = false; });
  }
  return forms;
}
export function setWaiverForms(data) { forms = data; formsAsked = true; }

// The state's form filled in from the job, to print and sign (decision 1): only for the job's own
// state, and never a final one while money on the job is still to come (decision 6), except with
// the retainage request when that is the last money (the server's retainage_final_holds, the rule
// its send gate uses; Georgia waivers, Nov 18).
export function filledFormLink(j, kind, forId, st, entry) {
  if (!entry || !entry.fillable || !kind || st !== unesc(j.waiver_state || "")) return "";
  const final = kind.endsWith("_final");
  const lastMoney = unesc(forId || "") === "retainage" && Array.isArray(j.retainage_final_holds) && !j.retainage_final_holds.length;
  if (final && (j.final_waiver_holds || []).length && !lastMoney) return "";
  const q = forId ? `?for=${encodeURIComponent(unesc(forId))}` : "";
  return `<p><a class="btn small secondary" href="/api/jobs/${j.id}/waiver-form/${final ? "final" : "interim"}.pdf${q}" target="_blank" rel="noopener" data-filled-form>Fill in the ${entry.name} form</a>${docusignWaiver(j, kind, forId, final)}</p>`;
}

// The state form for a job (M22): the job's state from its address, or one picked here. Where the
// server has the state's form switched on (decision 1), a link to it filled in for this waiver:
// forId is the pay app or retainage release it is for.
// A sent pay app whose waiver is settled (paid, nothing owed a waiver) has no form left to fill in.
export function filledFormOffered(inv) {
  if (!inv || DRAFT.includes(inv.status)) return true;
  return !(inv.status === "paid" && !(inv.waiver_due && !inv.waiver_sent));
}

export function waiverFormHtml(j, kind, forId = "", offerFilled = true) {
  const all = waiverForms();
  const st = pickedState[j.id] || unesc(j.waiver_state || "");
  const entry = all && st ? (all.states || {})[st] : null;
  const picker = `<div class="form-inline"><label for="waiver-state-${j.id}" class="inline-label">Job's state</label>
    <select id="waiver-state-${j.id}"><option value="">Pick…</option>${US_STATES.map(s => `<option value="${s}"${s === st ? " selected" : ""}>${s}</option>`).join("")}</select>
    <button class="btn small secondary" data-action="waiver-state" data-id="${j.id}">Show</button></div>`;
  let body;
  if (!all) body = "";
  else if (!st) body = `<p class="sub">Pick the job's state to see its form.</p>`;
  else if (!entry) body = (all.other && all.other.notes || []).map(n => `<p class="sub">${n}</p>`).join("");
  else body = `<p><strong>${entry.name}</strong>: ${entry.citation}</p>
    ${kind && entry.forms && entry.forms[kind] ? `<p>Form for this waiver: <strong>${entry.forms[kind]}</strong></p>` : ""}
    ${offerFilled ? filledFormLink(j, kind, forId, st, entry) : ""}
    <ul class="plain-list">${(entry.notes || []).map(n => `<li>${n}</li>`).join("")}</ul>`;
  return `<div class="waiver-form-state"><h3>State form</h3>${picker}${body}</div>`;
}

// "Check the signed form shows" (M15): what Duracash knows that the signed form has to carry.
export function waiverChecklistHtml(j, kind, inv = null, amount = null) {
  const company = state && state.company || {};
  const legal = company.legal_name || company.name || "";
  const cents = amount != null ? amount : inv ? inv.amount_cents - (inv.short_pay_cents || 0) : null;
  // What the job still holds to date, not only this pay app's share (B-wording of the Oct 30 review).
  const held = inv && kind && kind.endsWith("progress") ? (j.money && j.money.retainage_open_cents) || 0 : 0;
  const law = unesc(j.waiver_law || ""), ga = law === "GA";   // the state whose rules it follows, as on the lien dates; "" when nobody has said
  const items = [
    `Job: ${j.name}${j.address ? ", " + j.address : ""}`,
    `Client: ${(j.payer || {}).name || ""}`,
    `Your legal name: ${legal}${company.legal_name ? "" : ` <button class="linkish tall" data-action="onb-go" data-view="company" data-focus="#co-legal-name">Add your legal name</button>`}`,
    cents != null ? `Amount covered: ${money(cents)}` : "",
    inv && inv.period_to ? `Work through: ${fmtDate(inv.period_to)}` : "",
    kind && kind.startsWith("conditional") ? (ga ? "The state's own wording, naming this payment" : !law ? "Conditional wording, naming this payment. In most states it counts once the payment clears" : "Conditional wording: it counts only once the payment clears") : "",
    held ? `Not released: the ${money(held)} retainage held to date on this job` : "",
    "Signature and date",
    kind ? `Type: ${waiverKindLabel(kind)}` : "",
  ].filter(Boolean);
  return `<div class="waiver-check"><h3>Check the signed form shows</h3><ul class="plain-list">${items.map(t => `<li>${t}</li>`).join("")}</ul>${(ga || !law) && kind && kind.startsWith("conditional")
    ? `<p class="notice waiver-ga-note" role="note">In Georgia a signed waiver ${GA_WAIVER_TAKES_EFFECT}. Don't sign anything that says you were paid in full until the money is in.</p>` : ""}</div>`;
}

// The app's own name on a row it wrote: what it did was suggest a file from the job records.
const byApp = (who) => unesc(String(who || "")).toLowerCase() === "duracash";

// Who put an attachment on an item, and when.
function attachedLine(a) {
  return `${a.auto ? (a.unconfirmed ? "found in the job records" : "attached automatically") : byApp(a.added_by) ? "suggested from the job records" : "added by " + a.added_by}${a.added_at ? ", " + fmtDate(a.added_at) : ""}`;
}

function attachmentRow(a, records, files, nameOnly) {
  const rec = records[a.record_id];
  // From before files were required: a name with nothing behind it (missing, with a way forward).
  if (!rec || nameOnly) return `<div class="sub">${a.auto ? "Attached from the job records" : "Attached"}: ${a.name}. No file was kept for it. Remove it and add the file.</div>`;
  const links = recordFileLinks(rec, files);
  return `<div class="attached-record"><span class="pill">${RECORD_KINDS[unesc(rec.kind)] || words(rec.kind)}</span> ${links || rec.label}${links && !links.includes(`>${rec.label}</a>`) ? ` <span class="sub">${rec.label}</span>` : ""} <span class="sub">· ${attachedLine(a)}</span></div>`;
}

// The job records of the period (M3): after the previous pay app's period, up to this one's
// (to now for a draft); the whole job for closeout.
function periodRecords(j, inv) {
  const records = j.records || [];
  if (!inv) return records;
  const live = (j.invoices || []).filter(i => i.status !== "void" && !i.replaced);
  const at = live.findIndex(i => i.id === inv.id);
  const prev = at > 0 ? live[at - 1] : null;
  const from = prev && prev.period_to ? unesc(prev.period_to) : "";
  const to = DRAFT.includes(inv.status) ? "9999" : unesc(inv.period_to || "9999");
  return records.filter(r => { const d = unesc(r.added_at || "").slice(0, 10); return d > from && d <= to; });
}

const GROUPS = [["Photos", ["photo"]], ["Diary entries", ["daily"]], ["Tickets and time sheets", ["ticket"]],
  ["Change orders", ["change_order"]], ["Waivers", ["waiver"]]];

function groupOf(kind) {
  const g = GROUPS.find(([, kinds]) => kinds.includes(kind));
  return g ? g[0] : "Other";
}

// What a work-tied ticket can cover (M6): the job's change orders and unit-price schedule lines.
function workChoices(j) {
  const cos = (j.change_orders || []).filter(c => c.status !== "withdrawn").map(c => [`co:${c.id}`, `CO ${c.number} · ${c.title}`]);
  const lines = ((j.sov_view || {}).lines || []).filter(l => !l.lump_sum).map(l => [`line:${l.id}`, l.description]);
  return [...cos, ...lines];
}

function periodRowHtml(j, rec, packet, inv, editable, files) {
  const kind = unesc(rec.kind);
  const holder = packet.find(p => (p.attachments || []).some(a => a.record_id === rec.id));
  const extra = inv && (inv.extra_record_ids || []).includes(rec.id);
  const fits = packet.filter(p => p.required && !p.present && (p.accepts_kinds || []).map(unesc).includes(kind));
  const options = [...fits.map(p => [p.id, p.label]), ...(inv && (rec.file_ids || []).length && !extra ? [["extra", termText("Send with the pay app")]] : [])];
  const links = recordFileLinks(rec, files);
  let tools = "";
  if (editable && !holder && !extra && options.length) {
    tools += `<span class="form-inline"><select id="period-attach-${rec.id}" aria-label="Attach to"><option value="">Attach to…</option>${options.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
      <button class="btn small secondary" data-action="attach-from-period" data-id="${j.id}" data-rec="${rec.id}"${inv ? ` data-inv="${inv.id}"` : ""}>Attach</button></span>`;
  }
  if (editable && kind === "ticket") {
    const choices = workChoices(j);
    const now = rec.co_id ? `co:${rec.co_id}` : rec.sov_line_id ? `line:${rec.sov_line_id}` : "";
    if (choices.length) tools += `<span class="form-inline"><select id="record-work-${rec.id}" aria-label="Work it backs up"><option value="">Covers no set work</option>${choices.map(([v, l]) => `<option value="${v}"${v === now ? " selected" : ""}>${l}</option>`).join("")}</select>
      <button class="btn small secondary" data-action="record-work" data-id="${j.id}" data-rec="${rec.id}">Save</button></span>`;
  }
  if (editable && kind === "waiver") {
    const has = recordWaiverKind(rec);
    tools += `<span class="form-inline"><select id="waiver-type-${rec.id}" aria-label="Waiver type"><option value="">Type not said</option>${Object.entries(WAIVER_KINDS).map(([k, v]) => `<option value="${k}"${k === has ? " selected" : ""}>${v}</option>`).join("")}</select>
      <button class="btn small secondary" data-action="waiver-type" data-id="${j.id}" data-rec="${rec.id}">Save</button></span>`;
  }
  return `<div class="list-item period-record">
    <div><span class="pill">${RECORD_KINDS[kind] || words(kind)}</span> ${rec.label} <span class="sub">${fmtDate(rec.added_at)}</span>
      ${links ? `<div class="sub row-sub">${links}</div>` : ""}
      ${holder ? `<div class="sub row-sub">On ${holder.label}</div>` : extra ? `<div class="sub row-sub">${termText("Goes with the pay app")}</div>` : ""}</div>
    ${tools}
  </div>`;
}

// "From the job record this period" (M3), grouped by kind.
function periodHtml(j, inv, packet, editable, isCloseout) {
  const recs = periodRecords(j, inv);
  const files = filesById();
  const groups = {};
  for (const r of [...recs].reverse()) (groups[groupOf(unesc(r.kind))] ||= []).push(r);
  const order = [...GROUPS.map(g => g[0]), "Other"].filter(g => groups[g]);
  return `<div class="card period-records">
    <h2>${isCloseout ? "From the job records" : "From the job records this period"}</h2>
    ${order.length ? order.map(g => `<h3>${g}</h3>${groups[g].map(r => periodRowHtml(j, r, packet, inv, editable, files)).join("")}`).join("")
      : `<p class="sub">Nothing added this period.</p>`}
  </div>`;
}

// The email a pay app goes with, as it will read.
export function emailTextHtml(inv) {
  const preview = inv.email_preview;
  return preview ? `<div class="send-email-text"><h3>The email</h3><p class="email-body">${preview.body.replace("[Your name]", (me && (me.name || me.email)) || "[Your name]")}</p></div>` : "";
}

// The paperwork part of a pay app's Review & send (M4, M5, M14): the client's rules, every file
// the email carries with Leave out and Put back, records to add, and the waiver check.
export function beforeYouSendHtml(j, inv, byEmail = true) {
  const records = Object.fromEntries((j.records || []).map(r => [r.id, r]));
  const files = filesById();
  const excluded = new Set(inv.excluded_file_ids || []);
  const extra = inv.extra_record_ids || [];
  const going = [];
  for (const item of inv.packet || j.packet || []) for (const a of item.attachments || []) {
    const rec = records[a.record_id];
    const fids = rec ? rec.file_ids || [] : [];
    for (const fid of fids) if (!going.some(g => g.fid === fid)) going.push({ fid, rec, item: item.label });
  }
  for (const rid of extra) {
    const rec = records[rid];
    const fids = rec ? rec.file_ids || [] : [];
    for (const fid of fids) if (!going.some(g => g.fid === fid)) going.push({ fid, rec, extra: true });
  }
  const editable = DRAFT.includes(inv.status) && !j.closed;
  const addable = (j.records || []).filter(r => (r.file_ids || []).length && !going.some(g => g.rec && g.rec.id === r.id));
  const fileRow = (g) => {
    const f = files[g.fid];
    const name = f ? fileLink(g.fid, f.name) : g.rec.label;
    const out = excluded.has(g.fid);
    const why = g.extra ? termText("added to this pay app") : `for ${g.item}`;
    const btn = !editable ? "" : g.extra && !out
      ? `<button class="btn small secondary" data-action="payapp-attach" data-id="${j.id}" data-inv="${inv.id}" data-op="remove_record" data-target="${g.rec.id}">Take off</button>`
      : `<button class="btn small secondary" data-action="payapp-attach" data-id="${j.id}" data-inv="${inv.id}" data-op="${out ? "include_file" : "exclude_file"}" data-target="${g.fid}">${out ? "Put back" : "Leave out"}</button>`;
    return `<li class="${out ? "left-out" : ""}"><span>${name} <span class="sub">${why}${out ? " · left out" : ""}</span></span> ${btn}</li>`;
  };
  const stages = inv.waiver_stages || {};
  const unconditional = unconditionalAttached(j, inv);
  const packet = inv.packet || j.packet || [];
  const overrides = packet.filter(p => p.present && p.override);
  const warned = packet.filter(p => flaggedProblems(p).length);
  const confirmed = packet.filter(p => p.present && p.confirmed_by);
  const skippedItems = packet.filter(p => !p.required && p.skipped_by);
  return `<div class="send-attachments">
      <h3>${byEmail ? "The email carries" : "What goes with it"}</h3>
      <ul class="plain-list attach-list">
        <li><a href="/api/jobs/${j.id}/payapp/${inv.id}.pdf" target="_blank" rel="noopener">${termText("Pay app PDF")}</a>${inv.sov_sheet && inv.sov_sheet.length ? " with continuation sheet" : ""} and the supporting documents checklist</li>
        ${going.map(fileRow).join("")}
      </ul>
      ${editable && addable.length ? `<div class="form-inline"><select id="payapp-add-${inv.id}" aria-label="Add from the job records"><option value="">Add from the job records…</option>${addable.map(r => `<option value="${r.id}">${r.label}</option>`).join("")}</select>
        <button class="btn small secondary" data-action="payapp-add" data-id="${j.id}" data-inv="${inv.id}">Add</button></div>` : ""}
      ${stages.conditional && stages.conditional.status ? `<div class="money-row"><span class="label">Conditional waiver</span><span>${waiverStageText(stages.conditional)}</span></div>` : ""}
    </div>
    ${overrides.length ? `<div class="send-overrides"><h3>Overrides</h3><ul class="plain-list">${overrides.map(p => `<li><strong>${p.label}</strong>: ${overrideText(p)}</li>`).join("")}</ul></div>` : ""}
    ${skippedItems.length ? `<div class="send-skipped"><h3>Not needed</h3><ul class="plain-list">${skippedItems.map(p => `<li><strong>${p.label}</strong>: ${skippedHtml(p, false)}</li>`).join("")}</ul></div>` : ""}
    ${confirmed.length ? `<div class="send-confirmed"><h3>Confirmations</h3><ul class="plain-list">${confirmed.map(p => `<li><strong>${p.label}</strong>: ${confirmedText(p)}</li>`).join("")}</ul></div>` : ""}
    ${warned.length ? `<div class="send-warnings doc-warning"><h3>Warnings</h3><ul class="plain-list">${warned.map(p => `<li><strong>${p.label}</strong>: ${flaggedProblems(p).join(" ")}${p.present && p.confirmed_by ? ` Confirmed by ${p.confirmed_by}.` : ""}</li>`).join("")}</ul></div>` : ""}
    ${byEmail ? emailTextHtml(inv) : ""}
    ${unconditional.length ? `<div class="unconditional-warning" role="alert">
      <p class="blocker">An unconditional waiver is attached: ${unconditional.map(r => r.label).join(", ")}. It gives up your lien rights before you are paid. Take it off, or send anyway with the reason.</p>
      <ul class="plain-list attach-list">${unconditional.map(r => {
        const named = (r.file_names || []).length && !r.file_names.includes(r.label) ? ` (${r.file_names.join(", ")})` : "";
        const off = !editable || !r.record_id ? "" : r.extra
          ? `<button class="btn small secondary" data-action="payapp-attach" data-id="${j.id}" data-inv="${inv.id}" data-op="remove_record" data-target="${r.record_id}">Take off</button>`
          : (r.file_ids || []).map(fid => `<button class="btn small secondary" data-action="payapp-attach" data-id="${j.id}" data-inv="${inv.id}" data-op="exclude_file" data-target="${fid}">Leave out</button>`).join(" ");
        return `<li><span><strong>${r.label}</strong>${named}: ${r.why || "unconditional"}</span> ${off}</li>`;
      }).join("")}</ul>
      ${may("send") && perms().owner ? `<div class="form-inline" data-form-key="override-${inv.id}"><input id="override-reason-${inv.id}" data-field="reason" value="${typedReason(`override-${inv.id}`)}" class="grow" aria-label="Why it goes with this pay app" placeholder="Why it goes with this pay app">
        <button class="btn small danger" data-action="send-override" data-id="${j.id}" data-inv="${inv.id}" data-reviewed="${(inv.email_preview || {}).stamp || ""}">${byEmail ? "Send anyway" : "Email it anyway"}</button></div>` : `<p class="sub">Only an owner can send it this way${(me && me.owner_names || []).length ? `. Ask ${me.owner_names.join(" or ")}, or take the file off` : ""}.</p>`}
    </div>` : ""}
    ${waiverQuestionHtml(j, inv.waiver_questions)}
    <div class="client-needs-box">${clientNeedsHtml(j, "h3")}</div>`;
}

// How an item that is in got there: the override (Decision 5) or who checked it, and any warning
// they looked past (Decision 6). Also on Review & send.
export function overrideText(p) {
  const o = p.override;
  return o ? `Overridden by ${o.by} on ${fmtDate(o.at)}: ${o.reason}` : "";
}

// Who checked it: a person's confirm, a photo or scan the check couldn't read, which is in once it
// is added (round 1, item 3), or on a waiver item, who said which waiver it is.
export function confirmedText(p) {
  if (!p.confirmed_by) return "";
  if (p.looked_as) return `Said by ${p.confirmed_by} on ${fmtDate(p.confirmed_at)}: the ${p.looked_as} waiver`;
  if (byApp(p.confirmed_by)) return `Suggested from the job records on ${fmtDate(p.confirmed_at)}`;
  if (p.unread) return `${p.unread === "photo" ? "Photo added" : "Added"} by ${p.confirmed_by} on ${fmtDate(p.confirmed_at)}${p.unread === "photo" ? "" : " · it couldn't be read"}`;
  return `Confirmed by ${p.confirmed_by} on ${fmtDate(p.confirmed_at)}`;
}

// Not needed, and on what: who and when once that was kept, with the reason (accept. 10).
function skippedHtml(p, isCloseout, j = null) {
  const where = p.skipped_scope === "pay_app" ? "on this pay app" : p.skipped_scope === "job" || isCloseout ? "on this job" : "for this client";
  const given = /^Not needed (for|on) this \w+$/.test(unesc(p.skipped_reason)) ? "" : p.skipped_reason;
  if (!p.skipped_by) return `<div class="sub">Not needed ${where}${given ? ": " + given : ""}</div>`;
  const back = j && p.skipped_scope === "job" && !isCloseout ? ` <button class="btn small secondary" data-action="waiver-needed" data-id="${j.id}">Needed after all</button>` : "";
  return `<div class="override-note">Not needed ${where}. Marked by ${p.skipped_by} on ${fmtDate(p.skipped_at)}: ${given || "no reason given"}${back}</div>`;
}

// What the document check found that a person answers: a mismatch (status flagged). A photo or a
// scan it couldn't read has nothing to answer.
function flaggedProblems(p) {
  const c = p.check || {};
  return c.status === "flagged" ? c.problems || [] : [];
}

function problemsHtml(p) {
  return flaggedProblems(p).map(t => `<li>${t}</li>`).join("");
}

// A file attached and not cleared yet: a suggestion to check, or the document check's warning with
// the way to say it is right anyway. Never a hard block (Decision 6).
let lookAgain = null;   // why Confirm was refused: a newer file took over while the page was open
onSessionEnd(() => { lookAgain = null; });

// "Which waiver is this?" on a waiver item (the Nov 6 redesign): one tap answers it, the app's
// guess filled in, and what the file reads as said beside it when that is the other one. With no
// reading the app says it couldn't tell and picks nothing: the tap is a choice of one of two buttons.
function whichWaiverHtml(j, p, editable, isCloseout = false) {
  const q = p.waiver_question || {};
  const needs = unesc(p.waiver_kind || "").startsWith("unconditional") ? "unconditional" : "conditional";
  const guess = unesc(q.guess || "");
  const reads = unesc(q.reads_as || "");
  const warn = reads && reads !== needs ? `<p class="blocker">This reads as ${reads}.</p>` : "";
  const problems = flaggedProblems(p).filter(t => !/^This reads as /.test(unesc(t)));
  const buttons = !editable ? "" : !mayAnswer(isCloseout) ? `<p class="sub">Someone who can send pay apps says which waiver this is.</p>` : `<span class="form-inline answer-row">${["conditional", "unconditional"].map(k => `<button class="btn small${k === guess ? "" : " secondary"}" data-action="packet-confirm" data-id="${j.id}" data-item="${p.id}" data-answer="${k}"${problems.length ? ` data-looked="1"` : ""}${k === guess ? ` aria-current="true"` : ""}>${k === "conditional" ? "Conditional" : "Unconditional"}</button>`).join("")}</span>`;
  return `<div class="which-waiver"><p><strong>Which waiver is this?</strong></p>${warn}${guess ? "" : couldntTell(q.both)}
    ${problems.length ? `<div class="doc-warning" role="alert"><ul class="plain-list">${problems.map(t => `<li>${t}</li>`).join("")}</ul></div>` : ""}${buttons}</div>`;
}

function confirmHtml(j, p, editable, isCloseout = false) {
  const waiting = !p.name_only && (p.attachments || []).some(a => a.unconfirmed);
  if (p.present || !waiting) return "";
  const again = lookAgain && lookAgain.item === p.id ? `<p class="form-error review-again" role="alert">${esc(lookAgain.text)}</p>` : "";
  if (unesc(p.waiver_kind || "")) return again + whichWaiverHtml(j, p, editable, isCloseout);
  const flagged = flaggedProblems(p).length > 0;
  const button = !editable ? "" : flagged
    ? `<button class="btn small" data-action="packet-confirm" data-id="${j.id}" data-item="${p.id}" data-looked="1">I opened it and it's right</button>`
    : `<button class="btn small" data-action="packet-confirm" data-id="${j.id}" data-item="${p.id}">I checked this file</button>`;
  return `${again}${flagged ? `<div class="doc-warning" role="alert"><p>Open the document and confirm it is right.</p><ul class="plain-list">${problemsHtml(p)}</ul></div>` : `<p class="sub">Open it and confirm it belongs here.</p>`}${button}`;
}

// The items of a pay app, the job or closeout: each file, who checked it, and the ways to fill it.
function packetItemsHtml(j, inv, packet, isCloseout, pick = null) {
  // What went with a pay app stays as it was sent: these are for a draft's paperwork, the job's and closeout's.
  const editable = !j.closed && !(inv && !DRAFT.includes(inv.status));
  const records = Object.fromEntries((j.records || []).map(r => [r.id, r]));
  const files = filesById();
  if (!packet.length) return `<p class="sub">${termText("This pay app needs no supporting documents.")}</p>`;
  return `${packet.filter(p => !pick || pick(p)).map(p => {
    const skipped = !p.required && p.skipped_reason;
    const waiver = unesc(p.waiver_kind || "");
    const made = p.present_reason === "Produced by Duracash";
    const hasWaiting = !p.name_only && (p.attachments || []).some(a => a.unconfirmed);
    // A check answered at Review & send isn't missing: checked is a tick, not needed a dash (Nov 27 hunt:
    // a sent pay app showed "✗ Daily tickets" over "Checked: Dana Whitfield").
    const answered = !p.present && !skipped && isSoft(p) && p.soft_check ? (p.soft_check.answer === "not_needed" ? "not_needed" : "checked") : "";
    const mark = p.present || answered === "checked" ? "✓" : skipped || answered ? "–" : "✗";
    const said = p.present ? "in" : skipped ? "not needed" : answered === "checked" ? "checked" : answered ? "not needed this time" : "missing";
    return `
    <div class="list-item packet-item ${p.present || skipped || answered ? "present" : "absent"}" id="packet-item-${p.id}" tabindex="-1">
      <div><span class="mark" aria-hidden="true">${mark}</span> <strong>${p.label}</strong> <span class="visually-hidden">${said}</span>
        ${gatePill(p, isCloseout)}
        ${!p.present && !skipped && !hasWaiting && !isSoft(p) ? `<span class="field-error">${p.blocker}</span>` : ""}
        ${!p.present && !skipped && isSoft(p) ? `<div class="sub">${p.soft_check ? softAnswerText(p) : "A check: asked at Review &amp; send, and the pay app can go without it."}</div>` : ""}
        ${(p.covers || []).length ? `<div class="sub">For ${p.covers.join(", ")}</div>` : ""}
        ${skipped ? skippedHtml(p, isCloseout, editable ? j : null) : ""}
        ${p.present && made ? `<div class="sub">Produced by Duracash with the pay app</div>` : ""}
        ${p.present && p.override ? `<div class="override-note">${overrideText(p)}</div>` : ""}
        ${p.present && !p.override && (p.present_reason || p.marked_in_hand) && !made ? `<div class="sub">Marked as in hand${p.present_reason ? `: ${p.present_reason}` : ""}</div>` : ""}
        ${p.present && !p.present_reason && !(p.attachments || []).length ? `<div class="sub">Marked as in hand.</div>` : ""}
        ${p.files_left_out && !p.present ? `<div class="sub">Its files are left out of the email.</div>` : ""}
        ${(p.attachments || []).map(a => attachmentRow(a, records, files, p.name_only)).join("")}
        ${p.present && p.confirmed_by ? `<div class="override-note">${confirmedText(p)}</div>` : ""}
        ${p.present && problemsHtml(p) ? `<div class="doc-warning"><p>${p.confirmed_by} ${p.looked_as ? "said which waiver it is" : "opened it and confirmed it"} after this warning:</p><ul class="plain-list">${problemsHtml(p)}</ul></div>` : ""}
        ${confirmHtml(j, p, editable, isCloseout)}
        ${(p.present && !made || hasWaiting || p.name_only) && editable ? `<button class="btn small secondary" data-action="packet-detach" data-id="${j.id}" data-item="${p.id}">Remove</button>` : ""}
      </div>
      ${!p.present && !skipped && editable ? `${hasWaiting ? "" : `<div class="form-inline packet-add">
        <button class="btn small" data-action="pick-files" data-job="${j.id}" data-attach="${p.id}" data-kind="${recordKindFor(p)}"${waiver ? ` data-waiver-kind="${waiver}"` : ""} data-capture="1">Take a photo</button>
        <button class="btn small secondary" data-action="pick-files" data-job="${j.id}" data-attach="${p.id}" data-kind="${recordKindFor(p)}"${waiver ? ` data-waiver-kind="${waiver}"` : ""}>Choose file</button>
      </div>`}
      ${!isSoft(p) && !isCloseout && !may("send") ? `<p class="sub">Required on this job: someone who can send pay apps can let it go without it.</p>` : ""}
      <div class="form-inline">
        <button class="btn small secondary" data-action="toggle-form" data-form="resolve-${p.id}" aria-expanded="${!!formOpen["resolve-" + p.id]}">I have this…</button>
        ${waiver.startsWith("conditional") && !isCloseout
          ? `<button class="btn small secondary" data-action="toggle-form" data-form="skip-${p.id}" aria-expanded="${!!formOpen["skip-" + p.id]}">Not needed…</button>`
          : `<button class="btn small secondary" data-action="packet-skip" data-id="${j.id}" data-item="${p.id}">${isCloseout ? "Not needed on this job" : can("company") ? "Not needed for this client" : "Not needed on this pay app"}</button>`}
      </div>
      ${formOpen["skip-" + p.id] ? `<div class="form-inline" data-form-key="skip-${p.id}"><input id="skip-reason-${p.id}" data-field="reason" value="${typedReason(`skip-${p.id}`)}" placeholder="Why (optional)" aria-label="Why it isn't needed (optional)" class="grow">
        <button class="btn small" data-action="packet-skip" data-id="${j.id}" data-item="${p.id}">On this job</button>
        ${can("company") ? `<button class="btn small secondary" data-action="packet-skip" data-id="${j.id}" data-item="${p.id}" data-whole-client="1">For this whole client</button>` : ""}</div>` : ""}
      ${formOpen["resolve-" + p.id] ? `<div class="form-inline" data-form-key="resolve-${p.id}"><input id="resolve-reason-${p.id}" data-field="reason" value="${typedReason(`resolve-${p.id}`)}" placeholder="Why it can go without a checked file" aria-label="Why it can go without a checked file" class="grow"><button class="btn small" data-action="resolve" data-id="${j.id}" data-item="${p.id}">Save override</button>${j.waiver_georgia && waiver ? `<div class="form-grid waiver-said-grid">${waiverSaidFields(`resolve-${p.id}`, lastSaid(inv || (isCloseout ? j : null)), { kind: p.waiver_kind })}</div>` : ""}</div>` : ""}` : ""}
      ${waiver && !skipped ? `<details class="waiver-details"><summary>What the signed waiver must show</summary>${waiverChecklistHtml(j, waiver, inv)}${waiverFormHtml(j, waiver, inv ? inv.id : isCloseout ? "retainage" : "", filledFormOffered(inv))}</details>` : ""}
    </div>`;
  }).join("")}`;
}

// What a draft still needs: required, not in, not marked not needed, and a hard stop. It sits in
// Review & send above Approve & send while there is any (round 1, item 4). A soft one is asked
// about there instead (Nov 26, softChecksHtml).
export function isMissing(p) {
  return p.required && !p.present && !p.skipped_reason && !isSoft(p);
}

// Hard and soft gates (Stephen, Nov 26): the job sets each document Required (hard stop) or Check (soft).
export function isSoft(p) { return unesc(p.gate || "") === "soft"; }
function gatePill(p, isCloseout) {
  if (isCloseout || !p.gate || !p.required) return "";
  return isSoft(p) ? `<span class="pill gate-soft">Check</span>` : `<span class="pill gate-hard">Required</span>`;
}
export function softAnswerText(p) {
  const c = p.soft_check || {};
  const stored = /stored materials/i.test(unesc(p.soft_question || "")) && !(p.covers || []).length;
  const said = stored ? (c.answer === "not_needed" ? "No stored materials this period" : "Stored materials are on this pay app")
    : c.answer === "not_needed" ? "Not needed this time" : "Checked";
  return `${said}: ${c.by || ""}, ${fmtDate(c.at)}${c.note ? ` (${c.note})` : ""}`;
}

// The soft items of a draft that aren't in: whoever sends says each was checked or isn't needed
// this time, and the pay app can go. Stored materials ask whether any came in to bill.
export function softChecksHtml(j, inv) {
  const packet = inv.packet || [];
  const soft = packet.filter(p => p.required && !p.present && !p.skipped_reason && isSoft(p));
  if (!soft.length) return "";
  // Stored materials with none billed yet ask whether any came in: Yes opens their boxes on the
  // Progress pay app page (Nov 27). Once billed, the item asks about each line's backup instead.
  const stored = (p) => /stored materials/i.test(unesc(p.soft_question || "")) && !(p.covers || []).length;
  return `<div class="send-soft" id="soft-checks">
      <h3>Check before it goes (${soft.length})</h3>
      ${soft.map(p => `<div class="list-item soft-check" data-item="${p.id}">
        <p>${p.soft_question || p.label}</p>
        ${p.soft_check ? `<p class="sub">${softAnswerText(p)} <button class="linkish" data-action="packet-soft-check" data-id="${j.id}" data-item="${p.id}" data-answer="">Change</button></p>`
          : `<div class="form-inline">
          ${stored(p) ? `<button class="btn small secondary" data-action="stored-enter" data-id="${j.id}">Yes, enter them</button>`
            : `<button class="btn small secondary" data-action="packet-soft-check" data-id="${j.id}" data-item="${p.id}" data-answer="checked">Checked</button>`}
          <button class="btn small secondary" data-action="packet-soft-check" data-id="${j.id}" data-item="${p.id}" data-answer="not_needed">${stored(p) ? "None this period" : "Not needed this time"}</button>
        </div>`}
      </div>`).join("")}
    </div>`;
}
export function softWaiting(inv) {
  return (inv.packet || []).some(p => p.required && !p.present && !p.skipped_reason && isSoft(p) && !p.soft_check);
}

export function missingDocsHtml(j, inv) {
  const packet = inv.packet || j.packet || [];
  const missing = packet.filter(isMissing);
  if (!missing.length) return "";
  return `<div class="send-missing" id="supporting-documents">
      <h3>Missing (${missing.length})</h3>
      ${packetItemsHtml(j, inv, packet, false, isMissing)}
    </div>`;
}

// A pay app's supporting documents, on its own page (Decision 9: they are part of the pay app).
// A draft's missing ones are in Review & send (missingDocsHtml); the rest are here.
export function supportingDocsHtml(j, inv) {
  const packet = inv.packet || j.packet || [];
  const editable = !j.closed && DRAFT.includes(inv.status);
  const split = DRAFT.includes(inv.status) && packet.some(isMissing);
  const rest = split ? packet.filter(p => !isMissing(p)) : packet;
  return `${rest.length || !split ? `<div class="card" id="${split ? "supporting-documents-in" : "supporting-documents"}">
      <h2>Supporting documents</h2>
      ${packetItemsHtml(j, inv, packet, false, split ? (p => !isMissing(p)) : null)}
    </div>` : ""}
    ${editable ? periodHtml(j, inv, packet, true, false) : ""}`;
}

// Where a button for a pay app's documents lands: the pay app. Closeout, and an older job with no
// pay app yet, have no pay app to land on. item: the one document to land on, and focus.
function landOn(item) {
  if (typeof requestAnimationFrame !== "function") return;
  requestAnimationFrame(() => {
    const row = item && document.getElementById(`packet-item-${item}`);
    if (row) { row.scrollIntoView({ block: "center" }); row.focus({ preventScroll: true }); }
    else document.getElementById("supporting-documents")?.scrollIntoView({ block: "start" });
  });
}

export function openSupportingDocs(jobId, invId, item = "") {
  const j = ((state && state.jobs) || []).find(x => x.id === jobId);
  const invs = (j && j.invoices) || [];
  const inv = invId && invId !== "closeout" ? invId : !invId ? ([...invs].reverse().find(i => DRAFT.includes(i.status)) || invs[invs.length - 1] || {}).id : null;
  if (!inv) {
    nav("packet-detail", jobId, invId || null);
    if (item) landOn(item);
    return null;
  }
  nav("payapp-detail", jobId, inv);
  landOn(item);
  return null;
}

// This module's pages, by the name their address opens (routes.js).
export const views = {
  packetDetail() {
    const j = state.jobs.find(x => x.id === currentJobId);
    if (!j) return backButton("payapps", termText("Pay apps")) + emptyState("Supporting documents not found", "The job may have been deleted.", `<button class="btn" data-action="nav" data-view="payapps">${termText("Go to Pay apps")}</button>`);
    const isCloseout = currentDetailId === "closeout";
    const inv = isCloseout ? null : (j.invoices.find(i => i.id === currentDetailId) || [...j.invoices].reverse().find(i => i.packet) || j.invoices[j.invoices.length - 1]);
    const packet = isCloseout ? (j.closeout_packet || []) : ((inv && inv.packet) || j.packet || []);
    if (!inv && !packet.length) return backButton("job", j.name, j.id) + emptyState(isCloseout ? "No closeout documents yet" : "No supporting documents yet", "", `<button class="btn" data-action="open-job" data-id="${j.id}">Back to ${j.name}</button>`);
    const missing = packet.filter(p => p.required && !p.present).length;
    // Unsigned change orders on the bill block the same send; say so here with a way to them (R3-05).
    const cosBlocking = !isCloseout && isBlocked(j) ? coBlockers(j) : [];
    // What went with a pay app stays as it was sent: Remove is for a draft's paperwork, the job's and closeout's.
    const canRemove = !j.closed && !(inv && !DRAFT.includes(inv.status));
    return `
      ${backButton("job", j.name, j.id)}
      <h1>${isCloseout ? "Closeout documents" : (inv ? "Supporting documents for " + inv.number : "Supporting documents")}</h1>
      <p class="sub">${j.name}${inv ? " · " + money(inv.amount_cents) + " · " + (INVOICE_WORDS[inv.status] || words(inv.status)) : ""}${isCloseout && j.money.retainage_open_cents > 0 ? " · needed before you ask for the money held back" : ""} · ${missing ? `<span class="blocker">${missing} missing</span>` : "complete"}</p>
      <div class="card">${clientNeedsHtml(j)}</div>
      <div class="card">
        <h2>Required items</h2>
        ${packetItemsHtml(j, inv, packet, isCloseout)}
      </div>
      ${isCloseout ? waiverQuestionHtml(j, j.closeout_waiver_questions, true) + waiverSignedCardHtml(j, null) : ""}
      ${periodHtml(j, inv, packet, canRemove, isCloseout)}
      ${!isCloseout && cosBlocking.length ? `<div class="card also-blocking" role="note">
        <h2>Also blocking send</h2>
        ${cosBlocking.map(b => `<div class="list-item">${b.text} <a href="${pathFor("co-detail", j.id, b.co_id)}" data-action="open-co" data-job="${j.id}" data-co="${b.co_id}">Open CO ${b.number}</a></div>`).join("")}
      </div>` : ""}
    `;
  },
  "packet-detail": function() { return views.packetDetail(); },
};

// What this module's buttons do: ACTIONS[name](el, el.dataset.id, event), merged in views/index.js.
export const actions = {
  "resolve": async (el, id) => {
    const box = document.getElementById(`resolve-reason-${el.dataset.item}`);
    const reason = (box?.value || "").trim();   // a blank one is refused under the button
    const key = `resolve-${el.dataset.item}`;   // on a Georgia lien waiver, was one signed goes with it
    await post(`/api/jobs/${id}/resolve/${el.dataset.item}`, { reason, ...waiverSaidBody(formValues(key)) }, { formKey: key, close: key });
  },
  // A flagged document's confirm is its own step, and says what didn't match (Decision 6).
  // What was on the screen goes with it: a newer file that took over asks for its own look (redrawn here).
  "packet-confirm": async (el, id) => {
    const j = state.jobs.find(x => x.id === id);
    const all = j ? [...j.invoices.flatMap(i => i.packet || []), ...(j.packet || []), ...(j.closeout_packet || [])] : [];
    const p = all.find(x => x.id === el.dataset.item);
    const shown = ((p && p.attachments) || []).filter(a => a.unconfirmed).map(a => unesc(a.record_id || ""));
    const item = el.dataset.item;
    lookAgain = null;
    // Another file took over: its look comes first, and the page says why it changed.
    const changed = async (r) => {
      if (!(r && r.data && r.data.review_changed)) return false;
      lookAgain = { item, text: String(r.data.error || "Look at it again, then confirm.") };
      await load();
      render();
      return true;
    };
    const answer = el.dataset.answer ? { answer: el.dataset.answer } : {};
    const confirm = async (body) => {
      const r = await post(`/api/jobs/${id}/packet-confirm/${item}`, { ...body, ...answer, shown });
      await changed(r);
      return r;
    };
    // Every problem at once, as Confirm would find them: the tap is the look (round 1, item 3). A
    // mismatch the page wasn't showing is shown first, for its own tap; a photo or a scan the check
    // couldn't read has nothing to answer.
    const onScreen = new Set(((p && p.check && p.check.status === "flagged" && p.check.problems) || []).map(unesc));
    const read = await post(`/api/jobs/${id}/packet-recheck/${item}`, { shown }, { quiet: true });
    if (!read || await changed(read) || !read.ok) return read;
    const problems = (read.data.check_problems || []).map(unesc);
    if (read.data.check_status === "flagged" && !read.mine) { toast(notSaved(nameOf(`/api/jobs/${id}/packet-confirm/${item}`).what, ["Look at what didn't match first."], "confirmed")); return null; }
    if (read.data.check_status === "flagged" && !(el.dataset.looked && problems.every(t => onScreen.has(t)))) {
      lookAgain = { item, text: "Look at what didn't match, then confirm." };
      await load();
      render();
      return null;
    }
    return confirm(problems.length ? { looked: true } : {});
  },
  "goto-packet": (el, id) => openSupportingDocs(id),
  "open-packet": (el) => openSupportingDocs(el.dataset.job, el.dataset.inv, el.dataset.item),
  "packet-detach": (el, id) => post(`/api/jobs/${id}/detach/${el.dataset.item}`),
  "waiver-needed": (el, id) => post(`/api/jobs/${id}/waiver-needed`),
  "packet-soft-check": (el, id) => post(`/api/jobs/${id}/packet-soft-check/${el.dataset.item}`, { answer: el.dataset.answer || "" }, { quiet: true }),
  "packet-skip": async (el, id) => {
    const reason = (document.getElementById(`skip-reason-${el.dataset.item}`)?.value || "").trim();
    await post(`/api/jobs/${id}/packet-skip/${el.dataset.item}`, { reason, ...(el.dataset.wholeClient ? { whole_client: true } : {}) }, { formKey: `skip-${el.dataset.item}` });
  },
  // A record of the period put on a missing item, or sent with the pay app as it is (M3, M4).
  "attach-from-period": async (el, id) => {
    const pick = document.getElementById(`period-attach-${el.dataset.rec}`);
    const to = pick ? pick.value : "";
    if (!to) { toast("Choose where it goes first."); pick?.focus(); return; }
    if (to === "extra") await post(`/api/jobs/${id}/payapp/${el.dataset.inv}/attachments`, { action: "add_record", record_id: el.dataset.rec });
    else await post(`/api/jobs/${id}/attach-record/${to}`, { record_id: el.dataset.rec });
  },
  "payapp-attach": (el, id) => {
    const op = el.dataset.op;
    const key = op.endsWith("_record") ? "record_id" : "file_id";
    return post(`/api/jobs/${id}/payapp/${el.dataset.inv}/attachments`, { action: op, [key]: el.dataset.target });
  },
  "payapp-add": async (el, id) => {
    const pick = document.getElementById(`payapp-add-${el.dataset.inv}`);
    if (!pick || !pick.value) { toast("Choose a record first."); pick?.focus(); return; }
    await post(`/api/jobs/${id}/payapp/${el.dataset.inv}/attachments`, { action: "add_record", record_id: pick.value });
  },
  "record-work": async (el, id) => {
    const v = document.getElementById(`record-work-${el.dataset.rec}`)?.value || "";
    const [what, ref] = v.split(":");
    await post(`/api/jobs/${id}/record-work/${el.dataset.rec}`, { co_id: what === "co" ? ref : "", sov_line_id: what === "line" ? ref : "" });
  },
  "waiver-type": async (el, id) => {
    const kind = document.getElementById(`waiver-type-${el.dataset.rec}`)?.value || "";
    if (!kind) { toast("Pick the waiver type first."); return; }
    await post(`/api/jobs/${id}/waiver-type/${el.dataset.rec}`, { kind });
  },
  "waiver-state": (el, id) => {
    pickedState[id] = document.getElementById(`waiver-state-${id}`)?.value || "";
    render();
  },
  // Is this a lien waiver? One tap answers it for the files on the screen.
  "waiver-answer": (el, id) => post(`/api/jobs/${id}/waiver-answer/${el.dataset.rec}`, { answer: el.dataset.answer, shown: (el.dataset.files || "").split(" ").filter(Boolean) }),
  // Approve & send with an unconditional waiver attached (M14): an owner, with the reason.
  "send-override": async (el, id) => {
    const box = document.getElementById(`override-reason-${el.dataset.inv}`);
    const reason = (box?.value || "").trim();
    if (!reason) { toast("Enter why it goes with this pay app."); box?.focus(); return; }
    if (!(await askConfirm("Send it with the unconditional waiver? It gives up your lien rights before you are paid.", "Send anyway", true))) return;
    await post(`/api/jobs/${id}/send`, { unconditional_override: reason, reviewed: el.dataset.reviewed || "" }, { formKey: `override-${el.dataset.inv}` });
  },
};
