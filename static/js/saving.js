// A form being saved. From the tap on Save to the answer (photos can take minutes) that form can't be typed in: what
// was typed then wasn't in the save, and went with the form once it was saved. The person may go on to another page or
// another filling of the form meanwhile, so everything after the tap goes by the save, and touches the form only while
// save.mine() says it is still the one on the page, and stops once save.ended.
import { startSave, endSave, isMine } from "./typed.js";
import { fillingOf } from "./forms.js";
import { showSaving } from "./dom.js";
import { state, onSessionEnd } from "./state.js";
import { render } from "./app-core.js";

const forms = {};          // form -> {card: its selector, button(card), words(): what the button says otherwise}. Without one, from the button tapped.
const going = new Set();   // {form, mark: typed.js startSave, mine()}
// Signed out meanwhile: the rest of it isn't sent as whoever signs in next, and nothing of it is said to them.
onSessionEnd(() => { for (const s of going) s.ended = true; going.clear(); });
export function savesForm(form, { card, button, words }) { forms[form] = { card, button: (el) => el.querySelector(button), words }; }
// el: the button of a form that says nothing of itself above. After a redraw it is the one in the card with the same data.
const own = new WeakMap();   // a button tapped -> its own words
function savesFrom(form, el) {
  // A second save from the same tap ("It's another payment") may come after a redraw let go of the button while it said "Saving…".
  if (el && !own.has(el)) own.set(el, el.textContent);
  const said = el ? own.get(el) : "", same = JSON.stringify(Object.entries((el && el.dataset) || {}).sort());
  return { card: `[data-form-key="${form}"]`, words: () => said, button: (card) => [...card.querySelectorAll("[data-action]")].find(b => JSON.stringify(Object.entries(b.dataset).sort()) === same) || null };
}
// The one on the page is being saved: also for the drawn HTML (dom.js savingAttrs), as a redraw makes a new card.
export const isGoing = (form) => [...going].some(s => s.form === form && s.mine());

function show(form, f) {
  const card = typeof document === "undefined" ? null : document.querySelector(f.card);
  if (card) showSaving(card, f.button(card), isGoing(form), f.words());
}
// After every redraw (app.js render): the new card is as the old one was.
export function showGoing() { for (const s of going) show(s.form, s.spec); }

// Not to be typed in, the card let go of the focus: it comes back to the button, unless something else took it.
function refocus(spec, visit, from) {
  const at = document.activeElement, card = fillingOf() === visit && (!at || at === document.body) ? document.querySelector(spec.card) : null;
  // Refused, and its Save stands outside the card (My account, Company): the box with the error takes the cursor from it.
  const bad = from && at === from && fillingOf() === visit ? document.querySelector(`${spec.card} [aria-invalid="true"]`) : null;
  if (bad) { bad.focus(); return; }
  const button = card && spec.button(card);
  if (button) button.focus({ preventScroll: true });
}

// Runs fn(save) and lifts it on every ending, a thrown error too. mine: for a form that typed.js doesn't tell apart, where
// its filling (forms.js) doesn't say it either. from: the button tapped, for a form without savesForm.
export async function whileSaving(form, fn, mine = null, from = null) {
  const mark = startSave(form), filling = fillingOf(form), visit = fillingOf(), spec = forms[form] || savesFrom(form, from);
  const save = { form, mark, spec, mine: mine || (mark ? () => isMine(mark) : () => fillingOf(form) === filling) };
  going.add(save);
  show(form, spec);
  try { return await fn(save); } finally {
    going.delete(save);
    endSave(mark);
    show(form, spec);
    refocus(spec, visit, from);
    if (state && document.querySelector(".typed-saving")) render();   // the line that said it was saving
  }
}
