// Money, Pay apps: the list and each pay app's page (Review & send, supporting documents, lines,
// payments, approval).
// A pay app is drafted on its job's page; New pay app here asks for the job and opens that job's
// step for it, the progress form or Draft pay app (Stephen's Oct 29 review, G10).
import { esc, unesc, money, fmtDate, fmtDateTime, fmtWhen, sentDay, invoicePill, emailStatusHtml, words, maySendAgain } from "../format.js";
import { payappFormsHtml } from "./gcforms.js";
import { shortPayLabel, shortPayAttrs, canPullBack, openJobs, draftFromDailyOn, payAppStarts, defaultJobId, finalOverrideText, awaitsFix } from "../jobs.js";
import { pathFor } from "../routes.js";
import { askConfirm, focusAfterDraw } from "../dom.js";
import { field, formErrorLine, refuseForm, formValues } from "../forms.js";
import { termText } from "../terms.js";
import { state, me, currentView, currentJobId, currentDetailId, formOpen, onSessionEnd, mailReady } from "../state.js";
import { may, can, perms, render, post, load, toast, backButton, emptyState, nav, EMAIL_PATTERN, moreDetails } from "../app-core.js";
import { continuationHtml } from "../sov.js";
import { localDay } from "../tasks.js";
import { companyGapsHtml } from "../setup.js";
import { QBO_READY, qboCsvLink, OWNER_SENDS, emailUnconfirmed, confirmFirstHtml } from "./money.js";
import { shortPayCardHtml, owedText, emailFailed, sendsTo } from "./job.js";
import { beforeYouSendHtml, emailTextHtml, supportingDocsHtml, missingDocsHtml, softChecksHtml, softWaiting } from "./paperwork.js";
import { sendConfirmText } from "../payapp-text.js";
import { complianceSendWarningHtml } from "./compliance.js";   // the soft gate: an expired COI the client needs (compliance stream)
import { sendWaysHtml, submittedHtml, figuresHtml, proofListHtml } from "./another-way.js";   // submitted through a portal, on paper...
import { clientTakes, proofsOf, reviseText, submittedText, wentText, withdrawText } from "../submitted.js";
import { waiverSignedCardHtml, waiverSaidFields, waiverSaidBody } from "./waiversigned.js";
import { promptPayPayAppHtml, promptPayReviseText, promptPayTypedHtml } from "./promptpay.js";
import { importedNoteHtml, storedBackupHtml, payappRetainageHtml } from "./job-payapp-core.js";

export { sendConfirmText, deleteDraftText } from "../payapp-text.js";
import { paymentLineHtml, takenOffLineHtml } from "./takeoff.js";
import { paymentsListHtml, qboPushHtml, qboStatus, loadQboStatus } from "./payments.js";
import { docusignButton } from "./docusign.js";
import { deliveryHtml, shownDelivery } from "./communications.js";

let payappFilter = "all";
let payPreselectJob = null;
// Signed out: a job picked for a new pay app is that company's.
onSessionEnd(() => { payPreselectJob = null; });

// The email subject the pay app goes out with (domain.pay_app_subject, R4-05).
// What a pencil copy will be before it goes: who to, how much, the PDF and the email. Missing
// documents are listed but don't hold it back: it is a check of the numbers.
function pencilReviewHtml(j, inv, noEmail, locked) {
  const preview = inv.pencil_preview || {};
  const missing = (inv.packet || j.packet || []).filter(p => p.required && !p.present);
  return `<div class="card pencil-check">
    <h2>Send draft for their review</h2>
    <div class="money-row"><span class="label">To</span><span>${j.payer.approver ? j.payer.approver + " · " : ""}${j.payer.ap_email || '<span class="blocker">no email yet</span>'}</span></div>
    <div class="money-row"><span class="label">Amount</span><span>${money(inv.amount_cents)}</span></div>
    <p><a class="btn secondary small" href="/api/jobs/${j.id}/payapp/${inv.id}.pdf" target="_blank" rel="noopener">Open the PDF</a></p>
    <div class="money-row"><span class="label">Subject</span><span>${preview.subject || ""}</span></div>
    <pre class="inbox-text">${preview.body || ""}</pre>
    ${missing.length ? `<p class="sub">Still missing:</p><ul class="plain-list">${missing.map(p => `<li>${p.label}</li>`).join("")}</ul>` : ""}
    ${noEmail ? `<p class="blocker">${termText("Add the email pay apps go to, then send.")}</p>` : ""}
    ${locked ? confirmFirstHtml(termText("the pay app")) : ""}
    <div class="form-inline">
      <button class="btn" data-action="pencil" data-id="${j.id}"${noEmail || locked ? " disabled" : ""}>Send draft for their review</button>
      <button class="btn secondary" data-action="toggle-form" data-form="pencilreview">Cancel</button>
    </div>
  </div>`;
}

// What a refused send (or its check) puts on the page: a file read only now brings its warning
// and the way past it; a pay app changed since it was opened is looked at again.
export async function sendRefused(id, r) {
  if (r && r.mine === false) return r;   // gone on since: post has said what became of it
  if (r && r.data && (r.data.unconditional_waiver || r.data.waiver_question)) { await load(); render(); }
  if (r && r.data && r.data.review_changed) {
    await load();
    reviewAgain = { jobId: id, text: String(r.data.error || "Look it over again, then send.") };
    if (r.data.invoice_id && r.data.invoice_id !== currentDetailId) nav("payapp-detail", id, r.data.invoice_id, { replace: true });
    else render();
  }
  return r;
}

function subjectPreview(j, inv) {
  const company = (state.company || {}).name || "";
  return [`${inv.final ? "Final pay application" : "Pay application"} ${inv.number}`, j.name, money(inv.amount_cents), company,
    inv.period_to ? `period to ${inv.period_to}` : ""].filter(Boolean).join(" — ");
}

// Pull back a sent pay app (R4-03): a button, then the reason and the button that does it.
function pullBackHtml(j, i) {
  const key = `voidsent-${i.id}`;
  if (!formOpen[key]) return `<button class="btn small secondary danger-text" data-action="toggle-form" data-form="${key}" aria-expanded="false">${termText("Pull back this pay app…")}</button>`;
  // Not said yet: asked here too, since a waiver signed for it runs its 90 days wherever the pay app is.
  const asksWaiver = j.waiver_georgia && (i.waiver_asks || []).some(a => a.id === `v${i.waiver_versions}`);
  return `<div class="pull-back" data-form-key="${key}"><h3>Pull back ${i.number}</h3>
    <p class="sub">${termText("For a pay app that went out with a mistake.")} ${withdrawText(i, (what) => `${j.payer.name || "The client"} is emailed that ${what} is withdrawn.`)} You can then bill again.</p>
    ${i.waiver_out ? `<p class="notice" role="note">A signed lien waiver went with it. Pulling it back doesn't undo the waiver: ask for it back in writing, then say so on this page.</p>` : ""}
    ${formErrorLine(key)}<div class="form-row">
      ${field({ form: key, name: "reason", id: `voidsent-reason-${i.id}`, label: "Why pull it back", required: true, placeholder: "Wrong quantity on line 3", wide: true })}
      <button class="btn small danger" data-action="void-sent" data-id="${j.id}" data-inv="${i.id}">Pull back ${i.number}</button>
      <button class="btn small secondary" data-action="toggle-form" data-form="${key}">Cancel</button>
    </div>${asksWaiver ? `<div class="form-grid waiver-said-grid">${waiverSaidFields(key, {}, { again: (i.waiver_versions || 1) > 1 })}</div>` : ""}</div>`;
}

// Revise (domain/revise.py): back to a draft to correct it, same number, with what went kept as a
// revision. A button, then the reason and the button that does it, as Pull back.
function reviseHtml(j, i) {
  const key = `revise-${i.id}`;
  if (!formOpen[key]) return `<button class="btn small secondary" data-action="toggle-form" data-form="${key}" aria-expanded="false">${termText("Revise this pay app…")}</button>`;
  return `<div class="revise-form" data-form-key="${key}"><h3>Revise ${i.number}</h3>
    <p class="sub">${termText("It goes back to a draft with the same number, to correct and send again. The version that went out, its PDF and figures, stays in its history.")} ${reviseText(i, `${j.payer.name || "The client"} isn't emailed until you send it again.`)} It needs approving again. ${promptPayReviseText(i)}</p>
    ${formErrorLine(key)}<div class="form-row">
      ${field({ form: key, name: "reason", id: `revise-reason-${i.id}`, label: "What needs correcting", required: true, placeholder: "Quantity on line 3", wide: true })}
      <button class="btn small" data-action="revise" data-id="${j.id}" data-inv="${i.id}">Revise ${i.number}</button>
      <button class="btn small secondary" data-action="toggle-form" data-form="${key}">Cancel</button>
    </div></div>`;
}

// Earlier versions of a pay app sent and then revised: each one's PDF as it went and its figures.
function revisionsHtml(j, inv) {
  const revs = inv.revisions || [];
  if (!revs.length) return "";
  return `<div class="card payapp-revisions"><h2>Earlier versions</h2>
    ${revs.slice().reverse().map(r => `<details class="revision" data-more="rev-${inv.id}-${r.n}"${moreDetails[`rev-${inv.id}-${r.n}`] ? " open" : ""}>
      <summary>Revision ${r.n} · ${wentText(r)} · ${money(r.amount_cents)} · back to draft ${fmtDate(r.at)}${r.by ? ` by ${r.by}` : ""}</summary>
      <p class="sub">Why: ${r.reason}</p>
      ${r.file_id ? `<p><a class="btn secondary small" href="/api/files/${r.file_id}" target="_blank" rel="noopener">Open the PDF as ${r.submitted ? "submitted" : "sent"}</a></p>` : `<p class="sub">Its PDF couldn't be saved.</p>`}
      ${r.submitted ? proofListHtml(proofsOf(j, inv, r.submitted)) : ""}
      ${promptPayTypedHtml(r.prompt_pay)}
      ${r.figures ? payappSummaryHtml({ figures: r.figures }) : ""}
      ${(r.lines || []).map(l => `<div class="money-row"><span>${l.label}</span><span>${money(l.amount_cents)}</span></div>`).join("")}
    </details>`).join("")}
  </div>`;
}

// Every email about this pay app (the pay app, its waivers, follow-ups naming it), with what
// became of it at each address (delivery.py), newest first.
function emailsHtml(inv) {
  const emails = inv.emails || [];
  if (!emails.length) return "";
  return `<div class="card payapp-emails"><h2>Emails</h2>
    ${emails.map(e => `<div class="list-item payapp-email"><div><strong>${words(e.kind || "")}</strong> · ${fmtDateTime(e.at)}${e.resend_of ? ' · <span class="sub">sent again</span>' : ""}</div>
      <div>${emailStatusHtml(e)}</div>${shownDelivery(e) ? deliveryHtml(e) : ""}</div>`).join("")}
  </div>`;
}

// When the money should come (domain/paydate.py): the client's own history, else the terms.
function predictedHtml(inv) {
  const p = inv.predicted_pay;
  if (!p) return "";
  return `<p class="sub predicted-pay">${termText(p.text)}${p.overdue_days ? ` <span class="pill amber">${p.overdue_days} day${p.overdue_days === 1 ? "" : "s"} past expected</span>` : ""}</p>`;
}

// Pay apps' Paperwork column (R6-03, was its own tab): what is missing, linked to the list.
function paperworkCell(a) {
  const pkt = a.packet || a.jobPacket || [];
  if (!pkt.length && !a.packet) return "—";
  const missing = pkt.filter(p => p.required && !p.present && p.gate !== "soft").length;
  return `<a href="${pathFor("payapp-detail", a.jobId, a.id)}" data-action="open-packet" data-job="${a.jobId}" data-inv="${a.id}">${missing ? `<span class="pill red">${missing} missing</span>` : pkt.some(p => p.override) ? `<span class="pill amber">Complete, overridden</span>` : `<span class="pill green">Complete</span>`}</a>`;
}

// The pay app's summary, lines 1-9 as its PDF prints them (Stephen's Oct 29 review, M2), from
// the server's figures (domain.payapp_figures), and the payments received on earlier pay apps.
export function payappSummaryHtml(inv) {
  const f = inv.figures;
  if (!f) return "";
  const row = (label, cents, cls = "") => `<div class="money-row${cls}"><span class="label">${label}</span><span>${money(cents)}</span></div>`;
  return `<div class="card payapp-summary">
    <h2>${termText("Pay app summary")}</h2>
    ${row("Contract sum", f.original)}
    ${row("Approved change orders", f.net_co)}
    ${f.unsigned_co ? row("Unsigned change orders billed here", f.unsigned_co) : ""}
    ${row("Contract sum to date", f.contract_to_date, " strong")}
    ${row("Completed and stored to date", f.completed)}
    ${row("Retainage held", f.retainage)}
    ${f.retainage_stored ? row("&nbsp;&nbsp;on completed work", f.retainage_work, " sub-row") + row(`&nbsp;&nbsp;on stored materials (${money(f.stored)} stored)`, f.retainage_stored, " sub-row") : ""}
    ${row("Earned less retainage", f.earned)}
    ${row(termText("Less previous pay apps"), f.previous)}
    ${row("Current amount due", f.due, " strong payapp-due")}
    ${row("Balance to finish, including retainage", f.balance)}
    <p class="sub payapp-received">Prior payments received: ${money(f.received_before || 0)}${f.released ? ` · Retainage released: ${money(f.released)}` : ""}</p>
  </div>`;
}

// A pay app marked sent whose email didn't go out (round 1, item 7): said under its pill, with
// Send again only where the server sends mail.
function undeliveredHtml(inv) {
  const e = (state.email_failures || []).find(x => x.payapp_invoice_id === inv.id);
  if (!e) return "";
  const why = unesc(e.status || "").replace(/^(failed|not sent):\s*/, "");
  return `<p class="notice email-undelivered" role="status">Marked sent · the email to ${e.to} was not delivered: ${esc(why)}.${mailReady && maySendAgain(e) && !why.includes("demo account") ? ` <button class="btn small secondary" data-action="email-retry" data-email="${e.id}">Send again</button>` : ""}</p>`;
}

// A GC, public or lower-tier job billed at 0% when the client usually holds some (round 1, item 1).
// Over 5% on a Georgia state or local job (domain/jobinfo.py public_retainage_notice): said, never changed.
export const retainageNoticeHtml = (j) => (j.retainage_notice ? `<p class="notice retainage-public" role="note">${j.retainage_notice}</p>` : "");
function retainageZeroHtml(j) {
  if (j.retainage_notice) return retainageNoticeHtml(j);
  if (Number(j.retainage_pct) || !Number(j.retainage_usual)) return "";
  return `<p class="notice retainage-zero">Retainage is 0% on this job. ${j.payer.name || "The client"} usually holds ${Number(j.retainage_usual)}%.</p>`;
}

// Who must approve it before it goes (Stephen, 10 Nov, decision 8; domain.approval_view): each
// approver, signed or not, and the signing form for the one signed in once it is ready to send.
// Approving is signing, and nothing goes unapproved (Stephen, 18 Nov): with nobody named the
// owners sign; a client whose list is empty can't be sent to, which is said here with the way out.
// The server refuses the send until all have signed, and a change to the pay app clears them.
export function approvalHtml(inv, meId = (me || {}).id, mayApprove = may("payapp-approve"), mayEditClient = can("company")) {
  const a = inv.approval || {};
  const people = a.required || [];
  if (a.blocked) {
    const where = a.source === "client" ? ["playbook", "Open Client playbook"] : ["company", "Open Settings, Company"];
    return `<div class="payapp-approvals">
    <h3>Approvals</h3>
    <p class="blocker approvals-none" role="status">${a.blocked}</p>
    ${mayEditClient ? `<button class="btn small secondary" data-action="nav" data-view="${where[0]}">${where[1]}</button>` : ""}
  </div>`;
  }
  if (!people.length) return "";
  const mine = people.find(p => p.id === meId && !p.approved_at);
  const ready = inv.status === "awaiting_approval";
  const key = `approve-${inv.id || ""}`;
  return `<div class="payapp-approvals">
    <h3>Approvals</h3>
    ${people.map(p => `<div class="money-row"><span class="label">${p.name}</span><span>${p.approved_at ? signedText(p) : `<span class="pill amber">Waiting</span>`}</span></div>`).join("")}
    ${awaitsFix(inv) ? `<p class="sub">The client wants changes${inv.pencil_note ? `: ${inv.pencil_note}` : ""}.</p><button class="btn small" data-action="pencil-fixed" data-id="${inv.job_id || ""}">Fixed, ask for signatures</button>` : ""}
    ${mine && mayApprove && ready ? `<div class="approve-sign" data-form-key="${key}">${formErrorLine(key)}
      <p class="sub approve-consent">${a.consent || ""}</p>
      <div class="form-grid">
        ${field({ form: key, name: "signature", id: `${key}-signature`, label: "Your full name", autocomplete: "name", required: true })}
        ${field({ form: key, name: "title", id: `${key}-title`, label: "Title", autocomplete: "organization-title" })}
      </div>
      <div class="form-inline"><button class="btn small" data-action="payapp-approve" data-id="${inv.job_id || ""}" data-inv="${inv.id || ""}" data-stamp="${a.stamp || ""}">Sign ${inv.number}</button>
      ${docusignButton(`data-kind="payapp" data-id="${inv.job_id || ""}" data-inv="${inv.id || ""}" data-stamp="${a.stamp || ""}"`)}</div>
    </div>` : ""}
  </div>`;
}

// "Signed /s/ Ana Ruiz, Project manager · Nov 18, 2026 3:00 PM".
export function signedText(p) {
  return `Signed /s/ ${p.signed_name || p.name}${p.title ? `, ${p.title}` : ""} · ${fmtWhen(p.approved_at, p.approved_on)}`;
}

// The numbers, folded under one line (round 1, item 4): the summary, lines, continuation sheet
// and approval. The fold stays as the person left it (moreDetails).
function numbersHtml(j, inv) {
  // The schedule's lines, as its card counts them: not the retainage held or an unsigned change order.
  const lines = (inv.sov_lines || []).length || (inv.lines || []).filter(l => l.amount_cents > 0 && !l.co_id).length;
  const draft = ["draft", "awaiting_approval"].includes(inv.status);
  const period = draft && j.sov_view && j.sov_view.period && j.sov_view.period.draft && j.sov_view.period.draft.id === inv.id;
  const key = `payapp-numbers-${inv.id}`;
  return `<details class="card payapp-numbers" data-more="${key}"${moreDetails[key] ? " open" : ""}>
      <summary>Show the numbers · ${money(inv.amount_cents)} due · ${lines} line${lines === 1 ? "" : "s"}</summary>
      ${payappSummaryHtml(inv)}
      <div class="card">
        <h2>Lines</h2>
        ${(inv.lines || []).map(l => `<div class="money-row"><span>${l.label}</span><span>${money(l.amount_cents)}</span></div>`).join("")}
        ${inv.progress_notes ? `<p class="payapp-notes"><span class="label">Notes</span> ${inv.progress_notes}</p>` : ""}
        ${period ? `<button class="btn small secondary" data-action="open-job" data-id="${j.id}" data-focus="#sov-card">Change this period's amounts</button>` : ""}
      </div>
      ${continuationHtml(inv, j)}
      <div class="card">
        <h2>Approval</h2>
        ${(inv.signatures || []).map(p => `<div class="money-row"><span class="label">Approved by ${p.name}</span><span>${signedText(p)}</span></div>`).join("")}
        <div class="money-row"><span class="label">${inv.submitted ? "Submitted by" : "Sent by"}</span><span>${inv.approved_by || "—"}</span></div>
        ${inv.submitted ? `<div class="money-row"><span class="label">How it went</span><span>${submittedText(inv)}</span></div>`
          : `<div class="money-row"><span class="label">Sent</span><span>${fmtWhen(inv.sent_at, inv.sent_on)}</span></div>`}
        ${inv.period_to ? `<div class="money-row"><span class="label">Period to</span><span>${fmtDate(inv.period_to)}</span></div>` : ""}
        ${inv.due_on ? `<div class="money-row"><span class="label">Payment due</span><span>${fmtDate(inv.due_on)}</span></div>` : ""}
        <div class="money-row"><span class="label">Received by the client</span><span>${inv.received_at ? `${inv.received_by || "the client"}, ${fmtDateTime(inv.received_at)}` : inv.sent_at ? "Not confirmed yet" : "—"}</span></div>
        ${inv.approved_at ? `<div class="money-row"><span class="label">Approved by the client</span><span>${inv.approved_by_payer || "the client"}, ${fmtDateTime(inv.approved_at)}</span></div>
        <div class="money-row"><span class="label">Payment expected by</span><span>${fmtDate(inv.expected_payment_on)}</span></div>` : ""}
        ${inv.customer_page ? `<p class="sub">The client's page for this pay app: <a href="/api/jobs/${j.id}/payapp/${inv.id}/page" target="_blank" rel="noopener">open it</a>.</p>` : ""}
      </div>
    </details>`;
}

// A fold of this page opened or closed stays that way through a redraw.
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("toggle", (e) => {
  const fold = e.target;
  if (fold && fold.dataset && String(fold.dataset.more || "").startsWith("payapp-numbers-")) moreDetails[fold.dataset.more] = fold.open;
}, true);

// Why Review & send was refused for a fresh look, kept on the page until the next send (or sign out).
let reviewAgain = null;
onSessionEnd(() => { reviewAgain = null; });

// This module's pages, by the name their address opens (routes.js).
export const views = {
  payappDetail() {
    const j = state.jobs.find(x => x.id === currentJobId);
    const inv = j && (j.invoices.find(i => i.id === currentDetailId) || j.invoices[j.invoices.length - 1]);
    if (!j || !inv) return backButton("payapps", "Pay apps") + emptyState("Pay app not found", "The job may have been deleted.", `<button class="btn" data-action="nav" data-view="payapps">Go to Pay apps</button>`);
    const pays = j.payments.filter(p => p.invoice_id === inv.id);
    if (!qboStatus && QBO_READY.has(inv.status)) loadQboStatus();   // for Send to QuickBooks
    const missing = (inv.packet || j.packet || []).filter(p => p.required && !p.present && p.gate !== "soft").length;
    const draft = ["draft", "awaiting_approval"].includes(inv.status);
    const currentDraft = j.invoices.find(i => ["draft", "awaiting_approval"].includes(i.status));
    const fromDaily = draftFromDailyOn(j, inv);
    const copies = (j.payer.copy && unesc(j.payer.copy) !== "None") ? j.payer.copy : "";
    const firstSend = draft && !j.payer.sent_before && !state.jobs.some(x => x.payer_id === j.payer_id && x.invoices.some(i => i.sent_at));
    const noEmail = !j.payer.ap_email;
    // The PDF's From block prints the company's address, phone and licence number (R2-05, Oct 23
    // note 1): a blank one is said here before it goes out, as a warning only.
    const locked = emailUnconfirmed();
    // The client's payment terms set the due date from the day it goes out (R4-04).
    const terms = Number(unesc(String(j.payer.payment_terms_days || ""))) || 0;
    const blocked = !!(missing || softWaiting(inv) || (j.blockers || []).length || ((inv.approval || {}).waiting || []).length || (inv.approval || {}).blocked);
    // Who the email goes to and its subject. For a client who takes pay apps another way these go in
    // the Email it instead fold (another-way.js), so the page doesn't read as if it will be emailed.
    const byEmail = clientTakes(j.payer) === "email" || !may("submit-another-way");
    const emailTo = !draft ? "" : `<div class="money-row"><span class="label">To</span><span>${j.payer.approver ? j.payer.approver + " · " : ""}${j.payer.ap_email || '<span class="blocker">no email yet</span>'}</span></div>
        ${noEmail ? `<div class="send-email" data-form-key="sendemail">${formErrorLine("sendemail")}
          <div class="form-grid">${field({ form: "sendemail", name: "ap_email", id: "send-email", label: "Email for pay apps", helpKey: "ap_email", type: "email", autocomplete: "off", placeholder: "name@example.com" })}</div>
          <button class="btn small secondary" data-action="save-send-email" data-id="${j.payer_id}">Save email</button>
        </div>` : ""}
        <div class="money-row"><span class="label" data-help="copy">Also email (CC)</span><span>${copies || "Nobody"}</span></div>`;
    const emailSubject = !draft ? "" : `<div class="money-row"><span class="label">Subject</span><span>${subjectPreview(j, inv)}</span></div>`;
    // The server's date (domain.payment_due_on): from today, on a business day (Nov 26).
    const dueIso = terms ? unesc((inv.email_preview || {}).due_on || "") || new Date(Date.now() + terms * 86400000).toISOString().slice(0, 10) : "";
    return `
      ${backButton("job", j.name, j.id)}
      <h1>${inv.number}</h1>
      <p class="sub">${invoicePill(inv)} <a href="${pathFor("job", j.id)}" data-action="open-job" data-id="${j.id}">${j.name}</a> · ${money(inv.amount_cents)}</p>
      ${predictedHtml(inv)}
      ${inv.sent_at && inv.status !== "void" ? undeliveredHtml(inv) : ""}
      ${inv.revised_at && draft ? `<p class="notice revised-note">Back to a draft for revision ${fmtDate(inv.revised_at)}. ${reviseText(inv, "Correct it, then approve and send it again.")}</p>` : ""}
      ${inv.revised_at && draft && inv.qbo && inv.qbo.invoice_id ? `<p class="notice qbo-revised-note">QuickBooks invoice will be updated when you send it again: invoice ${inv.qbo.doc_number || inv.qbo.invoice_id} still shows ${money(inv.qbo.total_cents || 0)} until then. Once ${inv.number} has gone, Send to QuickBooks updates that same invoice.</p>` : ""}
      ${fromDaily ? `<p class="sov-daily payapp-daily">Updated from job records on ${fmtDate(fromDaily)}</p>` : ""}
      ${inv.status === "void" && inv.voided_reason ? `<p class="notice pulled-back">Pulled back ${fmtDate(inv.voided_at)}${inv.voided_by ? " by " + inv.voided_by : ""}: ${inv.voided_reason}. ${withdrawText(inv, (what) => `The client was told nothing is due on ${what}.`)}</p>` : ""}
      ${inv.final_override ? `<p class="override-note final-override">${finalOverrideText(inv.final_override)}</p>` : ""}
      ${importedNoteHtml(inv)}
      ${inv.status !== "void" ? submittedHtml(j, inv) : ""}
      <p><a class="btn secondary small" href="/api/jobs/${j.id}/payapp/${inv.id}.pdf" target="_blank" rel="noopener">Open the PDF</a></p>
      ${inv.status !== "void" ? payappFormsHtml(j, inv) : ""}
      ${!draft ? figuresHtml(j, inv) : ""}
      ${QBO_READY.has(inv.status) && !inv.imported ? qboPushHtml(j, inv) : ""}
      ${QBO_READY.has(inv.status) && !inv.imported ? `<p>${qboCsvLink(j.id, inv.id)} <span class="sub">A file to import in QuickBooks: Sales, Invoices, Import invoices.</span></p>` : ""}
      ${inv.status === "void" && currentDraft ? `<p class="notice"><a href="${pathFor("payapp-detail", j.id, currentDraft.id)}" data-action="open-payapp" data-job="${j.id}" data-inv="${currentDraft.id}">Go to the current draft, ${currentDraft.number}</a></p>` : ""}
      ${draft && formOpen.pencilreview === inv.id && inv.pencil_status !== "sent" ? pencilReviewHtml(j, inv, noEmail, locked) : ""}
      ${draft ? `<div class="card send-check">
        <h2>Review &amp; send</h2>
        ${reviewAgain && reviewAgain.jobId === j.id ? `<p class="form-error review-again" role="alert">${esc(reviewAgain.text)}</p>` : ""}
        ${byEmail ? emailTo : ""}
        <div class="money-row"><span class="label">Amount</span><span>${money(inv.amount_cents)}</span></div>
        <div class="money-row"><span class="label">Period to</span><span>${inv.period_to ? fmtDate(inv.period_to) : "—"}</span></div>
        ${terms ? `<div class="money-row"><span class="label">Payment due</span><span>${fmtDate(dueIso)}, ${terms} days after it goes out</span></div>` : ""}
        ${byEmail ? emailSubject : ""}
        ${inv.final ? `<p class="sub final-note">${termText("The final pay app: the PDF is marked FINAL APPLICATION.")}</p>` : ""}
        ${payappRetainageHtml(j, inv)}
        ${missingDocsHtml(j, inv)}
        ${softChecksHtml(j, inv)}
        ${beforeYouSendHtml(j, inv, byEmail)}
        ${complianceSendWarningHtml(j)}
        ${approvalHtml({ ...inv, job_id: j.id })}
        ${companyGapsHtml(state.company)}
        ${retainageZeroHtml(j)}
        ${sendWaysHtml(j, inv, { blocked,
          email: `${byEmail ? "" : emailTo + emailSubject + emailTextHtml(inv)}
        ${firstSend && !noEmail ? `<p class="notice">First pay app to ${j.payer.name}. Check the email above; a typo sends it to a stranger.${can("company") ? ` Change it in <button class="linkish tall" data-action="nav" data-view="playbook">Client playbook</button>.` : ""}</p>` : ""}
        ${noEmail ? `<p class="blocker">${termText("Add the email pay apps go to, then send.")}</p>` : ""}
        ${locked ? confirmFirstHtml(termText("the pay app")) : ""}`,
          button: may("send") ? `<button class="btn" data-action="send" data-id="${j.id}" data-reviewed="${(inv.email_preview || {}).stamp || ""}"${blocked || noEmail || locked ? ' data-blocked="1"' : ""}>Approve & send to ${j.payer.ap_email || "the client"}</button>` : OWNER_SENDS })}
      </div>` : ""}
      ${draft ? figuresHtml(j, inv) : ""}
      ${storedBackupHtml(j, inv)}
      ${supportingDocsHtml(j, inv)}
      ${!draft ? `<div class="card">
        <h2>Payments received</h2>
        ${pays.length ? pays.map(p => paymentLineHtml(j, p)).join("") : `<p class="sub">None yet.</p>`}
        ${(j.payments_taken_off || []).filter(p => p.invoice_id === inv.id).map(p => takenOffLineHtml(j, p)).join("")}
        ${inv.short_pay_cents ? `<p class="sub">Short pay accepted ${fmtDate(inv.short_pay_at)}: ${money(inv.short_pay_cents)} not paid. ${inv.short_pay_reason || ""}</p>` : ""}
        ${inv.status === "partial" && inv.remaining_cents > 0 && !formOpen[`shortpay-${inv.id}`] && may("accept-short-pay") ? `<p class="sub short-pay-row">Paid short, and the rest won't come? <button class="btn small secondary" ${shortPayAttrs(j, inv)}>${shortPayLabel(inv)}</button></p>` : ""}
        ${inv.status === "partial" ? shortPayCardHtml(j, inv) : ""}
      </div>` : ""}
      ${waiverSignedCardHtml(j, inv)}
      ${promptPayPayAppHtml(j, inv)}
      ${emailsHtml(inv)}
      ${numbersHtml(j, inv)}
      ${revisionsHtml(j, inv)}
      ${canPullBack(j, inv) && may("revise") ? `<div class="revise-row">${reviseHtml(j, inv)}</div>` : ""}
      ${canPullBack(j, inv) && may("void-sent") ? `<div class="pull-back-row">${pullBackHtml(j, inv)}</div>` : ""}
    `;
  },
  "payapp-detail": function() { return views.payappDetail(); },
  payapps() {
    let apps = [];
    // A finished job's pay apps are in its job file (J9), not on this working list.
    openJobs(state.jobs).forEach(j => j.invoices.forEach(inv => apps.push({ ...inv, job: j.name, jobId: j.id, jobPacket: j.packet, blockers: ["draft", "awaiting_approval"].includes(inv.status) ? j.blockers : [] })));
    // "Unpaid" (the sent filter) holds every pay app out for payment, part-paid ones too (R3-02).
    const shown = { draft: ["draft", "awaiting_approval"], sent: ["sent", "approved", "partial"] };
    if (payappFilter !== "all") apps = apps.filter(a => (shown[payappFilter] || [payappFilter]).includes(a.status));
    const f = (key, label) => `<button class="${payappFilter === key ? "btn" : "btn secondary"} small" data-action="payapp-filter" data-filter="${key}"${key === "payments" ? ' data-anchor="payments"' : ""} aria-pressed="${payappFilter === key}">${label}</button>`;
    const starts = payAppStarts(state.jobs, perms());
    const picking = formOpen.papick && starts.length > 1;
    return `
      <div class="job-head"><h1>${termText("Pay apps")}</h1>
        ${starts.length ? `<button class="btn small" data-action="payapp-new" aria-expanded="${!!picking}">${termText("New pay app")}</button>` : ""}
      </div>
      ${picking ? `<div class="card" data-form-key="papick">
        ${formErrorLine("papick")}
        <div class="form-row">
          ${field({ form: "papick", name: "job", id: "new-payapp-job", label: "Which job?", value: unesc(defaultJobId(starts.map(s => s.job), payPreselectJob || "")),
            options: [["", "Pick a job…"], ...starts.map(s => [unesc(s.job.id), unesc(s.job.name)])] })}
          <button class="btn small" data-action="payapp-new-open">Continue</button>
          <button class="btn small secondary" data-action="toggle-form" data-form="papick">Cancel</button>
        </div>
      </div>` : ""}
      <div class="filter-bar" role="group" aria-label="Show">${f("all", "All")}${f("draft", "Ready to send")}${f("sent", "Unpaid")}${f("paid", "Paid")}${f("payments", "Payments")}</div>
      ${payappFilter === "payments" ? paymentsListHtml() : apps.length ? `<div class="table-wrap">
        <table>
          <tr><th>Number</th><th>Job</th><th>Amount</th><th>Status</th><th>Supporting documents</th><th>Sent</th><th>Before it can go</th></tr>
          ${apps.slice().reverse().map(a => `<tr>
            <td><a href="${pathFor("payapp-detail", a.jobId, a.id)}" data-action="open-payapp" data-job="${a.jobId}" data-inv="${a.id}">${a.number}</a></td>
            <td><a href="${pathFor("job", a.jobId)}" data-action="open-job" data-id="${a.jobId}">${a.job}</a></td>
            <td class="num">${a.status === "partial" ? owedText(a) : money(a.amount_cents)}</td>
            <td>${invoicePill(a)}</td>
            <td>${paperworkCell(a)}</td>
            <td>${a.sent_at ? fmtDate(sentDay(a)) : "—"}${emailFailed(a.id) ? " · email failed" : ""}</td>
            <td>${a.blockers.join("; ") || "—"}</td>
          </tr>`).join("")}
        </table>
      </div>` : emptyState(payappFilter === "all" ? termText("No pay apps yet") : "None in this view", "", payappFilter !== "all" ? "" : starts.length ? `<button class="btn" data-action="payapp-new">${termText("New pay app")}</button>` : openJobs(state.jobs).length ? "" : `<button class="btn" data-action="onb-newjob">New job</button>`)}
    `;
  },
  // Paperwork is a column of Pay apps now (R6-03); /money/packets still opens it.
  packets() { return views.payapps(); },
};

// Start a pay app on a job the way its own page does (G10): the Progress pay app form while the
// work goes on, or Draft pay app for a job marked done. step comes from payAppStarts.
export async function startPayApp(jobId, step) {
  if (step === "draft") { nav("job", jobId); return post(`/api/jobs/${jobId}/draft`); }
  nav("payapp-new", jobId);   // its own page (Nov 26)
  focusAfterDraw(() => document.querySelector('[data-form-key="progress"] input, [data-form-key="sovprogress"] input:not([disabled])'));
  return null;
}

// What this module's buttons do: ACTIONS[name](el, el.dataset.id, event), merged in views/index.js.
export const actions = {
  // New pay app on the list (G10): with one job to bill its step opens; else pick the job first.
  // Send Draft for Their Review opens this first: nothing is emailed until its own button.
  "pencil-review": (el) => {
    nav("payapp-detail", el.dataset.job, el.dataset.inv);
    formOpen.pencilreview = el.dataset.inv;
    render();
    requestAnimationFrame(() => document.querySelector(".pencil-check")?.scrollIntoView({ block: "start" }));
  },
  "payapp-new": () => {
    const starts = payAppStarts(state.jobs, perms());
    if (starts.length === 1) return startPayApp(starts[0].job.id, starts[0].step);
    formOpen.papick = !formOpen.papick;
    render();
    focusAfterDraw(() => document.getElementById("new-payapp-job"));
    return null;
  },
  "payapp-new-open": () => {
    const jobId = formValues("papick").job;
    const start = payAppStarts(state.jobs, perms()).find(s => unesc(s.job.id) === jobId);
    if (refuseForm("papick", start ? {} : { job: "Pick a job." })) return null;
    payPreselectJob = start.job.id;
    formOpen.papick = false;
    return startPayApp(start.job.id, start.step);
  },
  // What was on the screen goes with it: a pay app changed since asks for a fresh look (reloaded here).
  // A draft replaced since has a new id, so this lands on the one that goes now, with why on the page.
  // It asks first, naming who, how much and the period (round 1, item 5), whatever the page was
  // drawn with: something fixed in another tab can make it go. What can't go yet the server
  // refuses, and its refusal shows under the button (Round 1 hunt).
  "send": async (el, id) => {
    reviewAgain = null;
    const j = state.jobs.find(x => x.id === id);
    const inv = j && j.invoices.find(i => ["draft", "awaiting_approval"].includes(i.status));
    // today: the sender's own day, which the payment terms count from (domain.payment_due_on).
    const body = { reviewed: el.dataset.reviewed || "", today: localDay(new Date()) };
    // A page that shows something in the way (data-blocked: missing documents, a signature, a
    // check) asks the server's checks first (check_only sends nothing), so what stands in the way
    // shows under the button and "Email PA-x?" is asked only of a pay app that can go (Nov 27 hunt).
    if (j && inv) {
      if (el.dataset.blocked === "1") {
        const pre = await post(`/api/jobs/${id}/send`, { ...body, check_only: true }, { quiet: true });
        if (!pre || !pre.ok) return sendRefused(id, pre);
      }
      if (!(await askConfirm(sendConfirmText(j, inv), "Send"))) return null;
    }
    const r = await post(`/api/jobs/${id}/send`, body);
    return sendRefused(id, r);
  },
  // The version shown is the one signed: a draft changed since is refused (B13). The typed full
  // name is the signature (Stephen, 18 Nov).
  "payapp-approve": async (el, id) => {
    const key = `approve-${el.dataset.inv || ""}`;
    const v = formValues(key);
    const name = String(v.signature || "").trim();
    if (refuseForm(key, name.length >= 2 ? {} : { signature: "Type your full name to sign." })) return null;
    const r = await post(`/api/jobs/${id}/payapp-approve`, { invoice_id: el.dataset.inv || "", stamp: el.dataset.stamp || "", signature: name, title: String(v.title || "").trim() }, { formKey: key });
    if (r && r.data && r.data.review_changed) { await load(); render(); }   // show the version there is now
    return r;
  },
  // "Review & send" with no email yet (R1-05): saved to the client's settings, then send unlocks.
  "save-send-email": async (el, id) => {
    const v = formValues("sendemail");
    if (refuseForm("sendemail", EMAIL_PATTERN.test(v.ap_email) ? {} : { ap_email: "Enter the email pay apps go to, like ap@builder.com." })) return;
    await post(`/api/payers/${id}/missing`, { ap_email: v.ap_email }, { formKey: "sendemail" });
  },
  // Short pay (R4-01): the card opens where the button was, or on the pay app's page.
  "short-pay-open": (el) => {
    const { job, inv } = el.dataset;
    const here = (currentView === "job" && currentJobId === job) || (currentView === "payapp-detail" && currentJobId === job && currentDetailId === inv);
    if (!here) nav("payapp-detail", job, inv);
    formOpen[`shortpay-${inv}`] = true;
    render();
    document.getElementById(`shortpay-reason-${inv}`)?.focus();
  },
  "accept-short-pay": async (el, id) => {
    const inv = el.dataset.inv, key = `shortpay-${inv}`;
    const j = state.jobs.find(x => x.id === id);
    const i = j && j.invoices.find(x => x.id === inv);
    const v = formValues(key);
    if (refuseForm(key, v.reason ? {} : { reason: "Enter why it was paid short, like a backcharge for cleanup." })) return;
    if (i && !(await askConfirm(`Accept ${money(i.amount_cents - i.remaining_cents)} on ${unesc(i.number)} as settled? The ${money(i.remaining_cents)} left is no longer owed, and its lien waiver comes due.`, "Accept short pay"))) return;
    await post(`/api/jobs/${id}/accept-short-pay/${inv}`, { reason: v.reason }, { formKey: key, close: key });
  },
  // Pull back a sent pay app (R4-03): a reason, then a confirm, then the client is told.
  "void-sent": async (el, id) => {
    const inv = el.dataset.inv, key = `voidsent-${inv}`;
    const j = state.jobs.find(x => x.id === id);
    const i = j && j.invoices.find(x => x.id === inv);
    const v = formValues(key);
    if (refuseForm(key, v.reason ? {} : { reason: "Enter why you are pulling it back, like a wrong quantity on line 3." })) return;
    const undo = withdrawText(i || { sent_at: "-" }, (what) => `An email to ${esc(sendsTo(j))} says ${what} is withdrawn and nothing is due on it.`);
    if (j && !(await askConfirm(`Pull back ${unesc(i ? i.number : termText("this pay app"))}? ${unesc(undo)}`, "Pull back", true))) return;
    await post(`/api/jobs/${id}/void-sent/${inv}`, { reason: v.reason, ...waiverSaidBody(v) }, { formKey: key, close: key });
  },
  // Revise (domain/revise.py): a reason, a confirm, then it is a draft again.
  revise: async (el, id) => {
    const inv = el.dataset.inv, key = `revise-${inv}`;
    const j = state.jobs.find(x => x.id === id);
    const i = j && j.invoices.find(x => x.id === inv);
    const v = formValues(key);
    if (refuseForm(key, v.reason ? {} : { reason: "Enter what needs correcting, like the quantity on line 3." })) return;
    if (j && !(await askConfirm(`Put ${unesc(i ? i.number : termText("this pay app"))} back to a draft to revise it? The version ${i && i.submitted ? "submitted" : "sent"} stays in its history. ${unesc(reviseText(i || {}, "Nothing is emailed until you send it again."))} ${promptPayReviseText(i)}`.trim(), "Revise"))) return;
    await post(`/api/jobs/${id}/revise/${inv}`, { reason: v.reason }, { formKey: key, close: key, then: (d) => {
      if (!d.draft_change) return;
      // A field total corrected since it went: it was drafted again at that total, or says why it wasn't.
      const draft = (state.jobs.find(x => x.id === id)?.invoices || []).find(x => ["draft", "awaiting_approval"].includes(x.status));
      if (draft && draft.id !== inv && currentView === "payapp-detail" && currentDetailId === inv) nav("payapp-detail", id, draft.id, { replace: true });
      toast(d.draft_change);
    } });
  },
  "open-payapp": (el) => {
    nav("payapp-detail", el.dataset.job, el.dataset.inv);
    if (el.dataset.focus) requestAnimationFrame(() => document.querySelector(el.dataset.focus)?.scrollIntoView({ block: "start" }));
  },
  "payapps-payments": () => { payappFilter = "payments"; nav("payapps"); },
  "payapp-filter": (el) => { payappFilter = el.dataset.filter; render(); },
};
