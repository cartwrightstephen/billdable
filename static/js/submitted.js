// A pay app submitted outside Duracash (domain/another_way.py): how it went, in words, and the figures
// to type into a client's portal, as text to copy. No page here, so node can test it.
import { esc, unesc, fmtDate, sentDay } from "./format.js";

export const HOWS = [["", "Choose…"], ["portal", "Through their portal"], ["paper", "On paper or by hand"], ["own_email", "By my own email"], ["other", "Another way"]];

function howWords(went) {
  const name = went.name || "";
  if (went.how === "portal") return `through ${name || "their portal"}`;
  if (went.how === "paper") return "on paper";
  if (went.how === "own_email") return "by email outside Duracash";
  return `another way${name ? ` (${name})` : ""}`;
}

// "Submitted through Textura on Dec 24, 2026, confirmation 123", as domain.submitted_text says it.
// From the page's state (already escaped), for HTML.
export function submittedText(inv) {
  const went = inv && inv.submitted;
  if (!went) return "";
  return `Submitted ${howWords(went)} on ${fmtDate(went.on)}${went.confirmation ? `, confirmation ${went.confirmation}` : ""}`;
}

// "sent Dec 24, 2026", or "submitted through Textura Dec 24, 2026".
export function wentText(inv) {
  return `${inv && inv.submitted ? `submitted ${howWords(inv.submitted)}` : "sent"} ${fmtDate(sentDay(inv))}`;
}

// Where the person has to take it back themselves: "in Textura", "with the client".
export function whereToUndo(inv) {
  const went = (inv && inv.submitted) || {};
  return went.how === "portal" ? `in ${went.name || "their portal"}` : "with the client";
}

// The moment its figures were locked (domain.locked_at): for one submitted another way, when that was
// recorded, which can be days after the day it went (sent_at).
export const lockedAt = (inv) => (inv && ((inv.submitted || {}).at || inv.sent_at)) || "";

// ----- taking it back: every version that went, not only the last (domain.emailed_version) -----
const versions = (inv) => [...(inv.revisions || []), ...(inv.sent_at || inv.submitted ? [inv] : [])];
// What the person withdraws themselves: the last version through each way.
const byHand = (inv) => [...new Map(versions(inv).filter(v => v.submitted).map(v => [howWords(v.submitted), v])).values()];
const both = (words) => [...new Set(words)].join(" and ");
const alsoByHand = (inv) => {
  const them = byHand(inv);
  return them.length ? `The version submitted ${both(them.map(v => howWords(v.submitted)))} is still out: withdraw it ${both(them.map(whereToUndo))} yourself.` : "";
};

// Pull back and Delete draft: who is told, and what the person withdraws themselves. told(what) says
// the email, where one goes: what is "it", or "the version sent Dec 20, 2026" under a newer one.
export function withdrawText(inv, told) {
  const all = versions(inv), emailed = all.filter(v => !v.submitted).pop();
  if (!all.length) return "";
  if (!emailed) return `Duracash didn't email it, so nobody is told: withdraw it ${both(byHand(inv).map(whereToUndo))} yourself.`;
  return [told(emailed === inv ? "it" : `the version ${wentText(emailed)}`), alsoByHand(inv)].filter(Boolean).join(" ");
}

// Revise, and the draft it became: nobody is emailed now (soFar says so, where the last to go was emailed).
export function reviseText(inv, soFar) {
  const last = versions(inv).pop();
  if (last && last.submitted) return `Duracash didn't email it, so withdraw it ${whereToUndo(last)} yourself, then submit the corrected one.`;
  return [soFar, alsoByHand(inv)].filter(Boolean).join(" ");
}

// Which of a pay app's proofs are for this submission (its `submitted`): a corrected one needs its own.
// One kept before that was noted is for the submission there was when it was added.
export function proofsOf(j, inv, submitted) {
  const ats = versions(inv).filter(v => v.submitted).map(v => v.submitted.at || "");
  const isFor = (r) => r.proof_submitted_at || ats.filter(at => at <= (r.added_at || "")).pop() || ats[0];
  return (j.records || []).filter(r => r.proof_invoice_id === inv.id && isFor(r) === (submitted.at || ""));
}

// How the client takes pay apps: "email" unless the Client playbook says portal or paper.
export const clientTakes = (p) => (["portal", "paper"].includes((p || {}).takes_payapps) ? p.takes_payapps : "email");

// The portal's address and its host, only when it is a plain web address: the server checks it when
// it is saved, and it is checked again here before it becomes a link. raw is unescaped.
export function safePortal(raw) {
  try {
    const url = new URL(String(raw || ""));
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || !url.hostname) return null;
    return { href: url.href, host: url.host };
  } catch (_) { return null; }
}
export function portalLinkHtml(p, cls = "btn") {
  const link = clientTakes(p) === "portal" && safePortal(unesc(p.portal_url || ""));
  return link ? `<a class="${cls}" href="${esc(link.href)}" target="_blank" rel="noopener noreferrer">Open ${p.portal_name || "their portal"}</a> <span class="sub">${esc(link.host)}</span>` : "";
}

// ---------- the figures ----------
// Each column of the sheet: [key, label]. Money is whole cents.
export const SHEET_COLUMNS = [["scheduled", "Scheduled value"], ["previous", "Previous"], ["this_period", "This period"], ["stored", "Stored materials, balance now"],
  ["to_date", "Completed and stored to date"], ["pct", "Percent"], ["balance", "Balance to finish"], ["retainage", "Retainage"]];

// Stored materials is a balance, restated on each pay app. What moved since the one before, as far as the
// server can tell (another_way.py _stored_moves): its columns come only where a line has stored materials.
export const STORED_COLUMNS = [["stored_change", "Stored materials, change this period"], ["stored_received", "Stored materials received this period"], ["stored_installed", "Stored materials installed this period"]];
export const hasStored = (sheet) => sheet.rows.some(r => r.stored || r.stored_change);

// A figure as a portal's box takes it: 12345.67, no $ and no commas. From whole cents only.
export function plainFigure(key, value) {
  if (value == null) return "";
  if (key === "pct") return String(value);
  const n = Math.abs(value);
  return `${value < 0 ? "-" : ""}${Math.floor(n / 100)}.${String(n % 100).padStart(2, "0")}`;
}

// One cell of what Copy all puts on the clipboard: one line, and nothing a spreadsheet would run.
function cell(text) {
  const line = String(text ?? "").replace(/\s+/g, " ").trim();
  return /^[=+\-@]/.test(line) ? `'${line}` : line.replace(/^"/, "'\"");
}

// Every line and the totals, tab separated with a heading row, to paste into a spreadsheet or a
// portal that takes one. sheet is the server's answer, not escaped.
export function sheetTsv(sheet) {
  const priced = sheet.rows.every(r => r.scheduled != null);
  const cols = priced ? [...SHEET_COLUMNS, ...(hasStored(sheet) ? STORED_COLUMNS : [])] : [["this_period", "Amount"]];
  const out = [["Item", "Description", ...cols.map(([, label]) => label)]];
  for (const r of sheet.rows) out.push([cell(r.item), cell(r.description), ...cols.map(([k]) => plainFigure(k, r[k]))]);
  out.push(["", "Totals", ...cols.map(([k]) => plainFigure(k, sheet.totals[k]))]);
  return out.map(row => row.join("\t")).join("\n");
}
