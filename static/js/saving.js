// A form being saved. From the tap on Save to the answer (photos can take minutes) that form can't be typed in: what
// was typed then wasn't in the save, and went with the form once it was saved. The person may go on to another page or
// another filling of the form meanwhile, so everything after the tap goes by the save, and touches the form only while
// save.mine() says it is still the one on the page, and stops once save.ended.
import { startSave, endSave, isMine } from "./typed.js";
import { formDraft } from "./forms.js";
import { showSaving } from "./dom.js";
import { state, onSessionEnd } from "./state.js";
import { render } from "./app-core.js";

const forms = {};          // form -> {card, button: their selectors, words(): what the button says otherwise}
const going = new Set();   // {form, mark: typed.js startSave, mine()}
// Signed out meanwhile: the rest of it isn't sent as whoever signs in next, and nothing of it is said to them.
onSessionEnd(() => { for (const s of going) s.ended = true; going.clear(); });
export function savesForm(form, spec) { forms[form] = spec; }
// The one on the page is being saved: also for the drawn HTML (dom.js savingAttrs), as a redraw makes a new card.
export const isGoing = (form) => [...going].some(s => s.form === form && s.mine());

function show(form) {
  const f = forms[form], card = typeof document === "undefined" ? null : document.querySelector(f.card);
  if (card) showSaving(card, card.querySelector(f.button), isGoing(form), f.words());
}

// Runs fn(save) and lifts it on every ending, a thrown error too. mine: for a form that typed.js doesn't tell apart.
export async function whileSaving(form, fn, mine = null) {
  const mark = startSave(form), draft = mark || mine ? null : (formDraft[form] ||= {});
  const save = { form, mark, mine: mine || (mark ? () => isMine(mark) : () => formDraft[form] === draft) };
  going.add(save);
  show(form);
  try { return await fn(save); } finally {
    going.delete(save);
    endSave(mark);
    show(form);
    if (state && document.querySelector(".typed-saving")) render();   // the line that said it was saving
  }
}
