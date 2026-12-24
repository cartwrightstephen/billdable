// Was a lien waiver signed? (Dec 24, Georgia only; domain/gawaivers.py). A waiver signed on paper or in
// the client's portal leaves no file here, and its 90 days run all the same: asked on the "Record as
// submitted" form, with "I have this" on a waiver, and on the pay app's page once it has gone. The
// dates it gives are on the To Do and Jobs, Compliance; this page never works them out.
import { unesc, fmtDate } from "../format.js";
import { field, formErrorLine, refuseForm, formValues, draftValue } from "../forms.js";
import { formOpen } from "../state.js";
import { may, can, post, showRefused, toast, notSaved, about } from "../app-core.js";
import { nameOf } from "../savenames.js";
import { askConfirm } from "../dom.js";

const KINDS = [["interim", "Interim waiver (progress payment)"], ["final", "Final waiver"]];
const mayUse = () => may("waiver-signed") || can("send_waivers");   // profiles.JOB_ACTION_ALSO
// What was said of the version about to go ("I have this" on its waiver), for the form that sends it.
// One already with the client is another waiver: the next version starts blank.
export const lastSaid = (target) => (((target && (target.waiver_list || target.retainage_waiver_list)) || []).filter(w => !w.went && w.answer && !w.ended).pop()) || {};
const kindOf = (kind) => (unesc(kind || "").includes("final") ? "final" : "interim");

const f = (key, o) => field({ form: key, id: `${key}-${o.name}`, ...o });
const dateFields = (key, had, kind, blank) => [
  f(key, { name: "waiver_kind", label: "Which waiver", value: unesc(had.kind || "") || kindOf(kind), options: KINDS }),
  f(key, { name: "waiver_dated_on", label: "Date on the waiver", type: "date", value: unesc(had.dated_on || ""), help: `Leave it blank if you don't know. The days then count from ${blank}.` }),
  f(key, { name: "waiver_signed_on", label: "Day you signed it, if different", type: "date", value: unesc(had.signed_on || "") })];

// The questions, for a form (key). had: what was said before; kind: the waiver the document asks for, if known;
// again: a version of it went before, so this is about another waiver.
export function waiverSaidFields(key, had = {}, { kind = "", answer = "", again = false } = {}) {
  const now = draftValue(key, "waiver_answer", unesc(had.answer || answer));
  return `${f(key, { name: "waiver_answer", label: again ? "Was a new lien waiver signed for this version?" : "Was a lien waiver signed for it?", value: unesc(had.answer || answer), attrs: "data-waiver-answer", options: [["", "Not answered"], ["yes", "Yes"], ["no", "No"]],
      help: "On paper or in their portal counts. In Georgia a signed waiver can take effect 90 days after its date even if you aren't paid." })}
    ${dateFields(key, had, kind, "the day the pay app went").map(html => `<div data-waiver-yes${now === "yes" ? "" : " hidden"}>${html}</div>`).join("")}`;
}
export const waiverSaidBody = (v) => Object.fromEntries(Object.entries(v).filter(([k]) => k.startsWith("waiver_")));

// "Another waiver replaced it": the one the client has now, from those here or a new one with its kind and date.
function replacedFields(key, others) {
  const now = draftValue(key, "waiver_replaced_by", others.length ? unesc(others[others.length - 1].id) : "");
  return `${others.length ? f(key, { name: "waiver_replaced_by", label: "Which waiver does the client have now?", value: now, attrs: "data-waiver-replaced", options: [...others.map(o => [unesc(o.id), unesc(o.label)]), ["", "A new one, not here yet"]] }) : ""}
    ${dateFields(key, {}, "", "the first waiver's date, the safest day").map(html => `<div data-waiver-new${now ? " hidden" : ""}>${html}</div>`).join("")}`;
}

// A save the server asks about first: one that would stop the 90 days of a waiver still out showing (the job leaves
// Georgia, or is deleted; gawaivers.stop_waivers), and another waiver with the date of one still out (compliance.py
// _keep_typed). It names it, and the save goes only with a yes. Asked only of the one who tapped, still
// on that page; gone on since, post has said by name that it isn't saved. opts.ownRefusal: the caller shows a refusal.
export async function postUnlessWaiverOut(path, body, opts = {}, yes = "Save anyway") {
  const r = await post(path, body, { ...opts, ownRefusal: true });
  if (!r || r.status !== 409 || !r.mine) return r;
  const ask = r.data.waivers_stop ? ["waivers_stop_ok", yes, true] : r.data.waiver_same ? ["waiver_same_ok", "Yes, another waiver", false] : null;
  if (!ask || body[ask[0]]) { if (!opts.ownRefusal && (!Object.keys(r.data.fields || {}).length || !opts.formKey)) showRefused(r.data); return r; }
  const { what, verb } = nameOf(path, body);
  if (await askConfirm(about(what, r.data.error), ask[1], ask[2])) return postUnlessWaiverOut(path, { ...body, [ask[0]]: true }, opts, yes);
  toast(notSaved(what, [], verb));
  return { ...r, asked: true };
}

// A form's key: kind, whose (the retainage has no id of its own, so its job's), and which waiver.
const keyFor = (kind, jobId, which, id) => `waiver-${kind}-${which === "retainage" ? `retainage-${jobId}` : which}-${id || "new"}`;

// On a pay app that went (inv), or on the closeout documents for the retainage (inv null): each waiver by
// itself, with what became of it, and a question for each version nobody has answered for.
export function waiverSignedCardHtml(j, inv) {
  const out = inv ? inv.waiver_out : j.retainage_waiver_out, list = (inv ? inv.waiver_list : j.retainage_waiver_list) || [], asks = (inv && inv.waiver_asks) || [];
  if (!j.waiver_georgia || !mayUse() || (j.closed && !out)) return "";
  if (inv ? inv.waiver_out === undefined : !(j.money && j.money.retainage_open_cents > 0) && !out && !list.some(w => w.ended && w.ended.what === "settled")) return "";
  const which = inv ? inv.id : "retainage";
  const back = !!inv && ["void", "draft", "awaiting_approval"].includes(inv.status);
  const attrs = (id) => `data-id="${j.id}" data-which="${which}" data-waiver="${id}" data-seen="${(list.find(w => w.id === id) || {}).turn || 0}"`;
  const toggle = (key, words, quiet = true) => `<button class="btn small${quiet ? " secondary" : ""}" data-action="toggle-form" data-form="${key}">${words}</button>`;
  const form = (key, id, action, fields) => `<div data-form-key="${key}">${formErrorLine(key)}<div class="form-grid">${fields}</div>
      <div class="form-inline"><button class="btn small" data-action="${action}" ${attrs(id)}>Save</button>${toggle(key, "Cancel")}</div></div>`;
  const settle = (id, what, words) => `<button class="btn small secondary" data-action="waiver-settled" ${attrs(id)} data-what="${what}">${words}</button>`;
  const ask = (id, words, last) => {
    const key = keyFor("said", j.id, which, id);
    return `<div class="waiver-one"><p>${words}</p>${formOpen[key] ? form(key, id, "waiver-said-save", waiverSaidFields(key, {}, { again: (inv.waiver_versions || 1) > 1 })) : `<div class="form-inline">${toggle(key, "Answer", !last)}</div>`}</div>`;
  };
  const many = (inv && inv.waiver_versions || 0) > 1;
  const questions = asks.map((a, n) => ask(a.id, `Was a${many ? " new" : ""} lien waiver signed for ${many ? `the version ${a.words}` : "this pay app"}, on paper or in their portal? ${n ? "" : "In Georgia a signed waiver can take effect 90 days after its date even if you aren't paid."}`, n === 0));
  const one = (w) => {
    const change = keyFor("said", j.id, which, w.id), swap = keyFor("replace", j.id, which, w.id), others = list.filter(o => o.live && o.id !== w.id);
    const line = w.ended ? `${w.label}: ${w.ended.what === "returned" ? "the client gave it back" : w.ended.what === "settled" ? "nothing more is owed on it" : `the client took another in its place${w.ended.replaced_by ? ` (${w.ended.replaced_by})` : ""}`}, recorded by ${w.ended.by} ${fmtDate(w.ended.at)}.`
      : w.answer === "no" && !w.live ? `No lien waiver was signed, recorded by ${w.by} ${fmtDate(w.at)}.`
      : `${w.label}${w.filed_on ? `, affidavit of nonpayment filed ${fmtDate(w.filed_on)}` : ""}.${w.assumed ? " Its own date isn't known, so its days are counted from the first one's: enter it if you can."
        : !w.date_known ? " If the date on the waiver is earlier, enter it: the 90 days may count from it." : ""}`;
    return `<div class="waiver-one${w.ended ? " ended" : ""}"><p>${line}</p>
      ${w.old ? `<p class="sub">Duracash used to keep one answer for the pay app, and worked this out from it. Check it, and change it if it isn't right.</p>` : ""}
      ${formOpen[change] ? form(change, w.id, "waiver-said-save", waiverSaidFields(change, w, { answer: w.live ? "yes" : "" }))
      : formOpen[swap] ? form(swap, w.id, "waiver-replaced-save", replacedFields(swap, others))
      : `<div class="form-inline" data-form-key="${keyFor("ended", j.id, which, w.id)}">${toggle(change, "Change")}${w.ended ? settle(w.id, "", "It is still with the client") : ""}${w.live ? settle(w.id, "returned", "The client gave it back") + toggle(swap, "Another waiver replaced it") + (!inv && !j.retainage_waiver_owed ? settle(w.id, "settled", "Nothing more is owed on it") : "") : ""}</div>`}</div>`;
  };
  const shown = list.filter(w => w.went || w.answer);
  const retKey = keyFor("said", j.id, which, "");
  return `<div class="card waiver-said${asks.length ? " needs-answer" : ""}" id="waiver-said-card"><h2>Lien waiver${shown.length > 1 ? "s" : ""} signed${asks.length ? "?" : ""}</h2>
    ${questions.join("")}${shown.map(one).join("")}
    ${!inv && !shown.length ? `<p>No lien waiver is recorded for the retainage.</p>${formOpen[retKey] ? form(retKey, "", "waiver-said-save", waiverSaidFields(retKey)) : `<div class="form-inline">${toggle(retKey, "Answer")}</div>`}` : ""}
    ${out && back ? `<p class="notice" role="note">The pay app came back, but a waiver is still with the client as far as Duracash knows, and its 90 days go on. Ask for it back in writing.</p>` : ""}
    ${out ? `<p class="sub">Its 90 days are on Jobs, Compliance and, as they run out, on the Dashboard.</p>` : ""}
  </div>`;
}

if (typeof document !== "undefined" && document.addEventListener) {
  // The kind and dates show with a Yes, or with a new waiver in the old one's place: no redraw.
  document.addEventListener("change", (e) => {
    const d = e.target && e.target.dataset, show = (sel, on) => e.target.closest("[data-form-key]").querySelectorAll(sel).forEach(box => { box.hidden = !on; });
    if (d && d.waiverAnswer !== undefined) show("[data-waiver-yes]", e.target.value === "yes");
    if (d && d.waiverReplaced !== undefined) show("[data-waiver-new]", !e.target.value);
  });
}

// seen: which change to that waiver the button was showing. The same tap after it was changed and changed back is another
// save, not the one before sent again (sends.js): "gave it back", its answer lost, undone, and given back after all.
const saveWaiver = (el, id, key, body) => post(`/api/jobs/${id}/waiver-signed/${el.dataset.which}`, { ...(el.dataset.waiver ? { waiver_id: el.dataset.waiver } : {}), ...body, seen: el.dataset.seen }, { formKey: key, close: key });
export const actions = {
  "waiver-said-save": async (el, id) => {
    const key = keyFor("said", id, el.dataset.which, el.dataset.waiver), v = formValues(key);
    if (refuseForm(key, v.waiver_answer ? {} : { waiver_answer: "Say whether a lien waiver was signed." })) return null;
    return saveWaiver(el, id, key, waiverSaidBody(v));
  },
  "waiver-replaced-save": (el, id) => {
    const key = keyFor("replace", id, el.dataset.which, el.dataset.waiver);
    return saveWaiver(el, id, key, { ...waiverSaidBody(formValues(key)), waiver_settled: "replaced" });
  },
  "waiver-settled": (el, id) => saveWaiver(el, id, keyFor("ended", id, el.dataset.which, el.dataset.waiver), { waiver_settled: el.dataset.what }),
};
