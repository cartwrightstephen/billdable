// Georgia prompt pay (prompt_pay.py works it all out; this draws it): on a sent pay app's page, when
// payment is due, how late it is and the interest estimate, the day the client was paid, and words
// to copy into a polite reminder; on the job page, what the dates rest on (the property, the owner,
// the contract's own payment terms) and each pay app's standing. Record a payment shows one line
// when taking it may end the interest. Nothing here sends anything or stops anything. Every place
// with a date or interest carries the not-legal-advice note.
// j and inv come escaped from the state, so their fields go in as they are; field() escapes its own.
import { unesc, money, centsFrom, fmtDate, fmtDay } from "../format.js";
import { field, moneyField, tickBox, formErrorLine, refuseForm, formValues, formDraft } from "../forms.js";
import { focusAfterDraw } from "../dom.js";
import { pathFor } from "../routes.js";
import { termText } from "../terms.js";
import { state } from "../state.js";
import { may, can, post, render, nav, toast, moreDetails } from "../app-core.js";

const said = () => state.prompt_pay_words || {};
const note = () => `<p class="notice prompt-pay-legal" role="note">${said().not_legal_advice || ""}</p>`;
const openAttr = (key, start = false) => ((key in moreDetails ? moreDetails[key] : start) ? " open" : "");
const days = (n) => `${n} day${n === 1 ? "" : "s"}`;
// The server's "may": record payments, or edit the job's details (profiles.JOB_ACTION_ALSO).
const mayDates = () => may("prompt-pay-dates") || can("manage_jobs");
const row = (label, value, cls = "") => `<div class="money-row${cls}"><span class="label">${label}</span><span>${value}</span></div>`;

const PILL = {
  late: (p) => ["amber", `${days(p.days_late)} late`], running: () => ["", "Not due yet"], not_started: () => ["", "Clock not started"],
  paid_late: (p) => ["", `Paid ${days(p.days_late)} late`], paid_on_time: () => ["green", "Paid on time"], ask: () => ["", "Needs answers"], excluded: () => ["", "No dates"],
};
const pill = (p) => { const [tone, text] = (PILL[p.status] || PILL.excluded)(p); return `<span class="pill ${tone}">${text}</span>`; };

// "the kind of property and who owns the property"
function askedFor(missing) {
  const names = (missing || []).map(m => m.label);
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0] || "";
}

// ---------- the pay app's page ----------

export function promptPayPayAppHtml(j, inv) {
  const p = inv.prompt_pay_view;
  if (!p) return "";
  if (p.status === "excluded") return `<p class="sub prompt-pay-none">${termText(p.why)}</p>`;
  if (p.status === "ask") return `<div class="card prompt-pay" id="prompt-pay-card"><h2>Georgia prompt pay</h2>
    <p>${termText("To see when payment is due under Georgia's Prompt Pay Act, answer")}: ${askedFor(p.missing)}.</p>
    ${may("prompt-pay") && !j.closed ? `<button class="btn small secondary" data-action="prompt-pay-answer" data-id="${j.id}">Answer on the job page</button>` : ""}</div>`;
  const by = { contract: "Payment due, from your contract", clause: "Payment due", statute: "Payment due, Georgia's Prompt Pay Act" }[p.due_from];
  const interest = p.status === "late" || p.status === "paid_late";
  const fold = `prompt-why-${inv.id}`;
  return `<div class="card prompt-pay" id="prompt-pay-card">
    <h2>Georgia prompt pay ${pill(p)}</h2>
    ${p.status === "not_started" ? `<p class="prompt-pay-waiting"><strong>${p.why}</strong></p>${p.contract ? row("Your contract's date", fmtDay(p.contract.due)) : ""}` : ""}
    ${p.due ? row(by, fmtDay(p.due), " strong") : ""}
    ${p.statute && p.due_from === "statute" && p.statute.moved ? row(`The ${p.statute.days}th day itself`, fmtDay(p.statute.raw)) : ""}
    ${p.contract && p.due_from === "clause" ? row("Your contract's date", fmtDay(p.contract.due)) : ""}
    ${p.statute && p.due_from === "contract" ? row("The Act's date, for reference", fmtDay(p.statute.due)) : ""}
    ${p.due ? row("Days late", p.days_late) : ""}
    ${interest ? row("Interest, an estimate", money(p.interest_cents)) + `<p class="sub">${termText(p.interest_why)}</p>` : ""}
    ${p.statute && p.statute.note ? `<p class="sub">${p.statute.note}</p>` : ""}
    <details class="prompt-pay-why" data-more="${fold}"${openAttr(fold)}><summary>What this rests on</summary>
      <ul class="plain-list">${(p.reasons || []).map(r => `<li>${termText(r)}</li>`).join("")}</ul>
      ${(p.cites || []).length ? `<p class="sub">${[...new Set(p.cites)].join("; ")}</p>` : ""}
      ${may("prompt-pay") && !j.closed ? `<button class="linkish tall" data-action="prompt-pay-answer" data-id="${j.id}">Change the job's answers</button>` : ""}</details>
    ${noticeHtml(p)}
    ${!j.closed && mayDates() ? datesForm(j, inv, p) : ""}
    ${p.reminder ? `<details class="prompt-pay-reminder" data-more="prompt-words-${inv.id}"${openAttr(`prompt-words-${inv.id}`)}><summary>See a polite reminder</summary><pre class="inbox-text">${p.reminder}</pre></details>
      <button class="btn small secondary" data-action="prompt-pay-copy" data-id="${j.id}" data-inv="${inv.id}">Copy a polite reminder</button> <span class="sub">Nothing is sent.</span>` : ""}
    ${note()}
  </div>`;
}

function noticeHtml(p) {
  const text = p.notice === "printed" ? "This pay app went with the notice about interest printed on it."
    : p.notice === "said" ? "You said a notice about interest went with this pay app." : "No notice about interest is recorded for this pay app.";
  return `<p class="sub prompt-pay-notice">${termText(text)}</p>`;
}

// When was the client paid (or, hired by the owner, when did they receive it), and how you know.
function datesForm(j, inv, p) {
  const f = `ppdates-${inv.id}`;
  const e = p.entered || {};
  const who = unesc((j.payer || {}).name || "the client");
  const sub = p.hired !== "owner";
  const trigger = sub ? e.paid_on : e.received_on;
  const today = `max="${new Date().toLocaleDateString("en-CA")}"`;
  const title = sub ? `When was ${who} paid?` : `When did ${who} receive it?`;
  return `<details class="prompt-pay-dates" data-more="${f}"${openAttr(f, !trigger)}><summary>${trigger ? "Change the dates" : "Enter the date"}</summary>
    <div data-form-key="${f}">${formErrorLine(f)}<div class="form-grid">
      ${sub ? `${field({ form: f, name: "paid_on", id: `${f}-paid`, label: title, type: "date", value: unesc(e.paid_on || ""), attrs: today, help: "The day their bank got the money for this work. A mailed check doesn't count until it is in the bank." })}
        ${field({ form: f, name: "paid_how", id: `${f}-how`, label: "How do you know?", value: unesc(e.paid_how || ""), placeholder: "Their office told us by phone", help: "Keep the proof, like an email." })}
        ${moneyField({ form: f, name: "paid_cents", id: `${f}-cents`, label: "How much was for your work ($, optional)", cents: e.paid_cents || undefined })}`
        : `${field({ form: f, name: "received_on", id: `${f}-got`, label: title, type: "date", value: unesc(e.received_on || ""), attrs: today, help: "The day the owner, or their architect or engineer, got it." })}`}
      ${moneyField({ form: f, name: "withheld_cents", id: `${f}-held`, label: "Held back or disputed ($, optional)", cents: e.withheld_cents || undefined, help: "What they say they won't pay yet. It is left out of the interest." })}
      ${field({ form: f, name: "withheld_why", id: `${f}-why`, label: "Why they are holding it (optional)", value: unesc(e.withheld_why || "") })}
      ${p.notice === "printed" ? "" : `<div class="field span-2"><label class="terms-check">${tickBox({ form: f, name: "notice", id: `${f}-notice`, label: "A notice about interest went with this pay app another way, like in your own letter", checked: !!e.notice })}</label></div>`}
    </div>
    <div class="form-inline"><button class="btn small" data-action="prompt-pay-dates" data-id="${j.id}" data-inv="${inv.id}">Save</button>
      ${!sub && !trigger && p.sent_on ? `<button class="btn small secondary" data-action="prompt-pay-use-sent" data-inv="${inv.id}" data-day="${p.sent_on}">Same day it was sent, ${fmtDate(p.sent_on)}</button>` : ""}</div></div></details>`;
}

// ---------- the job page ----------

const FROM = { client: "From the client's type", lien: "From the lien dates" };
function pick(f, v, name, label, options, help = "") {
  const labels = Object.fromEntries(options);
  const from = v[`${name}_from`];
  const known = from && from !== "saved" ? `${FROM[from]}: ${labels[unesc(v[name])] || ""}` : "Choose…";
  return field({ form: f, name, id: `${f}-${name}`, label, value: unesc((v.saved || {})[name] || ""), options: [["", known], ...options], help });
}

export function promptPayJobHtml(j) {
  const v = j.prompt_pay_view;
  if (!v || j.closed) return "";
  const key = "prompt-pay-job", f = "promptpay";
  const w = said(), s = v.saved || {}, edit = may("prompt-pay");
  const sent = (j.invoices || []).filter(i => i.prompt_pay_view && !["excluded", "ask"].includes(i.prompt_pay_view.status));
  const late = sent.filter(i => i.prompt_pay_view.status === "late").length;
  const line = v.excluded ? "No dates for this job" : (v.missing || []).length ? `${v.missing.length} to answer` : late ? `${late} late` : sent.length ? "Dates below" : termText("Starts once a pay app goes");
  const otherState = v.state && v.state !== "GA";
  const known = s.pay_terms || !v.terms_days ? "" : `Blank uses the client's payment terms, ${days(v.terms_days)}.`;
  const form = !edit || otherState ? "" : `<div data-form-key="${f}">${formErrorLine(f)}<div class="form-grid">
      ${pick(f, v, "hired", "Who hired you", w.hired || [])}
      ${pick(f, v, "property", "Kind of property", w.property || [])}
      ${pick(f, v, "owner", "Who owns the property", w.owner || [], v.owner_public ? "It is a public job: say which kind." : "")}
      <h3 class="span-2">What your contract says</h3>
      ${field({ form: f, name: "contract_days", id: `${f}-days`, label: "Days it gives them to pay", inputmode: "numeric", value: s.contract_days ? String(s.contract_days) : "", help: known || "Leave it blank if you don't know." })}
      ${field({ form: f, name: "contract_from", id: `${f}-from`, label: "Counted from", value: unesc(s.contract_from || "payapp"), options: w.contract_from || [] })}
      <div class="field span-2"><label class="terms-check">${tickBox({ form: f, name: "no_days", id: `${f}-nodays`, label: "It sets no payment days", checked: s.pay_terms === "none" })}</label></div>
      ${field({ form: f, name: "rate", id: `${f}-rate`, label: "Late interest it sets", suffix: "%", inputmode: "decimal", value: s.rate_bp != null ? String(s.rate_bp / 100) : "", help: "Blank uses the Act's 1% a month." })}
      ${field({ form: f, name: "rate_per", id: `${f}-per`, label: "That rate is for", value: unesc(s.rate_per || "month"), options: w.rate_per || [] })}
      ${field({ form: f, name: "pay_clause", id: `${f}-clause`, label: "Pay when paid, or pay if paid", value: unesc(s.pay_clause || ""), options: [["", "Neither, or not sure"], ...(w.pay_clause || [])] })}
      <div class="field span-2"><label class="terms-check">${tickBox({ form: f, name: "replaces_act", id: `${f}-replaces`, label: "It says it replaces Georgia's Prompt Pay Act", checked: !!s.replaces_act })}</label></div>
      <div class="field span-2"><label class="terms-check">${tickBox({ form: f, name: "before_1995", id: `${f}-old`, label: "It was made before January 1, 1995", checked: !!s.before_1995 })}</label></div>
    </div><button class="btn small" data-action="prompt-pay-save" data-id="${j.id}">Save answers</button></div>`;
  return `<details class="card prompt-pay-job" id="prompt-pay-job" data-more="${key}"${openAttr(key)}>
    <summary><h2>Georgia prompt pay</h2><span class="sub">${line}</span></summary>
    ${v.excluded ? `<p>${v.excluded}</p>` : `<p class="sub">When your client has to pay you under Georgia's Prompt Pay Act, and the interest when they are late.</p>`}
    ${(v.missing || []).length ? `<p class="prompt-pay-asks"><strong>To see the dates, answer:</strong> ${askedFor(v.missing)}.${v.missing.some(m => m.key === "state") ? " The state goes in the job's address, on Edit job." : ""}</p>` : ""}
    ${sent.map(i => { const p = i.prompt_pay_view; return `<div class="list-item"><a href="${pathFor("payapp-detail", j.id, i.id)}" data-action="open-payapp" data-job="${j.id}" data-inv="${i.id}" data-focus="#prompt-pay-card"><strong>${i.number}</strong></a> ${pill(p)}
      <div class="sub row-sub">${p.status === "not_started" ? p.why : `Due ${fmtDay(p.due)}${p.interest_cents ? ` · interest about ${money(p.interest_cents)}` : ""}`}</div></div>`; }).join("")}
    ${sent.length ? note() : ""}
    ${form}</details>`;
}

// ---------- before a payment is recorded ----------

// One plain line, on a pay app late with interest showing. It never stops the payment.
export function acceptingLine(inv) {
  const p = inv && inv.prompt_pay_view;
  return p && p.status === "late" && p.interest_cents > 0 ? `Accepting a payment on ${inv.number} may end your right to interest on it.` : "";
}
export const acceptingHtml = (inv) => `<p class="sub prompt-pay-accept" id="match-accept" aria-live="polite">${acceptingLine(inv)}</p>`;
// The payments import: the same line for each such pay app a row is for.
export function acceptingImportHtml(rows) {
  const ids = new Set((rows || []).filter(r => r.ticked !== false).map(r => r.invoice_id).filter(Boolean));
  const lines = (state.jobs || []).flatMap(j => (j.invoices || []).filter(i => ids.has(i.id)).map(acceptingLine)).filter(Boolean);
  return lines.length ? `<p class="sub prompt-pay-accept">${lines.join(" ")}</p>` : "";
}

// ---------- actions ----------

const findInv = (id) => state.jobs.flatMap(j => j.invoices || []).find(i => i.id === id);
// Dollars from a box to cents, "" for a blank one; what is wrong goes in errors.
function dollars(v, name, errors) {
  if (!v[name]) return "";
  const c = centsFrom(v[name]);
  if (c.error || c.cents < 0) { errors[name] = "Enter the amount in dollars, like 9,500."; return ""; }
  return c.cents;
}

export const actions = {
  // To the job page's answers, open.
  "prompt-pay-answer": (el, id) => {
    moreDetails["prompt-pay-job"] = true;
    nav("job", id);
    focusAfterDraw(() => document.querySelector("#prompt-pay-job select"));
    requestAnimationFrame(() => document.getElementById("prompt-pay-job")?.scrollIntoView({ block: "start" }));
  },
  "prompt-pay-save": async (el, id) => {
    const v = formValues("promptpay");
    const body = { ...v, pay_terms: v.no_days ? "none" : v.contract_days ? "days" : "", replaces_act: !!v.replaces_act, before_1995: !!v.before_1995 };
    delete body.no_days;
    await post(`/api/jobs/${id}/prompt-pay`, body, { formKey: "promptpay" });
  },
  "prompt-pay-dates": async (el, id) => {
    const f = `ppdates-${el.dataset.inv}`;
    const v = formValues(f), errors = {};
    const body = { ...v, notice: !!v.notice, withheld_cents: dollars(v, "withheld_cents", errors) };
    if ("paid_cents" in v) body.paid_cents = dollars(v, "paid_cents", errors);
    if (refuseForm(f, errors)) return;
    const r = await post(`/api/jobs/${id}/prompt-pay-dates/${el.dataset.inv}`, body, { formKey: f });
    if (r && r.ok) { delete moreDetails[f]; render(); }
  },
  // The day it was sent, put in the box for the person to look at and save.
  "prompt-pay-use-sent": (el) => {
    const f = `ppdates-${el.dataset.inv}`;
    (formDraft[f] ||= {}).received_on = el.dataset.day;
    const box = document.getElementById(`${f}-got`);
    if (box) { box.value = el.dataset.day; box.focus(); }
  },
  "prompt-pay-copy": async (el) => {
    const inv = findInv(el.dataset.inv);
    const text = unesc(((inv || {}).prompt_pay_view || {}).reminder || "");
    if (!text) return;
    try { await navigator.clipboard.writeText(text); toast("Copied. Paste it into your message."); }
    catch (_) { moreDetails[`prompt-words-${el.dataset.inv}`] = true; render(); toast("Copy blocked by the browser. Select the words and copy them."); }
  },
};
