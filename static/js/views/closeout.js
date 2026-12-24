// Money, Closeout: lien waivers by pay app and the money held back (retainage), and each job's
// waiver page.
import { money, centsFrom, fmtDate, unesc } from "../format.js";
import { WAIVER_KINDS, waiverKindLabel, waiverTypeWords, waiverHint, waiverSendForm, waiverPick, waiverPicked, waiverAskText, waiverStageText, retainageAskWaits, retainageFacts, daysAgoText, openJobs } from "../jobs.js";
import { pathFor } from "../routes.js";
import { askConfirm } from "../dom.js";
import { moneyField, field, formErrorLine, refuseForm, formValues, clearForm } from "../forms.js";
import { termText } from "../terms.js";
import { state, currentJobId } from "../state.js";
import { may, perms, post, load, render, showRefused, backButton, emptyState, nav } from "../app-core.js";
import { OWNER_SENDS, emailUnconfirmed, confirmFirstHtml } from "./money.js";
import { sendsTo } from "./job.js";
import { waiverChecklistHtml, waiverFormHtml } from "./paperwork.js";

// Georgia: the final waiver on file went with a request that was paid (gawaivers.waiver_signed_view).
const waiverAgain = (j) => `The final waiver in the closeout documents went with the retainage request of ${j.retainage_waiver_again}, which was paid. If this is for other money, attach a new waiver first.`;

// Ask for retainage from Closeout (M24): only once the job is marked done; an amount box, blank
// for all of it.
function retainageAskHtml(j) {
  const key = `retask-${j.id}`;
  if (j.work_status !== "complete") return `<span class="sub">After Final pay app.</span>`;
  if (!may("retainage")) return `<span class="sub">An owner asks for it.</span>`;
  // chase_retainage waits the client's days between contacts after the last request.
  const asked = retainageAskWaits(j);
  if (asked) return `<span class="sub">Asked ${fmtDate(asked.last)}. Ask again from ${fmtDate(asked.due)}.</span>`;
  // An unconditional waiver in the closeout documents (M14): an owner asks with the reason.
  const unconditional = j.closeout_unconditional || [];
  const owner = perms().owner;
  return `<div class="retainage-ask" data-form-key="${key}">${formErrorLine(key)}
    ${unconditional.length ? `<p class="blocker">An unconditional waiver is in the closeout documents: ${unconditional.map(r => r.label).join(", ")}. It gives up your lien rights before you are paid.${owner ? "" : " Only an owner can ask for retainage with it."}</p>` : ""}
    ${j.retainage_waiver_again ? `<p class="sub">${waiverAgain(j)}</p>` : ""}
    <div class="form-inline">
    ${moneyField({ form: key, name: "amount_cents", id: `${key}-amt`, label: "Amount ($), blank for all" })}
    ${unconditional.length && owner ? field({ form: key, name: "unconditional_override", id: `${key}-why`, label: "Why it goes with the request" }) : ""}
    ${unconditional.length && !owner ? "" : `<button class="btn small" data-action="retainage" data-id="${j.id}">Ask for retainage</button>`}</div></div>`;
}

// The signed waiver on file that would go as this type, as the server found it for each (domain.waivers_on_file).
function waiverOnFile(byKind, kind) {
  const f = (byKind || {})[kind];
  return { onFile: !!f && !f.which, which: !!f && !!f.which, record: f ? f.label : "", recordId: f ? unesc(f.record_id) : "", byKind };
}

// Everything that owes or owed a lien waiver on a job (M20): each paid pay app, each retainage
// release, and an older job-level one (Earlier payment). {inv | release | legacy, kind, amount,
// due, sent, sent_at, label, picked (the type picked in its list, else kind), onFile, record (the signed waiver that would go out), which (it isn't
// said which pay app it is for, B1), notNeeded (the reason none goes out through Duracash, B2)}.
export function waiverRows(j) {
  const rows = [];
  const owed = (byKind, inv, release) => { const picked = waiverPicked(j, inv, release); return { picked, ...waiverOnFile(byKind, picked) }; };
  for (const inv of j.invoices || []) {
    // Each part payment's waiver already settled (decision 5), then the one owed now.
    for (const pw of inv.partial_waivers || []) {
      rows.push({ inv, label: `${inv.number}, part payment`, amount: pw.cents, due: false, sent_at: pw.not_needed ? null : pw.at,
        kind: pw.not_needed ? "" : unesc(pw.kind || ""), onFile: false, which: false, record: "", recordId: "", notNeeded: pw.not_needed ? pw.reason || "Not needed" : "" });
    }
    const off = inv.waiver_not_needed;
    if (!inv.waiver_due && !inv.waiver_sent && !off) continue;
    const part = inv.status === "partial";
    if (part && (inv.waiver_sent || off)) continue;   // in partial_waivers above
    const stage = (inv.waiver_stages && inv.waiver_stages.unconditional) || {};
    rows.push({ inv, label: part ? `${inv.number}, part payment` : inv.number,
      amount: inv.waiver_amount_cents != null ? inv.waiver_amount_cents : inv.amount_cents - (inv.short_pay_cents || 0), due: !inv.waiver_sent && !off,
      sent_at: inv.waiver_sent_at, kind: inv.waiver_sent ? unesc(inv.waiver_kind || "") : off ? "" : waiverPick(j, inv),
      ...owed(stage.by_kind, inv, null),
      notNeeded: off ? off.reason || "Not needed" : "" });
  }
  for (const release of j.retainage_waivers || []) {
    const off = release.waiver_not_needed;
    rows.push({ release, label: `Retainage released ${fmtDate(release.at)}`, amount: release.amount_cents, due: !release.waiver_sent && !off,
      sent_at: release.waiver_sent_at, kind: unesc(release.kind || ""),
      ...owed(release.by_kind, null, release), notNeeded: off ? off.reason || "Not needed" : "" });
  }
  const lw = j.legacy_waiver;   // the older job-level waiver still owed (domain._paperwork_view)
  if (lw) {
    rows.push({ legacy: true, label: "Earlier payment", amount: null, due: true, sent_at: null, kind: waiverPick(j),
      ...owed(lw.by_kind, null, null), notNeeded: "" });
  } else if (!rows.length && (j.waiver_due || j.waiver_sent || j.waiver_not_needed)) {
    const off = j.waiver_not_needed;
    rows.push({ label: "Earlier payment", amount: null, due: !j.waiver_sent && !off, sent_at: j.waiver_sent_at, kind: "", onFile: true,
      notNeeded: off ? off.reason || "Not needed" : "" });
  }
  return rows;
}

// The row's id: its pay app's or release's, or "job" for the earlier payment (domain.EARLIER_PAYMENT).
function rowId(r) { return r.inv ? r.inv.id : r.release ? r.release.id : "job"; }

// "Take a photo" and "Choose file" for the signed waiver of one row: its type (the one picked in the
// row's own list, when it has one: inbox.js pick-files), and the pay app or
// release it is for (B1), so it can't go out for another.
function uploadButtons(j, kind, forId = "") {
  const also = `data-waiver-kind="${kind}" data-waiver-pick="${forId || "job"}"${forId ? ` data-waiver-for="${forId}"` : ""}`;
  return `<div class="form-inline">
    <button class="btn small" data-action="pick-files" data-job="${j.id}" data-kind="waiver" ${also} data-capture="1">Take a photo</button>
    <button class="btn small secondary" data-action="pick-files" data-job="${j.id}" data-kind="waiver" ${also}>Choose file</button>
  </div>`;
}

// A signed waiver is on the job record but not said to be for any pay app while several owe one
// (B1): pick which, then it can be sent. Each row has its own picker (the same waiver can show
// on several rows), and the earlier job-level payment is a choice too.
function waiverForHtml(j, r, rows) {
  const key = `wfor-${r.recordId}-${rowId(r)}`;
  const options = rows.filter(x => x.due && (x.inv || x.release || x.legacy)).map(x =>
    `<option value="${rowId(x)}"${rowId(x) === rowId(r) ? " selected" : ""}>${x.label}</option>`).join("");
  return `<div data-form-key="${key}">${formErrorLine(key)}
    <p class="blocker">${r.record} is in the job records. More than one waiver is due: say which one it is for, then send.</p>
    <div class="form-inline"><select id="${key}" aria-label="Which pay app this signed waiver is for">${options}</select>
    <button class="btn small" data-action="waiver-for" data-id="${j.id}" data-record="${r.recordId}" data-row="${rowId(r)}" data-kind="${r.picked}">This waiver is for it</button></div></div>`;
}

// What one row's picked type would send, or a way to add it.
function waiverFileHtml(j, r, rows) {
  if (!r.due) return "";
  return `${!j.summary && r.which && r.recordId && may("waiver") ? waiverForHtml(j, r, rows) : ""}
            ${!j.summary && !r.onFile && !r.which ? `<p class="blocker">${waiverAskText(r.picked)}</p>${uploadButtons(j, r.kind, rowId(r))}` : ""}
            ${r.onFile && r.record ? `<p class="sub">Sends ${r.record} from the job records.</p>` : ""}`;
}
// Another type picked in a row's list: its line follows, in place.
export function waiverTypeChanged(key, kind) {
  const box = document.querySelector(`[data-waiver-file="${key}"]`);
  const j = state.jobs.find(x => x.id === currentJobId);
  const rows = box && j ? waiverRows(j) : [];
  const r = rows.find(x => x.due && rowId(x) === key);
  if (r) box.innerHTML = waiverFileHtml(j, { ...r, picked: kind, ...waiverOnFile(r.byKind, kind) }, rows);
}

// The way out (B2): no waiver goes out through Duracash for this payment, with the reason, kept
// and shown. The server keeps it in the activity log.
function waiverNotNeededHtml(j, r) {
  const key = `wnn-${r.inv ? r.inv.id : r.release ? r.release.id : "job"}`;
  return `<details class="waiver-not-needed"><summary>Not needed, or handed over outside Duracash…</summary>
    <div data-form-key="${key}">${formErrorLine(key)}<div class="form-row">
      ${field({ form: key, name: "reason", id: `${key}-reason`, label: "Why no waiver goes out through Duracash", placeholder: "Handed the signed form to the owner on site", wide: true })}
      <button class="btn small secondary" data-action="waiver-not-needed" data-id="${j.id}"${r.inv ? ` data-inv="${r.inv.id}"` : ""}${r.release ? ` data-release="${r.release.id}"` : ""}>Mark not needed</button>
    </div></div></details>`;
}

// This module's pages, by the name their address opens (routes.js).
export const views = {
  waiverDetail() {
    const j = state.jobs.find(x => x.id === currentJobId);
    if (!j) return backButton("waivers", "Closeout") + emptyState("Waiver not found", "The job may have been deleted.", `<button class="btn" data-action="nav" data-view="waivers">Go to Closeout</button>`);
    const locked = emailUnconfirmed();
    const rows = waiverRows(j);
    const owed = rows.some(r => r.due);
    const first = rows.find(r => r.due);
    const payApps = (j.invoices || []).filter(i => i.status !== "void" && i.waiver_stages);
    return `
      ${backButton("waivers", "Closeout")}
      <h1>Closeout: ${j.name}</h1>
      <div class="card">
        <h2>What the client needs</h2>
        <p>${j.waiver_standard || j.payer.packet || "See the Client playbook."}</p>
      </div>
      <div class="card send-check">
        <h2>Waivers due</h2>
        ${owed && j.payer.ap_email ? `<div class="money-row"><span class="label">To</span><span>${j.payer.approver ? j.payer.approver + " · " : ""}${j.payer.ap_email}</span></div>` : ""}
        ${owed && !j.payer.ap_email ? `<p class="blocker">Add the email pay apps go to in <button class="linkish" data-action="nav" data-view="playbook">Client playbook</button>, then send.</p>` : ""}
        ${owed && locked ? confirmFirstHtml("the waiver") : ""}
        ${rows.length ? rows.map(r => `<div class="list-item waiver-row">
            <div><strong>${r.label}</strong>${r.amount != null ? " · " + money(r.amount) : ""} · ${r.due ? `<span class="pill amber">Due</span>` : r.notNeeded ? `<span class="pill">Not needed</span> ${r.notNeeded}` : `sent ${fmtDate(r.sent_at)}${r.kind ? " · " + waiverKindLabel(r.kind) : ""}`}</div>
            <div data-waiver-file="${rowId(r)}">${waiverFileHtml(j, r, rows)}</div>
            ${r.due ? (may("waiver") ? waiverSendForm(j, r.inv || null, false, r.release || null) + (j.summary ? "" : waiverNotNeededHtml(j, r)) : OWNER_SENDS) : ""}
          </div>`).join("")
          : `<p class="sub">${termText("No waiver is due yet. One is due after each paid pay app.")}</p>`}
      </div>
      ${first ? `<div class="card">${waiverChecklistHtml(j, first.kind, first.inv || null, first.amount)}</div>` : ""}
      <div class="card">${waiverFormHtml(j, first ? first.kind : "", first && (first.inv || first.release) ? rowId(first) : "")}</div>
      ${payApps.length ? `<div class="card">
        <h2>${termText("By pay app")}</h2>
        <div class="table-wrap"><table>
          <tr><th>${termText("Pay app")}</th><th>Before payment</th><th>After payment</th></tr>
          ${payApps.map(i => `<tr><td>${i.number}</td><td>${waiverStageText(i.waiver_stages.conditional)}</td><td>${waiverStageText(i.waiver_stages.unconditional)}</td></tr>`).join("")}
        </table></div>
      </div>` : ""}
    `;
  },
  "waiver-detail": function() { return views.waiverDetail(); },
  // Closeout (R6-01): the lien waivers, one row per pay app and per retainage release (M20), and
  // the money held back. /money/retainage opens the same page at the held-back part.
  waivers() {
    // A finished job's waivers and releases are in its job file (J9).
    const jobs = openJobs(state.jobs);
    const states = [...new Set(jobs.map(j => unesc(j.waiver_law || "")))], oneState = states.length === 1 ? states[0] : states.some(s => !s || s === "GA") ? "" : states[0] || "";
    const rows = jobs.flatMap(j => waiverRows(j).map(r => ({ j, r })));
    rows.sort((a, b) => (b.r.due - a.r.due));
    const open = jobs.filter(j => j.money.retainage_open_cents > 0);
    return `
      <h1>Closeout</h1>
      <section class="card closeout-waivers" aria-labelledby="closeout-waivers-h">
        <h2 id="closeout-waivers-h">Lien waivers</h2>
        <details class="waiver-hints"><summary>Which type?</summary>
          <ul>${Object.entries(WAIVER_KINDS).map(([k, v]) => `<li><strong>${v}.</strong> ${waiverHint(k, oneState)}</li>`).join("")}</ul>
        </details>
        ${rows.length ? `<div class="table-wrap">
          <table>
            <tr><th>Job</th><th>${termText("Pay app")}</th><th>Type</th><th>Amount</th><th>Status</th><th>Action</th></tr>
            ${rows.map(({ j, r }) => `<tr>
                <td><a href="${pathFor("waiver-detail", j.id)}" data-action="open-waiver" data-id="${j.id}">${j.name}</a></td>
                <td>${r.label}</td>
                <td>${r.notNeeded ? "—" : r.kind ? waiverKindLabel(r.kind) : "Not chosen yet"}</td>
                <td class="num">${r.amount != null ? money(r.amount) : "—"}</td>
                <td>${r.due ? `<span class="pill amber">Due</span>` : r.notNeeded ? `<span class="pill">Not needed</span>` : `<span class="pill green">Sent</span>`}</td>
                <td>${r.due ? `<button class="btn small" data-action="open-waiver" data-id="${j.id}">Choose type and send</button>` : "—"}</td>
              </tr>`).join("")}
          </table>
        </div>` : emptyState("No waivers due")}
      </section>
      <section class="card closeout-retainage" id="closeout-retainage" aria-labelledby="closeout-retainage-h">
        <h2 id="closeout-retainage-h">Held back, still owed</h2>
        ${open.length ? `<div class="table-wrap">
          <table>
            <tr><th>Job</th><th>Held back</th><th>Done</th><th>Times asked</th><th>Last asked</th><th>Holding it up</th><th>Next</th><th>Contact</th></tr>
            ${open.map(j => {
              const missing = j.closeout_missing || [];   // labels (domain.closeout_missing)
              const f = retainageFacts(j);
              return `<tr>
                <td><a href="${pathFor("job", j.id)}" data-action="open-job" data-id="${j.id}">${j.name}</a></td>
                <td class="num">${money(j.money.retainage_open_cents)}</td>
                <td>${f.doneDays != null ? daysAgoText(f.doneDays) : "Not yet"}</td>
                <td class="num">${f.asked}</td>
                <td>${f.last ? `${fmtDate(f.last.toISOString())}<div class="sub row-sub">${daysAgoText(f.askedDays)}</div>` : "—"}</td>
                <td>${missing.length ? missing.join(", ") : (j.work_status === "complete" ? "Closeout documents complete" : "Job still in progress")}</td>
                <td>${j.work_status === "complete" && missing.length ? `<button class="btn small" data-action="open-packet" data-job="${j.id}" ${j.closeout_packet && j.closeout_packet.length ? `data-inv="closeout"` : ""}>Open closeout documents</button>` : retainageAskHtml(j)}</td>
                <td>${j.payer.approver}<div class="sub row-sub"><a href="mailto:${j.payer.ap_email}">${j.payer.ap_email}</a></div></td>
              </tr>`;
            }).join("")}
          </table>
        </div>` : emptyState("Nothing held back")}
      </section>
    `;
  },
  retainage() { return views.waivers(); },
};

// What this module's buttons do: ACTIONS[name](el, el.dataset.id, event), merged in views/index.js.
export const actions = {
  // A person approves each waiver (M21). A file that doesn't match what it goes as (blank, other
  // wording, another job or amount, a scan) warns: those looks come first, each for what it names
  // (accept. 67, 76), read with nothing sent; then one confirm names the type, what it covers and
  // who gets it (Round 1 acceptance, item 17). A final waiver while money is still to come is
  // refused with no way past it (decision 6).
  "waiver": async (el, id) => {
    const key = el.dataset.release || el.dataset.inv || "job";
    const kind = document.getElementById(`waiver-kind-${key}`)?.value;
    const j = state.jobs.find(x => x.id === id);
    const body = { ...(el.dataset.inv ? { invoice_id: el.dataset.inv } : {}), ...(el.dataset.release ? { release_id: el.dataset.release } : {}), ...(kind ? { kind } : {}) };
    const said = {};
    let r = await post(`/api/jobs/${id}/waiver`, { ...body, check_only: true }, { quiet: true, ownRefusal: true });
    while (r && r.mine && r.data && r.data.look_warning) {
      if (!(await askConfirm(r.data.error, r.data.confirm_label || "I opened it and it's right", true))) return;
      said.looked_at = r.data.record_id;
      r = await post(`/api/jobs/${id}/waiver`, { ...body, ...said, check_only: true }, { quiet: true, ownRefusal: true });
    }
    // Anything else it can't go for, or a check that didn't come back: say why and stop. The send
    // only ever follows the confirm.
    if (!r || !r.ok) { if (r && r.status === 409 && r.mine) showRefused(r.data, el); return; }
    if (j) {
      const row = waiverRows(j).find(x => x.due && rowId(x) === key) || waiverRows(j).find(x => x.due);
      const what = row ? `${unesc(row.label)}${row.amount != null ? ", " + money(row.amount) : ""}` : j.name;
      if (!(await askConfirm(`Email the signed ${waiverTypeWords(kind || (row && row.kind) || "")} waiver for ${what} to ${sendsTo(j)}?`, "Send the waiver"))) return;
    }
    await post(`/api/jobs/${id}/waiver`, { ...body, ...said }, { then: () => clearForm(`waiver-${key}`) });
  },
  // All of the retainage, or the part typed in the box, once the job is done (M24).
  "retainage": async (el, id) => {
    const j = state.jobs.find(x => x.id === id);
    const key = `retask-${id}`, form = document.querySelector(`[data-form-key="${key}"]`);
    const open = j ? j.money.retainage_open_cents : 0;
    let cents = null;
    if (form) {
      const typed = String(formValues(key).amount_cents || "").trim();
      const a = centsFrom(typed);
      if (typed && (a.error || a.cents <= 0)) { refuseForm(key, { amount_cents: "Enter the retainage to ask for in dollars, like 5,000." }); return; }
      if (typed && a.cents > open) { refuseForm(key, { amount_cents: `Enter no more than the ${money(open)} held.` }); return; }
      if (typed) cents = a.cents;
    }
    const part = cents != null && cents < open;
    const why = form ? String(formValues(key).unconditional_override || "").trim() : "";
    if (j && form && (j.closeout_unconditional || []).length && !why) { refuseForm(key, { unconditional_override: "Enter why it goes with the request, or take it off the closeout documents." }); return; }
    if (j && !(await askConfirm(`Email a request for ${part ? `${money(cents)} of the ${money(open)}` : `the ${money(open)}`} retainage to ${sendsTo(j)}?${j.retainage_waiver_again ? ` ${unesc(waiverAgain(j))}` : ""}`, "Send the request", !!why))) return;
    const r = await post(`/api/jobs/${id}/retainage`, { ...(cents != null ? { amount_cents: cents } : {}), ...(why ? { unconditional_override: why } : {}) }, form ? { formKey: key } : {});
    // What the closeout documents were read as goes on the page: the question, or the owner's reason.
    if (r && r.data && (r.data.waiver_question || r.data.unconditional_waiver)) { await load(); render(); }
  },
  "open-waiver": (el, id) => nav("waiver-detail", id),
  // Say which paid pay app or release a signed waiver is for (B1), keeping its type.
  "waiver-for": async (el, id) => {
    const key = `wfor-${el.dataset.record}-${el.dataset.row}`;
    const forId = document.getElementById(key)?.value || "";
    await post(`/api/jobs/${id}/waiver-type/${el.dataset.record}`, { kind: el.dataset.kind, for_id: forId }, { formKey: key });
  },
  // No waiver through Duracash for this payment (B2): a reason is needed, and it is kept.
  "waiver-not-needed": async (el, id) => {
    const key = `wnn-${el.dataset.inv || el.dataset.release || "job"}`;
    const reason = String(formValues(key).reason || "").trim();
    if (!reason) { refuseForm(key, { reason: "Enter why no waiver goes out through Duracash, like handed to the owner on site." }); return; }
    await post(`/api/jobs/${id}/waiver-not-needed`, { reason, ...(el.dataset.inv ? { invoice_id: el.dataset.inv } : {}), ...(el.dataset.release ? { release_id: el.dataset.release } : {}) },
      { formKey: key });
  },
};
