// The schedule editor's reading of a client's G703 or Excel schedule (sov_sheet.py): what was read
// and whether it agrees with the sheet's own total, the question when the columns or the sheet can't
// be told, and the offer to carry what the sheet shows as billed to the Earlier pay apps card.
// Nothing here is saved: the lines go in the editor (job-sov.js), and the person checks them there.
// What the server read comes as written in the sheet, so it is escaped here.
import { esc, unesc, money } from "./format.js";

export const MAX_SHEET_FILE = 5 * 1024 * 1024;   // as sov_sheet.MAX_FILE_BYTES
// What a column can be (sov_sheet.FIELDS), in the order they are offered.
export const COLUMN_FIELDS = [["", "Not used"], ["item", "Item number"], ["description", "Description"], ["amount", "Scheduled value"], ["quantity", "Quantity"],
  ["unit", "Unit"], ["rate", "Unit price"], ["previous", "Billed before"], ["this", "This period"], ["stored", "Materials stored"],
  ["to_date", "Total to date"], ["balance", "Balance to finish"], ["retainage", "Retainage"], ["pct", "Percent complete"]];

const isFilled = (l) => [l.description, l.quantity, l.rate].some(x => String(x || "").trim());

// The answer to a read put on the draft. Reading the same rows or file again (another sheet, other
// columns) replaces the lines it gave, and so does a file chosen to replace earlier reads
// (source.replaces, their ids); anything else read is added below the lines already there.
export function takeRead(draft, data, source) {
  const before = draft.sheet;
  const again = !!before && before.source === source;
  const nothing = !!(data.error || data.ask || data.pick_sheet);
  const gone = new Set([...(again ? [before.id] : []), ...(nothing ? [] : source.replaces || [])]);
  // The overhead and profit a replaced read filled in goes with it; one typed since stays.
  if (draft.opRead && gone.has(draft.opRead.id)) {
    if (draft.op_pct === draft.opRead.pct) draft.op_pct = "";
    draft.opRead = null;
  }
  draft.kept = (draft.kept || []).filter(r => !gone.has(r.id));
  const sheet = { source, id: again ? before.id : (draft.reads = (draft.reads || 0) + 1), data, choosing: false, choice: null };
  if (nothing) {
    // Nothing was read: lines this same file gave under other columns go, so none is left from a wrong reading.
    if (again) draft.lines = draft.lines.filter(l => l.from !== sheet.id);
    draft.sheet = sheet;
    draft.warnings = data.warnings || [];
    return;
  }
  const kept = draft.lines.filter(l => isFilled(l) && !gone.has(l.from));
  sheet.added = kept.length;
  draft.lines = kept.concat((data.lines || []).map(l => ({ id: "", item: l.item, description: l.description, quantity: l.quantity, unit: l.unit, rate: l.rate,
    needsPrice: !!l.needs_price, from: sheet.id, ...(l.billed ? { billed: l.billed } : {}) })));
  if (data.op_pct && !String(draft.op_pct || "").trim()) {
    draft.op_pct = data.op_pct;
    draft.opRead = { id: sheet.id, pct: data.op_pct };
  }
  draft.warnings = data.warnings || [];
  draft.sheet = sheet;
  // What each read gave stays with its lines, whatever is read after it.
  draft.kept.push({ id: sheet.id, name: nameOf(sheet), file: !!source.file, billed: data.billed || null,
    used: data.used || "", check: data.check || {}, notes: data.notes || [] });
}

const linesOf = (draft, id) => draft.lines.filter(l => l.from === id && isFilled(l));

// The reads of a file by this name whose lines are still on the draft: {ids, lines: how many}.
export function readBefore(draft, name) {
  const held = (draft.kept || []).filter(r => r.file && r.name === name && linesOf(draft, r.id).length);
  return { ids: held.map(r => r.id), lines: held.reduce((n, r) => n + linesOf(draft, r.id).length, 0) };
}

// The billed figures of the reads whose lines are still there, {name, ...}, or null. One sheet's,
// whole: two sheets' can't be told apart on one pay app.
export function billedOn(draft) {
  const held = (draft.kept || []).filter(r => r.billed && linesOf(draft, r.id).length);
  if (held.length > 1) return { name: held.map(r => r.name).join(" and "), problem: "Two sheets with work billed were read. Load one of them." };
  return held.length ? { name: held[0].name, ...held[0].billed } : null;
}

// The columns chosen, as the server takes them: "item,description,,amount".
export function columnsParam(columns, choice) {
  const last = Math.max(-1, ...columns.map(c => c.n));
  const out = Array.from({ length: last + 1 }, () => "");
  for (const c of columns) out[c.n] = choice && c.n in choice ? choice[c.n] : c.field || "";
  return out.join(",");
}

function sheetButtons(d) {
  return `<div class="filter-bar" role="group" aria-label="Sheet">${d.sheets.map((name, n) =>
    `<button class="btn small${d.sheet === n || (d.likely || []).includes(n) ? "" : " secondary"}" data-action="sov-sheet" data-n="${n}"${d.sheet === n ? ' aria-pressed="true"' : ""}>${esc(name)}</button>`).join("")}</div>`;
}

function columnsHtml(s) {
  const d = s.data;
  const pick = (c) => {
    const now = s.choice && c.n in s.choice ? s.choice[c.n] : c.field || "";
    return `<select id="sov-col-${c.n}" data-sov-col="${c.n}" aria-label="Column ${c.letter}">${COLUMN_FIELDS.map(([v, words]) => `<option value="${v}"${v === now ? " selected" : ""}>${words}</option>`).join("")}</select>`;
  };
  return `<div class="table-wrap sov-wrap"><table class="sov-table sov-columns"><tr><th>Column</th><th>Its heading</th><th>First figures</th><th>What it is</th></tr>
      ${(d.columns || []).map(c => `<tr><td>${c.letter}</td><td>${esc(c.heading) || `<span class="sub">None</span>`}</td><td class="sub">${c.samples.map(esc).join("<br>")}</td><td>${pick(c)}</td></tr>`).join("")}</table></div>
    <div class="form-inline"><button class="btn small" data-action="sov-columns-read">Read with these columns</button>${d.ask ? "" : `<button class="btn small secondary" data-action="sov-columns">Cancel</button>`}</div>`;
}

const nameOf = (s) => s.source.name || "the pasted rows";

function billedHtml(draft) {
  const b = billedOn(draft);
  if (!b) return "";
  return b.problem ? `<p>${esc(b.name)} shows work already billed. Once the schedule is saved, enter the last pay app's totals by hand under Earlier pay apps. ${esc(b.problem)}</p>`
    : `<p>${esc(b.name)}: ${money(b.to_date_cents || b.previous_cents)} already billed. Once the schedule is saved, you can carry it to Earlier pay apps.</p>`;
}

// What stands between the paste box and the lines: the last read, or what it asks. Every read says
// which columns it used, with the way to change them; updateSovTotals fills in the difference to the contract.
export function sheetHtml(draft) {
  const s = draft.sheet;
  if (!s) return "";
  const d = s.data;
  const billed = billedHtml(draft);
  const sheets = (d.sheets || []).length > 1 ? sheetButtons(d) : "";
  if (d.error) return `<div class="sov-read" id="sov-read-said" tabindex="-1" role="alert"><p class="form-error">${esc(d.error)}</p>${sheets}${billed}</div>`;
  if (d.pick_sheet) return `<div class="sov-read asks" id="sov-read-said" tabindex="-1" role="status"><p><strong>${esc(d.pick_sheet)}</strong> ${esc(nameOf(s))} has ${d.sheets.length}.</p>${sheets}${billed}</div>`;
  if (d.ask) {
    return `<div class="sov-read asks" id="sov-read-said" tabindex="-1" role="status"><p><strong>No lines were read.</strong> ${esc(d.ask)}</p>${sheets}
      <p>Pick what each column is, then tap Read with these columns. Leave the ones that don't matter as Not used.</p>${columnsHtml(s)}${billed}</div>`;
  }
  const c = d.check || {};
  return `<div class="sov-read ${c.status === "match" ? "agrees" : "asks"}" id="sov-read-said" tabindex="-1" role="status">
      <p><strong>Read ${esc(c.read || `${(d.lines || []).length} lines`)}</strong> from ${esc(nameOf(s))}${s.added ? `, added below the ${s.added} line${s.added === 1 ? "" : "s"} already here` : ""}. ${esc(c.message || "")} Check ${(d.lines || []).length === 1 ? "it" : "them"} below, then save.</p>
      ${s.choosing ? columnsHtml(s) : `<p>${esc(d.used || "")}${(d.columns || []).length ? ` <button class="linkish tall" data-action="sov-columns">Change what each column is</button>` : ""}</p>`}
      <p id="sov-read-diff"></p>
      ${sheets}${(d.notes || []).map(n => `<p class="sub">${esc(n)}</p>`).join("")}${billed}</div>`;
}

// ---------- what the sheet shows as billed ----------

// Why earlier pay apps can't be entered on the job as it stands now, or "".
export function carryBlocked(job) {
  const e = job.earlier_payapps || {};
  if (e.count) return "This job has earlier pay apps already.";
  return e.can_enter ? "" : "Earlier pay apps are entered before the first pay app here. Delete the draft first.";
}

// After the schedule is saved: the sheet's billed figures against the lines as they were saved.
// sent: the draft's lines in the order they were saved. {problem} when they no longer agree.
export function offerFrom(draft, sent, job) {
  const b = billedOn(draft);
  if (!b) return null;
  const offer = { jobId: job.id, ...b };
  if (b.problem) return offer;
  const view = job.sov_view || {};
  const saved = (view.lines || []).filter(l => !l.co_id);
  const refuse = (problem) => ({ jobId: job.id, name: offer.name, problem });
  const blocked = carryBlocked(job);
  if (blocked) return refuse(blocked);
  if (view.op_bp) return refuse("Overhead and profit was added on top of the lines, and the sheet doesn't say what was billed on it.");
  const sum = (key) => sent.reduce((a, l) => a + ((l.billed || {})[key] || 0), 0);
  const same = saved.length === sent.length && saved.every((l, i) => unesc(l.description) === String(sent[i].description || "").trim().slice(0, 200));
  if (!same || sum("to_date_cents") !== (b.to_date_cents || 0) || (b.previous_cents && sum("previous_cents") !== b.previous_cents)
    || saved.some((l, i) => ((sent[i].billed || {}).to_date_cents || 0) > l.scheduled_cents)) {
    return refuse("The lines were changed after the sheet was read, so its billed figures no longer fit them.");
  }
  offer.lines = saved.map((l, i) => ({ id: unesc(l.id), ...(sent[i].billed || { to_date_cents: 0, previous_cents: 0 }) }));
  return offer;
}

// An offer made before, after the schedule was saved again: it stays while every line it was read for is still there with
// room for what was billed on it, whatever the lines are called now. {problem} once it no longer fits.
export function offerStill(offer, job) {
  if (!offer || offer.problem) return offer || null;
  const view = job.sov_view || {}, now = Object.fromEntries((view.lines || []).map(l => [unesc(l.id), l.scheduled_cents]));
  const refuse = (problem) => ({ jobId: job.id, name: offer.name, problem });
  if (view.op_bp) return refuse("Overhead and profit was added on top of the lines, and the sheet doesn't say what was billed on it.");
  if (!offer.lines.every(l => l.id in now && Math.max(l.to_date_cents || 0, l.previous_cents || 0) <= now[l.id])) return refuse("The schedule was changed since, so its billed figures no longer fit the lines.");
  return { ...offer, jobId: job.id };
}

// What the Earlier pay apps card is filled in with: which is "to_date" or "previous".
export function carryFrom(offer, which) {
  const previous = which === "previous";
  return {
    jobId: offer.jobId, name: offer.name,
    lines: Object.fromEntries(offer.lines.map(l => [l.id, previous ? l.previous_cents : l.to_date_cents]).filter(([, cents]) => cents)),
    to_date_cents: previous ? offer.previous_cents : offer.to_date_cents,
    stored_cents: previous ? 0 : offer.stored_cents || 0,
    retainage_cents: previous ? null : offer.retainage_cents ?? null,
    retainage_note: previous ? "The sheet's retainage is for its total to date, not for what was billed before this period." : offer.retainage_note || "",
  };
}

export function offerHtml(offer, mayEnter, blocked = "") {
  if (!offer) return "";
  const later = `<button class="btn secondary" data-action="sov-offer-close">${offer.problem || !mayEnter ? "OK" : "Not now"}</button>`;
  const head = `<div class="sov-read asks" id="sov-offer" tabindex="-1" role="status"><h3>Work billed before Duracash</h3>`;
  if (offer.problem) return `${head}<p>${esc(offer.name)} shows work already billed. Enter the last pay app's totals by hand under Earlier pay apps. ${esc(offer.problem)}</p><div class="form-inline">${later}</div></div>`;
  const shown = money(offer.to_date_cents || offer.previous_cents);
  if (!mayEnter) return `${head}<p>${esc(offer.name)} shows ${shown} already billed. Someone who can change a job's contract can enter it under Earlier pay apps.</p><div class="form-inline">${later}</div></div>`;
  // A pay app drafted since: the offer waits for it to be deleted.
  if (blocked) return `${head}<p>${esc(offer.name)} shows ${shown} already billed. It can't be carried to Earlier pay apps now. ${esc(blocked)}</p><div class="form-inline">${later}</div></div>`;
  const both = offer.to_date_cents && offer.previous_cents;
  return `${head}<p>${esc(offer.name)} shows ${shown} already billed. Carry it to Earlier pay apps, check it there, and save it. Nothing is entered until you do.</p>
    ${both ? `<p>If this sheet has gone to the client, carry its total to date. If its period isn't billed yet, carry only what was billed before it.</p>` : ""}
    ${offer.previous_problem ? `<p class="sub">Only the total to date can be carried. ${esc(offer.previous_problem)}</p>` : ""}
    <div class="form-inline">
      ${offer.to_date_cents ? `<button class="btn" data-action="sov-carry" data-which="to_date">Carry the total to date, ${money(offer.to_date_cents)}</button>` : ""}
      ${offer.previous_cents ? `<button class="btn${both ? " secondary" : ""}" data-action="sov-carry" data-which="previous">Carry what was billed before, ${money(offer.previous_cents)}</button>` : ""}
      ${later}</div></div>`;
}
