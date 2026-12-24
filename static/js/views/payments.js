// Money, Payments: payments received. The QuickBooks import (CSV or the connection) and the
// QuickBooks card are drawn here for Import (data.js); the card is also on Settings, Company.
import { esc, unesc, escDeep, money, fmtDate, words } from "../format.js";
import { pathFor } from "../routes.js";
import { readJson, setNetBanner, postJson } from "../net.js";
import { askConfirm } from "../dom.js";
import { field, draftValue, clearForm } from "../forms.js";
import { state, me, currentView, onSessionEnd } from "../state.js";
import { render, toast, emptyState, nav, setState, can, perms } from "../app-core.js";
import { canRecord, needsPick, splitTooMuch, whyText, picksFrom, afterRecord, refreshOwed } from "../payimport.js";
import { qboCsvLink } from "./money.js";
import { openJobs, payAppStarts } from "../jobs.js";
import { acceptingImportHtml } from "./promptpay.js";
import { termText } from "../terms.js";
import { takeOffButton, takeOffConfirm, takenOffLineHtml } from "./takeoff.js";

export let paymentImport = null;  // {rows, warnings} proposed from a QuickBooks CSV or the QuickBooks connection
export let qboStatus = null;      // /api/qbo/status: configured, connected, environment (escaped)
let qboReconcile = null;   // /api/qbo/reconcile: {rows, invoices}
let qboItems = null;       // /api/qbo/items: {items, mapping} (escaped), while the items are being chosen
let qboCustomers = null;   // /api/qbo/customers: {customers, suggest} (escaped), while clients are being linked
let qboSynced = null;      // the last Sync now: {recorded, problems, checked} (escaped)
const RECON_WORDS = { missing: "Not in QuickBooks", amount: "Amount differs", paid_in_qbo: "Paid in QuickBooks", open_in_qbo: "Open in QuickBooks", withdrawn_open: "Withdrawn here, open in QuickBooks" };

// Signed out: the QuickBooks connection and the payments being imported are that company's.
onSessionEnd(() => { paymentImport = null; qboStatus = null; qboReconcile = null; qboItems = null; qboCustomers = null; qboSynced = null; });

export async function loadQboStatus() {
  qboStatus = { loading: true };
  const asked = me;
  try {
    const res = await fetch("/api/qbo/status");
    const data = res.ok ? await readJson(res) : null;
    if (me !== asked) return;   // signed out while this was asked: the last company's connection
    if (!data) { qboStatus = null; return; }
    qboStatus = escDeep(data);
  } catch (_) { if (me === asked) qboStatus = null; setNetBanner(true); return; }
  if (["import", "company", "payapp-detail"].includes(currentView)) render();
}

// A payments export chosen on Payments: a CSV is read here, an Excel file on the server (R5-04).
const MAX_PAYMENTS_XLSX = 700 * 1024;   // base64 of it has to fit in a 1 MB request
async function readPaymentsFile(file) {
  const xlsx = /\.xlsx$/i.test(file.name);
  if (xlsx && file.size > MAX_PAYMENTS_XLSX) { toast("That Excel file is too large. In QuickBooks, export the report to CSV instead."); return; }
  let body;
  if (xlsx) {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let bin = "";
    for (let k = 0; k < bytes.length; k += 0x8000) bin += String.fromCharCode(...bytes.subarray(k, k + 0x8000));
    body = { xlsx: btoa(bin) };
  } else {
    body = { csv: await file.text() };
  }
  const r = await postJson("/api/import/payments-csv", body);
  if (!r.ok) { toast(r.data.error || "Couldn't read it."); return; }
  paymentImport = escDeep(r.data); render();
}

// The Payments import's tick box: on for a match, off until a pay app is picked (R5-03).
function qboTick(row, n) {
  const label = `Record ${row.ref || "this payment"}`;
  if (canRecord(row)) return `<input type="checkbox" data-qbo-row="${n}"${row.ticked === false ? "" : " checked"} aria-label="${label}">`;
  return needsPick(row) ? `<input type="checkbox" data-qbo-row="${n}" disabled aria-label="${label}">` : "";
}

// The Payments import's pay-app cell: the matched pay app, a select of open pay apps for a row
// that needs one, or "Record $owed to PA-X" for a payment larger than its pay app (R5-03).
function qboPayAppCell(row, n) {
  const pill = row.status === "not recorded" ? `<span class="pill red">Not recorded</span>` : `<span class="pill">${words(row.status)}</span>`;
  if (needsPick(row)) {
    return `${pill}<select class="qbo-pick" data-qbo-pick="${n}" aria-label="Pay app for ${row.ref || "this payment"}">
      <option value="">Pick a pay app…</option>
      ${row.candidates.map((c, k) => `<option value="${k}"${row.picked === String(k) ? " selected" : ""}>${c.number} · ${c.job} · ${money(c.owed_cents)} owed</option>`).join("")}
    </select>`;
  }
  if (row.status === "too much" && row.split && row.split.owed_cents > 0) {
    return `${pill}<button class="btn small secondary" data-action="qbo-split" data-row="${n}">Record ${money(row.split.owed_cents)} to ${row.split.number}</button>`;
  }
  return row.number ? `${row.number} · ${row.job}` : pill;
}

// The QuickBooks card, on Import and on Settings > Company (R4-11): connect, Sync now, the items
// pay apps go in on and the clients' QuickBooks customers (Nov 27).
export function qboCardHtml(onImport) {
  const q = qboStatus;
  const owner = can("company");   // connect and disconnect need Edit company details and connections
  return !q || q.loading ? "" : `<div class="card"><h2>Connect QuickBooks</h2>${
      !q.configured ? `<p class="sub">The QuickBooks connection isn't available yet. Use the CSV import ${onImport ? "below" : "on Import"}.</p>`
      : !q.connected ? (owner
        ? `<p class="sub">Send pay apps to QuickBooks as invoices, and bring back the payments recorded there.</p><button class="btn" data-action="qbo-connect">Connect QuickBooks</button>`
        : `<p class="sub">An owner of this company can connect QuickBooks here.</p>`)
      : `<p class="sub"><span class="pill green">Connected</span> ${q.environment === "sandbox" ? "Sandbox company. " : ""}Since ${fmtDate(q.connected_at)}${q.connected_by ? ", by " + q.connected_by : ""}.</p>
        ${qboSettingsHtml()}
        <div class="form-inline">${can("record_payments") ? `<button class="btn" data-action="qbo-sync-now">Sync now</button>` : ""}<button class="btn secondary" data-action="qbo-sync">Read payments from QuickBooks</button>${can("financials") ? `<button class="btn secondary" data-action="qbo-reconcile">Check against QuickBooks</button>` : ""}${owner ? `<button class="btn secondary" data-action="qbo-disconnect">Disconnect</button>` : ""}</div>
        ${qboReconcile ? (qboReconcile.rows.length
          ? `<h3>Where Duracash and QuickBooks differ</h3>${qboReconcile.rows.map(r => `<div class="list-item"><span class="pill">${RECON_WORDS[r.kind] || words(r.kind)}</span> <a href="${pathFor("job", r.job_id)}" data-action="open-job" data-id="${r.job_id}">${r.job}</a>: ${r.detail}${r.kind === "missing" && r.invoice_id ? " " + qboCsvLink(r.job_id, r.invoice_id) : ""}</div>`).join("")}`
          : `<p class="sub">Duracash and QuickBooks agree on every sent pay app (${qboReconcile.invoices} QuickBooks invoices checked).</p>`) : ""}
        ${qboSynced ? qboSyncedHtml(qboSynced) : ""}`}
    </div>`;
}

// What Sync now did: payments recorded on pay apps sent to QuickBooks, and any it couldn't record.
function qboSyncedHtml(r) {
  const done = r.recorded.length
    ? `<p class="sub">Recorded from QuickBooks: ${r.recorded.map(x => `${x.number} ${money(x.amount_cents)}`).join(", ")}.</p>`
    : `<p class="sub">Nothing new from QuickBooks for the pay apps sent there.</p>`;
  // Keyed in here by hand and entered in QuickBooks too: said, so the unchanged balance isn't a surprise.
  const here = (r.already || []).length
    ? `<p class="sub">Already recorded here, so not recorded again: ${r.already.map(x => `${x.number} ${money(x.amount_cents)}${x.day ? ` on ${fmtDate(x.day)}` : ""}`).join(", ")}. If one is a second payment of the same amount, record it with Record a payment.</p>` : "";
  // Taken off here by a person: the sync leaves it off, and the way to put it back is named.
  const off = (r.taken_off || []).length
    ? `<p class="sub">Still in QuickBooks, and left off here because someone took it off: ${r.taken_off.map(x => `${x.number} ${money(x.amount_cents)} (${x.reference})`).join(", ")}. If it was right after all, use Record it again under <a href="/money/payments" data-action="payapps-payments">Payments</a>.</p>` : "";
  return done + here + off + r.problems.map(x => `<p class="form-error">${x.number}: ${x.error}</p>`).join("");
}

// The items pay apps go in on, and which QuickBooks customer each client is (qbo_sync.py). Only
// someone with both Edit company details and connections and See company financials changes them.
function qboSettingsHtml() {
  const m = (state.company && state.company.qbo) || {};
  const mayMap = can("company") && can("financials");
  const chosen = m.billing_item
    ? `Pay apps go in on <strong>${m.billing_item.name}</strong>${m.retainage_item ? `, retainage held on <strong>${m.retainage_item.name}</strong>` : ", with no retainage item chosen (a pay app holding retainage can't be sent)"}.`
    : "Choose the QuickBooks item pay apps go in on before sending one.";
  const items = qboItems ? `<div class="form-grid">
      <label>Billing item (income)<select id="qbo-billing-item">${qboItems.items.map(i => `<option value="${i.id}"${m.billing_item && m.billing_item.id === i.id ? " selected" : ""}>${i.name}${i.account ? " · " + i.account : ""}</option>`).join("")}</select></label>
      <label>Retainage item (Retainage Receivable)<select id="qbo-retainage-item"><option value="">None</option>${qboItems.items.map(i => `<option value="${i.id}"${m.retainage_item && m.retainage_item.id === i.id ? " selected" : ""}>${i.name}${i.account ? " · " + i.account : ""}</option>`).join("")}</select></label>
    </div><div class="form-inline"><button class="btn small" data-action="qbo-save-items">Save items</button><button class="btn small secondary" data-action="qbo-items-cancel">Cancel</button></div>` : "";
  const links = qboCustomers ? `<h3>Clients in QuickBooks</h3>${(state.payers || []).map(p => {
      const linked = p.qbo_customer_id || qboCustomers.suggest[p.id] || "";
      return `<div class="list-item"><label>${p.name} <select data-qbo-customer="${p.id}"><option value="">Not linked: found or made when a pay app is sent</option>${qboCustomers.customers.map(c => `<option value="${c.id}"${c.id === linked ? " selected" : ""}>${c.name}${c.email ? " · " + c.email : ""}</option>`).join("")}</select></label>
        <button class="btn small secondary" data-action="qbo-link" data-id="${p.id}">${p.qbo_customer_id ? "Save link" : "Link"}</button></div>`;
    }).join("")}<div class="form-inline"><button class="btn small secondary" data-action="qbo-customers-cancel">Done</button></div>` : "";
  return `<p class="sub qbo-mapping">${chosen}</p>${mayMap ? (items || links ? items + links
      : `<div class="form-inline"><button class="btn small secondary" data-action="qbo-items">Choose items</button><button class="btn small secondary" data-action="qbo-customers">Link clients</button></div>`) : ""}`;
}

// The pay app page's QuickBooks line (Nov 27): Send to QuickBooks, and where it went.
export function qboPushHtml(j, inv) {
  const q = qboStatus;
  if (!q || !q.connected) return "";
  const at = inv.qbo ? `<span class="sub">In QuickBooks as invoice ${inv.qbo.doc_number}, sent ${fmtDate(inv.qbo.pushed_at)}${inv.qbo.pushed_by ? " by " + inv.qbo.pushed_by : ""}.</span>` : "";
  const button = can("financials") ? `<button class="btn secondary small" data-action="qbo-push" data-job="${j.id}" data-inv="${inv.id}">${inv.qbo ? "Send to QuickBooks again" : "Send to QuickBooks"}</button>` : "";
  return button || at ? `<p class="qbo-push">${button} ${at}</p>` : "";
}

async function getQbo(path) {
  try {
    const res = await fetch(path);
    const data = await readJson(res);
    if (!res.ok) { toast(data.error || "Couldn't read QuickBooks."); return null; }
    return escDeep(data);
  } catch (_) { setNetBanner(true); return null; }
}

async function pushToQbo(el, overwrite) {
  toast("Sending to QuickBooks…");
  const r = await postJson("/api/qbo/push", { job_id: unesc(el.dataset.job), invoice_id: unesc(el.dataset.inv), overwrite });
  if (!r.ok) {
    if (r.data.qbo_code === "changed" && !overwrite) {
      if (await askConfirm(r.data.error, "Replace it in QuickBooks")) await pushToQbo(el, true);
      return;
    }
    toast(r.data.error || "It didn't go to QuickBooks.");
    return;
  }
  setState(r.data);
  const p = r.data.qbo_push;
  toast(`In QuickBooks as invoice ${p.doc_number} (${p.action === "created" ? "new" : "updated"}).`);
  render();
}

// Import's payments card (I1): paste or choose a QuickBooks payments export, then tick and record.
// id="qbo-import" is where onboarding's Import payments and a payments file in the Inbox land.
export function paymentsImportHtml() {
  const imp = paymentImport;
  return `<div class="card" id="qbo-import">
      <h2>Import payments received (QuickBooks or CSV)</h2>
      <p class="sub">Paste a QuickBooks report with payments in it (CSV), or choose the file. Nothing is recorded until you tick and apply.</p>
      ${imp ? `${imp.warnings.length ? `<div class="sov-warn">${imp.warnings.map(w => `<div>${w}</div>`).join("")}</div>` : ""}
        <div class="table-wrap"><table>
          <tr><th>Record</th><th>Date</th><th>Client</th><th>Number</th><th>Amount</th><th>Pay app</th><th>Why</th></tr>
          ${imp.rows.map((row, n) => `<tr><td>${qboTick(row, n)}</td>
            <td>${row.date ? fmtDate(row.date) : "—"}</td><td>${row.customer}</td><td>${row.ref}</td><td class="num">${money(row.amount_cents)}</td>
            <td>${qboPayAppCell(row, n)}</td><td class="sub">${whyText(row)}</td></tr>`).join("")}
        </table></div>
        ${acceptingImportHtml(imp.rows)}
        <div class="form-inline">${can("record_payments") ? `<button class="btn" data-action="qbo-apply">Record the ticked payments</button>` : `<span class="sub">Your profile doesn't include Record payments, so someone who has it records these.</span>`}<button class="btn secondary" data-action="qbo-cancel">Cancel</button></div>`
      : `<div data-form-key="qbocsv"><textarea id="qbo-csv" data-field="csv" rows="5" placeholder="Paste the CSV here" class="full-input" aria-label="QuickBooks payments CSV">${esc(draftValue("qbocsv", "csv"))}</textarea></div>
        <div class="form-inline"><button class="btn small" data-action="qbo-read">Read payments</button><button class="btn small secondary" data-action="qbo-choose-file">Choose the file</button></div>`}
    </div>`;
}

// What comes next with no payments yet: record one when a pay app is out, else bill, else a job.
function noPaymentsButton() {
  const open = openJobs(state.jobs);
  const waiting = open.find(j => j.invoices.some(i => ["sent", "approved", "partial"].includes(i.status)));
  if (waiting) return `<button class="btn" data-action="record-payment" data-id="${waiting.id}">Record a payment</button>`;
  if (payAppStarts(state.jobs, perms()).length) return `<button class="btn" data-action="payapp-new">${termText("New pay app")}</button>`;
  if (open.length) return `<button class="btn" data-action="open-job" data-id="${open[0].id}" data-focus=".task-card, .job-actions">Open ${open[0].name}</button>`;
  return `<button class="btn" data-action="onb-newjob">New job</button>`;
}

// This module's pages, by the name their address opens (routes.js).
// The payments received, newest first: Pay apps' Payments filter (round 1, item 19: once a tab).
export function paymentsListHtml() {
    const pays = [];
    // A finished job's payments are in its job file (J9).
    openJobs(state.jobs).forEach(j => {
      j.payments.forEach(p => pays.push({ ...p, job: j.name, jobId: j.id }));
      (j.retainage_payments || []).forEach(p => pays.push({ ...p, matched_at: p.at, retainage: true, job: j.name, jobId: j.id }));
    });
    // Taken off (takeoff.js), newest first: they stay listed, out of every total.
    const off = openJobs(state.jobs).flatMap(j => [...(j.payments_taken_off || []).map(p => ({ j, p })), ...(j.retainage_taken_off || []).map(p => ({ j, p, retainage: true }))])
      .sort((a, b) => String(b.p.taken_off_at).localeCompare(String(a.p.taken_off_at)));
    return `
      ${pays.length ? `<div class="table-wrap">
        <table>
          <tr><th>Job</th><th>Pay app</th><th>Amount</th><th>Reference</th><th>Received</th><th></th></tr>
          ${pays.slice().reverse().map(p => {
            const job = state.jobs.find(j => j.id === p.jobId);
            const inv = job && job.invoices.find(i => i.id === p.invoice_id);
            return `<tr>
              <td><a href="${pathFor("job", p.jobId)}" data-action="open-job" data-id="${p.jobId}">${p.job}</a></td>
              <td>${inv ? `<a href="${pathFor("payapp-detail", p.jobId, inv.id)}" data-action="open-payapp" data-job="${p.jobId}" data-inv="${inv.id}">${inv.number}</a>` : p.retainage ? "Retainage" : "—"}</td>
              <td class="num">${money(p.amount_cents)}</td>
              <td>${p.reference}</td>
              <td>${fmtDate(p.matched_at)}</td>
              <td>${takeOffButton(job, p, p.retainage)}</td>
            </tr>${takeOffConfirm(job, p, p.retainage) ? `<tr class="takeoff-row"><td colspan="6">${takeOffConfirm(job, p, p.retainage)}</td></tr>` : ""}`;
          }).join("")}
        </table>
      </div>` : emptyState("No payments yet", "", noPaymentsButton())}
      ${off.length ? `<section class="card" aria-labelledby="taken-off-h"><h2 id="taken-off-h">Payments taken off</h2>
        ${off.map(({ j, p, retainage }) => takenOffLineHtml(j, p, { job: true, retainage })).join("")}</section>` : ""}
      <p class="sub">Payments from QuickBooks or a CSV file come in on <a href="/data/import" data-action="onb-go" data-view="import" data-focus="#qbo-csv">Import</a>.</p>
    `;
}

export const views = {};

// What this module's buttons do: ACTIONS[name](el, el.dataset.id, event), merged in views/index.js.
export const actions = {
  "qbo-read": async () => {
    const text = document.getElementById("qbo-csv")?.value || "";
    if (!text.trim()) { toast("Paste the CSV first."); return; }
    const r = await postJson("/api/import/payments-csv", { csv: text });
    if (!r.ok) { toast(r.data.error || "Couldn't read it."); return; }
    clearForm("qbocsv");   // read: Cancel shows an empty box again, as before
    paymentImport = escDeep(r.data); render();
  },
  "qbo-apply": async () => {
    const picks = picksFrom(paymentImport.rows, unesc);
    if (!picks.length) { toast("Tick the payments to record."); return; }
    const r = await postJson("/api/import/payments-apply", { payments: picks });
    if (!r.ok) { toast(r.data.error || "Nothing was recorded."); return; }
    // Recorded rows go; a refused row stays with its reason, and rows still to pick stay (R5-03).
    // A repeat of a long list comes back without its results (once.py): it was all dealt with.
    const after = r.data.import_results ? afterRecord(paymentImport.rows, escDeep(r.data.import_results))
      : { rows: null, toast: "These were already recorded. They weren't recorded twice." };
    setState(r.data);
    paymentImport = after.rows ? { ...paymentImport, rows: refreshOwed(after.rows, state.jobs), warnings: [] } : null;
    toast(after.toast);
    render();
  },
  "qbo-split": (el) => {
    paymentImport = { ...paymentImport, rows: splitTooMuch(paymentImport.rows, +el.dataset.row) };
    render();
  },
  "qbo-cancel": () => { paymentImport = null; render(); },
  // A payments export dropped in the Inbox, read on Import (R5-04).
  "inbox-read-payments": async (el) => {
    const r = await postJson("/api/import/payments-csv", { file_id: el.dataset.file });
    if (!r.ok) { toast(r.data.error || "Couldn't read it."); return; }
    paymentImport = escDeep(r.data);
    nav("import");
    document.getElementById("qbo-import")?.scrollIntoView({ block: "start" });
  },
  "qbo-choose-file": () => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".csv,.xlsx,.txt";
    input.addEventListener("change", () => { if (input.files[0]) readPaymentsFile(input.files[0]); });
    input.click();
  },
  "qbo-connect": async () => {
    const r = await postJson("/api/qbo/connect", {});
    if (!r.ok) { toast(r.data.error || "Couldn't start the QuickBooks connection."); return; }
    if (typeof r.data.url === "string" && r.data.url.startsWith("https://")) location.assign(r.data.url);
  },
  "qbo-sync": async () => {
    toast("Reading payments from QuickBooks…");
    const r = await postJson("/api/qbo/payments", { days: 90 });
    if (!r.ok) { toast(r.data.error || "Couldn't read QuickBooks."); qboStatus = null; render(); return; }
    paymentImport = escDeep(r.data); render();
  },
  "qbo-reconcile": async () => {
    try {
      const res = await fetch("/api/qbo/reconcile");
      const data = await readJson(res);
      if (!res.ok) { toast(data.error || "Couldn't read QuickBooks."); qboStatus = null; render(); return; }
      qboReconcile = escDeep(data);
    } catch (_) { setNetBanner(true); return; }
    render();
  },
  "qbo-push": (el) => pushToQbo(el, false),
  "qbo-sync-now": async () => {
    toast("Syncing with QuickBooks…");
    const r = await postJson("/api/qbo/sync", {});
    if (!r.ok) { toast(r.data.error || "Couldn't sync with QuickBooks."); return; }
    setState(r.data);
    qboSynced = escDeep(r.data.qbo_sync);
    toast(qboSynced.recorded.length ? `Recorded ${qboSynced.recorded.length} payment${qboSynced.recorded.length === 1 ? "" : "s"} from QuickBooks.` : "Nothing new from QuickBooks.");
    render();
  },
  "qbo-items": async () => { const d = await getQbo("/api/qbo/items"); if (d) { qboItems = d; render(); } },
  "qbo-items-cancel": () => { qboItems = null; render(); },
  "qbo-save-items": async () => {
    const pick = (id) => {
      const sel = document.getElementById(id);
      const it = sel && qboItems.items.find(i => i.id === sel.value);
      return it ? { id: unesc(it.id), name: unesc(it.name) } : null;
    };
    const r = await postJson("/api/qbo/settings", { billing_item: pick("qbo-billing-item"), retainage_item: pick("qbo-retainage-item") });
    if (!r.ok) { toast(r.data.error || "The items weren't saved."); return; }
    setState(r.data); qboItems = null; toast("QuickBooks items saved."); render();
  },
  "qbo-customers": async () => { const d = await getQbo("/api/qbo/customers"); if (d) { qboCustomers = d; render(); } },
  "qbo-customers-cancel": () => { qboCustomers = null; render(); },
  "qbo-link": async (el, id) => {
    const sel = document.querySelector(`select[data-qbo-customer="${id}"]`);
    const r = await postJson("/api/qbo/link", { payer_id: unesc(id), customer_id: sel ? unesc(sel.value) : "" });
    if (!r.ok) { toast(r.data.error || "The link wasn't saved."); return; }
    setState(r.data); toast(sel && sel.value ? "Linked." : "Unlinked."); render();
  },
  "qbo-disconnect": async () => {
    if (!(await askConfirm("Disconnect QuickBooks? Payments already recorded stay. An owner can connect it again any time.", "Disconnect"))) return;
    const r = await postJson("/api/qbo/disconnect", {});
    if (r.ok) { qboStatus = escDeep(r.data); qboReconcile = null; }
    toast(r.ok ? "QuickBooks is disconnected." : (r.data.error || "That didn't work."));
    render();
  },
};
