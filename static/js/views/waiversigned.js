// Was a lien waiver signed? (Dec 24, Georgia only; domain/gawaivers.py). A waiver signed on paper or in
// the client's portal leaves no file here, and its 90 days run all the same: asked on the "Record as
// submitted" form, with "I have this" on a waiver, and on the pay app's page once it has gone. The
// dates it gives are on the To Do and Jobs, Compliance; this page never works them out.
import { unesc, fmtDate } from "../format.js";
import { field, formErrorLine, refuseForm, formValues, draftValue } from "../forms.js";
import { formOpen } from "../state.js";
import { may, can, post } from "../app-core.js";

const KINDS = [["interim", "Interim waiver (progress payment)"], ["final", "Final waiver"]];
const mayUse = () => may("waiver-signed") || can("send_waivers");   // profiles.JOB_ACTION_ALSO
export const lastSaid = (target) => { const said = ((target && target.waiver_signed) || {}).said || []; return said[said.length - 1] || {}; };
const kindOf = (kind) => (unesc(kind || "").includes("final") ? "final" : "interim");

// The questions, for a form (key). had: what was said before; kind: the waiver the document asks for, if known.
export function waiverSaidFields(key, had = {}, { kind = "", answer = "" } = {}) {
  const f = (o) => field({ form: key, id: `${key}-${o.name}`, ...o });
  const now = draftValue(key, "waiver_answer", unesc(had.answer || answer));
  const when = (html) => `<div data-waiver-yes${now === "yes" ? "" : " hidden"}>${html}</div>`;
  return `${f({ name: "waiver_answer", label: "Was a lien waiver signed for it?", value: unesc(had.answer || answer), attrs: "data-waiver-answer", options: [["", "Not answered"], ["yes", "Yes"], ["no", "No"]],
      help: "On paper or in their portal counts. In Georgia a signed waiver can take effect 90 days after its date even if you aren't paid." })}
    ${when(f({ name: "waiver_kind", label: "Which waiver", value: unesc(had.kind || "") || kindOf(kind), options: KINDS }))}
    ${when(f({ name: "waiver_dated_on", label: "Date on the waiver", type: "date", value: unesc(had.dated_on || ""), help: "Leave it blank if you don't know. The days then count from the day the pay app went." }))}
    ${when(f({ name: "waiver_signed_on", label: "Day you signed it, if different", type: "date", value: unesc(had.signed_on || "") }))}`;
}
export const waiverSaidBody = (v) => Object.fromEntries(Object.entries(v).filter(([k]) => k.startsWith("waiver_")));

// On a pay app that went (inv), or on the closeout documents for the retainage (inv null).
export function waiverSignedCardHtml(j, inv) {
  const target = inv || j, out = inv ? inv.waiver_out : j.retainage_waiver_out;
  if (!j.waiver_georgia || !mayUse() || j.closed) return "";
  if (inv ? inv.waiver_out === undefined : !(j.money && j.money.retainage_open_cents > 0)) return "";
  const said = lastSaid(target), settled = (target.waiver_signed || {}).settled, ask = !!inv && inv.waiver_ask;
  if (inv && inv.status === "void" && !out && !settled) return "";
  const which = inv ? inv.id : "retainage", key = `waiver-said-${which}`, open = !!formOpen[key];
  const back = !!inv && ["void", "draft", "awaiting_approval"].includes(inv.status);
  const line = settled ? `${settled.what === "returned" ? "The client gave the waiver back" : "The client took another waiver in its place"}, recorded by ${settled.by} ${fmtDate(settled.at)}.`
    : said.answer === "yes" ? `${said.kind === "final" ? "Final" : "Interim"} waiver signed${said.dated_on ? `, dated ${fmtDate(said.dated_on)}` : ". Its date isn't known: enter it if you can, because the 90 days may count from it"}.`
    : out ? "A signed waiver went with it. If the date on the waiver is earlier than the day it went, enter it: the 90 days may count from it."
    : said.answer === "no" ? `No lien waiver was signed, recorded by ${said.by} ${fmtDate(said.at)}.`
    : ask ? "Was a lien waiver signed for this pay app, on paper or in their portal? In Georgia a signed waiver can take effect 90 days after its date even if you aren't paid."
    : "No lien waiver is recorded for it.";
  const settle = (what, words) => `<button class="btn small secondary" data-action="waiver-settled" data-id="${j.id}" data-which="${which}" data-what="${what}">${words}</button>`;
  return `<div class="card waiver-said${ask ? " needs-answer" : ""}" id="waiver-said-card"><h2>Lien waiver signed${ask ? "?" : ""}</h2>
    <p>${line}</p>
    ${out && back ? `<p class="notice" role="note">The pay app came back, but the waiver is still with the client as far as Duracash knows, and its 90 days go on. Ask for it back in writing.</p>` : ""}
    ${out ? `<p class="sub">Its 90 days are on Jobs, Compliance and, as they run out, on the Dashboard.</p>` : ""}
    ${open ? `<div data-form-key="${key}">${formErrorLine(key)}<div class="form-grid">${waiverSaidFields(key, said, { answer: out && !said.answer ? "yes" : "" })}</div>
      <div class="form-inline"><button class="btn small" data-action="waiver-said-save" data-id="${j.id}" data-which="${which}">Save</button>
      <button class="btn small secondary" data-action="toggle-form" data-form="${key}">Cancel</button></div></div>`
    : `<div class="form-inline">${settled ? settle("", "It is still with the client") : `<button class="btn small${ask ? "" : " secondary"}" data-action="toggle-form" data-form="${key}">${ask ? "Answer" : "Change"}</button>`}
      ${out ? settle("returned", "The client gave it back") + settle("replaced", "Another waiver replaced it") : ""}</div>`}
  </div>`;
}

if (typeof document !== "undefined" && document.addEventListener) {
  // The kind and dates show with a Yes: no redraw.
  document.addEventListener("change", (e) => {
    const pick = e.target;
    if (!pick || !pick.dataset || pick.dataset.waiverAnswer === undefined) return;
    pick.closest("[data-form-key]").querySelectorAll("[data-waiver-yes]").forEach(box => { box.hidden = pick.value !== "yes"; });
  });
}

export const actions = {
  "waiver-said-save": async (el, id) => {
    const key = `waiver-said-${el.dataset.which}`, v = formValues(key);
    if (refuseForm(key, v.waiver_answer ? {} : { waiver_answer: "Say whether a lien waiver was signed." })) return null;
    return post(`/api/jobs/${id}/waiver-signed/${el.dataset.which}`, waiverSaidBody(v), { formKey: key, close: key });
  },
  "waiver-settled": (el, id) => post(`/api/jobs/${id}/waiver-signed/${el.dataset.which}`, { waiver_settled: el.dataset.what }),
};
