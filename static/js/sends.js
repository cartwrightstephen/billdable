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

import { me } from "./state.js";

export const SEND_HEADER = "X-Duracash-Request";
const LOOSE_MS = 10 * 60 * 1000;
const kept = new Map();   // key -> {id, form, slot: the filling of a kept form it is for, path, what, at, main: the save of a kept form, n: when it was last sent, going: how many are on their way, lost: sent, and no answer yet}
let sent = 0;
// typed.js. A mark is one filling of a kept form, {form, slot, rid}: mark(form) is the one on the page. main(mark, path):
// the id its own save goes under, or "". changed(form, slot): the ids of its uploads changed. busy(slot): a save of it
// is on its way. told(mark, what): its own save was "sent", got no answer ("lost"), was refused
// ("no", or "sure" when only a save that isn't in gets that answer), is in "first" with other words, or "saved".
let watching = { mark: () => null, main: () => "", changed() {}, busy: () => false, told() {} };
export function watchSends(fns) { watching = { ...watching, ...fns }; }

// Saves that had no answer when their form was left or cleared, by where they went and what they said: the page told the
// person to save again, so the same words entered again soon go under the same id, once. While one is still on its way,
// the same again waits (stillGoing). A number made from the words is kept, not the words, and only for who sent them.
const left = [];   // the sends themselves, each with whose: the user's id
const whose = () => (me && me.id) || "";
function letGo(key, send) {
  kept.delete(key);
  if (send.lost && send.said && !send.main) left.push(send);
}
const leftOne = (path, said) => {
  for (let n = left.length; n--;) if (!left[n].lost || (!left[n].going && Date.now() - left[n].at > LOOSE_MS)) left.splice(n, 1);
  return left.findIndex(s => s.path === path && s.said === said && s.whose === whose());
};
// Only what adds something is taken for the one before it: the same setting saved again may be put back after another one
// (reminder days 40, then 45, then 40), and saving it twice changes nothing.
const ADDS = new RegExp("^/api/(jobs|payers|tasks|compliance/docs|compliance/requirements|team/invite|team/profiles|import/text|import/payments-apply|import/quantities/apply|import/field/apply|qbo/push|payers/[^/]+/client-forms/send|outbox/[^/]+/(retry|resend)"
  + "|jobs/[^/]+/(match-payment|retainage-paid|retainage-credit|add-co|add-record|add-evidence|daily-record|earlier-payapps|payapp/[^/]+/attachments|follow-up|note-contact|retainage|waiver|import-qbo|learn-rejection))([?].*)?$");
// What takes something back, and what it takes back: the same added again after it is a new one ($250 recorded, taken off, recorded again).
const TAKES_BACK = [[/\/payment-take-off$/, /\/(match-payment|retainage-paid|retainage-credit)$/], [/\/earlier-payapps-remove$/, /\/earlier-payapps$/], [/\/withdraw-co\//, /\/add-co$/],
  [/\/record-delete\//, /\/(add-record|add-evidence|daily-record)$/], [/\/detach\//, /\/attachments$/], [/\/(void-sent|revise)\//, /\/(retainage|waiver|follow-up)$/],
  [/^\/api\/(tasks|compliance|team|jobs|payers)\/.*\/(delete|revoke)$|^\/api\/tasks\/[^/]+\/done$/, /^\/api\/(jobs|payers|tasks|compliance\/docs|compliance\/requirements|team\/invite|team\/profiles)$/],
  [/^\/api\/import\/field\/undo$/, /^\/api\/import\/field\/apply$/]];
const about = (path) => (/^\/api\/(jobs|payers)\/[^/]+/.exec(path) || [""])[0];
const undoes = (path, other) => TAKES_BACK.some(([back, added]) => back.test(path) && added.test(other)) && (path.startsWith(other) || about(other) === about(path));
const wordsOf = (body) => (body ? mark(body) : "");
export const STILL = "The last one is still saving. Save again in a moment.";
export function stillGoing(path, body) { const n = leftOne(path, wordsOf(body)); return n >= 0 && left[n].going > 0; }

// crypto.randomUUID needs a secure page (https or localhost); this doesn't.
export function newId() {
  return Array.from(globalThis.crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
}

// One write: {id, headers, over(), known(sure), first(), done(), saved()}. over: its answer came, or none will. known:
// the answer was no, so nothing was saved by this try (sure: nor by one before it under this id). first: an earlier try is in, with other
// words. done: its id is used up. saved: that, and it is a change, so what was tapped before it is a new wish now, except
// what is still on its way to somewhere else (uploads go side by side). form: the form it comes from, if any; what: tells it from
// another write to the same path (the button's data, the body, or fileKey(file)). mark: the filling it is for, when that may
// not be the one on the page any more.
const keyFor = (form, slot, path, what) => JSON.stringify([form, slot, path, what]);
// body: the words it says, as sent.
export function sendOf(path, { form = "", what = "", mark: its = null, body = "" } = {}) {
  const m = form ? its || watching.mark(form) : null, slot = m ? m.slot : "";
  const main = m ? watching.main(m, path) : "";
  let key = main ? JSON.stringify([form, "main", main]) : keyFor(form, slot, path, what);
  let send = kept.get(key);
  if (main && (!send || send.id !== main)) kept.set(key, send = { id: main, form, slot, path, what, at: Date.now(), going: 0, main: true });
  else if (!send || (!send.form && Date.now() - send.at > LOOSE_MS)) kept.set(key, send = { id: newId(), form, slot, path, what, at: Date.now(), going: 0 });
  const said = wordsOf(body), before = !main && !send.n && ADDS.test(path) ? leftOne(path, said) : -1;
  if (before >= 0) send.id = left.splice(before, 1)[0].id;   // entered again after no answer: still that save
  send.said = said; send.whose = whose();
  if (form && !slot) send.at = Date.now();
  send.key = key;
  const n = send.n = ++sent;
  send.going++;
  send.lost = true;
  const tell = (what) => { if (send.main) watching.told(m, what); else if (form) watching.changed(form, send.slot); };
  tell("sent");   // kept before it goes: the page may close while it is on its way
  let answered = false;
  const done = () => { answered = true; send.lost = false; key = send.key; if (kept.get(key) === send) { kept.delete(key); if (form && !send.main) watching.changed(form, send.slot); } };
  return {
    id: send.id, headers: { [SEND_HEADER]: send.id }, done,
    over() { send.going--; if (send.main) setTimeout(() => { if (!answered) tell("lost"); }, 0); },
    known(sure = true) { answered = true; send.lost = false; tell(sure ? "sure" : "no"); },
    first() { done(); if (send.main) tell("first"); },
    saved() {
      done();
      if (send.main) tell("saved");
      for (const [k, other] of kept) if (!other.form && (other.path === path || (!other.going && other.n < n))) kept.delete(k);
      for (const [k, other] of kept) if (!other.main && !other.going && undoes(path, other.path)) kept.delete(k);
      for (let i = left.length; i--;) if (!left[i].going && undoes(path, left[i].path)) left.splice(i, 1);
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

// Forget a form's ids: the one on the page. Another filling of it that is still saving needs its own.
export function forgetSends(form) {
  const m = watching.mark(form);
  for (const [key, send] of kept) if (send.form === form && ((m && send.slot === m.slot) || !watching.busy(send.slot))) letGo(key, send);
}
export function forgetAllSends() { for (const [key, send] of kept) if (!send.slot || !watching.busy(send.slot)) letGo(key, send); }

// The ids of a filling's uploads, and the same put back when its typed text is picked up again after a reload.
export function sendsOf(form, slot) {
  return [...kept.values()].filter(s => s.form === form && s.slot === slot && !s.main).map(({ id, path, what, at, lost }) => ({ id, path, what, at, lost: !!lost }));
}
export function putBackSends(form, slot, list) {
  for (const { id, path, what = "", at, lost } of list) {
    const key = keyFor(form, slot, path, what);
    // One still on its way is here already.
    if (/^[A-Za-z0-9-]{8,64}$/.test(id || "") && typeof path === "string" && !kept.has(key)) kept.set(key, { id, form, slot, path, what, at, lost, going: 0, n: ++sent, key });
  }
}
export function moveSends(form, from, to) {
  for (const [key, send] of [...kept]) if (send.form === form && send.slot === from) {
    send.slot = to;
    if (send.main) continue;
    kept.delete(key);
    kept.set(send.key = keyFor(form, to, send.path, send.what), send);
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
