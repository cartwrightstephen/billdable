// Small DOM helpers shared by the views.
import { onSessionEnd, SessionEnded } from "./state.js";

export function moreButton(kind, page) {
  return page && page.entries.length < page.total
    ? `<p><button class="btn small secondary" data-action="list-more" data-kind="${kind}">Show older (${page.total - page.entries.length} more)</button></p>` : "";
}

// A money cell that reads $0.00: hidden on a phone, where a card of noughts says nothing
// (R6-02). The contract total and the next step always show.
export const KEEP_ZERO = new Set(["Contract total", "Next"]);
export function isZeroMoney(text) { return /^-?\$0\.00$/.test(String(text ?? "").trim()); }

// Tables become cards on a phone: each cell carries its column's name for the CSS to show.
// A schedule of values keeps its own layout (sov-table: cards only below 600 px), but its
// cells get the same names, except where the markup set a better one ("% done").
export function labelTables(root) {
  root.querySelectorAll(".main table").forEach(t => {
    const head = t.rows[0];
    if (!head || !head.querySelector("th")) return;
    if (!t.classList.contains("sov-table")) t.classList.add("stack");
    head.classList.add("head-row");
    const labels = [...head.cells].map(c => c.textContent.replace(/[↑↓]/g, "").trim());
    [...t.rows].slice(1).forEach(r => [...r.cells].forEach((c, i) => {
      if (labels[i] && r.cells.length > 1 && !c.hasAttribute("data-label")) c.dataset.label = labels[i];
      if (c.classList.contains("num") && isZeroMoney(c.textContent) && !KEEP_ZERO.has(labels[i])) c.classList.add("zero");
    }));
  });
}

// While a form is being saved it can't be typed in: what was typed then wasn't in the save, and went with the
// form once it was saved. on also has to be in the drawn HTML (savingAttrs), since a redraw makes a new card.
export const savingAttrs = (on) => (on ? ' inert aria-busy="true"' : "");
export function showSaving(card, button, on, words) {
  if (!card || !!card.inert === on) return;
  card.inert = on;
  if (on) card.setAttribute("aria-busy", "true"); else card.removeAttribute("aria-busy");
  if (button) button.textContent = on ? "Saving…" : words;
  // Refused: the box with the error takes the cursor now that it can.
  if (!on && button && (!document.activeElement || document.activeElement === document.body)) (card.querySelector('[aria-invalid="true"]') || button).focus({ preventScroll: true });
}

// Answer an open askConfirm with Cancel (the browser's Back). True when there was one.
export function cancelConfirm() {
  const open = document.querySelector("dialog.confirm-dialog[open]");
  if (open) open.dispatchEvent(new Event("cancel", { cancelable: true }));
  return !!open;
}

// An in-page confirmation instead of the browser's confirm(): styled like the app, the focus
// stays inside it, Escape cancels. The message is plain text. Resolves true for the main button,
// false for Cancel, and "alt" for altLabel's button when there is one (a second, gentler way out).
// Signed out while it is open: it closes, and what asked it goes no further (state.js SessionEnded).
const asking = new Set();
onSessionEnd(() => { for (const end of asking) end(); asking.clear(); });
export function askConfirm(message, okLabel = "Yes", danger = false, altLabel = "") {
  return new Promise((resolve, reject) => {
    const back = document.activeElement;
    const dlg = document.createElement("dialog");
    dlg.className = "confirm-dialog";
    dlg.setAttribute("aria-labelledby", "confirm-text");
    const text = document.createElement("p");
    text.id = "confirm-text";
    text.textContent = message;
    const row = document.createElement("div");
    row.className = "confirm-actions";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "btn secondary";
    cancel.textContent = "Cancel";
    const ok = document.createElement("button");
    ok.type = "button";
    ok.className = danger ? "btn danger" : "btn";
    ok.textContent = okLabel;
    row.append(cancel);
    if (altLabel) {
      const alt = document.createElement("button");
      alt.type = "button";
      alt.className = "btn secondary";
      alt.textContent = altLabel;
      alt.addEventListener("click", () => done("alt"));
      row.append(alt);
    }
    row.append(ok);
    dlg.append(text, row);
    document.body.append(dlg);
    const shut = () => { asking.delete(end); dlg.close(); dlg.remove(); };
    const end = () => { shut(); reject(new SessionEnded("signed out meanwhile")); };
    asking.add(end);
    const done = (answer) => {
      shut();
      if (back && back.focus) back.focus();
      resolve(answer);
    };
    cancel.addEventListener("click", () => done(false));
    ok.addEventListener("click", () => done(true));
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); done(false); });
    dlg.showModal();
    cancel.focus();  // the safe choice has the focus
  });
}

// A focused control without an id, described by its tag and data-* (data-action, data-kind,
// data-n, data-id...), so the redraw can put the focus back on the one that does the same thing
// (a filter chip, a row's button). Null for anything without a data-action: nothing to go by.
export function focusSignature(el) {
  if (!el || !el.dataset || !(el.dataset.action || el.dataset.key) || !el.tagName) return null;
  return { tag: el.tagName.toLowerCase(), data: { ...el.dataset } };
}
export function findBySignature(root, sig) {
  if (!root || !sig) return null;
  const sel = sig.tag + Object.entries(sig.data).map(([k, v]) =>
    `[data-${k.replace(/[A-Z]/g, c => "-" + c.toLowerCase())}="${String(v).replace(/["\\]/g, "\\$&")}"]`).join("");
  try { return root.querySelector(sel); } catch (_) { return null; }
}

// Put the cursor in a box once the page has drawn, unless the person has already gone to another
// box by then: the frame can come late, and the focus would take what they are typing elsewhere.
export function focusAfterDraw(find) {
  const before = document.activeElement;
  requestAnimationFrame(() => {
    const now = document.activeElement;
    if (now && now !== before && now !== document.body && now.isConnected) return;
    find()?.focus();
  });
}

// A section title with a small (i) beside it that opens the section's explanation (Nov 26
// walkthrough: "a little i pop up somewhere on top of notifications"): the "for you and your
// team" kind of words stay out of the page and are one tap away. A <details>, so it needs no
// script, opens by tap or keyboard, and a screen reader announces it as a disclosure. title and
// label are raw text; body is HTML the caller has escaped.
export function titleWithInfo(title, label, body, { level = 2, id = "" } = {}) {
  const t = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  return `<div class="title-info"><h${level}${id ? ` id="${id}"` : ""}>${t(title)}</h${level}>`
    + `<details class="info-pop"><summary aria-label="${t(label)}" title="${t(label)}"><span aria-hidden="true">i</span></summary>`
    + `<div class="info-pop-body" role="note">${body}</div></details></div>`;
}
