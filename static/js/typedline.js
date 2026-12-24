// What the page says about typed work the device kept (typed.js): over a form it was put back in,
// "Pick up where you left off" with Start over; where the form isn't open, a line that opens it.
// What no longer fits anywhere (a schedule line taken off since) stays readable, to be copied.
import { esc } from "./format.js";
import { askConfirm } from "./dom.js";
import { toast, render } from "./app-core.js";
import { pickedUp, typedAt, typedFor, specOf, lostSave } from "./typed.js";

const names = (list) => list.map(esc).join(", ");

// "Add the photo again: roof.jpg." Only the name of a file is kept, never the file.
export function filesNote(files) {
  if (!files.length) return "";
  const photos = files.every(n => /\.(jpe?g|png|webp|heic|heif|gif)$/i.test(n));
  return `${files.length === 1 ? `Add the ${photos ? "photo" : "file"} again` : `Add the ${photos ? "photos" : "files"} again`}: ${names(files)}.`;
}

// found.lost: "again" or "look" (typed.js lostSave); where: what to look at before saving again.
export function lostNote(lost, where) {
  return lost === "again" ? "The last save had no answer, so it may be saved already. Save again: it won't be recorded twice."
    : lost ? `The last save had no answer, so it may be saved already. Check ${where} before you save this again.` : "";
}

export function looseHtml(form, loose, why) {
  if (!loose || !loose.length) return "";
  return `<div class="typed-loose"><p>${why}</p><pre id="typed-loose-${form}" tabindex="0" aria-label="What you typed">${esc(loose.join("\n"))}</pre>
      <button type="button" class="btn small secondary" data-action="copy" data-target="typed-loose-${form}">Copy</button></div>`;
}

const NOT_PLACED = "This is what you typed that no longer has a place on the form. Copy what you need:";

// Over a form that was filled in again. notes: what changed since, as HTML. id: what Start over is given.
export function typedLineHtml(form, id = "") {
  const p = pickedUp(form);
  if (!p) return "";
  const files = p.filesLeft ? p.filesLeft() : [];
  const notes = [...(p.notes || []), ...(p.left || []), filesNote(files)].filter(Boolean);
  return `<div class="typed-line" id="typed-line-${form}" role="status">
      <p><strong>Pick up where you left off:</strong> typed ${esc(typedAt(p.at))}. Nothing is saved yet.</p>
      ${notes.length ? `<ul>${notes.map(n => `<li>${n}</li>`).join("")}</ul>` : ""}
      ${looseHtml(form, p.loose, NOT_PLACED)}
      <button type="button" class="btn small secondary" data-action="typed-over" data-form="${form}"${id ? ` data-id="${id}"` : ""}>Start over</button></div>`;
}

// Kept, and its form isn't open. what: "a new job that isn't saved", as HTML.
export function typedWaitingHtml(entry, what) {
  return `<div class="typed-line waiting"><p>You have ${what}, typed ${esc(typedAt(entry.at))}.</p>
      <button type="button" class="btn small" data-action="typed-open" data-form="${esc(entry.form)}" data-slot="${esc(entry.slot)}">Pick up where you left off</button></div>`;
}

export const actions = {
  "typed-open": (el) => {
    const entry = typedFor(el.dataset.form, el.dataset.slot);
    if (!entry) { toast("What you typed isn't on this device any more."); render(); return; }
    specOf(entry.form).open(entry);
  },
  "typed-over": async (el) => {
    const form = el.dataset.form;
    const question = lostSave({ sends: pickedUp(form)?.sends || [] }) ? "Clear what you typed? The last save may still have gone in." : "Clear what you typed and start over? It can't be brought back.";
    if (!(await askConfirm(question, "Start over", true))) return;
    await specOf(form).startOver(el.dataset.id || "");
    render();
  },
};
