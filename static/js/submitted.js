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
export const SHEET_COLUMNS = [["scheduled", "Scheduled value"], ["previous", "Previous"], ["this_period", "This period"], ["stored", "Stored materials"],
  ["to_date", "Completed and stored to date"], ["pct", "Percent"], ["balance", "Balance to finish"], ["retainage", "Retainage"]];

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
  const cols = priced ? SHEET_COLUMNS : [["this_period", "Amount"]];
  const out = [["Item", "Description", ...cols.map(([, label]) => label)]];
  for (const r of sheet.rows) out.push([cell(r.item), cell(r.description), ...cols.map(([k]) => plainFigure(k, r[k]))]);
  out.push(["", "Totals", ...cols.map(([k]) => plainFigure(k, sheet.totals[k]))]);
  return out.map(row => row.join("\t")).join("\n");
}
