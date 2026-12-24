// A save sent again does nothing the second time (Dec 23 hunt, item 2; the server's half is once.py).
//
// Each write goes with a one-time id. When the answer never comes, the person can't tell whether it
// saved and taps Save again: that goes with the same id, so the server answers with what is true now
// instead of recording a second payment. The id belongs to one filling of a form, until it saves or
// the form is cleared (forms.js clearForm); for a button or a file outside a form, until it is done,
// another change made after it saves, or a few minutes pass. After that, the same tap is a new wish:
// a role set to Member (no answer), then to Owner, then to Member again is three changes.
//
// Kept here while the page is open; the server keeps the ids of what went through. A form whose typed
// text is kept on the device (typed.js) keeps its ids with it, so a save whose answer was lost is still
// that save after a reload.

export const SEND_HEADER = "X-Duracash-Request";
const LOOSE_MS = 10 * 60 * 1000;
const kept = new Map();   // key -> {id, form, path, what, at, n: when it was last sent, going: how many are on their way, lost: sent, and no answer yet}
let sent = 0;
let watching = { changed() {}, saved() {} };   // typed.js: a form's ids changed (form), or one was saved (form, id)
export function watchSends(fns) { watching = { ...watching, ...fns }; }

// crypto.randomUUID needs a secure page (https or localhost); this doesn't.
function newId() {
  return Array.from(globalThis.crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
}

// One write: {id, headers, over(), known(), done(), saved()}. over: its answer came, or none will. known:
// the answer was no, so nothing was saved. done: its id is used up. saved: that, and it is a change, so what was tapped before it is a new wish now, except
// what is still on its way to somewhere else (uploads go side by side). form: the form it comes from, if any; what: tells it from
// another write to the same path (the button's data, the body, or fileKey(file)).
export function sendOf(path, { form = "", what = "" } = {}) {
  const key = JSON.stringify([form, path, what]);
  let send = kept.get(key);
  if (!send || (!send.form && Date.now() - send.at > LOOSE_MS)) kept.set(key, send = { id: newId(), form, path, what, at: Date.now(), going: 0 });
  const n = send.n = ++sent;
  send.going++;
  send.lost = true;
  if (form) watching.changed(form);   // kept before it goes: the page may close while it is on its way
  const done = () => { if (kept.get(key) === send) { kept.delete(key); if (form) watching.changed(form); } };
  return {
    id: send.id, headers: { [SEND_HEADER]: send.id }, done,
    over() { send.going--; },
    known() { if (send.lost) { send.lost = false; if (form) watching.changed(form); } },
    saved() {
      done();
      if (form) watching.saved(form, send.id);
      for (const [k, other] of kept) if (!other.form && (other.path === path || (!other.going && other.n < n))) kept.delete(k);
    },
  };
}

// The same file picked again after it failed is the same upload.
export const fileKey = (f) => [f.name || "", f.size, f.lastModified || 0].join("|");

// Forget a form's ids.
export function forgetSends(form) {
  for (const [key, send] of kept) if (send.form === form) kept.delete(key);
}
export function forgetAllSends() { kept.clear(); }

// A form's ids, and the same put back when its typed text is picked up again after a reload.
export function sendsOf(form) {
  return [...kept.values()].filter(s => s.form === form).map(({ id, path, what, at, lost }) => ({ id, path, what, at, lost: !!lost }));
}
export function putBackSends(form, list) {
  for (const { id, path, what = "", at, lost } of list) {
    if (/^[A-Za-z0-9-]{8,64}$/.test(id || "") && typeof path === "string") kept.set(JSON.stringify([form, path, what]), { id, form, path, what, at, lost, going: 0, n: ++sent });
  }
}

// ----- which answer is the newest (item 9) -----
// Requests are numbered as they are sent. An answer to one sent before the request whose answer the
// page already shows may be out of date: app-core.js setState looks at the number.
let asked = 0;
const numbers = new WeakMap();   // a reply -> the number of the request it answers
export function askNumber() { return ++asked; }
export function answers(data, number) { if (data && typeof data === "object") numbers.set(data, number); return data; }
export function numberOf(data) { return numbers.get(data) || ++asked; }
