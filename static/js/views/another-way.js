// Review & send's other way (Dec 24): "I submitted it another way", for a client who takes pay apps
// through a portal or on paper; the figures to type into the portal; and, once it is recorded, how it
// went and its proof. The server's side is domain/another_way.py.
import { esc, unesc, money, fmtDateTime } from "../format.js";
import { askConfirm } from "../dom.js";
import { field, formErrorLine, refuseForm, formValues, keptFileInput, chosenFile, clearForm, draftValue, stillOn } from "../forms.js";
import { readJson, sendFile } from "../net.js";
import { termText } from "../terms.js";
import { state, formOpen, onSessionEnd } from "../state.js";
import { may, perms, render, post, load, toast, fileLink, moreDetails, showRefused } from "../app-core.js";
import { localDay } from "../tasks.js";
import { unconditionalAttached } from "./paperwork.js";
import { waiverSaidFields, waiverSaidBody, lastSaid } from "./waiversigned.js";
import { sendRefused } from "./payapps.js";
import { HOWS, SHEET_COLUMNS, STORED_COLUMNS, hasStored, clientTakes, plainFigure, portalLinkHtml, proofsOf, sheetTsv, submittedText } from "../submitted.js";

const DRAFT = ["draft", "awaiting_approval"];
const PROOF_TYPES = ".pdf,.png,.jpg,.jpeg,.heic,.eml,.doc,.docx";
const takesWords = (p) => (clientTakes(p) === "paper" ? "on paper" : `through ${p.portal_name || "their portal"}`);

// ---------- Review & send ----------

// A lien waiver among the documents going with it: which kind, and that the answer is likely yes.
function waiverWithIt(inv) {
  const item = (inv.packet || []).find(p => p.waiver_kind);
  return item ? { kind: item.waiver_kind, answer: (item.attachments || []).length && item.present ? "yes" : "" } : {};
}

// The form: how, the portal, the day, the confirmation and the proof.
function formHtml(j, inv, blocked, lead) {
  const key = `outside-${inv.id}`, today = localDay(new Date()), takes = clientTakes(j.payer);
  const how = draftValue(key, "how", takes === "email" ? "" : takes);
  const f = (o) => field({ form: key, id: `${key}-${o.name}`, ...o });
  const unconditional = unconditionalAttached(j, inv).length && perms().owner;
  return `<div class="outside-form" data-form-key="${key}">
    ${lead ? "" : `<h3>I submitted it another way</h3>`}
    <p class="sub">${termText("Submit the pay app first, then record it here. It locks the figures and starts the due date and follow-ups, as sending does. Duracash emails nobody.")}</p>
    ${formErrorLine(key)}
    <div class="form-grid">
      ${f({ name: "how", label: "How you submitted it", options: HOWS, value: how, required: true, attrs: "data-outside-how" })}
      ${f({ name: "on", label: "Date submitted", type: "date", value: today, required: true, attrs: `max="${today}"` })}
      <div data-when="portal"${how === "portal" ? "" : " hidden"}>${f({ name: "portal", label: "Portal", value: unesc(j.payer.portal_name || ""), placeholder: "Textura", autocomplete: "off" })}</div>
      <div data-when="other"${how === "other" ? "" : " hidden"}>${f({ name: "other", label: "What way", placeholder: "Dropped at their office", autocomplete: "off" })}</div>
      ${f({ name: "confirmation", label: "Confirmation number, if there is one", autocomplete: "off" })}
      <div class="field"><label for="${key}-proof">Proof, if you have it</label>${keptFileInput({ name: "proof", id: `${key}-proof`, attrs: `accept="${PROOF_TYPES}"` })}<span class="sub field-help">A screenshot or receipt. It goes to the job records.</span></div>
      ${j.waiver_georgia ? waiverSaidFields(key, lastSaid(inv), { ...waiverWithIt(inv), again: (inv.revisions || []).length > 0 }) : ""}
      ${unconditional ? f({ name: "unconditional_override", label: "Why the unconditional waiver goes with it", wide: true, help: "It gives up your lien rights before you are paid." }) : ""}
    </div>
    <div class="form-inline outside-actions">
      <button class="btn" data-action="submit-another-way" data-id="${j.id}" data-inv="${inv.id}" data-reviewed="${(inv.email_preview || {}).stamp || ""}"${blocked ? ' data-blocked="1"' : ""}>Record as submitted</button>
      ${lead ? "" : `<button class="btn secondary" data-action="toggle-form" data-form="${key}">Cancel</button>`}
    </div>
  </div>`;
}

// The end of the Review & send card: Send, with the other way beside it; or, for a client who takes
// pay apps through a portal or on paper, the other way first and the email in a fold. email is what
// the email way needs (who it goes to, its button), drawn by payapps.js.
export function sendWaysHtml(j, inv, { blocked, email, button }) {
  const key = `outside-${inv.id}`;
  if (!may("submit-another-way")) return email + button;
  if (clientTakes(j.payer) === "email") return `${email}<div class="send-ways">${button}
      <button class="btn secondary" data-action="toggle-form" data-form="${key}" aria-expanded="${!!formOpen[key]}">I submitted it another way</button></div>
    ${formOpen[key] ? formHtml(j, inv, blocked, false) : ""}`;
  const more = `send-email-${inv.id}`;
  return `<div class="outside-lead">
      <h3>${j.payer.name} takes pay apps ${takesWords(j.payer)}</h3>
      ${portalLinkHtml(j.payer, "btn secondary") ? `<p class="portal-link">${portalLinkHtml(j.payer, "btn secondary")}</p>` : ""}
      <p class="sub">The figures to type in are under Figures to copy, below.</p>
      ${formHtml(j, inv, blocked, true)}
    </div>
    <details class="email-instead" data-more="${more}"${moreDetails[more] ? " open" : ""}><summary>Email it instead</summary>${email}${button}</details>`;
}

// What the confirm says before it is recorded: v is the form, not escaped.
export function outsideConfirmText(inv, v) {
  const name = v.how === "portal" ? v.portal : v.how === "other" ? v.other : "";
  const said = submittedText({ submitted: { how: v.how, name, on: v.on, confirmation: v.confirmation } });
  return `Record ${unesc(inv.number)} for ${money(inv.amount_cents)} as ${said.charAt(0).toLowerCase() + said.slice(1)}? It locks the figures. Duracash emails nobody.`;
}

// ---------- once it is recorded ----------

export function proofListHtml(proofs) {
  if (!proofs.length) return "";
  const names = Object.fromEntries((state.files || []).map(f => [f.id, f.name]));
  return `<h3>Proof</h3><ul class="plain-list">${proofs.map(r => `<li>${(r.file_ids || []).map(id => fileLink(id, names[id] || r.label)).join(", ") || r.label}</li>`).join("")}</ul>`;
}

export function submittedHtml(j, inv) {
  if (!inv.submitted) return "";
  const proofs = proofsOf(j, inv, inv.submitted);   // an earlier version's are under Earlier versions
  const key = `proof-${inv.id}`;
  return `<div class="card submitted-card">
    <h2>${submittedText(inv)}</h2>
    <p class="sub">Recorded by ${inv.submitted.by || "—"} ${fmtDateTime(inv.submitted.at)}. Duracash didn't email it, so it can't tell whether the client has it.</p>
    ${portalLinkHtml(j.payer, "btn small secondary")}
    ${proofListHtml(proofs)}
    ${(unsaid.get(inv.id) || {}).file && !unsaid.get(inv.id).asking ? `<p class="notice">The proof you chose wasn't uploaded. Add it here.</p>` : ""}
    ${!j.closed && may("submit-another-way") ? `<div class="form-inline proof-add" data-form-key="${key}">
      <label for="${key}-file" class="inline-label">${proofs.length ? "Add more proof" : "Add proof it was submitted"}</label>
      ${keptFileInput({ name: "proof", id: `${key}-file`, attrs: `accept="${PROOF_TYPES}"` })}
      <button class="btn small secondary" data-action="add-submission-proof" data-id="${j.id}" data-inv="${inv.id}">Upload</button></div>` : ""}
  </div>`;
}

// A save whose answer never came: pay app id -> { file, asking }, until the page knows whether it was recorded.
const unsaid = new Map();
onSessionEnd(() => unsaid.clear());

// The pay app is recorded as this form said it (the server keeps one line of 80 letters).
export function isRecorded(inv, body) {
  const kept = (inv && inv.submitted) || null, line = (v) => String(v || "").split(/\s+/).filter(Boolean).join(" ").slice(0, 80).trim();
  return !!kept && kept.how === body.how && kept.on === body.on && unesc(kept.confirmation || "") === line(body.confirmation) && unesc(kept.name || "") === line(body.name);
}

// After a save with no answer, or a refusal of the one tapped again after it: what is true now. It was
// recorded (its proof goes up then), or it went some other way meanwhile, or it is still a draft (null).
async function whatBecame(id, invId, body, file, key, here) {
  if (!state) return null;   // signed out
  unsaid.set(invId, { file, asking: true });
  await load();
  const inv = ((state && state.jobs.find(x => x.id === id)) || { invoices: [] }).invoices.find(i => i.id === invId);
  if (!inv || DRAFT.includes(inv.status)) { unsaid.set(invId, { file }); return null; }
  if (isRecorded(inv, body)) return finished(id, inv, file, key, `${unesc(inv.number)} was recorded as submitted.`, here);
  unsaid.delete(invId);
  if (here()) clearForm(key);
  render();
  toast(`${unesc(inv.number)} has gone out already, and not as you entered it. Yours wasn't recorded.`);
  return { ok: false };
}

// here: whether the form tapped is still the one on the page.
// Recorded: the form is done with, and the proof chosen on it goes up.
async function finished(id, inv, file, key, said, here) {
  unsaid.delete(inv.id);
  if (here()) { clearForm(key); formOpen[key] = false; }
  if (!file) { render(); if (said) toast(said); return { ok: true }; }
  const why = await uploadProof(id, inv.id, file, key);
  await load();
  render();
  toast(why ? `${unesc(inv.number)} is recorded as submitted, but the proof didn't upload: ${why} Add it on this page.` : "Recorded, with its proof");
  return { ok: true };
}

async function uploadProof(jobId, invId, file, form) {
  const r = await sendFile(`/api/import/file?job=${encodeURIComponent(unesc(jobId))}&file=1&kind=other&proof_of=${encodeURIComponent(unesc(invId))}`, file, file.name || "proof", "", { form });
  return r.ok ? "" : String(r.data.error || "Try again.");
}

// ---------- the figures to copy ----------

const sheets = {};   // invoice id -> { forState, sheet, failed, loading }
onSessionEnd(() => { for (const k of Object.keys(sheets)) delete sheets[k]; });

// Asked for when the fold is open, and again once the page's data changes.
function loadSheet(jobId, invId) {
  const seen = state, had = sheets[invId];
  if (had && had.forState === seen) return;
  sheets[invId] = { forState: seen, sheet: had && had.sheet, loading: true };
  fetch(`/api/jobs/${encodeURIComponent(unesc(jobId))}/payapp/${encodeURIComponent(unesc(invId))}/figures`)
    .then(r => (r.ok ? readJson(r) : null)).catch(() => null)
    .then(sheet => { if (sheets[invId] && sheets[invId].forState === seen) { sheets[invId] = { forState: seen, sheet, failed: !sheet }; render(); } });
}

// One figure: the whole tile is its Copy button, big enough for a thumb.
function tile(label, shown, copy) {
  if (copy === "") return "";
  return `<button type="button" class="copy-tile" data-action="copy-figure" data-copy="${esc(copy)}" aria-label="${esc(`Copy ${label}: ${shown}`)}">
    <span class="sub">${esc(label)}</span><strong>${esc(shown)}</strong><span class="copy-word" aria-hidden="true">Copy</span></button>`;
}
const figureTiles = (r) => [...SHEET_COLUMNS, ...(r.stored || r.stored_change ? STORED_COLUMNS : [])]
  .map(([k, label]) => tile(label, r[k] == null ? "" : k === "pct" ? `${r[k]}%` : money(r[k]), plainFigure(k, r[k]))).join("");
const STORED_NOTE = "Stored materials is a balance: everything stored and not yet installed as of this pay app. If the portal's box asks for materials stored this period, or for what was received and what was installed, don't put the balance there.";

export function sheetHtml(sheet, invId) {
  const s = sheet.summary, priced = sheet.rows.every(r => r.scheduled != null);
  const sum = (label, cents) => tile(label, money(cents), plainFigure("", cents));
  return `<div class="form-inline"><button class="btn" data-action="copy-sheet" data-inv="${esc(invId)}">Copy all</button>
      <span class="sub">Every line and the totals, for a spreadsheet.</span></div>
    <div class="figure-line"><h3>${termText("The whole pay app")}</h3><div class="copy-tiles">
      ${sum("Contract sum", s.original)}${sum("Change orders", s.net_co + (s.unsigned_co || 0))}${sum("Contract sum to date", s.contract_to_date)}
      ${sum("Completed and stored to date", s.completed)}${s.stored ? sum("Stored materials, balance now", s.stored) : ""}${sum("Retainage held", s.retainage)}
      ${sum("Earned less retainage", s.earned)}${sum(termText("Less previous pay apps"), s.previous)}${sum("Current amount due", s.due)}${sum("Balance to finish, including retainage", s.balance)}
    </div></div>
    ${hasStored(sheet) ? `<p class="notice stored-note" role="note">${STORED_NOTE}${sheet.rows.some(r => r.stored_change != null && r.stored_received == null) ? " Where a line had materials stored before and still does, Duracash knows only the change, so enter received and installed from your own records." : ""}</p>` : ""}
    ${sheet.rows.map((r, n) => `<div class="figure-line"><h3>${esc([r.item, r.description].filter(Boolean).join(" · ") || `Line ${n + 1}`)}</h3><div class="copy-tiles">
      ${tile("Item", r.item, r.item)}${tile("Description", r.description, r.description)}
      ${priced ? figureTiles(r) : tile("Amount", money(r.this_period), plainFigure("this_period", r.this_period))}</div></div>`).join("")}
    ${priced ? `<div class="figure-line"><h3>Totals</h3><div class="copy-tiles">${figureTiles(sheet.totals)}</div>
      ${sheet.totals.retainage === s.retainage ? "" : `<p class="sub">Retainage by line is worked out line by line. The retainage held on this pay app is ${money(s.retainage)}, as the PDF's line 5 says.</p>`}</div>` : ""}`;
}

export function figuresHtml(j, inv) {
  if (inv.status === "void" || inv.imported) return "";
  const more = `figures-${inv.id}`, open = !!moreDetails[more], got = sheets[inv.id];
  if (open) loadSheet(j.id, inv.id);
  return `<details class="card figures-copy" data-more="${more}" data-figures-job="${j.id}"${open ? " open" : ""}>
    <summary>Figures to copy <span class="sub">for a portal or a form, line by line</span></summary>
    ${!open ? "" : got && got.sheet ? sheetHtml(got.sheet, inv.id) : got && got.failed ? `<p class="blocker">The figures didn't load. Close this and open it again.</p>` : `<p class="sub">Loading…</p>`}
  </details>`;
}

// Put text on the clipboard. Where the browser refuses (an old iPad, a page not on https), the older
// way; where that is refused too, the text in a box, selected, with what to do.
export async function copyText(text, el) {
  document.querySelectorAll(".copy-refused").forEach(b => b.remove());
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; } catch (_) {
    const box = document.createElement("textarea");
    box.value = text;
    box.className = "copy-hidden";
    document.body.appendChild(box);
    box.select();
    try { ok = document.execCommand("copy"); } catch (_) { ok = false; }
    box.remove();
    el.focus({ preventScroll: true });
  }
  if (ok) {
    toast("Copied");
    el.classList.add("copied");
    setTimeout(() => el.classList.remove("copied"), 1500);
    return true;
  }
  const said = document.createElement("div");
  said.className = "copy-refused form-error";
  said.setAttribute("role", "alert");
  const p = document.createElement("p"), box = document.createElement("textarea");
  p.textContent = "This browser didn't let Duracash copy. The text is selected here: press and hold it (or right-click), then pick Copy.";
  box.value = text;
  box.readOnly = true;
  box.setAttribute("aria-label", "Text to copy");
  said.append(p, box);
  (el.closest(".copy-tiles") || el.closest(".form-inline") || el).after(said);
  box.focus();
  box.select();
  return false;
}

// ---------- the Client playbook ----------

export const TAKES = [["email", "By email"], ["portal", "Through a portal"], ["paper", "On paper"]];

export function takesFieldsHtml(p, f) {
  const portal = draftValue(`payer-${p.id}`, "takes_payapps", clientTakes(p)) === "portal";
  return `${f({ name: "takes_payapps", label: "How they take pay apps", helpKey: "takes_payapps", options: TAKES, value: clientTakes(p), attrs: "data-outside-how" })}
    <div data-when="portal"${portal ? "" : " hidden"}>${f({ name: "portal_name", label: "Portal", placeholder: "Textura", autocomplete: "off", value: unesc(p.portal_name || "") })}</div>
    <div data-when="portal"${portal ? "" : " hidden"}>${f({ name: "portal_url", label: "Portal's web address", type: "url", placeholder: "https://", autocomplete: "off", value: unesc(p.portal_url || "") })}${portalLinkHtml(p, "portal-open")}</div>`;
}
// For people who can't edit the client.
export const takesText = (p) => `${TAKES.find(([k]) => k === clientTakes(p))[1]}${clientTakes(p) === "portal" ? `: ${p.portal_name || ""} ${portalLinkHtml(p, "portal-open")}` : ""}`;

if (typeof document !== "undefined" && document.addEventListener) {
  // The boxes that go with what was picked (data-when) show, and the others hide: no redraw.
  document.addEventListener("change", (e) => {
    const pick = e.target;
    if (!pick || !pick.dataset || pick.dataset.outsideHow === undefined) return;
    pick.closest("[data-form-key]").querySelectorAll("[data-when]").forEach(box => { box.hidden = box.dataset.when !== pick.value; });
  });
  document.addEventListener("toggle", (e) => {
    const fold = e.target, more = String((fold && fold.dataset && fold.dataset.more) || "");
    if (more.startsWith("send-email-")) moreDetails[more] = fold.open;
    if (!more.startsWith("figures-") || moreDetails[more] === fold.open) return;
    moreDetails[more] = fold.open;
    if (!fold.open) return;
    const id = more.slice("figures-".length);
    if (sheets[id] && sheets[id].failed) delete sheets[id];   // opened again: asked for again
    render();   // which asks for them
  }, true);
}

// ---------- the buttons ----------

export const actions = {
  "submit-another-way": async (el, id) => {
    const invId = el.dataset.inv, key = `outside-${invId}`;
    const j = state.jobs.find(x => x.id === id);
    const inv = j && j.invoices.find(i => i.id === invId && DRAFT.includes(i.status));
    if (!inv) { toast(termText("This pay app has gone out already.")); return null; }
    const v = formValues(key), today = localDay(new Date()), here = stillOn(key);
    const errors = {};
    if (!v.how) errors.how = "Pick how you submitted it.";
    if (!v.on) errors.on = "Enter the day you submitted it.";
    else if (v.on > today) errors.on = "Enter a day that has already happened.";
    if (refuseForm(key, errors)) return null;
    const file = chosenFile(key, "proof");   // read before the save, which forgets the form
    const body = { how: v.how, name: v.how === "portal" ? v.portal : v.how === "other" ? v.other : "", confirmation: v.confirmation, on: v.on, today,
      reviewed: el.dataset.reviewed || "", unconditional_override: v.unconditional_override || "", ...waiverSaidBody(v) };
    // The server's checks first (check_only records nothing), so the question is asked only of one that can go.
    const pre = await post(`/api/jobs/${id}/submit-another-way`, { ...body, check_only: true }, { quiet: true, ownRefusal: true });
    if (!pre || !pre.ok) {
      // Saved again, as the page said to: the first one was in.
      const became = unsaid.has(invId) ? await whatBecame(id, invId, body, file, key, here) : null;
      if (became) return became;
      if (pre && !pre.mine) return pre;
      const fields = pre && pre.data && pre.data.fields;
      if (fields && Object.keys(fields).length) refuseForm(key, fields);
      else if (pre && pre.status === 409) showRefused(pre.data, el);
      return sendRefused(id, pre);
    }
    if (!(await askConfirm(outsideConfirmText(inv, v), "Record as submitted"))) return null;
    const r = await post(`/api/jobs/${id}/submit-another-way`, body, { formKey: key, close: key });
    if (!r) return whatBecame(id, invId, body, file, key, here);
    if (!r.ok) return sendRefused(id, r);
    await finished(id, inv, file, key, "", here);
    return r;
  },
  "add-submission-proof": async (el, id) => {
    const key = `proof-${el.dataset.inv}`, file = chosenFile(key, "proof"), here = stillOn(key);
    if (!file) { toast("Choose the file first."); document.getElementById(`${key}-file`)?.focus(); return; }
    const why = await uploadProof(id, el.dataset.inv, file, key);
    if (why) { toast(`The file didn't upload: ${why}`); return; }
    if (here()) clearForm(key);
    unsaid.delete(el.dataset.inv);
    await load();
    render();
    toast("Uploaded");
  },
  "copy-figure": (el) => copyText(el.dataset.copy, el),
  "copy-sheet": (el) => { const got = sheets[el.dataset.inv]; return got && got.sheet ? copyText(sheetTsv(got.sheet), el) : null; },
};
