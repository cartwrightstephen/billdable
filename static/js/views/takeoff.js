// Take off a payment recorded by mistake (domain/takeoff.py): the button on each payment, the
// confirm that says what will change (worked out by the server on a copy) with the reason it needs,
// and the payments taken off, which stay listed with who, when and why. Used by the pay app's page,
// Pay apps' Payments list, the payments of the retainage and the job's page.
import { money, fmtDate, unesc, escDeep } from "../format.js";
import { field, formErrorLine, formValues, refuseForm, clearForm } from "../forms.js";
import { formOpen, state, onSessionEnd } from "../state.js";
import { render, post, may, toast, showRefused, notSaved, about } from "../app-core.js";
import { askConfirm } from "../dom.js";
import { nameOf } from "../savenames.js";

let asking = null;   // the payment whose confirm is open: {key, changes} (escaped)
onSessionEnd(() => { asking = null; });

// A payment recorded already may be this one (domain/samepay.py): the server names it, and the
// person says whether they are two.
export async function postAsking(path, body, opts = {}) {
  const r = await post(path, body, { ...opts, ownRefusal: true });
  if (!r || r.status !== 409 || !r.mine) return r;   // gone on since: post has said it isn't recorded
  if (!r.data.same_payment) { if (!Object.keys(r.data.fields || {}).length || !opts.formKey) showRefused(r.data); return r; }
  const { what } = nameOf(path, body);
  if (await askConfirm(about(what, r.data.error), "It's another payment")) return post(path, { ...body, separate: true }, opts);
  toast(notSaved(what, [], "recorded"));
  return r;
}

const keyOf = (j, p) => `takeoff-${j.id}-${p.id}`;

// The button, or nothing: no permission, a finished job, or a payment entered with the earlier pay
// apps, which is corrected there.
export function takeOffButton(j, p, retainage = false) {
  if (!may("payment-take-off") || j.closed || p.imported || (asking && asking.key === keyOf(j, p) && formOpen[keyOf(j, p)])) return "";
  return `<button class="btn small secondary" data-action="takeoff-open" data-id="${j.id}" data-payment="${p.id}"${retainage ? ' data-retainage="1"' : ""} aria-label="Take off the ${money(p.amount_cents)} payment ${p.reference}">Take this payment off</button>`;
}

// The confirm, under the payment it is about.
export function takeOffConfirm(j, p, retainage = false) {
  const key = keyOf(j, p);
  if (!formOpen[key] || !asking || asking.key !== key) return "";
  return `<div class="takeoff-confirm" data-form-key="${key}"><h3>Take off ${money(p.amount_cents)} (${p.reference})?</h3>
    <ul>${asking.changes.map(c => `<li>${c}</li>`).join("")}</ul>
    ${formErrorLine(key)}<div class="form-row">
      ${field({ form: key, name: "reason", id: `${key}-reason`, label: "Why it comes off", required: true, placeholder: "The check bounced", wide: true })}
      <button class="btn danger" data-action="takeoff-save" data-id="${j.id}" data-payment="${p.id}"${retainage ? ' data-retainage="1"' : ""}>Take this payment off</button>
      <button class="btn secondary" data-action="takeoff-cancel" data-form="${key}">Cancel</button>
    </div></div>`;
}

// One payment in a card: what came in, its button, and its confirm.
export function paymentLineHtml(j, p, retainage = false) {
  return `<div class="list-item payment-line"><span>${money(p.amount_cents)} · ${p.reference} · ${fmtDate(retainage ? p.at : p.matched_at)}</span>${takeOffButton(j, p, retainage)}${takeOffConfirm(j, p, retainage)}</div>`;
}

// One taken off. QuickBooks keeps its own copy, which Duracash never touches: said here, with the
// way to record it again when it was right after all.
export function takenOffLineHtml(j, p, { job = false, retainage = false } = {}) {
  const again = !p.again_at && !retainage && !j.closed && may("payment-record-again");
  const seen = p.qbo_seen;
  const books = p.again_at || !p.qbo_payment_id ? "" : p.qbo_voided ? `<div class="notice">It is voided in QuickBooks too.</div>` : `<div class="notice">${seen
    ? `QuickBooks still shows it (${money(seen.cents)}, checked ${fmtDate(seen.on)}).`
    : "QuickBooks may still show it."} The daily sync leaves it off. Delete it in QuickBooks if it was wrong there too.</div>`;
  return `<div class="list-item taken-off"><div><span class="pill">Taken off</span> <s>${money(p.amount_cents)}</s> · ${p.reference}${p.number ? ` · ${p.number}` : ""}${retainage ? " · Retainage" : ""}${job ? ` · ${j.name}` : ""}</div>
    <div class="sub row-sub">${p.taken_off_by}, ${fmtDate(p.taken_off_at)}: ${p.taken_off_reason}${p.again_at ? ` · recorded again ${fmtDate(p.again_at)}` : ""}</div>
    ${books}${again ? `<button class="btn small secondary" data-action="takeoff-again" data-id="${j.id}" data-payment="${p.id}">Record it again</button>` : ""}</div>`;
}

// The job page's Retainage received card: only once some was recorded.
export function retainageReceivedHtml(j) {
  const on = j.retainage_payments || [], off = j.retainage_taken_off || [];
  if (!on.length && !off.length) return "";
  return `<section class="card retainage-received" aria-labelledby="retrec-h"><h2 id="retrec-h">Retainage received</h2>
    ${on.map(p => paymentLineHtml(j, p, true)).join("") || `<p class="sub">None now.</p>`}
    ${off.map(p => takenOffLineHtml(j, p, { retainage: true })).join("")}</section>`;
}

const find = (el) => {
  const j = state.jobs.find(x => x.id === el.dataset.id);
  const retainage = el.dataset.retainage === "1";
  return { j, retainage, p: j && ((retainage ? j.retainage_payments : j.payments) || []).find(x => x.id === el.dataset.payment) };
};

export const views = {};

export const actions = {
  // The server says what would change, or why it can't, before a reason is asked for.
  "takeoff-open": async (el, id) => {
    const { j, p, retainage } = find(el);
    if (!p) return;
    const r = await post(`/api/jobs/${id}/payment-take-off`, { payment_id: unesc(p.id), retainage, check_only: true }, { quiet: true, looks: true });
    if (!r || !r.ok) return;
    const key = keyOf(j, p);
    asking = { key, changes: escDeep(r.data.take_off.changes) };
    clearForm(key);
    formOpen[key] = true;
    render();
    document.getElementById(`${key}-reason`)?.focus();
  },
  "takeoff-save": async (el, id) => {
    const { j, p, retainage } = find(el);
    if (!p) return;
    const key = keyOf(j, p), v = formValues(key);
    if (refuseForm(key, (v.reason || "").trim() ? {} : { reason: "Enter why it comes off, like the check bounced." })) return;
    await post(`/api/jobs/${id}/payment-take-off`, { payment_id: unesc(p.id), retainage, reason: v.reason }, { formKey: key, close: key, said: "Payment taken off.", then: () => { asking = null; } });
  },
  "takeoff-cancel": (el) => { formOpen[el.dataset.form] = false; asking = null; clearForm(el.dataset.form); render(); },
  "takeoff-again": async (el, id) => {
    const j = state.jobs.find(x => x.id === id);
    const p = j && (j.payments_taken_off || []).find(x => x.id === el.dataset.payment);
    if (!p) return;
    const cents = (p.qbo_seen && p.qbo_seen.cents) || p.amount_cents;
    if (!(await askConfirm(`Record ${money(cents)} (${unesc(p.reference)}) on ${unesc(p.number)} again?`, "Record it again"))) return;
    await postAsking(`/api/jobs/${id}/payment-record-again`, { payment_id: unesc(p.id) });
  },
};
