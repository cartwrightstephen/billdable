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
// text is kept on the device (typed.js) has one id for its save from the first word on, kept with the
// text: a save whose answer was lost is still that save after a reload, on another job, or in another tab.

export const SEND_HEADER = "X-Duracash-Request";
const LOOSE_MS = 10 * 60 * 1000;
const kept = new Map();   // key -> {id, form, path, what, at, main: the save of a kept form, n: when it was last sent, going: how many are on their way, lost: sent, and no answer yet}
let sent = 0;
// typed.js. main(form, path): the id a kept form's own save goes under, or "". changed(form): the ids of
// its uploads changed. told(form, id, what): its own save was "sent", got no answer ("lost"), was refused
// ("no", or "sure" when only a save that isn't in gets that answer), is in "first" with other words, or "saved".
let watching = { main: () => "", changed() {}, told() {} };
export function watchSends(fns) { watching = { ...watching, ...fns }; }

// crypto.randomUUID needs a secure page (https or localhost); this doesn't.
export function newId() {
  return Array.from(globalThis.crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
}

// One write: {id, headers, over(), known(sure), first(), done(), saved()}. over: its answer came, or none will. known:
// the answer was no, so nothing was saved by this try (sure: nor by one before it under this id). first: an earlier try is in, with other
// words. done: its id is used up. saved: that, and it is a change, so what was tapped before it is a new wish now, except
// what is still on its way to somewhere else (uploads go side by side). form: the form it comes from, if any; what: tells it from
// another write to the same path (the button's data, the body, or fileKey(file)).
export function sendOf(path, { form = "", what = "" } = {}) {
  const main = form ? watching.main(form, path) : "";
  const key = JSON.stringify(main ? [form, "main"] : [form, path, what]);
  let send = kept.get(key);
  if (main && (!send || send.id !== main)) kept.set(key, send = { id: main, form, path, what, at: Date.now(), going: 0, main: true });
  else if (!send || (!send.form && Date.now() - send.at > LOOSE_MS)) kept.set(key, send = { id: newId(), form, path, what, at: Date.now(), going: 0 });
  const n = send.n = ++sent;
  send.going++;
  send.lost = true;
  const tell = (what) => { if (send.main) watching.told(form, send.id, what); else if (form) watching.changed(form); };
  tell("sent");   // kept before it goes: the page may close while it is on its way
  let answered = false;
  const done = () => { answered = true; if (kept.get(key) === send) { kept.delete(key); if (form && !send.main) watching.changed(form); } };
  return {
    id: send.id, headers: { [SEND_HEADER]: send.id }, done,
    over() { send.going--; if (send.main) setTimeout(() => { if (!answered) tell("lost"); }, 0); },
    known(sure = true) { answered = true; send.lost = false; tell(sure ? "sure" : "no"); },
    first() { done(); if (send.main) tell("first"); },
    saved() {
      done();
      if (send.main) tell("saved");
      for (const [k, other] of kept) if (!other.form && (other.path === path || (!other.going && other.n < n))) kept.delete(k);
    },
  };
}

// The same file picked again after it failed is the same upload.
// Its name can say who and what ("Payroll Ben Ortiz"), and this may be kept on the device: a number made from it.
export const fileKey = (f) => mark([f.name || "", f.size, f.lastModified || 0].join("|"));
function mark(text) {   // cyrb53
  let a = 0xdeadbeef, b = 0x41c6ce57;
  for (let i = 0; i < text.length; i++) { const c = text.charCodeAt(i); a = Math.imul(a ^ c, 2654435761); b = Math.imul(b ^ c, 1597334677); }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  return `f${(4294967296 * (2097151 & b) + (a >>> 0)).toString(36)}`;
}

// Forget a form's ids.
export function forgetSends(form) {
  for (const [key, send] of kept) if (send.form === form) kept.delete(key);
}
export function forgetAllSends() { kept.clear(); }

// The ids of a form's uploads, and the same put back when its typed text is picked up again after a reload.
export function sendsOf(form) {
  return [...kept.values()].filter(s => s.form === form && !s.main).map(({ id, path, what, at, lost }) => ({ id, path, what, at, lost: !!lost }));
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
