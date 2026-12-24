// The job page: where it stands, its next step and forms (progress, final pay app, record a payment),
// the pay apps and change orders, and its activity; a finished job shows as its job file (J9). Its other cards have their own modules: job-money.js,
// job-record.js, job-sov.js and job-cos.js (change orders).
import { wentText } from "../submitted.js";
import { esc, unesc, money, centsFrom, percentFrom, dollarsText, fmtDate, fmtDateTime, words, INVOICE_WORDS, invoicePill, emailStatusHtml } from "../format.js";
import { activityAlsoHtml } from "../activity.js";
import { deleteDraftText } from "../payapp-text.js";
import { unpaidPayApps, payAppNames, shortDay, jobPageActions, oneLumpLine, lumpDollars, closeBlockerActions, finalPayAppConfirm, closeoutMissing as closeoutMissingCount, closeoutShown, statusPill, coStatusWords, coOnPayApp, dollarBasis, progressFigures, shortPayable, shortPayLabel, shortPayAttrs, clientTypeLabel, waiverKindLabel } from "../jobs.js";
import { sovProgressHtml } from "../sov.js";
import { pathFor } from "../routes.js";
import { moreButton, askConfirm, focusAfterDraw } from "../dom.js";
import { field, moneyField, formErrorLine, refuseForm, formValues, formDraft, draftValue, clearForm, stillOn } from "../forms.js";
import { termText, actionWords } from "../terms.js";
import { state, me, currentJobId, currentView, formOpen } from "../state.js";
import { may, can, listPage, listPages, listWaiting, DEMO_COMPANY_ID, perms, post, toast, render, jobDetailLoading, jobDetailFailed, backButton, emptyState, nav, moreDetails, notSaved, LEFT } from "../app-core.js";
import { jobFields, jobFieldErrors, savedJobFields, assigneeField } from "./jobs.js";
import { coSignControls, newCoCardHtml, coAmountText } from "./job-cos.js";
import { sovCardHtml, progressDone } from "./job-sov.js";
import { recordCardHtml } from "./job-record.js";
import { retainageReceivedHtml, postAsking } from "./takeoff.js";
import { moneyCardHtml } from "./job-money.js";
import { retainageNoticeHtml } from "./payapps.js";
import { promptPayJobHtml, acceptingHtml, acceptingLine } from "./promptpay.js";
import { playbookMissingHtml, jobPaperworkHtml } from "./job-paperwork.js";
import { postUnlessWaiverOut } from "./waiversigned.js";
import { earlierCardHtml, earlierLinkHtml, lineRetainageHtml, releaseCardHtml } from "./job-payapp-core.js";
import { getJson } from "../net.js";
import { nameOf } from "../savenames.js";

// Notes typed with Progress Pay App or Final Pay App go on that pay app and its PDF (R4-12).
const NOTES_HELP = "Printed under the lines on this pay app and its PDF, so the client sees it.";
let progressMode = "period";   // the progress form takes this draw $ (default), the total done so far $, or % complete (R3-01)
// A one-line schedule billed in dollars instead of its % done (Round 1, item 10).
let lumpInDollars = false;

// The job page on a phone (Round 1, item 13): the long cards start folded, each with a one-line
// summary; on a wider screen they start open. A fold the person opened or closed stays that way
// (moreDetails, kept by data-more across redraws).
export function onPhone() {
  try { return !!(globalThis.matchMedia && globalThis.matchMedia("(max-width: 600px)").matches); } catch (_) { return false; }
}
export function foldOpen(key) {
  return key in moreDetails ? !!moreDetails[key] : !onPhone();
}
const openAttr = (key) => (foldOpen(key) ? " open" : "");

// Who a client email goes to, for a confirmation: "Sam Jones · ap@jones.example" (plain text).
export function sendsTo(j) {
  const p = j.payer || {};
  return unesc(`${p.approver || p.name || "the client"}${p.ap_email ? " · " + p.ap_email : ""}`);
}

// What is owed on a pay app: "$13,725.00", or "$2,000.00 of $5,000.00" once part is paid (R3-02).
export function owedText(i) {
  const left = i.remaining_cents ?? i.amount_cents;
  return left < i.amount_cents ? `${money(left)} of ${money(i.amount_cents)}` : money(i.amount_cents);
}

// Accept short pay (R4-01): why it was short, then Accept. On the job page and the pay app's page.
export function shortPayCardHtml(j, i) {
  const key = `shortpay-${i.id}`;
  if (!formOpen[key]) return "";
  return `<div class="card form-card short-pay" data-form-key="${key}"><h2>Accept short pay on ${i.number}</h2>
    <p class="sub">${i.number} was ${money(i.amount_cents)} and ${money(i.amount_cents - i.remaining_cents)} came in. Accepting marks it paid: the ${money(i.remaining_cents)} left is no longer owed, and its lien waiver comes due.</p>
    ${j.waiver_georgia && (i.waiver_out || (i.retainage_release && j.retainage_waiver_out)) ? `<p class="notice" role="note">A signed lien waiver is with the client. Duracash will stop showing its 90 days. If you may still claim the rest, ask a Georgia attorney first.</p>` : ""}
    ${formErrorLine(key)}<div class="form-row">
      ${field({ form: key, name: "reason", id: `shortpay-reason-${i.id}`, label: "Why it was paid short", required: true, placeholder: "Backcharge for cleanup", wide: true })}
      <button class="btn small" data-action="accept-short-pay" data-id="${j.id}" data-inv="${i.id}">Accept short pay</button>
      <button class="btn small secondary" data-action="toggle-form" data-form="${key}">Cancel</button>
    </div></div>`;
}

// The short-pay buttons for a job's part-paid pay apps, naming the pay app when there are several.
export function shortPayButtons(j) {
  const list = may("accept-short-pay") ? shortPayable(j) : [];
  return list.map(i => `<button class="btn small secondary" ${shortPayAttrs(j, i)}>${list.length > 1 ? i.number + ": " : ""}${shortPayLabel(i)}</button>`).join(" ");
}

// Today on this device, as a date box wants it (YYYY-MM-DD).
function todayIso(d = new Date()) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// The date a new pay app runs to (R4-04): today, or the last sent pay app's when that is later
// (domain.period_to), which is also the earliest the box takes.
function lastPeriod(j) {
  return (j.invoices || []).filter(i => i.period_to && !["void", "draft", "awaiting_approval"].includes(i.status)).map(i => unesc(i.period_to)).sort().pop() || "";
}
// The box starts at the end of the job's pay period (Nov 26: the contract's dates, "16th to the
// 15th"), when it is no more than a month ahead (domain.period_to's limit).
function periodField(form, j) {
  const last = lastPeriod(j), today = todayIso();
  const end = unesc((j.pay_period || {}).to || "");
  const monthAhead = new Date(); monthAhead.setDate(monthAhead.getDate() + 31);
  const usable = end && end >= last && end <= todayIso(monthAhead) ? end : "";
  return field({ form, name: "period_to", id: `${form}-period`, label: "Period to", helpKey: "period_to", type: "date",
    value: usable || (last > today ? last : today), attrs: last ? `min="${last}"` : "" });
}

// The box the progress form shows for its mode, by request key.
const progressInput = () => progressMode === "percent" ? "percent" : progressMode === "total" ? "completed_cents" : "period_cents";

// The progress form's "This pay app: ..." line, from what is typed (R3-01).
function progressPreviewText(j, typed = draftValue("progress", progressInput(), "")) {
  const head = termText("This pay app");
  if (!String(typed).trim()) return `${head}: enter an amount above.`;
  const f = progressFigures(j, progressMode, typed);
  if (f.error) return `${head}: ${f.error}`;
  return f.retained ? `${head}: ${money(f.gross)} less retainage ${money(f.retained)} = ${money(f.net)}.` : `${head}: ${money(f.net)}.`;
}

// The progress card for a job billed in dollars: where the job stands, three ways to say how
// far it got, what the pay app comes to, and "All of it" for the last one.
function progressFormHtml(j, openDraft, lump = null) {
  const { base, total } = dollarBasis(j);
  const pctBilled = total ? Math.round(base * 100 / total) : 0;
  if (lump && progressMode === "percent") progressMode = "period";
  const mode = (key, label) => `<button class="${progressMode === key ? "btn" : "btn secondary"} small" data-action="progress-mode" data-mode="${key}" aria-pressed="${progressMode === key}">${label}</button>`;
  const input = progressMode === "percent"
    ? field({ form: "progress", name: "percent", id: "progress-pct", label: "% complete", suffix: "%", inputmode: "decimal", help: "How much of the whole contract is done." })
    : progressMode === "total"
      ? moneyField({ form: "progress", name: "completed_cents", id: "progress-amt", label: "Total done so far ($)", help: "All the work done to date, not just this draw." })
      : moneyField({ form: "progress", name: "period_cents", id: "progress-draw", label: "This draw ($)", help: "The work done since the last pay app, before retainage." });
  return `<div class="card form-card" data-form-key="progress"><h2>${termText("Progress pay app")}</h2>
    <p class="sub progress-context">Billed so far ${money(base)} of ${money(total)} contract (${pctBilled}%).</p>
    ${openDraft && openDraft.pencil_status !== "sent" ? `<p class="sub">This replaces ${openDraft.number} (${money(openDraft.amount_cents)}). Its number and supporting documents stay.</p>` : ""}
    <div class="filter-bar progress-modes" role="group" aria-label="Enter">${mode("period", "This draw $")}${mode("total", "Total done so far $")}${lump ? "" : mode("percent", "% complete")}</div>
    ${formErrorLine("progress")}<div class="form-row">
      ${input}
      ${periodField("progress", j)}
      ${field({ form: "progress", name: "notes", id: "progress-notes", label: "What was completed (optional)", wide: true, help: NOTES_HELP })}
    </div>
    <p class="progress-preview" id="progress-preview" aria-live="polite">${progressPreviewText(j)}</p>
    <div class="form-inline">
      <button class="btn small" data-action="progress" data-id="${j.id}">${termText("Draft progress pay app")}</button>
      ${lump ? `<button class="linkish" data-action="progress-dollars" data-off="1">Bill by % done instead</button>` : ""}
      ${may("done") ? `<button class="linkish" data-action="progress-all">${termText("All of it: Final pay app")}</button>` : ""}
    </div></div>`;
}

// The pay app's latest email didn't go out (light_snapshot's email_failures).
export function emailFailed(invoiceId) {
  return (state.email_failures || []).some(e => e.payapp_invoice_id === invoiceId);
}

// What happened on the job, newest first (UI/UX Option B): actions from the audit trail and
// emails with what became of them, 50 at a time.
// Called Activity (J7) so it isn't taken for Where this job stands.
// Folded, with how many entries and the latest; open, the 5 latest and Show all (Round 1, item 13).
const ACTIVITY_SHOWN = 5;
function jobHistoryHtml(j) {
  const page = listPage("timeline", j.id);
  const all = page ? page.entries : [];
  const rows = moreDetails["job-activity-all"] ? all : all.slice(0, ACTIVITY_SHOWN);
  const total = page ? Math.max(page.total || 0, all.length) : 0;
  const last = all[0];
  const summary = !page ? (listPages.timeline?.failed ? "Couldn't load" : "") : total ? `${total} ${total === 1 ? "entry" : "entries"} · last: ${last.kind === "email" ? "Email" : actionWords(last.action)} ${shortDay(last.at)}` : "Nothing yet";
  return `<details class="card job-history" data-more="job-activity"${openAttr("job-activity")}>
    <summary><h2>Activity</h2><span class="sub">${summary}</span></summary>
    ${rows.length ? `<ol class="timeline">${rows.map(e => `<li>
        <span class="pill${e.kind === "email" ? " copper" : ""}">${e.kind === "email" ? "Email" : actionWords(e.action)}</span> ${e.text}
        <div class="sub">${fmtDateTime(e.at)}${e.who ? " · " + e.who : ""}${e.kind === "email" ? ` · to ${e.to} · ${emailStatusHtml(e)}` : ""}</div>
        ${activityAlsoHtml(e)}
      </li>`).join("")}</ol>${rows.length < all.length ? `<p><button class="btn small secondary" data-action="activity-all">Show all</button></p>` : moreButton("timeline", page)}`
      : !page ? listWaiting("timeline") : `<p class="sub">Nothing has happened on this job yet.</p>`}
  </details>`;
}

// Where this job stands (J7): its stage on one line, then the dates that matter this month. Both
// come from the server (domain.job_stage, job_key_dates).
export function standingCardHtml(j) {
  const stage = j.stage;
  const dates = j.key_dates || [];
  if (!stage && !dates.length) return "";
  return `<section class="card job-standing" aria-labelledby="standing-h">
      <h2 id="standing-h">Where this job stands</h2>
      ${stage ? `<ol class="stage-line">${stage.steps.map(s => `<li class="stage-step ${s.state}"${s.state === "current" ? ' aria-current="step"' : ""}>${termText(s.label)}${s.key === "in_progress" && s.state === "current" && stage.pct_billed ? `, ${stage.pct_billed}% billed` : ""}</li>`).join("")}</ol>` : ""}
      ${dates.length ? `<dl class="key-dates">${dates.map(d => `<div><dt>${termText(d.label)}</dt><dd>${fmtDate(d.date)}</dd></div>`).join("")}</dl>` : ""}
    </section>`;
}

// A finished job's file (J9): what it came to, then every pay app with its PDF, the payments,
// change orders and waivers sent; the job record and the activity follow on the page.
function archiveHtml(j) {
  const m = j.money;
  const live = (j.invoices || []).filter(i => !i.replaced && !(i.status === "void" && !i.sent_at));
  // The pay apps' waivers and each retainage release's, and every payment with the retainage paid
  // (Round 1 acceptance, item 26), oldest first.
  const waivers = [...(j.invoices || []).flatMap(i => (i.partial_waivers || []).filter(w => !w.not_needed).map(w => ({ what: `${i.number}, part payment`, kind: w.kind, at: w.at }))),
    ...(j.invoices || []).filter(i => i.waiver_sent_at && i.status !== "partial").map(i => ({ what: i.number, kind: i.waiver_kind, at: i.waiver_sent_at })),
    ...(j.retainage_waivers || []).filter(r => r.waiver_sent_at).map(r => ({ what: `Retainage${r.amount_cents ? " " + money(r.amount_cents) : ""}`, kind: r.kind, at: r.waiver_sent_at }))]
    .sort((a, b) => String(a.at).localeCompare(String(b.at)));
  const received = [...(j.payments || []).map(p => ({ at: p.matched_at, cents: p.amount_cents, reference: p.reference, what: "" })),
    ...(j.retainage_payments || []).map(p => ({ at: p.at, cents: p.amount_cents, reference: p.reference, what: "Retainage" }))]
    .sort((a, b) => String(a.at).localeCompare(String(b.at)));
  const row = (k, v) => `<div class="money-row"><span class="label">${k}</span><span>${v}</span></div>`;
  return `<div class="detail-grid job-archive">
      <div class="card">
        <h2>Job file</h2>
        ${row("Contract", money(m.contract_cents))}
        ${row("Signed change orders", money(m.approved_co_cents))}
        ${row("Contract total", money(m.contract_total_cents))}
        ${row("Billed", money(m.billed_cents))}
        ${row("Received", money(m.collected_cents))}
        ${row("Retainage released", money(m.retainage_received_cents))}
        ${row("Started", `${j.started_on ? fmtDate(j.started_on) : "—"} ${may("edit") ? `<button class="linkish" data-action="toggle-form" data-form="editstart" aria-expanded="${!!formOpen.editstart}">${formOpen.editstart ? "Cancel" : "Change"}</button>` : ""}`)}
        ${formOpen.editstart && may("edit") ? `<div class="form-row" data-form-key="editstart">${formErrorLine("editstart")}${jobFields("editstart", "es", j).started_on}
          <button class="btn small" data-action="save-start" data-id="${j.id}">Save start date</button></div>` : ""}
        ${row("Finished", fmtDate(j.closed_at || j.completed_at))}
        ${closeoutOverrideNote(j)}
        ${can("sensitive_docs") ? `<div class="form-inline"><a class="btn secondary small" href="/api/jobs/${j.id}/archive/job-file.zip" download>Download job file</a></div>`
          : `<p class="sub">The job file holds the payroll and waivers, so downloading it needs the permission "See payroll and sensitive documents".</p>`}
      </div>
      <div class="card">
        <h2>${termText("Pay apps")}</h2>
        ${live.length ? live.map(i => `<div class="list-item"><strong>${i.number}</strong> ${invoicePill(i)} <span class="num">${money(i.amount_cents)}</span>
          <div class="sub row-sub">${i.sent_at ? wentText(i) : "not sent"}${i.received_at ? " · received " + fmtDate(i.received_at) : ""}${i.sent_at && i.status !== "void" ? ` · <a href="/api/jobs/${j.id}/payapp/${i.id}.pdf" target="_blank" rel="noopener">PDF</a>` : ""}</div></div>`).join("") : `<p class="sub">None.</p>`}
        <h2 class="h2-gap">Payments received</h2>
        ${received.length ? received.map(p => `<div class="list-item">${fmtDate(p.at)} · ${p.what ? p.what + " · " : ""}${money(p.cents)}${p.reference ? ` · ${p.reference}` : ""}</div>`).join("") : `<p class="sub">None.</p>`}
        <h2 class="h2-gap">Change orders</h2>
        ${(j.change_orders || []).length ? j.change_orders.map(co => `<div class="list-item">CO ${co.number} · ${co.title} · ${coAmountText(co)} <span class="pill">${coStatusWords(co.status)}</span></div>`).join("") : `<p class="sub">None.</p>`}
        <h2 class="h2-gap">Waivers sent</h2>
        ${waivers.length ? waivers.map(w => `<div class="list-item">${w.what} · ${waiverKindLabel(w.kind)} · ${fmtDate(w.at)}</div>`).join("")
          : j.waiver_sent_at ? `<div class="list-item">${j.waiver_kind || "Waiver"} · ${fmtDate(j.waiver_sent_at)}</div>` : `<p class="sub">None.</p>`}
      </div>
    </div>`;
}

// The job page's buttons come from jobs.js (jobPageActions); the sample company also gets the
// QuickBooks sample.
function jobActions(j) {
  return jobPageActions(j, { demo: !!(me && me.company_id === DEMO_COMPANY_ID), perms: perms() });
}

// One job-page button. A rare or destructive one is smaller, and still shown.
function actionButton(a) {
  return `<button class="btn secondary small${a.danger ? " danger-text" : ""}" ${a.attrs}>${a.label}</button>`;
}

// The banner (Yusuf, 10 Nov): only while the job has something to do now. What the pay app is
// missing, then each task as its own button; a task this person may not take is listed without one.
export function jobTasksHtml(tasks, blockers) {
  if (!tasks.length && !blockers.length) return "";
  return `<section class="task-card${blockers.length ? " is-blocked" : ""}" aria-label="To do">
      ${blockers.length ? `<ul class="blocker-list">${blockers.map(b => `<li>${b}</li>`).join("")}</ul>` : ""}
      ${tasks.length ? `<div class="task-actions">${tasks.map(t => t.allowed
        ? `<button class="btn task-action" ${t.attrs}>${t.label}</button>`
        : `<span class="task-waiting">${t.label}</span>`).join("")}</div>` : ""}
    </section>`;
}

// The four buttons, side by side, each its own colour; then the occasional ones in one row.
export function jobActionsHtml(main, others = []) {
  if (!main.length && !others.length) return "";
  return `<section class="job-actions" aria-label="Actions">
      ${main.length ? `<div class="main-actions">${main.map(a => `<button class="btn main-action main-${a.key}" ${a.enabled ? a.attrs : "disabled"}>${a.label}</button>`).join("")}</div>` : ""}
      ${others.length ? `<div class="more-actions">${others.map(actionButton).join("")}</div>` : ""}
    </section>`;
}

// The progress form's preview follows what is typed, without a redraw.
export function updateProgressPreview() {
  const j = state.jobs.find(x => x.id === currentJobId);
  const line = document.getElementById("progress-preview");
  const box = document.querySelector(`[data-form-key="progress"] [data-field="${progressInput()}"]`);
  if (j && line && box) line.textContent = unesc(progressPreviewText(j, box.value));
}

// Picking another pay app in Record a payment fills in what is still owed on it.
export function prefillPaymentAmount(invoiceId) {
  const j = state.jobs.find(x => x.id === currentJobId);
  const inv = j && j.invoices.find(i => unesc(i.id) === invoiceId);
  const box = document.getElementById("match-amt");
  if (!inv || !box) return;
  const line = document.getElementById("match-accept");
  if (line) line.textContent = unesc(acceptingLine(inv));
  box.value = dollarsText(inv.remaining_cents ?? inv.amount_cents);
  (formDraft.match ||= {}).amount_cents = box.value;
}

// This module's pages, by the name their address opens (routes.js).
// Finish job while closeout documents are missing (Stephen, 10 Nov, decision 4): the reason, then Finish job.
function closeOverrideHtml(j) {
  const missing = (j.closeout_missing || []).join(", ");
  return `<div class="card form-card close-override" data-form-key="closeoverride"><h2>Finish without closeout documents</h2>${formErrorLine("closeoverride")}
    <p class="blocker">Missing: ${missing}.</p>
    <div class="form-row">
      ${field({ form: "closeoverride", name: "closeout_override", id: "close-override-reason", label: "Why it can finish without them", required: true, wide: true })}
      <button class="btn small" data-action="close-override" data-id="${j.id}">Finish job</button>
      <button class="btn small secondary" data-action="toggle-form" data-form="closeoverride">Cancel</button>
    </div></div>`;
}

// The override, on the job file: who, when and why (as "I have this" on a pay app).
export function closeoutOverrideNote(j) {
  const o = j.closeout_override;
  if (!o) return "";
  return `<p class="override-note closeout-override">Finished without ${(o.missing || []).join(", ") || "closeout documents"}. Override by ${o.by}, ${fmtDateTime(o.at)}: ${o.reason}</p>`;
}

export const views = {
  // Progress pay app, on its own page (Stephen, Nov 26): the schedule of values' lines filled in
  // from the job records within the pay period, or the dollar form for a job without one.
  "payapp-new"() {
    const j = state.jobs.find(x => x.id === currentJobId);
    if (!j && jobDetailLoading === currentJobId) return backButton("jobs", "Open jobs") + `<p class="sub">Loading the job…</p>`;
    if (!j || j.closed) return backButton("jobs", "Open jobs") + emptyState("Job not found", "It may have been finished or deleted.", `<button class="btn" data-action="nav" data-view="jobs">Go to Jobs</button>`);
    const openDraft = (j.invoices || []).find(i => ["draft", "awaiting_approval"].includes(i.status));
    const lump = oneLumpLine(j);
    const sovForm = !!(j.sov_view && j.sov_view.present) && !(lump && lumpInDollars);
    const p = j.pay_period;
    const head = `${backButton("job", j.name, j.id)}
      <h1>${termText("Progress pay app")}</h1>
      <p class="sub"><a href="${pathFor("job", j.id)}" data-action="open-job" data-id="${j.id}">${j.name}</a>${p ? ` · pay period ${fmtDate(p.from)} to ${fmtDate(p.to)}` : ""}${j.payapp_due_on ? ` · due to ${j.payer.name} ${fmtDate(j.payapp_due_on)}` : ""}</p>`;
    if (j.work_status === "complete") return `${head}<p class="sub">The work is marked done: draft the final pay app from the job page.</p>`;
    if (openDraft && openDraft.retainage_release) return `${head}<p class="sub">${openDraft.number} is a retainage release draft. Send or delete it, then record progress.</p>`;
    return `${head}
      ${sovForm ? sovProgressHtml(j, periodField("sovprogress", j), formErrorLine("sovprogress"),
        lump ? `<p class="form-inline"><button class="linkish" data-action="progress-dollars">Bill by dollars instead</button></p>` : "") : progressFormHtml(j, openDraft, lump)}`;
  },
  job() {
    const j = state.jobs.find(x => x.id === currentJobId);
    if (!j && jobDetailLoading === currentJobId) return backButton("jobs", "Open jobs") + `<p class="sub">Loading the job…</p>`;
    if (!j && jobDetailFailed === currentJobId) return backButton("jobs", "Open jobs") + emptyState("Couldn't load this job", "Check your connection, then try again.", `<button class="btn" data-action="nav" data-view="job" data-id="${esc(currentJobId)}">Try again</button>`);
    if (!j) return backButton("jobs", "Open jobs") + emptyState("Job not found", "It may have been deleted, or the link belongs to another company.", `<button class="btn" data-action="nav" data-view="jobs">Go to Jobs</button>`);
    const m = j.money;
    const openDraft = j.invoices.find(i => ["draft", "awaiting_approval"].includes(i.status));
    const openForPay = j.invoices.filter(i => ["sent", "approved", "partial"].includes(i.status) || i.refund_owed_cents);
    const closeout = closeoutShown(j) ? j.closeout_packet : [];
    const closeoutMissing = closeoutMissingCount(j);
    const { main, tasks, blockers, others } = jobActions(j);
    const hasPayApps = j.invoices.some(i => i.status !== "void");
    const ejf = jobFields("editjob", "ej", j);
    // A one-line schedule can be billed in dollars instead (the dollar form, sent as the line's % done).
    const lump = oneLumpLine(j);
    const sovForm = !!(j.sov_view && j.sov_view.present) && !(lump && lumpInDollars);
    // What the actions above already offer isn't offered again beside Before you can finish (item 6).
    const shown = new Set([...main.filter(a => a.enabled), ...tasks.filter(t => t.allowed), ...others].map(a => a.attrs));
    const head = `
      ${j.closed ? backButton("history", "Job history") : backButton("jobs", "Open jobs")}
      <div class="job-head">
        <div>
          <h1>${j.name}</h1>
          <p class="sub">${statusPill(j)} ${j.code} · ${j.address} · ${j.payer.name} <span class="client-type">${clientTypeLabel(j.payer)}</span></p>
        </div>
        ${j.closed ? (may("reopen") && !formOpen.reopen ? `<button class="btn secondary small" data-action="toggle-form" data-form="reopen" aria-expanded="false">Add more work</button>` : "")
          : `<div class="form-inline"><button class="btn secondary" data-action="daily-for-job" data-id="${j.id}">New job record</button>
          ${may("edit") ? `<button class="btn secondary small" data-action="toggle-form" data-form="editjob" aria-expanded="${!!formOpen.editjob}">${formOpen.editjob ? "Cancel" : "Edit job"}</button>` : ""}</div>`}
      </div>`;
    // A finished job is its job file (J9): what it came to, its papers and its activity. Add more
    // work opens the same job again, so its record stays in one place (Finish and reopen jobs, with a reason).
    if (j.closed) return `${head}
      ${formOpen.reopen && may("reopen") ? `<div class="card reopen-card" data-form-key="reopen"><h2>Add more work</h2>${formErrorLine("reopen")}<div class="form-row">
          ${field({ form: "reopen", name: "reason", id: "reopen-reason", label: "What is the new work?", required: true, placeholder: "The owner added a backsplash", wide: true })}
          <button class="btn small" data-action="reopen" data-id="${j.id}">Add more work</button>
          <button class="btn small secondary" data-action="toggle-form" data-form="reopen">Cancel</button></div></div>` : ""}
      ${standingCardHtml(j)}
      ${archiveHtml(j)}
      ${recordCardHtml(j, foldOpen("job-records"))}
      ${sovCardHtml(j, foldOpen("job-sov"))}
      ${jobHistoryHtml(j)}
    `;
    return `
      ${head}
      ${formOpen.editjob && may("edit") ? `
        <div class="card" data-form-key="editjob">
          <h2>Edit job</h2>
          ${formErrorLine("editjob")}
          <div class="form-grid">
            ${ejf.name}
            ${ejf.address}
            ${ejf.contract_number}
            ${(hasPayApps || (j.sov_view && j.sov_view.present)) && !(j.sov_view && j.sov_view.contract_follows) ? "" : ejf.contract_cents}
            ${ejf.retainage_pct}
            ${ejf.started_on}
            ${ejf.anticipated_end_on}
            ${ejf.period_end_day}
            ${assigneeField("editjob", "ej", j.assignee_id)}
          </div>
          <p class="sub">${hasPayApps && !(j.sov_view && j.sov_view.contract_follows) ? "The contract amount is fixed once a pay app exists; use a change order. A new retainage applies from the next pay app; those sent keep theirs. " : ""}The client's type and where pay apps go: <button class="linkish" data-action="nav" data-view="playbook">Client playbook</button>. ${earlierLinkHtml(j)}</p>
          <div class="form-inline">
            <button class="btn" data-action="save-job" data-id="${j.id}">Save changes</button>
            ${j.can_delete && may("delete") ? `<button class="btn secondary danger-text" data-action="delete-job" data-id="${j.id}" data-name="${j.name}"${j.invoices.length ? ` data-drafts="${j.invoices.length}"` : ""}>Delete job</button>` : ""}
          </div>
        </div>` : ""}
      ${retainageNoticeHtml(j)}
      ${playbookMissingHtml(j)}
      ${standingCardHtml(j)}
      ${jobTasksHtml(tasks, blockers)}
      ${jobActionsHtml(main, others)}
      ${formOpen.sentback ? `<div class="card form-card" data-form-key="sentback"><h2>${termText("Client sent pay app back")}</h2>${formErrorLine("sentback")}<div class="form-row">
        ${field({ form: "sentback", name: "reason", id: "learn-reason", label: "Why they sent it back", placeholder: "For example: needs a revised schedule of values", wide: true })}
        <button class="btn small" data-action="learn" data-id="${j.id}">Save to the client playbook</button>
        <button class="btn small secondary" data-action="toggle-form" data-form="sentback">Cancel</button></div></div>` : ""}
      ${formOpen.pencilchanges ? `<div class="card form-card" data-form-key="pencilchanges"><h2>Client wants changes</h2><div class="form-inline"><input id="pencil-note" data-field="note" value="${esc(draftValue("pencilchanges", "note"))}" placeholder="What to change: quantities, change orders, missing items" class="grow"><button class="btn small" data-action="pencil-changes" data-id="${j.id}">Save</button></div></div>` : ""}
      ${formOpen.done && may("done") ? `<div class="card form-card" data-form-key="done"><h2>${termText("Final pay app")}</h2>${formErrorLine("done")}<div class="form-row">
        ${field({ form: "done", name: "notes", id: "done-notes", label: "Anything to note? (optional)", wide: true, help: NOTES_HELP })}
        ${periodField("done", j)}
        ${unpaidPayApps(j).length ? `<p class="blocker">${payAppNames(unpaidPayApps(j))} ${unpaidPayApps(j).length === 1 ? "is" : "are"} not paid yet.</p>
          ${field({ form: "done", name: "unpaid_reason", id: "done-unpaid", label: "Why the final pay app goes now", wide: true, required: true })}` : ""}
        ${openDraft && openDraft.pencil_status !== "sent" ? `<p class="sub">${openDraft.number} becomes the final pay app. Its number and supporting documents stay.</p>` : ""}
        <button class="btn small" data-action="done" data-id="${j.id}">${termText("Draft final pay app")}</button></div></div>` : ""}
      ${formOpen.closeoverride && may("close") ? closeOverrideHtml(j) : ""}
      ${formOpen.match ? `<div class="card form-card" data-form-key="match"><h2>Record a payment</h2>${openForPay.length ? `${formErrorLine("match")}<div class="form-row">
        ${field({ form: "match", name: "invoice_id", id: "match-inv", label: "Pay app", oneAsText: true, options: openForPay.map(i => [unesc(i.id), `${unesc(i.number)} · ${owedText(i)} · ${INVOICE_WORDS[unesc(i.status)] || unesc(i.status)}`]) })}
        ${moneyField({ form: "match", name: "amount_cents", id: "match-amt", label: "Amount received ($)", cents: (openForPay.find(i => i.id === draftValue("match", "invoice_id", "")) || openForPay[0]).remaining_cents })}
        ${field({ form: "match", name: "received_on", id: "match-date", label: "Date received", type: "date", value: todayIso(), attrs: `max="${todayIso()}"` })}
        ${field({ form: "match", name: "reference", id: "match-ref", label: "Check or reference no. (optional)", placeholder: "CHK 2207" })}
        <button class="btn small" data-action="match" data-id="${j.id}">Record</button></div>
        ${acceptingHtml(openForPay.find(i => unesc(i.id) === draftValue("match", "invoice_id", "")) || openForPay[0])}
        ${shortPayable(j).length && may("accept-short-pay") ? `<p class="sub short-pay-row">Paid short, and the rest won't come? ${shortPayButtons(j)}</p>` : ""}` : `<p class="sub">No sent pay app is waiting for payment.</p>`}</div>` : ""}
      ${shortPayable(j).map(i => shortPayCardHtml(j, i)).join("")}
      ${formOpen.retcredit ? `<div class="card form-card" data-form-key="retcredit"><h2>Take a signed credit off the retainage</h2>${formErrorLine("retcredit")}<p class="sub">No money is recorded as received. If this finishes the job, the final lien waiver comes due.</p><div class="form-row">
        ${moneyField({ form: "retcredit", name: "amount_cents", id: "retcredit-amt", label: "Amount ($)", cents: ((j.close_blocker_items || []).find(b => b.kind === "overbilled") || {}).creditable_cents || 0 })}
        ${field({ form: "retcredit", name: "reason", id: "retcredit-reason", label: "What was agreed", placeholder: "CO 3's credit comes off retainage" })}
        <button class="btn small" data-action="retainage-credit" data-id="${j.id}">Save</button></div></div>` : ""}
      ${formOpen.retpay ? `<div class="card form-card" data-form-key="retpay"><h2>Record retainage paid</h2>${formErrorLine("retpay")}<div class="form-row">
        ${moneyField({ form: "retpay", name: "amount_cents", id: "retpay-amt", label: "Retainage received ($)", cents: j.money.retainage_open_cents })}
        ${field({ form: "retpay", name: "reference", id: "retpay-ref", label: "Reference", placeholder: "Check no. or QuickBooks id" })}
        <button class="btn small" data-action="retainage-paid" data-id="${j.id}">Record</button></div></div>` : ""}
      ${formOpen.newco ? newCoCardHtml(j) : ""}
      ${j.work_status === "complete" && (j.close_blocker_items || []).length ? `
        <section class="card close-blockers" aria-labelledby="close-blockers-h">
          <h2 id="close-blockers-h">Before you can finish this job</h2>
          <ul class="close-blocker-list">${j.close_blocker_items.map(b => `<li data-blocker="${b.kind}"><span>${termText(b.text)}</span><span class="form-inline">${closeBlockerActions(j, b, perms()).filter(a => !shown.has(a.attrs)).map((a, n) => `<button class="btn small${n ? " secondary" : ""}" ${a.attrs}>${a.label}</button>`).join("")}</span></li>`).join("")}</ul>
          ${formOpen.overbilled ? `<div data-form-key="overbilled">${formErrorLine("overbilled")}<div class="form-inline"><input id="overbilled-reason" data-field="reason" value="${esc(draftValue("overbilled", "reason"))}" placeholder="What was done, like refund check 1044" aria-label="What was done about the overbilling" class="grow"><button class="btn small" data-action="overbilling-settled" data-id="${j.id}">Save</button></div></div>` : ""}
        </section>` : ""}
      <div class="detail-grid">
        ${moneyCardHtml(j, foldOpen("job-money"), onPhone())}
        <div class="card">
          <h2>${termText("Pay apps")}</h2>
          ${j.invoices.length ? j.invoices.filter(i => !i.replaced).map(i => {  // a draft replaced by a progress correction stays in the history only
            const pkt = i.packet || j.packet || [];
            const missing = pkt.filter(p => p.required && !p.present && p.gate !== "soft").length;
            const pencil = i.pencil_status ? ` · draft ${i.pencil_status === "sent" ? "with client" : words(i.pencil_status)}${i.pencil_note ? ": " + i.pencil_note : ""}` : "";
            return `<div class="list-item row-link">
              <div><a href="${pathFor("payapp-detail", j.id, i.id)}" data-action="open-payapp" data-job="${j.id}" data-inv="${i.id}"><strong>${i.number}</strong></a> ${invoicePill(i)} <span class="num">${money(i.amount_cents)}</span>
              <div class="sub row-sub">${i.status === "void" ? (i.voided_reason ? "Pulled back: " + i.voided_reason : "Deleted") : missing ? `${missing} supporting document${missing === 1 ? "" : "s"} missing` : (i.packet || []).some(p => p.override) ? "Supporting documents in, with an override" : "Supporting documents complete"}${i.sent_at ? " · " + wentText(i) : ""}${emailFailed(i.id) ? " · email failed" : ""}${i.received_at ? " · received " + fmtDate(i.received_at) : ""}${i.approved_by && i.sent_at ? (i.submitted ? " · recorded by " : " · sent by ") + i.approved_by : ""}${i.due_on && ["sent", "approved", "partial"].includes(i.status) ? " · due " + fmtDate(i.due_on) : ""}${i.short_pay_cents ? " · short pay " + money(i.short_pay_cents) : ""}${pencil}</div></div>
            </div>`;
          }).join("") : `<p class="sub">${termText("No pay apps yet.")}</p>`}
          ${closeout.length ? `<div class="list-item row-link"><div><a href="${pathFor("packet-detail", j.id, "closeout")}" data-action="open-packet" data-job="${j.id}" data-inv="closeout"><strong>Closeout documents</strong></a> <span class="sub">${m.retainage_open_cents > 0 ? "needed before held-back money is paid · " : ""}${closeoutMissing ? closeoutMissing + " missing" : "complete"}</span></div></div>` : ""}
          <h2 class="h2-gap">Change orders</h2>
          ${j.change_orders.length ? j.change_orders.map(co => `
            <div class="list-item">CO ${co.number} · ${co.title} · ${coAmountText(co)} <span class="pill ${co.status === "approved" ? "green" : co.status === "withdrawn" ? "" : "amber"}">${coStatusWords(co.status)}</span>${co.included_in_billing ? ` <span class="sub">${termText(coOnPayApp(j, co) ? "on a pay app" : "on the next pay app")}</span>` : ""}
              ${coSignControls(j, co, !co.included_in_billing && !(openDraft && openDraft.pencil_status === "sent") && co.amount_cents > 0 && may("include-co") ? `<button class="btn small secondary" data-action="include-co" data-id="${j.id}" data-co="${co.id}">Bill now (send waits for signature)</button>` : "")}
            </div>`).join("") : `<p class="sub">None.</p>`}
        </div>
      </div>
      ${earlierCardHtml(j)}
      ${retainageReceivedHtml(j)}
      ${releaseCardHtml(j)}
      ${sovCardHtml(j, foldOpen("job-sov"))}
      ${lineRetainageHtml(j)}
      ${promptPayJobHtml(j)}
      ${jobPaperworkHtml(j, foldOpen("job-docs"))}
      ${recordCardHtml(j, foldOpen("job-records"))}
      ${jobHistoryHtml(j)}
    `;
  },
};

// What this module's buttons do: ACTIONS[name](el, el.dataset.id, event), merged in app.js.
export const actions = {
  "draft": (el, id) => post(`/api/jobs/${id}/draft`),
  // This draw goes to the server as period_cents, which it adds to what is billed; the total and
  // the percent go as the total done so far (R3-01).
  "progress": async (el, id) => {
    const j = state.jobs.find(x => x.id === id);
    const v = formValues("progress");
    const input = progressInput();
    const line = lumpInDollars && oneLumpLine(j);
    if (line) {
      // One lump-sum line in dollars: its % done and the exact dollars, in one request (item 10).
      const d = lumpDollars(j, progressMode, v[input]);
      if (refuseForm("progress", d.error ? { [input]: d.error } : {})) return;
      await post(`/api/jobs/${id}/sov-progress`, { done: { [line.id]: d.done }, amounts: { [line.id]: d.amount }, notes: v.notes || "", period_to: v.period_to || "" },
        { formKey: "progress", close: "progress", then: () => { lumpInDollars = false; progressDone(id); } });
      return;
    }
    const f = progressFigures(j, progressMode, v[input]);
    if (refuseForm("progress", f.error ? { [input]: f.error } : {})) return;
    await post(`/api/jobs/${id}/progress`, { [f.field]: f.field === "period_cents" ? f.period : f.completed, notes: v.notes, period_to: v.period_to || "" },
      { formKey: "progress", close: "progress", then: () => progressDone(id) });
  },
  // Progress pay app opens its own page (Stephen, Nov 26), not a form inside the job page.
  "progress-open": (el, id) => {
    nav("payapp-new", id);
    focusAfterDraw(() => document.querySelector('[data-form-key="progress"] input, [data-form-key="sovprogress"] input:not([disabled])'));
  },
  // A one-line schedule: the dollar form, or back to its % done.
  "progress-dollars": (el) => { lumpInDollars = !el.dataset.off; progressMode = "period"; render(); document.querySelector('[data-form-key="progress"] [data-money], [data-sovp]')?.focus(); },
  "activity-all": () => { moreDetails["job-activity-all"] = true; render(); },
  "progress-mode": (el) => { progressMode = el.dataset.mode; render(); document.querySelector('[data-form-key="progress"] [data-money], #progress-pct')?.focus(); },
  // "All of it": the Final Pay App form instead, which drafts the final pay app for the rest.
  "progress-all": () => {
    const id = currentJobId;
    clearForm("progress");
    if (currentView === "payapp-new") nav("job", id);   // the Final pay app form is on the job page
    formOpen.done = true;
    render();
    focusAfterDraw(() => document.getElementById("done-notes"));
  },
  "done": async (el, id) => {
    const j = state.jobs.find(x => x.id === id);
    const v = formValues("done");
    // An earlier pay app unpaid: the final one takes a reason, kept as an override (decision 6).
    if (j && unpaidPayApps(j).length && refuseForm("done", v.unpaid_reason ? {} : { unpaid_reason: `Enter why the final pay app goes while ${payAppNames(unpaidPayApps(j))} ${unpaidPayApps(j).length === 1 ? "is" : "are"} unpaid.` })) return;
    // Says the amount before anything changes. A refusal is the server's own, shown by the post below.
    const here = stillOn("done"), res = await getJson(`/api/jobs/${encodeURIComponent(id)}/final-preview`);
    if (!here()) { toast(notSaved(nameOf(`/api/jobs/${id}/done`).what, [LEFT], "drafted")); return; }
    if (!res.ok && res.status !== 409) { toast("Couldn't work out the amount. Nothing was changed."); return; }
    if (res.ok) {
      const { text, button } = finalPayAppConfirm(j || {}, res.data);
      if (!(await askConfirm(text, button))) return;
    }
    await post(`/api/jobs/${id}/done`, { notes: v.notes || "", period_to: v.period_to || "", ...(v.unpaid_reason ? { unpaid_reason: v.unpaid_reason } : {}) }, { formKey: "done", close: "done" });
  },
  // From a page with no job open, such as Payments: the job, with Record a payment's form open.
  "record-payment": (el, id) => {
    nav("job", id);
    formOpen.match = true;
    render();
    focusAfterDraw(() => document.getElementById("match-amt"));
  },
  "retainage-paid": async (el, id) => {
    const v = formValues("retpay");
    const amount = centsFrom(v.amount_cents);
    if (refuseForm("retpay", amount.error || amount.cents <= 0 ? { amount_cents: "Enter the retainage received in dollars, like 2,425." } : {})) return;
    await postAsking(`/api/jobs/${id}/retainage-paid`, { amount_cents: amount.cents, reference: v.reference }, { formKey: "retpay", close: "retpay" });
  },
  // Sent from its review screen on the pay app, which shows what goes (payapps.js).
  "pencil": async (el, id) => {
    await post(`/api/jobs/${id}/pencil`, {}, { then: () => { formOpen.pencilreview = false; } });
  },
  "pencil-fixed": (el, id) => post(`/api/jobs/${id}/pencil-fixed`, {}, { said: "Asked for signatures." }),
  "pencil-agreed": (el, id) => post(`/api/jobs/${id}/pencil-response`, { agreed: true }),
  "retainage-credit": async (el, id) => {
    const v = formValues("retcredit");
    const amount = centsFrom(v.amount_cents);
    if (refuseForm("retcredit", amount.error || amount.cents <= 0 ? { amount_cents: "Enter the amount in dollars, like 5,000." } : {})) return;
    await post(`/api/jobs/${id}/retainage-credit`, { amount_cents: amount.cents, reason: v.reason || "" }, { formKey: "retcredit", close: "retcredit" });
  },
  "overbilling-settled": (el, id) => post(`/api/jobs/${id}/overbilling-settled`, { reason: formValues("overbilled").reason || "" }, { formKey: "overbilled", close: "overbilled" }),
  "pencil-changes": async (el, id) => {
    const note = (document.getElementById("pencil-note")?.value || "").trim();
    if (!note) { toast("Say what the client wants changed."); document.getElementById("pencil-note")?.focus(); return; }
    await post(`/api/jobs/${id}/pencil-response`, { agreed: false, note }, { formKey: "pencilchanges", close: "pencilchanges" });
  },
  // Add more work (J9): the finished job opens again, with a reason in its activity.
  "reopen": async (el, id) => {
    const v = formValues("reopen");
    if (refuseForm("reopen", v.reason ? {} : { reason: "Enter the new work, like the owner added a backsplash." })) return;
    await post(`/api/jobs/${id}/reopen`, { reason: v.reason }, { formKey: "reopen", close: "reopen" });
  },
  // A finished job's start date, corrected on its job file (J8).
  "save-start": async (el, id) => {
    const v = formValues("editstart");
    if (refuseForm("editstart", v.started_on ? {} : { started_on: "Enter the start date." })) return;
    await post(`/api/jobs/${id}/edit`, { started_on: v.started_on }, { formKey: "editstart", close: "editstart" });
  },
  "undo-done": async (el, id) => {
    const j = state.jobs.find(x => x.id === id);
    const draft = j && j.invoices.find(i => ["draft", "awaiting_approval"].includes(i.status));
    if (!(await askConfirm(`Undo done on ${unesc(j ? j.name : "the job")}? ${draft ? `The final draft ${unesc(draft.number)} is deleted and the` : "The"} job goes back to in progress at what is billed.`, "Undo done", true))) return;
    await post(`/api/jobs/${id}/undo-done`);
  },
  "void-draft": async (el, id) => {
    if (!(await askConfirm(deleteDraftText(state.jobs.find(x => x.id === id) || {}), "Delete draft", true))) return;
    await post(`/api/jobs/${id}/void-draft`);
  },
  "match": async (el, id) => {
    const v = formValues("match");
    const amount = centsFrom(v.amount_cents);
    const errors = {};
    if (amount.error || amount.cents <= 0) errors.amount_cents = "Enter the payment amount in dollars, like 9,500.";
    if (!v.received_on) errors.received_on = "Enter the date received.";
    if (refuseForm("match", errors)) return;
    await postAsking(`/api/jobs/${id}/match-payment`, { amount_cents: amount.cents, reference: v.reference, invoice_id: v.invoice_id || "", received_on: v.received_on },
      { formKey: "match", close: "match" });
  },
  "import-qbo": (el, id) => post(`/api/jobs/${id}/import-qbo`),
  "close": async (el, id) => {
    const j = state.jobs.find(x => x.id === id);
    // Missing closeout documents take an override with a reason, recorded like "I have this"
    // (Stephen, 10 Nov, decision 4; a warning before): the job page asks for it.
    if (j && (j.closeout_missing || []).length) {
      if (currentJobId !== id) nav("job", id);
      formOpen.closeoverride = true;
      render();
      focusAfterDraw(() => document.getElementById("close-override-reason"));
      return;
    }
    if (!(await askConfirm(`Finish ${unesc(j ? j.name : "the job")}? It moves to Job history and no more payments can be recorded.`, "Finish job"))) return;
    await post(`/api/jobs/${id}/close`);
  },
  "close-override": async (el, id) => {
    const v = formValues("closeoverride");
    if (refuseForm("closeoverride", v.closeout_override ? {} : { closeout_override: "Enter why the job can finish without them." })) return;
    await post(`/api/jobs/${id}/close`, { closeout_override: v.closeout_override }, { formKey: "closeoverride", close: "closeoverride" });
  },
  "learn": async (el, id) => {
    const v = formValues("sentback");
    await post(`/api/jobs/${id}/learn-rejection`, { reason: v.reason || "" }, { formKey: "sentback", close: "sentback" });
  },
  "open-job": (el, id) => {
    nav("job", id);
    if (el.dataset.focus) requestAnimationFrame(() => document.querySelector(el.dataset.focus)?.scrollIntoView({ block: "start" }));
  },
  "save-job": async (el, id) => {
    const v = formValues("editjob");
    // The address goes as its four boxes (J1); the server builds the one line from them.
    const body = { name: v.name, street: v.street, city: v.city, state: v.state, zip: v.zip, contract_number: v.contract_number };
    if (v.started_on) body.started_on = v.started_on;
    if ("anticipated_end_on" in v) body.anticipated_end_on = v.anticipated_end_on;
    if ("period_end_day" in v) body.period_end_day = v.period_end_day;
    if ("assignee_id" in v) body.assignee_id = v.assignee_id;
    const errors = jobFieldErrors(v, savedJobFields(state.jobs.find(x => x.id === id)));
    if ("contract_cents" in v) {
      const amount = centsFrom(v.contract_cents);
      if (amount.error || amount.cents <= 0) errors.contract_cents = v.contract_cents && amount.error ? amount.error : "Enter the contract amount, like 48,500.";
      body.contract_cents = amount.cents;
    }
    if ("retainage_pct" in v) {
      const ret = v.retainage_pct ? percentFrom(v.retainage_pct) : { value: 0, error: "" };
      if (ret.error || !Number.isInteger(ret.value) || ret.value > 20) errors.retainage_pct = "Enter a whole percent from 0 to 20.";
      body.retainage_pct = ret.value;
    }
    if (refuseForm("editjob", errors)) return;
    await postUnlessWaiverOut(`/api/jobs/${id}/edit`, body, { formKey: "editjob", close: "editjob" });
  },
  "delete-job": async (el, id) => {
    const billed = el.dataset.drafts ? "Nothing was billed: its pay apps are deleted drafts." : "It has no pay apps, so nothing billed is lost.";
    if (!(await askConfirm(`Delete ${unesc(el.dataset.name || "this job")}? ${billed} Its record and notes go too.`, "Delete the job", true))) return;
    await postUnlessWaiverOut(`/api/jobs/${id}/delete`, {}, { then: () => nav("jobs") }, "Delete the job");
  },
};
