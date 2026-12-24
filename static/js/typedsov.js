// The schedule of values editor kept on the device (typed.js), put back against the schedule as it is
// by then. Lines are matched by their id only. A figure someone else changed meanwhile is never
// replaced by the one typed earlier: that one is listed beside the form, to be copied.
import { esc } from "./format.js";
import { sovMilli, sovCents, sovBp } from "./sov.js";

const BOXES = ["item", "description", "quantity", "unit", "rate"];
const said = (v) => String(v ?? "").trim();
const filled = (l) => ["description", "quantity", "rate"].some(k => said(l[k]));
// The same line, however its figures are written: "1,200" and "1200.000", no quantity and 1.
const amount = (read, v, blank) => { const n = said(v) ? read(v) : blank; return Number.isNaN(n) ? said(v) : n; };
const sameLine = (a, b) => said(a.item) === said(b.item) && said(a.description) === said(b.description)
  && amount(sovMilli, a.quantity, 1000) === amount(sovMilli, b.quantity, 1000) && amount(sovCents, a.rate, 0) === amount(sovCents, b.rate, 0)
  && (said(a.unit) || "LS").toUpperCase() === (said(b.unit) || "LS").toUpperCase();
const samePct = (a, b) => amount(sovBp, a, 0) === amount(sovBp, b, 0);

// Whether two schedules read the same, line for line. ids: the lines are the same ones too.
export function sameSchedule(a, b, ids = false) {
  const x = a.lines.filter(filled), y = b.lines.filter(filled);
  return x.length === y.length && samePct(a.op_pct, b.op_pct) && x.every((l, i) => sameLine(l, y[i]) && (!ids || (l.id || "") === (y[i].id || "")));
}

// As the paste box reads them back: item, description, quantity, unit, unit rate.
const HEAD = "Item\tDescription\tQty\tUnit\tUnit rate";
export const lineText = (l) => BOXES.map(k => said(l[k]).replace(/\s+/g, " ")).join("\t");
export const linesText = (lines) => (lines.length ? [HEAD, ...lines.map(lineText)] : []);

const count = (n, one, many) => (n === 1 ? one : many.replace("#", String(n)));

// d: what was kept ({lines, op_pct, base: the schedule it was typed over}). now: {lines, op_pct} on the
// server. editable: whether it can still be changed. Returns {status, lines, op_pct, notes, loose}:
//   saved    what was typed is the schedule now
//   same     nobody changed it since: the editor is as it was left
//   changed  put together: what was typed, except where someone else's change came in
//   fixed    it can't be changed any more, or someone else set it up: only to be read and copied
export function scheduleAgainst(d, now, editable = true) {
  const base = d.base || { lines: [], op_pct: "" };
  const out = { lines: d.lines, op_pct: d.op_pct || "", notes: [], loose: [...(d.loose || [])] };
  if (sameSchedule(d, now) && !out.loose.length && !said(d.paste)) return { ...out, status: "saved" };
  const all = () => { const lines = d.lines.filter(filled); return [...out.loose, ...linesText(lines), ...(said(d.op_pct) ? [`Overhead and profit ${said(d.op_pct)}%`] : [])]; };
  if (!editable) return { ...out, status: "fixed", loose: all() };
  if (sameSchedule(base, now, true)) return { ...out, status: "same" };
  if (!base.lines.length) return { ...out, status: "fixed", loose: all(), notes: ["Someone set up this schedule since you typed yours."] };
  const byId = (list) => new Map(list.filter(l => l.id).map(l => [l.id, l]));
  const was = byId(base.lines), mine = byId(d.lines), left = [];
  let theirs = 0, clash = 0, added = 0, gone = 0;
  const lines = [];
  for (const l of now.lines) {
    const b = was.get(l.id);
    if (!b) { added++; lines.push(l); continue; }            // new since
    // The server numbers the lines that have no item of their own: a new number alone is no one's change.
    const changed = !sameLine({ ...l, item: b.item }, b), old = mine.get(l.id);
    const m = old && said(old.item) === said(b.item) ? { ...old, item: l.item } : old;
    if (!m) { if (changed) { theirs++; lines.push(l); } continue; }   // taken off here: that stands, unless it was changed since
    if (!changed) { lines.push(m); continue; }
    theirs++;
    lines.push(l);
    if (!sameLine(old, b) && !sameLine(m, l)) { clash++; left.push(old); }
  }
  const here = new Set(now.lines.map(l => l.id));
  for (const [id, m] of mine) if (!here.has(id)) { gone++; if (!was.get(id) || !sameLine(m, was.get(id))) left.push(m); }
  for (const l of d.lines) if (!l.id && filled(l)) lines.push(l);
  let pct = out.op_pct;
  if (!samePct(base.op_pct, now.op_pct) && !samePct(pct, now.op_pct)) {
    if (!samePct(pct, base.op_pct)) out.loose.push(`Overhead and profit ${said(pct) || "0"}%`);
    pct = now.op_pct;
    out.notes.push(`Overhead and profit was changed to ${esc(said(now.op_pct) || "0")}% since.`);
  }
  const parts = [theirs && count(theirs, "one line was changed", "# lines were changed"), added && count(added, "one was added", "# were added"), gone && count(gone, "one was removed", "# were removed")].filter(Boolean);
  if (parts.length) out.notes.unshift(`The schedule changed since you typed this: ${parts.join(", ")}. It shows the newer figures${clash ? ", and yours for the same lines are below" : ""}. Check it before you save.`);
  else if (!out.notes.length) out.notes.push("The order of the lines changed since you typed this. Check it before you save.");
  out.loose.push(...linesText(left));
  return { ...out, status: "changed", lines, op_pct: pct };
}
