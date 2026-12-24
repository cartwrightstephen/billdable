// Typed work kept through a reload, an idle sign-out, a closed tab or lost signal (Dec 24): a job
// record written on a phone on site was lost with the tab. The forms' own memory (forms.js formDraft)
// lasts as long as the page; this keeps a copy of it on the device, and gives it back to the same
// person on the same form.
//
// It is in localStorage, not on the server: what someone has only half typed is theirs, it has to be
// there with no signal, and nothing is a record until they press Save. sessionStorage would go with
// the tab. Anyone who can open this browser's own tools can read it, so it holds only what KEEPS
// lists, for DAYS at most, and Log out clears it.
//
// One entry for each user, company, form and slot (a job's schedule, one filling of a job record).
import { unesc } from "./format.js";
import { me, beforeSessionEnd, DEMO_COMPANY_ID } from "./state.js";
import { newId, sendsOf, moveSends, watchSends } from "./sends.js";

const PREFIX = "duracash-typed:";
const OUT = "duracash-typed-out";   // tells this browser's other tabs of a Log out, and of signing in again
const SAVED = "duracash-typed-saved";   // the ids of the saves that went in, so another tab with the same form open knows
const V = 2;   // the shape of an entry: one of another shape isn't guessed at
const DAY_MS = 24 * 60 * 60 * 1000;
export const DAYS = 14;
export const MAX_ONE = 150_000;    // characters in one entry: a schedule of 500 lines is about 80,000
export const MAX_ALL = 400_000;    // and in all of them; the oldest go first
export const timing = { pause: 600, most: 4000 };   // kept this long after the last key, and at least this often while typing

// The boxes that may be kept, by form. A list of what may be, so a box added later (a tax number, pay)
// is not kept until someone puts it here. Left out on purpose: New job's Notes, which ask for a gate
// code; the contract's text and every file's contents.
const words = (text) => text.split(" ");
export const KEEPS = {   // names as they are, and rows: names with a row's number (qty_: a schedule line's id) after them
  daily: { names: words("said date notes weather weather_note materials punch"),
    rows: words("ts_pick ts_name ts_hours co co_hours co_desc delivery_supplier delivery_number delivery_what photos_note invoices_supplier invoices_number invoices_amount "
      + "inspections_who inspections_outcome conversation_text conversation_next_on other_kind other_label other_note"), lines: "qty_" },
  newjob: { names: ["name", "street", "city", "state", "zip", "contract_cents", "retainage_pct", "retainage_touched", "client_mode", "customer", "client_type", "approver", "ap_email", "phone",
    "started_on", "anticipated_end_on", "payapp_due_day", "payment_terms_days", "period_end_day", "contract_number", "assignee_id", "has_earlier"],
    rows: words("sov_desc sov_qty sov_unit sov_rate") },
  sov: { names: [], rows: [] },        // the editor's own draft, whole (plain, below): lines, where each came from, billed figures
  sovoffer: { names: [], rows: [] },   // the billed work a saved schedule's file showed, until it is entered or put off
};
function listed(form, name) {
  const k = KEEPS[form], row = /^(.+)_\d+$/.exec(name);
  return !!k && (k.names.includes(name) || (!!row && k.rows.includes(row[1])) || (!!k.lines && name.startsWith(k.lines) && name.length > k.lines.length));
}
// A form's boxes, only those that may be kept and hold something.
export function mayKeep(form, values) {
  const out = {};
  for (const [name, value] of Object.entries(values || {})) {
    if ((typeof value === "string" ? value : value === true) && listed(form, name)) out[name] = value;
  }
  return out;
}

// The schedule editor's draft is all the schedule's own, and what a file's read adds to it goes together:
// a copy of its plain values, whatever they are called, never a file, and nothing named like a secret.
const NEVER = /passw|passcode|secret|token|routing|account|tax_?id|ssn|payroll/i;
export function plain(v) {
  if (typeof v === "string") return v.slice(0, 60_000);
  if (v === null || typeof v === "boolean" || Number.isFinite(v)) return v;
  if (Array.isArray(v)) return v.map(x => plain(x) ?? null);
  if (typeof v !== "object" || ![Object.prototype, null].includes(Object.getPrototypeOf(v))) return undefined;
  return Object.fromEntries(Object.entries(v).filter(([k]) => !NEVER.test(k) && k !== "__proto__").map(([k, x]) => [k, plain(x)]).filter(([, x]) => x !== undefined));
}

// Read back, it is a stranger's: these throw on a wrong type, and the entry is dropped (putBackSafely).
const wrong = (what) => { throw new Error(`kept: ${what}`); };
export const texts = (v) => (v === undefined ? [] : Array.isArray(v) && v.every(x => typeof x === "string") ? v : wrong("texts"));
export const rowsOf = (v) => (v === undefined ? [] : Array.isArray(v) && v.every(isPlain) ? v : wrong("rows"));
export const mapOf = (v) => (v === undefined ? {} : isPlain(v) ? v : wrong("map"));
export const textOf = (v) => (v === undefined ? "" : typeof v === "string" ? v : wrong("text"));
function isPlain(v) { return !!v && typeof v === "object" && !Array.isArray(v); }

// ---------- the device ----------

// Whose it is. The sample company is one account for every visitor: nothing of it is kept.
function who() {
  const user = unesc((me && me.id) || ""), company = unesc((me && me.company_id) || "");
  return user && company && company !== DEMO_COMPANY_ID ? { user, company } : null;
}
const keyOf = (w, form, slot) => PREFIX + [w.user, w.company, form, slot].map(encodeURIComponent).join(":");

// A blocked or full store (a private window) must never get in the way of typing: every touch of it is here.
function store(fn, otherwise = null) { try { return fn(localStorage); } catch (_) { return otherwise; } }

function keys() {
  return store(s => {
    const out = [];
    for (let n = 0; n < s.length; n++) { const k = s.key(n); if (k && k.startsWith(PREFIX)) out.push(k); }
    return out;
  }, []);
}
const partsOf = (key) => {
  try { const [user, company, form, slot] = key.slice(PREFIX.length).split(":").map(decodeURIComponent); return KEEPS[form] && slot ? { user, company, form, slot } : null; } catch (_) { return null; }
};
const sound = (e, w) => isPlain(e) && !!w && e.v === V && e.user === w.user && e.company === w.company && e.form === w.form && e.slot === w.slot && Number.isFinite(e.at)
  && (!!e.gone || (isPlain(e.data) && typeof e.label === "string" && typeof e.rid === "string" && typeof e.by === "string" && Number.isFinite(e.tried) && ["", "try", "tab"].includes(e.first)
    && Array.isArray(e.sends) && e.sends.every(x => isPlain(x) && ["id", "path", "what"].every(k => typeof x[k] === "string"))));
// An entry, null when there is none, or {gone: "broken"} for one that can't be read.
function read(key) {
  const raw = store(s => s.getItem(key));
  if (raw === null || raw === undefined) return null;
  let e = null;
  try { e = JSON.parse(raw); } catch (_) { /* half an entry, or not ours */ }
  if (!sound(e, partsOf(key))) return { gone: "broken", at: 0, key };
  if (!e.gone) inOther(e);
  return { ...e, key };
}
const remove = (key) => store(s => s.removeItem(key));
const tooOld = (e) => Date.now() - e.at > DAYS * DAY_MS;
// What had to go leaves a line in its place, so the person is told: "broken", "long" or "full".
function leaveWord(key, why) {
  const w = partsOf(key);
  if (!w || !store(s => { s.setItem(key, JSON.stringify({ v: V, ...w, at: Date.now(), gone: why })); return true; }, false)) remove(key);
}

// What is too old goes, whoever's it is: a device passed on doesn't hold it for good. So do the words of
// an entry that can't be read.
export function sweepTyped() {
  for (const k of keys()) {
    const e = read(k);
    if (e && e.gone === "broken" && !e.v) leaveWord(k, "broken");
    else if (!e || tooOld(e)) remove(k);
  }
  trimSaved();
}

function write(key, entry) {
  const text = JSON.stringify(entry);
  if (text.length > MAX_ONE) return false;   // what was kept before stays, with its own time on it
  const others = keys().filter(k => k !== key).map(k => ({ k, ...read(k), size: store(s => (s.getItem(k) || "").length, 0) })).sort((a, b) => a.at - b.at);
  let all = text.length + others.reduce((sum, o) => sum + o.size, 0);
  while (all > MAX_ALL && others.length) {
    const old = others.shift();
    if (old.gone) remove(old.k); else leaveWord(old.k, "full");
    all -= old.size;
  }
  return store(s => { s.setItem(key, text); return true; }, false);
}

const savedIds = () => store(s => { const got = JSON.parse(s.getItem(SAVED) || "[]"); return Array.isArray(got) ? got.filter(x => Array.isArray(x) && typeof x[0] === "string" && Number.isFinite(x[1])) : []; }, []);
const savedAt = (id) => (id && (savedIds().find(([x]) => x === id) || [])[1]) || 0;
// Another tab saved what this one still has.
function inOther(x) {
  const at = x.first ? 0 : savedAt(x.rid);
  if (at) Object.assign(x, { first: "tab", tried: x.tried > 1 ? x.tried : at });
  return !!at;
}
const savedLately = () => savedIds().filter(([, at]) => Date.now() - at < (DAYS + 1) * DAY_MS);
function trimSaved() {
  const list = savedLately();
  store(s => { if (!list.length) s.removeItem(SAVED); else if (list.length !== savedIds().length) s.setItem(SAVED, JSON.stringify(list)); });
}
function addSaved(id) {
  const list = [...savedLately().filter(([x]) => x !== id), [id, Date.now()]].slice(-200);
  store(s => s.setItem(SAVED, JSON.stringify(list)));
}

// ---------- the forms being typed in ----------

const specs = {};   // form -> {pack() -> {data, label} or null when nothing is typed, startOver(slot), stays, saves(path): its own save, says(): what is said over it now, as HTML}
// form -> {who, slot, last: what it held when last looked at, at, by: who wrote the entry this one goes on from,
//   rid: the one id its save goes under, tried: when a save under it first went out with no answer since (1: under another id),
//   first: "try" when an earlier save is in with other words, "tab" when another tab's is, going, agreed: told that, and saving another,
//   over: another tab's words took this one's place on the device}
const live = {};
// The saves on their way, each a mark {form, slot, rid, who, sent: it went out, before: tried until then}. The person may open
// another filling of the form before the answer comes: what the answer says is this one's, wherever it is by then.
const busy = new Set();
export function startSave(form) {
  const l = live[form], m = l ? { form, slot: l.slot, rid: l.rid, who: l.who, sent: false, before: 0 } : null;
  if (m) busy.add(m);
  return m;
}
export const endSave = (m) => { busy.delete(m); };
// Whether that filling is the one on the page.
export const isMine = (m) => !!m && !!live[m.form] && live[m.form].slot === m.slot && live[m.form].rid === m.rid;
export const isSavingSlot = (form, slot) => [...busy].some(m => m.form === form && m.slot === slot);
export const isSaving = (e) => [...busy].some(m => m.form === e.form && m.slot === e.slot && m.rid === e.rid);
const picked = {};  // form -> {slot, at, notes, loose, left, files}: what came back, said over the form
const gone = {};    // form -> why what was kept for it can't come back, said until the next page
let changed = () => {};   // typedline.js: what is said over a form is out of date
export function onTypedChange(fn) { changed = fn; }
let stopped = false;    // logged out in another tab: nothing more is kept from this one
let arriving = false;
let opening = false;    // a page was just opened: a form drawn now may be filled in from what is kept, one emptied by a save isn't
let timer = null, since = 0, made = 0;
const tab = Math.random().toString(36).slice(2, 10);

export function keepsForm(form, spec) { specs[form] = spec; }
export const newSlot = () => `${Date.now().toString(36)}${tab}${++made}`;
export const liveRid = (form) => (live[form] ? live[form].rid : "");
export const isLive = (form, slot = live[form]?.slot) => !!live[form] && live[form].slot === slot;
export const liveSlot = (form) => (live[form] ? live[form].slot : "");
export const pickedUp = (form) => picked[form] || null;
export const specOf = (form) => specs[form];

// Opened from outside the app (a reload, a sign-in, a link), until the first move to another page: a
// form left open then opens again by itself.
export function setArriving(on) {
  arriving = opening = on;
  const w = on && who();   // signed in, perhaps again after a Log out: this person's other tabs keep what they type again
  if (w) store(s => { s.setItem(OUT, `in:${w.user}`); s.removeItem(OUT); });
}
export const isArriving = () => arriving;
export const isOpening = () => opening;

// What is kept of a form for whoever is signed in, the newest first.
export function typedList(form) {
  const w = who();
  if (!w) return [];
  const list = keys().map(read).filter(e => e && !e.gone && e.form === form && e.user === w.user && e.company === w.company && !tooOld(e)).sort((a, b) => b.at - a.at);
  for (const e of list) if (e.rid && !e.tried) e.tried = (list.find(o => o.rid === e.rid && o.tried) || e).tried;   // one save, tried from the other's tab
  return list;
}
// Why something kept for this form (this slot of it) isn't there any more, or "". Said once, then the word goes too.
export function typedGone(form, slot = "") {
  const w = who();
  for (const k of w ? keys() : []) {
    const p = partsOf(k);
    if (!p || p.form !== form || p.user !== w.user || p.company !== w.company || (slot && p.slot !== slot)) continue;
    const e = read(k);
    if (e && e.gone) { gone[form] = e.gone; remove(k); }
  }
  return gone[form] || "";
}
// fn puts an entry back. One of an odd shape is dropped, and that is said: never a page that can't be drawn.
export function putBackSafely(form, entry, fn, reset) {
  try { fn(); return true; } catch (_) {
    remove(entry.key);
    delete live[form]; delete picked[form];
    gone[form] = "broken";
    reset();
    return false;
  }
}
export const typedFor = (form, slot) => typedList(form).find(e => e.slot === slot) || null;

function packed(form) {
  try {
    const p = specs[form].pack();
    return p && p.data ? p : null;
  } catch (_) { return undefined; }   // a surprise in here is not the typing's problem: what was kept stays
}
const asText = (form, p) => (p ? JSON.stringify([p.data, sendsOf(form, liveSlot(form))]) : "");

// The form is on the page from here on. entry: what it was filled in from; found: what is said over it.
export function startTyped(form, slot, entry = null, found = null) {
  const w = who();
  opening = false;
  delete picked[form];
  if (found) picked[form] = { ...found, slot };
  if (!w) return;
  const e = entry || {};
  const l = live[form] = { who: w, slot, last: "", data: "", at: e.at || 0, by: e.by || "",
    rid: e.rid || newId(), tried: e.tried || 0, first: e.first || "", short: !!e.short };
  l.going = [...busy].some(m => m.sent && isMine(m));   // left and opened again before the answer
  const p = packed(form);
  l.last = asText(form, p); l.data = p ? JSON.stringify(p.data) : "";
}

// always: something other than the words changed (a save went out), and has to be with them on the device.
function keepOne(form, always = false) {
  const l = live[form], w = who();
  if (!l || l.done || !w || w.user !== l.who.user || w.company !== l.who.company || stopped) return;
  const p = packed(form);
  if (p === undefined) return;
  if (specs[form].says) changed(form);   // the day may have changed under an open page
  const now = asText(form, p);
  if (now === l.last && !always) return;   // nothing typed here since: another tab's newer words stay
  let key = keyOf(l.who, form, l.slot), there = read(key);
  if (!p) {   // emptied by hand, or closed: nothing to come back to
    if ((there || {}).by === l.by) remove(key);
    l.last = now; l.data = "";
    return;
  }
  // What another tab learned of its saves isn't written over.
  if (there && !there.gone && there.by !== l.by) {
    if (there.rid === l.rid) { l.tried ||= there.tried; l.first ||= there.first; }
    else if (there.tried || there.first) l.tried ||= 1;
  }
  inOther(l);
  // Nothing newer was typed here: the other tab's words stay, with what is known of the save.
  if (now === l.last && there && !there.gone && there.by !== l.by) {
    const { key: _, ...theirs } = there;
    // "tab" is safe to save under the id that is in, and no other: under theirs, it is "try", which asks.
    write(key, { ...theirs, ...(theirs.rid === l.rid ? { tried: l.tried || theirs.tried, first: theirs.first || l.first } : l.tried || l.first ? { first: "try" } : {}) });
    return;
  }
  // Both tabs typed on from the same words: this one's wait beside the other's, where a form can have several.
  if (there && !there.gone && there.by !== l.by && specs[form].moved) {
    const from = l.slot;
    l.slot = newSlot();
    for (const m of busy) if (m.form === form && m.slot === from) m.slot = l.slot;
    moveSends(form, from, l.slot);
    specs[form].moved(l.slot);
    key = keyOf(l.who, form, l.slot); there = null;
  }
  // The time it says is when something was typed, not when a save was tried.
  const data = JSON.stringify(p.data);
  if (data !== l.data || !l.at) l.at = Date.now();
  const by = `${tab}.${++made}`, sends = sendsOf(form, l.slot), said = { by, rid: l.rid, tried: l.tried, first: l.first, sends };
  const entry = { v: V, ...l.who, form, slot: l.slot, at: l.at, label: String(p.label || ""), data: p.data, ...said };
  l.short = !write(key, entry);
  if (!l.short) l.by = by;
  // Too long, or no room: the last good copy stays, with what is known of its save, and says it isn't all.
  else if (there && !there.gone) { const { key: _, ...old } = there; if (store(s => { s.setItem(key, JSON.stringify({ ...old, ...said, short: true })); return true; }, false)) l.by = by; }
  else leaveWord(key, "long");
  l.last = now; l.data = data;
  if (l.over && !l.short) { l.over = false; changed(form); }
}
export function saveTyped() {
  clearTimeout(timer);
  timer = null; since = 0;
  Object.keys(live).forEach(form => keepOne(form));
}
// Something may have changed: look once the typing stops, and every few seconds while it goes on.
export function typedSoon() {
  if (!Object.keys(live).length) return;
  since ||= Date.now();
  clearTimeout(timer);
  if (Date.now() - since >= timing.most) { saveTyped(); return; }
  timer = setTimeout(saveTyped, timing.pause);
  if (timer && typeof timer.unref === "function") timer.unref();   // under node (tests) it doesn't hold the process
}

// Saved, cancelled or started over: gone from the device too, unless another tab has typed in it since.
export function dropTyped(form) {
  const l = live[form];
  delete live[form];
  delete picked[form];
  if (!l) return;
  const key = keyOf(l.who, form, l.slot);
  if ((read(key) || {}).by === l.by) remove(key);
}
// Moving to another page: kept, and picked up on the next visit. A form that stays open meanwhile (the schedule's) goes on.
export function closeTyped() {
  saveTyped();
  arriving = false;
  opening = true;
  for (const form of Object.keys(gone)) delete gone[form];
  for (const form of Object.keys(live)) if (!specs[form].stays) { delete live[form]; delete picked[form]; }
}

// A deliberate Log out: all of this person's, in every company. The other tabs of this browser are
// signed out with this one, so they are told to keep nothing more either.
export function typedLabels() {
  saveTyped();
  const kept = Object.keys(KEEPS).flatMap(form => typedList(form));
  // On the page but not on the device (a blocked store): it goes all the same.
  const here = Object.keys(live).filter(form => !kept.some(e => e.form === form && e.slot === live[form].slot)).map(form => (packed(form) || {}).label);
  return [...kept.map(e => e.label), ...here].filter(Boolean);
}
// Whether any of it may be saved after all: a save with no answer, or one another tab made.
export const typedUnsure = () => Object.keys(KEEPS).some(form => typedList(form).some(e => lostState(e)));
export function forgetTyped(match = null) {
  const w = who();
  for (const form of Object.keys(live)) { delete live[form]; delete picked[form]; }
  if (!w) return;
  for (const k of keys()) { const e = partsOf(k); if (e && (match ? match(e, w) : e.user === w.user)) remove(k); }
  if (match) return;
  stopped = true;
  store(s => { s.setItem(OUT, `out:${w.user}`); s.removeItem(OUT); });
}
// The company was emptied or deleted: nothing typed for it has anywhere to go, whoever typed it.
export function forgetCompanyTyped() { forgetTyped((e, w) => e.company === w.company); }

// ---------- what it says ----------

// "today at 2:14 pm", "yesterday at 2:14 pm", "Dec 20 at 2:14 pm".
export function typedAt(at, now = Date.now()) {
  const d = new Date(at), today = new Date(now);
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }).replace(/\s/g, " ").toLowerCase();
  const start = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((start(today) - start(d)) / DAY_MS);
  return `${days === 0 ? "today" : days === 1 ? "yesterday" : d.toLocaleDateString("en-US", { month: "short", day: "numeric" })} at ${time}`;
}

// What is known of an entry's save, or a form's: "" (none is in), "again" (it had no answer, and the server
// still knows its id: saving again can't record it twice), "look" (it may be in, and only looking can
// tell), "first" (an earlier try is in, with other words) or "tab" (another tab saved it).
// The server keeps the ids a day longer than this (once.py KEEP_TYPED_HOURS).
export function lostState({ tried = 0, first = "" } = {}, now = Date.now()) {
  const known = tried > 1 && now >= tried && now - tried < DAYS * DAY_MS;
  if (first) return first === "tab" && known ? "tab" : "first";
  return !tried ? "" : known ? "again" : "look";
}
export const liveState = (form) => (live[form] && !live[form].going ? lostState(live[form]) : "");
export const isOver = (form) => !!(live[form] && live[form].over);
export const isShort = (form) => !!(live[form] && live[form].short);
// Whether to ask before this save: what an earlier one did can't be told from the id any more, or it is in.
export const askFirst = (form) => !!live[form] && !live[form].agreed && ["first", "look"].includes(lostState(live[form]));
export function agreeAgain(form) { if (live[form]) live[form].agreed = true; }

// What is kept of a filling the person has left while it saves: fn(entry) gives it as it is now, or null to drop it.
function changeEntry(m, fn) {
  const key = keyOf(m.who, m.form, m.slot), e = read(key);
  if (!e || e.gone || e.rid !== m.rid) return;
  const { key: _, ...x } = e, now = fn(x);
  if (now) write(key, now); else remove(key);
}
export function changeKept(m, fn) { if (m && !isMine(m)) changeEntry(m, (x) => ({ ...x, data: fn(x.data) })); }

// A save with no id of its own (a schedule, which is sent whole): what became of it.
export function typedSent(m, what) { if (m) told(m, what); }

function told(m, what) {
  const { form } = m;
  if (what === "saved" || what === "first") addSaved(m.rid);   // in: this one now, or an earlier try
  const l = isMine(m) ? live[form] : null;
  const next = (x) => {
    if (what === "sent") { m.before = x.tried; x.tried ||= Date.now(); }
    else if (what === "no") x.tried = m.before;
    else if (what === "sure") x.tried = x.tried === 1 ? 1 : 0;
    else if (what === "first") Object.assign(x, { tried: 0, first: "try", rid: newId() });
    return x;
  };
  m.sent = what === "sent";
  if (!l) {   // the page moved on: only what the device keeps of it
    changeEntry(m, (x) => {
      if (what === "saved") return x.by.startsWith(`${tab}.`) ? null : x;   // another tab typed on in it
      next(x);
      if (what === "first") m.rid = x.rid;
      return x;
    });
    return;
  }
  l.going = m.sent;
  if (what === "saved") { l.done = true; return; }
  if (what === "sent") l.agreed = false;
  next(l);
  if (what === "first") m.rid = l.rid;
  keepOne(form, true);
  if (what !== "sent") changed(form);
}

// A thing kept as it is, with no form being typed in (the billed work a schedule's file showed).
export function keepAside(form, slot, label, data) {
  const w = who();
  if (w && !stopped) write(keyOf(w, form, slot), { v: V, ...w, form, slot, at: Date.now(), by: `${tab}.${++made}`, rid: "", tried: 0, first: "", sends: [], label, data: plain(data) });
}
export function dropAside(form, slot) { const w = who(); if (w) remove(keyOf(w, form, slot)); }

// ---------- when it is kept ----------

beforeSessionEnd(() => {
  saveTyped();
  for (const form of Object.keys(live)) { delete live[form]; delete picked[form]; }
  stopped = false;
  arriving = false;
});
watchSends({
  mark: (form) => { const l = live[form]; return l ? { form, slot: l.slot, rid: l.rid, who: l.who, sent: false, before: 0 } : null; },
  main: (m, path) => (specs[m.form].saves && specs[m.form].saves(path) ? m.rid : ""),
  busy: (slot) => [...busy].some(m => m.slot === slot),
  changed: (form, slot) => {
    if (slot === liveSlot(form)) keepOne(form);
    else for (const m of busy) if (m.form === form && m.slot === slot) changeEntry(m, (x) => ({ ...x, sends: sendsOf(form, slot) }));
  },
  told,
});
if (typeof document !== "undefined" && document.addEventListener) {
  for (const type of ["input", "change", "click"]) document.addEventListener(type, typedSoon);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") saveTyped(); });
}
if (typeof window !== "undefined" && window.addEventListener) {
  window.addEventListener("pagehide", saveTyped);
  window.addEventListener("storage", (e) => {   // from this browser's other tabs
    const w = who();
    if (!w || !e.newValue) return;
    if (e.key === OUT && e.newValue === `out:${w.user}`) stopped = true;
    if (e.key === OUT && e.newValue === `in:${w.user}` && stopped) { stopped = false; saveTyped(); }
    for (const [form, l] of Object.entries(live)) {
      if (l.going) continue;
      if (e.key === SAVED && inOther(l)) changed(form);
      // The same words went on in two tabs (keepOne): a save tried in the other is this one's too.
      const there = e.key && e.key.startsWith(PREFIX) && read(e.key);
      if (there && !there.gone && there.rid && there.rid === l.rid && there.tried && !l.tried) { l.tried = there.tried; changed(form); }
      // Other words took the place of the ones typed here, where a form has one place: said, since a reload would bring those.
      if (there && !there.gone && !specs[form].moved && e.key === keyOf(l.who, form, l.slot) && l.by.startsWith(`${tab}.`) && there.by !== l.by && JSON.stringify(there.data) !== l.data && !l.over) { l.over = true; changed(form); }
    }
  });
}
sweepTyped();
