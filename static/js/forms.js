// Forms: one field() for the label, required mark, input, error line and aria; what was typed
// kept across re-renders; errors shown in place, without a re-render.
//
// A form is any element with data-form-key="<key>". Each input carries data-field="<name>",
// where the name is the request's own key (ap_email, contract_cents), so a field error from
// the server (a 409's "fields") lands under the right input.

import { esc, centsFrom, commaProblem, dollarsText } from "./format.js";
import { validate, tidy, zipStateQuestion } from "./validate.js";
import { forgetSends, forgetAllSends } from "./sends.js";
import { dropTyped } from "./typed.js";

export const formDraft = {};   // form key -> {field name: text as typed}
export const formFiles = {};   // form key -> {name: the File chosen}, for keptFileInput()'s boxes
export const formErrors = {};  // form key -> {field name: message, _form: a message for no one field}
// form key -> {field name: {value, from, check, why, quiet}}: what a form was filled in from (New job
// record's "Tell us about the day"). from is shown under the box, check highlights it until it is
// changed; page: from a photo of a page. quiet marks a box filled along with another one in its row, which shows the words.
export const formMarks = {};

export function markClass(form, name) {
  const m = (formMarks[form] || {})[name];
  return m && m.check ? " from-check" : "";
}
const MARK_CHARS = 100;
export function markHtml(form, name, id) {
  const m = (formMarks[form] || {})[name];
  if (!m || (m.quiet && !m.check)) return "";
  const words = String(m.from || "");
  const from = m.quiet ? "" : words ? `from: “${words.length > MARK_CHARS ? words.slice(0, MARK_CHARS) + "…" : words}”` : m.page ? "from the page" : "from your words";
  return `<span class="from-words" id="${id}-from">${m.check ? `<strong class="from-look">Check</strong> ` : ""}${esc([from, m.check ? m.why : ""].filter(Boolean).join(" · "))}</span>`;
}

// What to show in a field: what was typed, else the saved value. Raw text, not escaped.
export function draftValue(key, name, fallback = "") {
  const d = formDraft[key];
  return d && d[name] != null ? d[name] : fallback;
}

// Which filling of a form is on the page: another one once it is cleared (it saved, or was cancelled) or the page is left.
// With no form, which visit of the page. A save notes it at the tap (app-core.js post).
let visits = 0;
const fillings = {};
export const fillingOf = (form = "") => `${visits}.${(form && fillings[form]) || 0}`;
// Asked at the tap, answers later: is that filling still the one on the page?
export function stillOn(form = "") { const at = fillingOf(form); return () => fillingOf(form) === at; }

// Forget a form's typed values and errors (after it saved, or was cancelled).
export function clearForm(key) {
  fillings[key] = (fillings[key] || 0) + 1;
  delete formDraft[key];
  delete formFiles[key];
  delete formErrors[key];
  delete formMarks[key];
  forgetSends(key);   // the next filling is another save (sends.js)
  dropTyped(key);     // and what the device kept of it (typed.js)
}

// One labelled field. label, help, placeholder, value and option texts are raw text and
// escaped here, so a value from the escaped state goes in through unesc().
// options: [[value, text], ...] makes a select; multiline makes a textarea.
// helpKey names the field's FIELD_HELP entry (the (i) text), put on the label as data-help.
// rule names a check in validate.js (phone, zip, state, email, licence, contract_number, name,
// street, city): the box is checked and tidied when it is left (watchForms), as the server does.
// oneAsText: a select with one choice reads as text (its value in a hidden input); buttons: the
// choices as a row of buttons, the picked one pressed (round 1, item 8: two choices, two buttons).
export function field({ form, name, id, label, type = "text", required = false, help = "", value = "", placeholder = "",
  autocomplete = "", inputmode = "", options = null, multiline = false, wide = false, attrs = "", helpKey = "", rule = "",
  oneAsText = false, buttons = false, suffix = "" }) {
  const err = (formErrors[form] || {})[name] || "";
  const current = type === "password" ? "" : String(draftValue(form, name, value ?? ""));
  const mark = markHtml(form, name, id);
  const checked = markClass(form, name);
  const describedBy = [help ? `${id}-help` : "", mark ? `${id}-from` : "", `${id}-err`].filter(Boolean).join(" ");
  const common = `id="${id}" name="${esc(name)}" data-field="${esc(name)}"${required ? " required" : ""}${err ? ' aria-invalid="true"' : ""} aria-describedby="${describedBy}"${placeholder ? ` placeholder="${esc(placeholder)}"` : ""}${autocomplete ? ` autocomplete="${autocomplete}"` : ""}${inputmode ? ` inputmode="${inputmode}"` : ""}${rule ? ` data-rule="${esc(rule)}"` : ""}${attrs ? " " + attrs : ""}`;
  const tail = `${help ? `<span class="sub field-help" id="${id}-help">${esc(help)}</span>` : ""}<span class="field-error" id="${id}-err">${esc(err)}</span></div>`;
  if (options && ((oneAsText && options.length === 1) || buttons)) {
    const picked = options.some(([v]) => String(v) === current) ? current : String(options[0][0]);
    const hidden = `<input type="hidden" ${common} value="${esc(picked)}">`;
    if (!buttons) return `<div class="field${wide ? " span-2" : ""}"><span class="field-label">${esc(label)}</span><span class="field-value">${esc(options[0][1])}</span>${hidden}${tail}`;
    const btn = ([v, text]) => `<button type="button" class="btn small${String(v) === picked ? "" : " secondary"}" data-action="seg-pick" data-for="${id}" data-value="${esc(v)}" aria-pressed="${String(v) === picked}">${esc(text)}</button>`;
    return `<div class="field${wide ? " span-2" : ""}"><span class="field-label" id="${id}-label">${esc(label)}</span><div class="seg" role="group" aria-labelledby="${id}-label">${hidden}${options.map(btn).join("")}</div>${tail}`;
  }
  let control;
  if (options) control = `<select ${common}>${options.map(([v, text]) => `<option value="${esc(v)}"${String(v) === current ? " selected" : ""}>${esc(text)}</option>`).join("")}</select>`;
  else if (multiline) control = `<textarea ${common}>${esc(current)}</textarea>`;
  else control = `<input ${common} type="${type}" value="${esc(current)}">`;
  // A unit after the box, such as the % on retainage (Stephen, 10 Nov).
  if (suffix && !options && !multiline) control = `<span class="with-suffix">${control}<span class="suffix" aria-hidden="true">${esc(suffix)}</span></span>`;
  return `<div class="field${wide ? " span-2" : ""}${checked}"><label for="${id}"${helpKey ? ` data-help="${esc(helpKey)}"` : ""}>${esc(label)}${required ? ' <span class="req">*</span>' : ""}</label>${control}${help ? `<span class="sub field-help" id="${id}-help">${esc(help)}</span>` : ""}${mark}<span class="field-error" id="${id}-err">${esc(err)}</span></div>`;
}

// A tick box that is part of what is being filled in: like typed text, it stays through a redraw
// (formDraft holds "1" or ""). Only a box drawn here is remembered. An agreement ("I accept",
// "Text me", "I checked it") is never drawn here: the person ticks it each time.
export function tickBox({ form, name, id, label, checked = false }) {
  const on = !!draftValue(form, name, checked ? "1" : "");
  return `<input type="checkbox" id="${id}" data-field="${esc(name)}" data-keep value="1"${on ? " checked" : ""}> ${esc(label)}`;
}

// A file box whose file stays chosen through a redraw (keepFiles puts it back once drawn). It isn't
// one of formValues' values: chosenFile gives it.
export function keptFileInput({ name, id, attrs = "" }) {
  return `<input type="file" id="${id}" data-keep-file="${esc(name)}"${attrs ? " " + attrs : ""}>`;
}
export function chosenFile(key, name) {
  const box = document.querySelector(`[data-form-key="${key}"] [data-keep-file="${name}"]`);
  return (box && box.files && box.files[0]) || (formFiles[key] || {})[name] || null;
}
export function keepFiles(root) {
  root.querySelectorAll("[data-keep-file]").forEach(box => {
    const file = (formFiles[box.closest("[data-form-key]")?.dataset.formKey] || {})[box.dataset.keepFile];
    if (!file || box.files.length) return;
    try {
      const put = new DataTransfer();
      put.items.add(file);
      box.files = put.files;
    } catch (_) { /* an older browser: the box shows no name, and chosenFile still gives the file */ }
  });
}

// Dollars: a text box (so "$48,500" and "48,500.00" both work), shown as "$48,500.00" once
// typed. cents is the saved amount, if any.
export function moneyField(opts) {
  const { cents, ...rest } = opts;
  // inputmode "text" where a minus sign is allowed (a phone's decimal pad has none).
  return field({ ...rest, type: "text", inputmode: opts.inputmode || "decimal", autocomplete: "off",
    value: cents != null ? dollarsText(cents) : (opts.value || ""), attrs: `data-money="1"${opts.attrs ? " " + opts.attrs : ""}` });
}

// The form-level error line, for a message that belongs to no one field.
export function formErrorLine(key) {
  const msg = (formErrors[key] || {})._form;
  return `<div class="form-error" role="alert" data-form-error${msg ? "" : " hidden"}>${esc(msg || "")}</div>`;
}

// Show these errors ({field name: message}) under their inputs, in place: no re-render, so
// nothing typed is lost. Errors for fields this form doesn't show go in its error line.
// Returns the first input with an error (to focus), or null.
// The number boxes of a table (a schedule's quantities, rates and amounts), which are sent as typed:
// one with a comma that isn't between thousands says so under itself, and nothing is sent.
export function refuseCommas(selector) {
  let first = null;
  for (const input of document.querySelectorAll(selector)) {
    const msg = input.disabled ? "" : commaProblem(input.value), id = `${input.id || `box-${Object.values(input.dataset).join("-")}`}-err`;
    let said = document.getElementById(id);
    if (msg) {
      if (!said) {
        said = document.createElement("span");
        said.id = id;
        said.className = "field-error";
        said.setAttribute("role", "alert");
        (input.closest(".with-suffix") || input).after(said);
      }
      said.textContent = msg;
      input.setAttribute("aria-invalid", "true");
      input.setAttribute("aria-describedby", id);
      first = first || input;
    } else if (said) { said.textContent = ""; input.removeAttribute("aria-invalid"); }
  }
  first?.focus();
  return !!first;
}

export function showFieldErrors(key, errors = {}) {
  const root = document.querySelector(`[data-form-key="${key}"]`);
  const inputs = root ? [...root.querySelectorAll("[data-field]")] : [];
  const shown = new Set(inputs.filter(i => document.getElementById(`${i.id}-err`)).map(i => i.dataset.field));   // a bare box has no line of its own: said over the form
  const rest = Object.entries(errors).filter(([k]) => k !== "_form" && !shown.has(k)).map(([, m]) => m);
  if (errors._form) rest.unshift(errors._form);
  formErrors[key] = { ...errors, _form: rest.join(" ") };
  if (!formErrors[key]._form) delete formErrors[key]._form;
  let first = null;
  for (const input of inputs) {
    const msg = errors[input.dataset.field] || "";
    const span = document.getElementById(`${input.id}-err`);
    if (span) span.textContent = msg;
    if (msg) {
      input.setAttribute("aria-invalid", "true");
      first = first || input;
      // A field folded away in a section opens so its error can be seen.
      const folded = input.closest("details");
      if (folded) folded.open = true;
    }
    else input.removeAttribute("aria-invalid");
  }
  if (root) {
    let line = root.querySelector("[data-form-error]");
    if (!line && rest.length) {
      line = document.createElement("div");
      line.className = "form-error";
      line.setAttribute("role", "alert");
      line.setAttribute("data-form-error", "");
      root.prepend(line);
    }
    if (line) { line.textContent = rest.join(" "); line.hidden = !rest.length; }
  }
  return first;
}

// Show errors and move to the first one. Returns true when there were any.
export function refuseForm(key, errors) {
  if (!Object.keys(errors).length) return false;
  const first = showFieldErrors(key, errors);
  (first || document.querySelector(`[data-form-key="${key}"] [data-form-error]`))?.focus?.();
  first?.scrollIntoView?.({ block: "center", behavior: "smooth" });
  return true;
}

// The values of a form's fields, by name, as typed (trimmed).
export function formValues(key) {
  const out = {};
  document.querySelectorAll(`[data-form-key="${key}"] [data-field]`).forEach(i => { out[i.dataset.field] = i.type === "checkbox" && !i.checked ? "" : i.value.trim(); });
  return out;
}

// Once, at start-up: remember what is typed, ticked (tickBox) or chosen (keptFileInput), clear a field's error as it is fixed, and show
// dollars as "$48,500.00" when the box is left.
export function watchForms(root = document) {
  const remember = (e) => {
    const el = e.target;
    const form = el && el.dataset && (el.dataset.field || el.dataset.keepFile) && el.closest("[data-form-key]");
    if (!form) return;
    const key = form.dataset.formKey;
    if (el.dataset.keepFile) { (formFiles[key] ||= {})[el.dataset.keepFile] = (el.files && el.files[0]) || null; return; }
    // A password is never kept: a re-render shows its box empty. Nor is a tick, unless it is tickBox()'s.
    if (el.type === "checkbox") { if (el.dataset.keep !== undefined) (formDraft[key] ||= {})[el.dataset.field] = el.checked ? "1" : ""; }
    else if (el.type !== "password") (formDraft[key] ||= {})[el.dataset.field] = el.value;
    // A box filled in from someone's words, now changed by hand: it has been looked at.
    const mark = (formMarks[key] || {})[el.dataset.field];
    if (mark && mark.check) {
      mark.check = false;
      el.closest(".from-check")?.classList.remove("from-check");
      document.querySelector(`#${el.id}-from .from-look`)?.remove();
    }
    const errs = formErrors[key];
    if (errs && errs[el.dataset.field]) {
      delete errs[el.dataset.field];
      el.removeAttribute("aria-invalid");
      const span = document.getElementById(`${el.id}-err`);
      if (span) span.textContent = "";
    }
  };
  root.addEventListener("input", remember);
  root.addEventListener("change", remember);
  // A state picked from its list, or a ZIP changed, re-asks whether they fit (askZipState).
  root.addEventListener("change", (e) => {
    const el = e.target;
    if (!el || !el.dataset || (el.dataset.rule !== "state" && el.dataset.rule !== "zip")) return;
    const form = el.closest("[data-form-key]");
    if (form) askZipState(form);
  });
  root.addEventListener("focusout", (e) => {
    const el = e.target;
    if (el && el.dataset && el.dataset.rule) checkRule(el);
    if (!el || !el.dataset || !el.dataset.money || !el.value.trim()) return;
    const { cents, error } = centsFrom(el.value);
    if (error) return;
    el.value = dollarsText(cents);
    const form = el.closest("[data-form-key]");
    if (form) (formDraft[form.dataset.formKey] ||= {})[el.dataset.field] = el.value;
  });
}

// A box with a rule, just left: tidied (a phone as (404) 555-0123), and its error shown under it,
// or cleared, in place. Blank is left to the required check on save.
export function checkRule(el) {
  const rule = el.dataset.rule;
  const value = tidy(rule, el.value.trim());
  if (value !== el.value.trim()) el.value = value;
  const form = el.closest && el.closest("[data-form-key]");
  const key = form && form.dataset.formKey;
  if (key && el.dataset.field) (formDraft[key] ||= {})[el.dataset.field] = el.value;
  const msg = validate(rule, el.value);
  if (key && el.dataset.field) {
    const errs = (formErrors[key] ||= {});
    if (msg) errs[el.dataset.field] = msg; else delete errs[el.dataset.field];
  }
  const span = document.getElementById(`${el.id}-err`);
  if (span) span.textContent = msg;
  if (msg) el.setAttribute("aria-invalid", "true"); else el.removeAttribute("aria-invalid");
  if (form && (rule === "zip" || rule === "state")) askZipState(form);
  return msg;
}

// A ZIP from another state is questioned under the ZIP box (Stephen, 10 Nov); it doesn't stop a save.
export function askZipState(form) {
  const zip = form.querySelector('[data-rule="zip"]');
  if (!zip) return "";
  const state = form.querySelector('[data-rule="state"]');
  const question = zipStateQuestion(zip.value, state ? state.value : "");
  let note = document.getElementById(`${zip.id}-ask`);
  if (!note && question) {
    note = document.createElement("span");
    note.className = "field-ask";
    note.id = `${zip.id}-ask`;
    note.setAttribute("role", "status");
    (document.getElementById(`${zip.id}-err`) || zip).insertAdjacentElement("afterend", note);
  }
  if (note) note.textContent = question;
  return question;
}

// Forget every form (moving to another page).
export function clearAllForms() {
  visits++;
  for (const k of Object.keys(formDraft)) delete formDraft[k];
  for (const k of Object.keys(formFiles)) delete formFiles[k];
  for (const k of Object.keys(formErrors)) delete formErrors[k];
  for (const k of Object.keys(formMarks)) delete formMarks[k];   // else an emptied box still says where its words came from
  forgetAllSends();
}
