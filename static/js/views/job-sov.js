// The job page's schedule of values: the card, the editor, pasted rows, and line-by-line progress.
import { esc, unesc, money, fmtDate, commaProblem } from "../format.js";
import { mayTake } from "../jobs.js";
import { sovMilli, lumpDone, sovCents, sovBp, sovExtend, sovMarkup, fmtQty, blankSovLine, sovLineProblem, sovFixedNote, sovPeriodHtml, sovLostLines, progressEstimate, progressEstimateHtml } from "../sov.js";
import { postJson, sendFile } from "../net.js";
import { askConfirm, focusAfterDraw, savingAttrs } from "../dom.js";
import { whileSaving, savesForm, isGoing } from "../saving.js";
import { field, formValues, formErrorLine, refuseForm, refuseCommas, clearForm } from "../forms.js";
import { termText } from "../terms.js";
import { state, onSessionEnd, currentView, currentJobId } from "../state.js";
import { perms, post, toast, render, nav } from "../app-core.js";
import { qtyImportForJob } from "./data.js";
import { takeRead, sheetHtml, columnsParam, offerFrom, offerStill, offerHtml, carryFrom, carryBlocked, readBefore, billedOn, MAX_SHEET_FILE } from "../sovfile.js";
import { carryEarlier } from "./job-payapp-core.js";
import { keepsForm, plain, startTyped, saveTyped, dropTyped, isLive, isArriving, typedFor, pickedUp, putBackSafely, texts, rowsOf, mapOf, textOf, lostState, typedSent, keepAside, dropAside } from "../typed.js";
import { typedLineHtml, typedWaitingHtml, typedGoneHtml, looseHtml } from "../typedline.js";
import { scheduleAgainst, sameSchedule } from "../typedsov.js";


export let sovDraft = null; // schedule-of-values editor: { jobId, lines: [{id,item,description,quantity,unit,rate}], op_pct, warnings } (raw text, not escaped)
// Signed out: a schedule being typed is that company's.
let sovCorrecting = null; // the line whose field total is being corrected: { jobId, lineId }
let sovReadingName = "";  // and what is being read
let sovReading = null;    // the draft a paste or a file is being read for: a second read waits for the first
let sovOffer = null;      // what the sheet just saved shows as billed, to carry to Earlier pay apps (sovfile.js)
let sovCarried = "";      // the job whose offer was taken up, and its Earlier pay apps not saved yet
onSessionEnd(() => { sovDraft = null; sovCorrecting = null; sovReading = null; sovOffer = null; sovCarried = ""; });

function sovStartEdit(j) {
  saveTyped();   // another job's schedule still open: it is kept as it stands
  const now = sovAsTyped(j);
  sovDraft = {
    jobId: j.id,
    lines: now.lines.length ? now.lines.map(l => ({ ...l })) : [blankSovLine(), blankSovLine(), blankSovLine()],
    op_pct: now.op_pct,
    warnings: [],
    base: now,
  };
  pickUpSov(j);
}

// The saved schedule as the editor's boxes have it.
function sovAsTyped(j) {
  const v = j.sov_view || {};
  // The one automatic lump-sum line isn't something to edit: real lines replace it.
  const base = v.auto ? [] : (v.lines || []).filter(l => !l.co_id);
  return {
    lines: base.map(l => ({ id: l.id, item: unesc(l.item), description: unesc(l.description), quantity: String(l.qty_milli / 1000), unit: unesc(l.unit), rate: (l.rate_cents / 100).toFixed(2) })),
    op_pct: v.op_bp ? String(v.op_bp / 100) : "",
  };
}

function sovFilledLines() {
  return sovDraft.lines.filter(l => [l.description, l.quantity, l.rate].some(x => String(x || "").trim()));
}

function sovDraftTotals() {
  let base = 0, bad = 0, noPrice = 0;
  const amounts = sovDraft.lines.map(l => {
    const filled = [l.description, l.quantity, l.rate].some(x => String(x || "").trim());
    if (!filled) return null;
    const problem = sovLineProblem(l);
    if (problem === "price") { bad++; noPrice++; return "price"; }
    if (problem) { bad++; return NaN; }
    const q = String(l.quantity || "").trim() ? sovMilli(l.quantity) : 1000;
    const r = sovCents(l.rate);
    const a = sovExtend(q, r);
    base += a;
    return a;
  });
  const bpRaw = String(sovDraft.op_pct || "").trim();
  const bp = bpRaw ? sovBp(bpRaw) : 0;
  const op = isNaN(bp) ? 0 : sovMarkup(base, bp);
  return { amounts, base, bp, op, total: base + op, bad, noPrice, badBp: isNaN(bp) || bp < 0 || bp > 5000 };
}

export function updateSovTotals() {
  if (!sovDraft) return;
  const j = state.jobs.find(x => x.id === sovDraft.jobId);
  if (!j) return;
  const t = sovDraftTotals();
  t.amounts.forEach((a, i) => {
    const el = document.getElementById(`sov-amt-${i}`);
    if (el) el.textContent = a === null ? "" : a === "price" ? "needs a price" : isNaN(a) ? "check" : money(a);
  });
  const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
  set("sov-sum-lines", money(t.base));
  set("sov-sum-op", t.badBp ? "check the percent" : money(t.op));
  set("sov-sum-total", money(t.total));
  const diff = t.total - j.contract_cents;
  set("sov-sum-diff", diff === 0 ? "matches the contract" : `${diff > 0 ? "+" : "−"}${money(Math.abs(diff))} vs the contract`);
  set("sov-read-diff", `Schedule total ${money(t.total)}: ${diff === 0 ? "matches the contract." : `${money(Math.abs(diff))} ${diff > 0 ? "more" : "less"} than the contract of ${money(j.contract_cents)}.`}`);
  const d = document.getElementById("sov-sum-diff");
  if (d) d.className = diff === 0 ? "ok" : "blocker";
  const alt = document.querySelector('[data-action="sov-save-contract"]');
  if (alt) {
    alt.hidden = diff === 0 || t.base === 0;
    alt.textContent = `Save and change the contract to ${money(t.total)}`;
  }
}

function sovEditorHtml(j) {
  const rows = sovDraft.lines.map((l, i) => `
    <tr>
      <td class="sov-item-cell"><input class="sov-in sov-item" data-sov-row="${i}" data-sov-field="item" value="${esc(l.item)}" aria-label="Line ${i + 1}: item"></td>
      <td class="sov-desc-cell"><input class="sov-in sov-desc" data-sov-row="${i}" data-sov-field="description" value="${esc(l.description)}" placeholder="Rough-in wiring" aria-label="Line ${i + 1}: description"></td>
      <td><input class="sov-in sov-num" data-sov-row="${i}" data-sov-field="quantity" value="${esc(l.quantity)}" inputmode="decimal" aria-label="Line ${i + 1}: quantity"></td>
      <td><input class="sov-in sov-unit" data-sov-row="${i}" data-sov-field="unit" value="${esc(l.unit)}" placeholder="LS" aria-label="Line ${i + 1}: unit"></td>
      <td><input class="sov-in sov-num${l.needsPrice ? " sov-need-price" : ""}" data-sov-row="${i}" data-sov-field="rate" value="${esc(l.rate)}" placeholder="${l.needsPrice ? "Price?" : "0.00"}" inputmode="decimal" aria-label="Line ${i + 1}: unit rate, dollars"></td>
      <td class="num sov-amt" id="sov-amt-${i}"></td>
      <td class="sov-remove-cell"><button class="btn small secondary" data-action="sov-remove" data-row="${i}" aria-label="Remove line ${i + 1}">×</button></td>
    </tr>`).join("");
  return `${typedLineHtml("sov", j.id)}
    <p class="sub">Each line is a quantity at a unit rate; a lump sum is quantity 1 (unit LS) at its amount. Overhead and profit goes on top of the base lines. Approved change orders add their own lines.</p>
    ${(j.sov_view || {}).auto ? `<p class="sub">Leave this blank to keep one lump-sum line for the contract amount.</p>` : ""}
    ${(j.sov_view || {}).open_draft ? `<p class="sub">Saving updates ${j.sov_view.open_draft.number}. Quantities done on lines you replace start again at zero.</p>` : ""}
    <div class="sov-paste">
      <textarea id="sov-paste" rows="3" aria-label="Rows to paste" placeholder="Paste rows from a G703, Excel, Google Sheets, a CSV or a PDF: description, quantity, unit, unit rate, or a lump-sum amount. Copy the headings too; total rows are skipped."></textarea>
      <button class="btn small" data-action="sov-read">Read pasted rows</button>
      <button class="btn small secondary" data-action="sov-choose-file">Choose the file</button>
    </div>
    <p class="sub" id="sov-reading" role="status">A client's G703 or any Excel schedule: .xlsx or .csv.</p>
    ${sheetHtml(sovDraft)}
    ${sovDraft.warnings.length ? `<div class="sov-warn">${sovDraft.warnings.map(w => `<div>${esc(w)}</div>`).join("")}</div>` : ""}
    <div class="table-wrap sov-wrap"><table class="sov-table sov-edit">
      <tr><th>Item</th><th>Description</th><th>Qty</th><th>Unit</th><th>Unit rate $</th><th>Scheduled value</th><th></th></tr>
      ${rows}
    </table></div>
    <div class="form-inline">
      <button class="btn small secondary" data-action="sov-add">Add line</button>
      <label for="sov-op" class="sov-op-label">Overhead and profit</label>
      <span class="with-suffix inline"><input id="sov-op" class="sov-in sov-num" data-sov-field="op_pct" value="${esc(sovDraft.op_pct)}" inputmode="decimal"><span class="suffix" aria-hidden="true">%</span></span>
    </div>
    <div class="sov-sums">
      <div class="money-row"><span class="label">Schedule lines</span><span id="sov-sum-lines"></span></div>
      <div class="money-row"><span class="label">Overhead and profit</span><span id="sov-sum-op"></span></div>
      <div class="money-row"><span class="label">Schedule total</span><span><strong id="sov-sum-total"></strong> · <span id="sov-sum-diff"></span></span></div>
      <div class="money-row"><span class="label">Contract</span><span>${money(j.contract_cents)}</span></div>
    </div>
    <div class="form-inline">
      <button class="btn" data-action="sov-save" data-id="${j.id}">${isGoing("sov") ? "Saving…" : "Save schedule"}</button>
      ${mayTake("edit", perms()) ? `<button class="btn secondary" data-action="sov-save-contract" data-id="${j.id}" hidden>Save and change the contract</button>` : ""}
      <button class="btn secondary" data-action="sov-cancel">Cancel</button>
    </div>`;
}

// How a line's quantity reads: a lump sum in %, anything else in its unit.
function lineQty(l, milli) { return l.lump_sum ? `${+(milli / 10).toFixed(1)}%` : `${fmtQty(milli)} ${l.unit}`; }

// Correct field total (a wrong quantity on a job record or an imported file): the total now, the new
// one and why. The change, with the old and new totals, goes in the activity log.
function sovCorrectHtml(j) {
  if (!sovCorrecting || sovCorrecting.jobId !== j.id) return "";
  const l = (j.sov_view.lines || []).find(x => x.id === sovCorrecting.lineId);
  if (!l) return "";
  return `<div class="sov-correct" data-form-key="sovcorrect">
    <h3>Correct field total: ${l.description}</h3>
    ${formErrorLine("sovcorrect")}
    <p class="sub">The field total is ${lineQty(l, l.done_milli)}.${l.sent_qty_milli ? ` ${lineQty(l, l.sent_qty_milli)} is on pay apps sent, and they stay as they are.` : ""}</p>
    <div class="form-grid">
      ${field({ form: "sovcorrect", name: "qty", id: "sov-correct-qty", label: l.lump_sum ? "New total, % done" : `New total (${l.unit})`, inputmode: "decimal" })}
      ${field({ form: "sovcorrect", name: "reason", id: "sov-correct-reason", label: "Why it was wrong" })}
    </div>
    <div class="form-inline"><button class="btn small" data-action="sov-correct-save" data-id="${j.id}">Correct field total</button>
      <button class="btn small secondary" data-action="sov-correct-cancel">Cancel</button></div>
  </div>`;
}

async function sovCorrectSave(jobId) {
  const line = (state.jobs.find(j => j.id === jobId)?.sov_view?.lines || []).find(l => l.id === sovCorrecting?.lineId);
  if (!line) return;
  const v = formValues("sovcorrect");
  const qty = line.lump_sum ? lumpDone(v.qty) : (v.qty || "").trim();
  const milli = qty === null ? NaN : sovMilli(qty);
  if (refuseForm("sovcorrect", { ...(isNaN(milli) || milli < 0 ? { qty: commaProblem(v.qty) || "Enter the correct total, zero or more." } : {}), ...((v.reason || "").trim() ? {} : { reason: "Enter why the total is wrong." }) })) return;
  const below = milli < (line.sent_qty_milli || 0);
  const said = `${unesc(line.description)}: ${unesc(lineQty(line, line.done_milli))} to ${unesc(lineQty(line, milli))}.`
    + (below ? ` ${unesc(lineQty(line, line.sent_qty_milli))} is already billed. Pay apps sent stay as they are, and nothing more is suggested on this line until the field total passes that.` : "");
  if (!(await askConfirm(said, "Correct field total", below))) return;
  await post(`/api/jobs/${jobId}/sov-correct`, { line_id: line.id, qty, reason: v.reason, below_billed: below }, { formKey: "sovcorrect", then: () => { sovCorrecting = null; } });
}

// "1 line · 25% billed": the folded card's summary (Round 1, item 13). What only a draft holds is
// "on the draft" until it is sent, so it never reads as billed beside Money's $0.00 billed.
export function sovSummary(v) {
  if (!v.present) return "Not set up";
  const lines = v.lines || [];
  const n = lines.length;
  const scheduled = (v.totals || {}).scheduled_cents || 0;
  const pct = (cents) => (scheduled > 0 ? Math.floor(cents * 100 / scheduled) : 0);
  const billed = lines.reduce((a, l) => a + (l.billed_cents || 0), 0) + (v.op_billed_cents || 0);
  const sent = lines.some(l => l.sent_cents !== undefined) ? lines.reduce((a, l) => a + (l.sent_cents || 0), 0) + (v.op_sent_cents || 0) : billed;
  const head = `${n} line${n === 1 ? "" : "s"}`;
  if (billed > sent && !sent) return `${head} · ${pct(billed)}% on the draft`;
  if (billed > sent) return `${head} · ${pct(sent)}% billed, ${pct(billed)}% with the draft`;
  return `${head} · ${pct(billed)}% billed`;
}

// open: unfolded (a phone starts it folded). It is open, as a plain card, while it is being edited
// or a field total corrected.
export function sovCardHtml(j, open = true) { const typed = typedSovHtml(j); pickUpOffer(j); return typed + sovCard(j, open); }
function sovCard(j, open) {
  const v = j.sov_view || {};
  if (sovDraft && sovDraft.jobId === j.id) {
    return `<div class="card" id="sov-card"${savingAttrs(isGoing("sov"))}><h2>Schedule of values</h2>${sovEditorHtml(j)}</div>`;
  }
  const fold = (body) => `<details class="card sov-file" id="sov-card" data-more="job-sov"${open || (sovCorrecting && sovCorrecting.jobId === j.id) || (sovOffer && sovOffer.jobId === j.id) ? " open" : ""}>
    <summary><h2>Schedule of values</h2><span class="sub">${sovSummary(v)}</span></summary>${body}</details>`;
  // The card is on every job (Nov 3 Decision 2): what it can't do, it says.
  const fixedNote = sovFixedNote(j, mayTake("void-draft", perms()));
  const offer = sovOffer && sovOffer.jobId === j.id ? offerHtml(sovOffer, mayTake("earlier-payapps", perms()), carryBlocked(j)) : "";
  if (!v.present) {
    if (!v.editable) return fold(fixedNote);
    return fold(`
      <p class="sub">Bill line by line, the way subs bill: quantity × unit rate plus overhead and profit. ${termText("Each pay app then shows what was done on each line this period. Without it, progress is entered in dollars. It can be set until the first pay app is sent.")}${v.open_draft ? ` Setting it updates ${v.open_draft.number}.` : ""}</p>
      <button class="btn secondary" data-action="sov-start" data-id="${j.id}">Set up schedule of values</button>`);
  }
  const t = v.totals;
  const rows = v.lines.map(l => `
    <tr>
      <td>${l.item}</td>
      <td class="sov-desc-cell">${l.description}${l.co_id ? ' <span class="pill green">CO</span>' : ""}</td>
      <td class="num">${l.lump_sum ? "" : fmtQty(l.qty_milli) + " " + l.unit}</td>
      <td class="num">${l.lump_sum ? "LS" : money(l.rate_cents)}</td>
      <td class="num">${money(l.scheduled_cents)}</td>
      <td class="num">${l.lump_sum ? l.pct + "%" : fmtQty(l.done_milli)}${l.stored_cents ? `<div class="sub">+ ${money(l.stored_cents)} stored</div>` : ""}${l.from_daily_on ? `<div class="sov-daily">Updated from job records on ${fmtDate(l.from_daily_on)}</div>` : ""}${!v.done && l.scheduled_cents >= 0 ? `<div><button class="linkish tall" data-action="sov-correct-open" data-id="${j.id}" data-line="${l.id}" aria-label="Correct field total: ${l.description}">Correct field total</button></div>` : ""}</td>
      <td class="num">${money(l.to_date_cents)}</td>
      <td class="num">${money(l.billed_cents)}</td>
      <td class="num">${money(l.scheduled_cents - l.to_date_cents)}</td>
    </tr>`).join("");
  return fold(`${offer}
    <div class="table-wrap sov-wrap"><table class="sov-table">
      <tr><th>Item</th><th>Description</th><th>Qty</th><th>Unit rate</th><th>Scheduled value</th><th>Done to date</th><th>Earned to date</th><th>Billed</th><th>Balance to finish</th></tr>
      ${rows}
      ${v.op_bp ? `<tr><td></td><td class="sov-desc-cell">Overhead and profit ${v.op_bp / 100}%</td><td></td><td></td><td class="num">${money(t.op_scheduled_cents)}</td><td></td><td class="num">${money(t.op_to_date_cents)}</td><td class="num">${money(v.op_billed_cents)}</td><td class="num">${money(t.op_scheduled_cents - t.op_to_date_cents)}</td></tr>` : ""}
      <tr class="sov-total"><td></td><td class="sov-desc-cell">Total</td><td></td><td></td><td class="num">${money(t.scheduled_cents)}</td><td></td><td class="num">${money(t.to_date_cents)}</td><td class="num">${money(v.lines.reduce((a, l) => a + l.billed_cents, 0) + v.op_billed_cents)}</td><td class="num">${money(t.scheduled_cents - t.to_date_cents)}</td></tr>
    </table></div>
    ${v.editable ? `<button class="btn small secondary" data-action="sov-start" data-id="${j.id}">${v.auto ? "Enter schedule lines" : "Edit schedule"}</button>` : fixedNote}
    ${qtyImportForJob(j)}
    ${sovCorrectHtml(j)}
    ${sovPeriodHtml(j, true)}`);
}

// Pasting reads the rows, so a tap on Read pasted rows while it does adds nothing more (sovRead).
async function sovReadPaste() {
  const box = document.getElementById("sov-paste");
  if (!box || !sovDraft) return;
  const text = box.value;
  if (!text.trim()) { toast("Paste rows into the box first."); return; }
  return sovRead({ text });
}

export async function sovReadFile(file) {
  if (!sovDraft) return;
  if (file.size > MAX_SHEET_FILE) { toast("That file is larger than 5 MB. Save only the schedule's sheet and choose that file."); return; }
  const draft = sovDraft;
  if (sovReading === draft) return sovRead({ file, name: file.name });
  // The same file again is most often one put right in Excel: its lines twice would double the schedule.
  const had = readBefore(draft, file.name);
  const source = { file, name: file.name };
  if (had.ids.length) {
    const lines = had.lines === 1 ? "1 line" : `${had.lines} lines`;
    const answer = await askConfirm(`${file.name} was already read, and gave ${lines} below. Replace ${had.lines === 1 ? "it" : "them"}, with any change you made there, or add this file's lines as well?`, "Replace the lines", false, "Add them as well");
    if (!answer || sovDraft !== draft) return;
    if (answer !== "alt") source.replaces = had.ids;
  }
  return sovRead(source);
}

// Read pasted rows or a file into the editor; nothing is saved. One read at a time: a second tap while
// one is on its way would add its lines twice. An answer that comes after the editor closed is dropped.
async function sovRead(source, { sheet = "", columns = "" } = {}) {
  const draft = sovDraft;
  if (!draft) return;
  if (sovReading === draft) {
    if (source.file) toast(`Still reading ${sovReadingName}. Choose the file again when it is done.`);
    return;
  }
  sovReading = draft;
  sovReadingName = source.name || "the pasted rows";
  const said = document.getElementById("sov-reading");
  if (said) said.textContent = "Reading…";
  const r = source.file
    ? await sendFile(`/api/sov/file?${new URLSearchParams({ sheet, columns })}`, source.file, source.name, "application/octet-stream")
    : await postJson("/api/sov/parse", { text: source.text, columns });
  if (sovReading === draft) sovReading = null;
  if (sovDraft !== draft) return;
  if (!r.ok && !(source.file && r.status === 409 && !columns)) {
    if (said) said.textContent = "";
    toast(r.data.error || "Couldn't read the rows.");   // the choice of columns stays, to be put right
    return;
  }
  // Pasted while this was being read: it stays in the box to be read next.
  const now = document.getElementById("sov-paste")?.value || "";
  const more = source.text && now.startsWith(source.text) ? now.slice(source.text.length) : now;
  takeRead(draft, r.data, source);
  if (!draft.lines.length) draft.lines = [blankSovLine()];
  render();
  const next = document.getElementById("sov-paste");
  if (more.trim() && next) next.value = more;
  focusAfterDraw(() => document.getElementById("sov-read-said"));
}

savesForm("sov", { card: "#sov-card", button: '[data-action="sov-save"]', words: () => "Save schedule" });
async function sovSave(jobId, updateContract) {
  if (isGoing("sov")) return;
  if (refuseCommas('[data-sov-field="quantity"], [data-sov-field="rate"], [data-sov-field="op_pct"]')) return;
  const t = sovDraftTotals();
  if (t.noPrice && t.noPrice === t.bad) { toast(t.noPrice === 1 ? "One line needs a price. Enter its unit rate, then save." : `${t.noPrice} lines need a price. Enter their unit rates, then save.`); return; }
  if (t.bad) { toast("Some lines need a description, a quantity above zero and a rate above zero."); return; }
  const j = state.jobs.find(x => x.id === jobId);
  if (updateContract && !(await askConfirm(`Change the contract amount from ${money(j.contract_cents)} to ${money(t.total)} to match the schedule?`, "Change the contract"))) return;
  const sent = sovFilledLines();
  const lines = sent.map(l => ({ id: l.id || undefined, item: l.item, description: l.description, quantity: l.quantity, unit: l.unit, rate: l.rate }));
  const lost = sovLostLines((j.sov_view || {}).lines, lines.map(l => l.id).filter(Boolean));
  if (lost.length && !(await askConfirm(`These lines are being replaced, and what is recorded on them is discarded: ${lost.map(l => `${unesc(l.description)} ${unesc(lineQty(l, l.done_milli))} (${money(l.to_date_cents)})`).join("; ")}.`, "Replace the lines", true))) return;
  const draftBefore = (j.sov_view || {}).open_draft;
  const draft = sovDraft;   // Cancel, or another job's schedule, may come before the answer
  const body = { lines, op_pct: draft.op_pct, update_contract: !!updateContract };
  const r = await whileSaving("sov", async (save) => {
    typedSent(save.mark, "sent");
    const got = await post(`/api/jobs/${jobId}/sov`, body, { mine: () => save.mine() && currentView === "job" && currentJobId === jobId, ended: () => save.ended, what: `the schedule of values for ${unesc(j.name)}` });
    typedSent(save.mark, got && got.ok ? "saved" : !got || got.data.first_saved || got.data.still_saving ? "lost" : got.status === 409 ? "sure" : got.status < 500 ? "no" : "lost");
    return got;
  }, () => sovDraft === draft && currentView === "job" && currentJobId === jobId);   // another job's schedule card is its own
  if (r && r.ok) {
    const saved = state.jobs.find(x => x.id === jobId);
    // Billed work offered from an earlier read stays, until it is entered or put off, unless this save has its own.
    if (saved) setOffer(jobId, offerFrom(draft, sent, saved) || offerStill(offerWaiting(jobId), saved));
    if (sovDraft === draft) sovDraft = null;
    render();
    if (sovOffer && sovOffer.jobId === jobId && billedOn(draft)) focusAfterDraw(() => document.getElementById("sov-offer"));
    if (draftBefore && saved && !(saved.sov_view || {}).open_draft) toast(`${draftBefore.number} comes back when you enter quantities on the new lines.`);
  }
}

// The amounts changed on the draft: only the boxes that differ from what the draft bills, a cleared
// box going back to the suggested amount. On the pay app's page, the redrafted one opens.
async function sovSaveAmounts(jobId, amounts) {
  const onDetail = !!document.querySelector(".send-check");
  await post(`/api/jobs/${jobId}/sov-amounts`, { amounts }, { formKey: "sovamounts", then: () => {
    const draft = onDetail && (state.jobs.find(x => x.id === jobId)?.sov_view?.period || {}).draft;
    if (draft) nav("payapp-detail", jobId, draft.id);
  } });
}

function sovAmounts(jobId) {
  const period = state.jobs.find(j => j.id === jobId)?.sov_view?.period;
  if (!period || refuseCommas("[data-sova]")) return;
  const amounts = {};
  document.querySelectorAll("[data-sova]").forEach(el => {
    const line = period.lines.find(l => l.line_id === el.dataset.sova);
    if (!line) return;
    const raw = el.value.trim();
    if (!raw) { if (line.changed) amounts[el.dataset.sova] = ""; return; }
    if (sovCents(raw) !== line.final_cents) amounts[el.dataset.sova] = raw;
  });
  if (!Object.keys(amounts).length) { toast("Change an amount first."); return; }
  return sovSaveAmounts(jobId, amounts);
}

function sovAmountsReset(jobId) {
  const period = state.jobs.find(j => j.id === jobId)?.sov_view?.period;
  if (!period) return;
  const amounts = Object.fromEntries(period.lines.filter(l => l.changed).map(l => [l.line_id, ""]));
  return sovSaveAmounts(jobId, amounts);
}

async function sovProgress(jobId) {
  if (refuseCommas("[data-sovp], [data-sovs]")) return;
  const done = {};
  let tooFine = false;
  document.querySelectorAll("[data-sovp]").forEach(el => {
    if (el.disabled) return;
    const raw = el.value.trim();
    if (!raw) return;
    if (el.dataset.lump === "1") {
      const qty = lumpDone(raw);
      if (qty === null) tooFine = true;
      else done[el.dataset.sovp] = qty;
    } else done[el.dataset.sovp] = raw;
  });
  if (tooFine) { toast("A lump-sum % done can have at most one decimal, like 99.9."); return; }
  const stored = {};
  document.querySelectorAll("[data-sovs]").forEach(el => {
    if (el.disabled) return;
    const raw = el.value.trim();
    const line = (state.jobs.find(j => j.id === jobId)?.sov_view?.lines || []).find(l => l.id === el.dataset.sovs);
    const before = line && line.stored_cents ? (line.stored_cents / 100).toFixed(2) : "";
    if (raw !== before) stored[el.dataset.sovs] = raw || "0";
  });
  // Work past where materials were stored may have used them (G703: stored moves into work done
  // when installed, Nov 27): asked line by line, so they aren't billed twice.
  const viewLines = state.jobs.find(j => j.id === jobId)?.sov_view?.lines || [];
  for (const line of viewLines) {
    const id = unesc(line.id);
    if (!line.stored_cents || id in stored || !(id in done)) continue;
    const qty = Math.min(sovMilli(done[id]), line.qty_milli);
    const from = line.stored_qty_milli ?? line.sent_qty_milli ?? 0;
    if (!(qty > from)) continue;
    const value = (q) => (q >= line.qty_milli ? line.scheduled_cents : sovExtend(q, line.rate_cents));
    const move = Math.min(line.stored_cents, value(qty) - value(from));
    if (move <= 0) continue;
    if (await askConfirm(`${unesc(line.description)}: ${money(line.stored_cents)} of materials are stored on this line. Did this work install ${money(move)} of them? Moving them to work done keeps them from being billed twice.`, "Move to installed")) {
      stored[id] = ((line.stored_cents - move) / 100).toFixed(2);
    }
  }
  const notes = document.querySelector("#progress-notes")?.value || "";
  await post(`/api/jobs/${jobId}/sov-progress`, { done, stored, notes, period_to: formValues("sovprogress").period_to || "" }, { formKey: "sovprogress", close: "progress", then: () => progressDone(jobId) });
}

// Drafted from the Progress pay app page (Nov 26): the draft's own page, to review and send it.
export function progressDone(jobId) {
  const j = state.jobs.find(x => x.id === jobId);
  const draft = j && (j.invoices || []).find(i => ["draft", "awaiting_approval"].includes(i.status));
  if (currentView === "payapp-new" && draft) nav("payapp-detail", jobId, draft.id);
  else render();
}

document.addEventListener("input", (e) => {
  const el = e.target;
  if (!sovDraft || !el || !el.dataset || !el.dataset.sovField) return;
  if (el.dataset.sovField === "op_pct") sovDraft.op_pct = el.value;
  else if (sovDraft.lines[+el.dataset.sovRow]) sovDraft.lines[+el.dataset.sovRow][el.dataset.sovField] = el.value;
  updateSovTotals();
});
document.addEventListener("change", (e) => {   // what a column is, kept across a redraw
  const n = e.target && e.target.dataset && e.target.dataset.sovCol;
  if (n !== undefined && sovDraft && sovDraft.sheet) (sovDraft.sheet.choice ||= {})[n] = e.target.value;
});
document.addEventListener("paste", (e) => {
  if (e.target && e.target.id === "sov-paste") setTimeout(sovReadPaste, 0);
});

// What this module's buttons do: ACTIONS[name](el, el.dataset.id, event), merged in views/index.js.
export const actions = {
  "sov-start": (el, id) => { sovStartEdit(state.jobs.find(x => x.id === id)); render(); },
  "sov-add": () => { sovDraft.lines.push(blankSovLine()); render(); document.querySelectorAll(".sov-desc")[sovDraft.lines.length - 1]?.focus(); },
  "sov-remove": (el) => { sovDraft.lines.splice(+el.dataset.row, 1); if (!sovDraft.lines.length) sovDraft.lines.push(blankSovLine()); render(); },
  "sov-read": () => sovReadPaste(),
  "sov-choose-file": () => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".xlsx,.csv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
    input.addEventListener("change", () => { if (input.files && input.files[0]) sovReadFile(input.files[0]); });
    input.click();
  },
  "sov-sheet": (el) => sovRead(sovDraft.sheet.source, { sheet: el.dataset.n }),
  "sov-columns": () => { sovDraft.sheet.choosing = !sovDraft.sheet.choosing; sovDraft.sheet.choice = null; render(); },
  "sov-columns-read": () => {
    const s = sovDraft.sheet;
    return sovRead(s.source, { sheet: s.data.sheet ?? "", columns: columnsParam(s.data.columns, s.choice) });
  },
  "sov-offer-close": () => { if (sovOffer) setOffer(sovOffer.jobId, null); render(); },
  "sov-carry": (el) => {
    const j = sovOffer && state.jobs.find(x => x.id === sovOffer.jobId);
    const blocked = !j ? "" : carryBlocked(j);
    if (blocked) { toast(blocked); render(); return; }   // the offer stays for when it can be
    const carry = carryFrom(sovOffer, el.dataset.which);
    sovOffer = null;   // still on the device until the earlier pay apps are saved, so a reload before that offers it again
    sovCarried = carry.jobId;
    carryEarlier(carry);
  },
  "sov-cancel": () => { sovDraft = null; render(); },
  "sov-save": (el, id) => sovSave(id, false),
  "sov-save-contract": (el, id) => sovSave(id, true),
  "sov-progress": (el, id) => sovProgress(id),
  "sov-amounts": (el, id) => sovAmounts(id),
  "sov-amounts-reset": (el, id) => sovAmountsReset(id),
  "sov-correct-open": (el, id) => { clearForm("sovcorrect"); sovCorrecting = { jobId: id, lineId: el.dataset.line }; render(); document.getElementById("sov-correct-qty")?.focus(); },
  "sov-correct-cancel": () => { sovCorrecting = null; render(); },
  "sov-correct-save": (el, id) => sovCorrectSave(id),
};

// The Progress pay app page's running figure follows the boxes as they are typed in (Nov 27 hunt).
export function updateProgressEstimate() {
  const shown = document.getElementById("sovp-estimate");
  const j = shown && state && state.jobs.find(x => x.id === currentJobId);
  if (!j || !j.sov_view) return;
  const typed = {};
  document.querySelectorAll("[data-sovp]").forEach(el => { (typed[el.dataset.sovp] ||= {}).done = el.value; });
  document.querySelectorAll("[data-sovs]").forEach(el => { (typed[el.dataset.sovs] ||= {}).stored = el.value; });
  shown.outerHTML = progressEstimateHtml(j, progressEstimate(j.sov_view.lines, typed));
}
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("input", (e) => {
  if (e.target && e.target.matches && e.target.matches("[data-sovp], [data-sovs]")) updateProgressEstimate();
});

// ---------- the editor kept on the device (typed.js, typedsov.js) ----------

// The box rows are pasted in, as long as it hasn't been read: a read puts new lines in the editor.
const unreadPaste = () => (sovDraft && sovDraft.paste && sovDraft.paste.lines === sovDraft.lines ? sovDraft.paste.text : "");
document.addEventListener("input", (e) => { if (e.target && e.target.id === "sov-paste" && sovDraft) sovDraft.paste = { text: e.target.value, lines: sovDraft.lines }; });
export function putPaste() {   // after a redraw (app.js render)
  const box = document.getElementById("sov-paste");
  if (box && !box.value && unreadPaste()) box.value = unreadPaste();
}

function sovTyped() {
  const d = sovDraft;
  if (!d || !d.base) return null;
  const box = document.getElementById("sov-paste");
  const text = (box && box.value) || unreadPaste();
  const before = pickedUp("sov") || {};
  if (sameSchedule(d, d.base, true) && !text.trim() && !(before.loose || []).length) return null;
  const j = state.jobs.find(x => x.id === d.jobId);
  return {
    label: `the schedule of values${j ? ` for ${unesc(j.name)}` : ""}`,
    // The draft whole, whatever a read put on it and its lines, so nothing that goes together is parted
    // (which read a line came from, the reads' billed figures and count). Not the file, nor what was last
    // said of it (sheet): its first figures are the file's own.
    data: { ...plain({ ...d, jobId: "", sheet: null, paste: "" }), paste: text.slice(0, 60_000), cut: text.length > 60_000, loose: before.loose || [],
      file: (d.sheet && d.sheet.source && d.sheet.source.name) || before.file || "" },
  };
}
const againstNow = (entry, j) => {
  const d = entry.data;
  [d.op_pct, d.paste, d.file].forEach(textOf);
  [d.warnings, d.loose].forEach(texts);
  const boxes = (l) => ["id", "item", "description", "quantity", "unit", "rate"].forEach(k => textOf(l[k]));
  rowsOf(d.lines).forEach(boxes);
  rowsOf(mapOf(d.base).lines).forEach(boxes);
  textOf(d.base.op_pct);
  rowsOf(d.kept).forEach(k => { textOf(k.name); texts(k.notes); mapOf(k.check); if (k.billed) mapOf(k.billed); });
  if (d.reads !== undefined && !Number.isInteger(d.reads)) textOf(d.reads);
  return scheduleAgainst({ ...d, lines: rowsOf(d.lines), tried: lostState(entry) }, sovAsTyped(j), !!(j.sov_view || {}).editable && !j.closed);
};

const clearKept = (entry) => { startTyped("sov", entry.slot, entry); dropTyped("sov"); };

// It is the schedule now: the save whose answer was lost went in. What its file showed as billed is offered all the same.
function keptIsSaved(entry, j) {
  const sent = entry.data.lines.filter(l => [l.description, l.quantity, l.rate].some(x => String(x || "").trim()));
  clearKept(entry);
  if (billedOn(entry.data)) setOffer(j.id, offerFrom({ ...entry.data, jobId: j.id }, sent, j));
}

// The offer to carry billed work is kept too (typed.js keepAside): it is made once, right after the save.
function offerWaiting(jobId) {
  if (sovOffer && sovOffer.jobId === jobId) return sovOffer;
  const entry = typedFor("sovoffer", unesc(jobId));
  return entry && (entry.data.problem || (Array.isArray(entry.data.lines) && entry.data.lines.every(l => l && typeof l === "object"))) ? { ...entry.data, jobId } : null;
}
function setOffer(jobId, offer) {
  if (offer || (sovOffer && sovOffer.jobId === jobId)) sovOffer = offer;   // another job's stays
  const j = state.jobs.find(x => x.id === jobId);
  if (offer) keepAside("sovoffer", unesc(jobId), `billed work on ${j ? unesc(j.name) : "a job"} not entered yet`, offer);
  else dropAside("sovoffer", unesc(jobId));
}
function pickUpOffer(j) {
  const slot = unesc(j.id), entry = typedFor("sovoffer", slot);
  if (!entry) return;
  if ((j.earlier_payapps || {}).count) { dropAside("sovoffer", slot); if (sovCarried === j.id) sovCarried = ""; return; }   // entered since
  if ((sovOffer && sovOffer.jobId === j.id) || sovCarried === j.id) return;
  putBackSafely("sovoffer", entry, () => {
    textOf(entry.data.name);
    if (!textOf(entry.data.problem)) rowsOf(entry.data.lines);
    const offer = offerStill({ ...entry.data, jobId: j.id }, j);
    offerHtml(offer, true);
    if (!offer.problem) carryFrom(offer, "to_date");
    sovOffer = offer;
  }, () => { sovOffer = null; });
}

// The editor has just been opened on this job's saved schedule: what was typed in it before comes back.
function pickUpSov(j) {
  const slot = unesc(j.id), entry = typedFor("sov", slot), blank = sovDraft;
  if (!entry || !putBackSafely("sov", entry, () => fillSov(j, slot, entry), () => { sovDraft = { ...blank, lines: blank.base.lines.length ? blank.base.lines.map(l => ({ ...l })) : [blankSovLine()], op_pct: blank.base.op_pct }; })) startTyped("sov", slot);
}
function fillSov(j, slot, entry) {
  const r = againstNow(entry, j), d = entry.data;
  if (r.status === "saved") { keptIsSaved(entry, j); startTyped("sov", slot); return; }
  if (r.status !== "fixed") {
    const { jobId, base, lines, sheet, paste, cut, loose, file, ...rest } = d;
    sovDraft = { ...sovDraft, ...rest, warnings: texts(d.warnings), op_pct: r.op_pct, lines: r.lines.length ? r.lines.map(l => ({ ...blankSovLine(), ...l })) : [blankSovLine()] };
    if (d.paste) sovDraft.paste = { text: d.paste, lines: sovDraft.lines };
    billedOn(sovDraft);
  }
  // Which files the lines are from, and one that was chosen and gave none yet (which sheet, which columns?).
  const held = (r.status === "fixed" ? [] : rowsOf(d.kept)).filter(k => sovDraft.lines.some(l => l.from === k.id));
  const read = [...new Set(held.filter(k => k.file).map(k => k.name))];
  const b = r.status === "fixed" ? null : billedOn(sovDraft);
  const notes = [...r.notes,
    ...(read.length ? [`The lines read from ${read.map(esc).join(" and ")} are here. The file itself isn't kept on this device.`] : []),
    // What was said of each read: the columns it used, and whether it agreed with its own total. The lines may have been changed since.
    ...held.flatMap(k => { const said = [k.used, (k.check || {}).message, ...texts(k.notes)].filter(Boolean).map(textOf); return said.length ? [`When ${esc(k.name)} ${k.file ? "was" : "were"} read: ${said.map(esc).join(" ")}`] : []; }),
    ...(d.file && !read.includes(d.file) ? [`No lines from ${esc(d.file)} are here. Choose the file again.`] : []),
    ...(b ? [b.problem ? `${esc(b.name)} shows work already billed. Once the schedule is saved, enter the last pay app's totals by hand under Earlier pay apps. ${esc(b.problem)}` : `${esc(b.name)}: ${money(b.to_date_cents || b.previous_cents)} already billed. Once the schedule is saved, you can carry it to Earlier pay apps.`] : []),
    ...(d.cut ? ["The end of the rows you pasted was too long to keep. Paste them again."] : [])];
  startTyped("sov", slot, entry, { at: entry.at, notes, loose: r.loose, file: d.file });
}

// Above the schedule's card, when what was typed isn't in the editor.
function typedSovHtml(j) {
  const slot = unesc(j.id);
  if (sovDraft && sovDraft.jobId === j.id) { if (!isLive("sov", slot)) startTyped("sov", slot, typedFor("sov", slot)); return ""; }
  if (isLive("sov", slot)) dropTyped("sov");   // the editor was closed: saved, or cancelled
  const entry = typedFor("sov", slot);
  let r = null;
  if (!entry || !putBackSafely("sov", entry, () => { r = againstNow(entry, j); }, () => {})) return typedGoneHtml("sov", slot) + typedGoneHtml("sovoffer", slot);
  if (r.status === "saved") { keptIsSaved(entry, j); return ""; }   // a save whose answer was lost: it is in
  if (r.status === "fixed") {
    const can = (j.sov_view || {}).editable && !j.closed;
    return `<div class="typed-line waiting"><p>You typed changes to this schedule. ${can ? r.notes.join(" ") : `${lostState(entry) ? "The last save had no answer, so check whether they are in." : "They weren't saved."} It can't be changed now.`}</p>
      ${looseHtml("sov-fixed", r.loose, "This is what you typed. Copy what you need:")}
      <button type="button" class="btn small secondary" data-action="typed-clear" data-id="${j.id}">Clear it</button></div>`;
  }
  // The page opened again after a reload or a sign-in: the editor opens as it was.
  if (isArriving() && !sovDraft) { sovStartEdit(j); return ""; }
  return typedWaitingHtml(entry, "changes to this schedule of values", "aren't");
}

keepsForm("sov", {
  pack: sovTyped,
  stays: true,   // the editor stays open while the person looks at another page
  open: (entry) => {
    const j = state.jobs.find(x => unesc(x.id) === entry.slot);
    if (j) { sovStartEdit(j); render(); document.getElementById("typed-line-sov")?.scrollIntoView?.({ block: "nearest" }); }
  },
  startOver: (id) => { dropTyped("sov"); const j = state.jobs.find(x => x.id === id); if (j) sovStartEdit(j); else sovDraft = null; },
});
Object.assign(actions, {
  "typed-clear": async (el, id) => {
    if (!(await askConfirm("Clear what you typed for this schedule? It can't be brought back.", "Clear it", true))) return;
    const entry = typedFor("sov", unesc(id));
    if (entry) clearKept(entry);
    render();
  },
});
