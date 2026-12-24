// What the page says about typed work the device kept (typed.js): over a form it was put back in,
// "Pick up where you left off" with Start over; where the form isn't open, a line that opens it.
// What no longer fits anywhere (a schedule line taken off since) stays readable, to be copied.
import { esc } from "./format.js";
import { askConfirm } from "./dom.js";
import { toast, render } from "./app-core.js";
import { pickedUp, typedAt, typedFor, typedGone, specOf, lostState, liveState, liveSlot, isShort, isOver, isSaving, askFirst, agreeAgain, onTypedChange } from "./typed.js";

const names = (list) => list.map(esc).join(", ");

// "Add the photo again: roof.jpg." Only the name of a file is kept, never the file.
export function filesNote(files) {
  if (!files.length) return "";
  const photos = files.every(n => /\.(jpe?g|png|webp|heic|heif|gif)$/i.test(n));
  return `${files.length === 1 ? `Add the ${photos ? "photo" : "file"} again` : `Add the ${photos ? "photos" : "files"} again`}: ${names(files)}.`;
}

// Where to look for a save that may be in, by form: what "Check ..." names.
const LOOK = { daily: "the job's records", newjob: "Open jobs", sov: "the lines" };

// state: typed.js lostState. Nothing here says a save isn't in, or can't be recorded twice, unless that is known.
export function lostNote(state, where) {
  return { again: "The last save had no answer, so it may be saved already. Save again: it won't be recorded twice.",
    look: `The last save had no answer, so it may be saved already. Check ${where} before you save this again.`,
    first: `Your first try was saved. Check ${where} before you save this again.`,
    tab: `This was saved in another tab. Check ${where} before you change it and save again.` }[state] || "";
}
// Before a save that could make a second one of what is in already.
export async function mayRecordAgain(form) {
  if (!askFirst(form)) return true;
  const first = liveState(form) === "first";
  if (!(await askConfirm(`${first ? "An earlier save of this is in already" : "The last save had no answer, so it may be in already"}. Check ${LOOK[form]} first. Save this as well?`, "Save this as well"))) return false;
  agreeAgain(form);
  return true;
}

const GONE = { broken: "What you typed here before couldn't be brought back on this device.", long: "What you typed here before was too long to keep on this device.",
  full: "What you typed here before isn't on this device any more: there was no more room for it." };

export function looseHtml(form, loose, why) {
  if (!loose || !loose.length) return "";
  return `<div class="typed-loose"><p>${why}</p><pre id="typed-loose-${form}" tabindex="0" aria-label="What you typed">${esc(loose.join("\n"))}</pre>
      <button type="button" class="btn small secondary" data-action="copy" data-target="typed-loose-${form}">Copy</button></div>`;
}

const OVER = "This is being typed in another tab too, and this device keeps only that one now. Save this one or copy it before you close or reload this page.";
const NOT_PLACED = "This is what you typed that no longer has a place on the form. Copy what you need:";

// Over a form. After a reload: "Pick up where you left off", with Start over; and at any time what is known
// of a save that may be in. notes: what changed since, as HTML. id: what Start over is given.
export function typedLineHtml(form, id = "") {
  return `<div id="typed-at-${form}" data-id="${id}">${lineHtml(form, id)}</div>`;
}
function lineHtml(form, id) {
  const p = pickedUp(form), lost = liveState(form), gone = GONE[typedGone(form, form === "sov" ? liveSlot("sov") : "")];
  const saved = lost ? lostNote(lost, (p && p.where) || LOOK[form]) : "";
  const over = isOver(form) ? OVER : "", spec = specOf(form), says = (spec && spec.says && spec.says()) || "";
  if (!p) return [gone, saved, over, says].filter(Boolean).map(t => `<div class="typed-line" role="status"><p>${t}</p></div>`).join("");
  const files = p.filesLeft ? p.filesLeft() : [];
  const notes = [gone, saved, over, ...(p.notes || []), (p.notes || []).includes(says) ? "" : says, ...(p.left || []), isShort(form) ? "The end of what you typed was too long to keep. Check it before you save." : "", filesNote(files)].filter(Boolean);
  return `<div class="typed-line" id="typed-line-${form}" role="status">
      <p><strong>Pick up where you left off:</strong> typed ${esc(typedAt(p.at))}.${lost ? "" : ` ${(p.none && p.none()) || "Nothing is saved yet."}`}</p>
      ${notes.length ? `<ul>${notes.map(n => `<li>${n}</li>`).join("")}</ul>` : ""}
      ${looseHtml(form, p.loose, NOT_PLACED)}
      <button type="button" class="btn small secondary" data-action="typed-over" data-form="${form}"${id ? ` data-id="${id}"` : ""}>Start over</button></div>`;
}
// A save was lost, refused or made in another tab: the line changes at once, and the boxes don't.
onTypedChange((form) => {
  const at = document.getElementById(`typed-at-${form}`);
  const html = at ? lineHtml(form, (at.dataset && at.dataset.id) || "") : "";
  if (at && html !== at.lineShown) { at.innerHTML = html; at.lineShown = html; }
});

// Kept, and its form isn't open. what: "a new job", as HTML; are: "isn't", or "aren't" for changes.
export function typedWaitingHtml(entry, what, are = "isn't") {
  if (isSaving(entry)) return `<div class="typed-line waiting typed-saving" role="status"><p>Saving ${what.replace(/,$/, "")}…</p></div>`;
  return `<div class="typed-line waiting"><p>You have ${what} that ${lostState(entry) ? "may be saved already" : `${are} saved`}, typed ${esc(typedAt(entry.at))}.</p>
      <button type="button" class="btn small" data-action="typed-open" data-form="${esc(entry.form)}" data-slot="${esc(entry.slot)}">Pick up where you left off</button></div>`;
}
// Something kept that can't come back, where its form isn't drawn.
export function typedGoneHtml(form, slot = "") {
  const why = typedGone(form, slot);
  return why ? `<div class="typed-line" role="status"><p>${GONE[why]}</p></div>` : "";
}

export const actions = {
  "typed-open": (el) => {
    const entry = typedFor(el.dataset.form, el.dataset.slot);
    if (!entry) { toast("What you typed isn't on this device any more."); render(); return; }
    specOf(entry.form).open(entry);
  },
  "typed-over": async (el) => {
    const form = el.dataset.form;
    const question = liveState(form) ? "Clear what you typed? The last save may still have gone in." : "Clear what you typed and start over? It can't be brought back.";
    if (!(await askConfirm(question, "Start over", true))) return;
    await specOf(form).startOver(el.dataset.id || "");
    render();
  },
};
