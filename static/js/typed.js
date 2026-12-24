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
import { sendsOf, watchSends } from "./sends.js";

const PREFIX = "duracash-typed:";
const OUT = "duracash-typed-out";   // tells this browser's other tabs of a Log out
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
  sov: { names: words("id item description quantity unit rate needsPrice"), rows: [] },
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
function read(key) {
  return store(s => {
    const e = JSON.parse(s.getItem(key) || "null");
    return e && e.data && typeof e.data === "object" && KEEPS[e.form] && Number.isFinite(e.at) ? { ...e, key } : null;
  });
}
const remove = (key) => store(s => s.removeItem(key));
const tooOld = (e) => Date.now() - e.at > DAYS * DAY_MS;

// What is too old, or can't be read, goes, whoever's it is: a device passed on doesn't hold it for good.
export function sweepTyped() { for (const k of keys()) { const e = read(k); if (!e || tooOld(e)) remove(k); } }

function write(key, entry) {
  const text = JSON.stringify(entry);
  if (text.length > MAX_ONE) return false;   // what was kept before stays, with its own time on it
  const others = keys().filter(k => k !== key).map(k => ({ k, at: (read(k) || { at: 0 }).at, size: store(s => (s.getItem(k) || "").length, 0) })).sort((a, b) => a.at - b.at);
  let all = text.length + others.reduce((sum, o) => sum + o.size, 0);
  while (all > MAX_ALL && others.length) { const old = others.shift(); remove(old.k); all -= old.size; }
  return store(s => { s.setItem(key, text); return true; }, false);
}

// ---------- the forms being typed in ----------

const specs = {};   // form -> {pack() -> {data, label} or null when nothing is typed, startOver(slot), stays}
const live = {};    // form -> {who, slot, last: what it held when last looked at, at, by: who wrote the entry this one goes on from}
const picked = {};  // form -> {slot, at, notes, loose, left, files, lost}: what came back, said over the form
let stopped = false;    // logged out in another tab: nothing more is kept from this one
let arriving = false;
let opening = false;    // a page was just opened: a form drawn now may be filled in from what is kept, one emptied by a save isn't
let timer = null, since = 0, made = 0;
const tab = Math.random().toString(36).slice(2, 10);

export function keepsForm(form, spec) { specs[form] = spec; }
export const newSlot = () => `${Date.now().toString(36)}${tab}${++made}`;
export const isLive = (form, slot = live[form]?.slot) => !!live[form] && live[form].slot === slot;
export const liveSlot = (form) => (live[form] ? live[form].slot : "");
export const pickedUp = (form) => picked[form] || null;
export const specOf = (form) => specs[form];

// Opened from outside the app (a reload, a sign-in, a link), until the first move to another page: a
// form left open then opens again by itself.
export function setArriving(on) { arriving = opening = on; }
export const isArriving = () => arriving;
export const isOpening = () => opening;

// What is kept of a form for whoever is signed in, the newest first.
export function typedList(form) {
  const w = who();
  if (!w) return [];
  return keys().map(read).filter(e => e && e.form === form && e.user === w.user && e.company === w.company && !tooOld(e)).sort((a, b) => b.at - a.at);
}
export const typedFor = (form, slot) => typedList(form).find(e => e.slot === slot) || null;

function packed(form) {
  try {
    const p = specs[form].pack();
    return p && p.data ? p : null;
  } catch (_) { return undefined; }   // a surprise in here is not the typing's problem: what was kept stays
}
const asText = (form, p) => (p ? JSON.stringify([p.data, sendsOf(form)]) : "");

// The form is on the page from here on. entry: what it was filled in from; found: what is said over it.
export function startTyped(form, slot, entry = null, found = null) {
  const w = who();
  opening = false;
  delete picked[form];
  if (found) picked[form] = { ...found, slot };
  if (!w) return;
  const p = packed(form);
  live[form] = { who: w, slot, last: asText(form, p), data: p ? JSON.stringify(p.data) : "", at: entry ? entry.at : 0, by: entry ? entry.by : "" };
}

function keepOne(form) {
  const l = live[form], w = who();
  if (!l || !w || w.user !== l.who.user || w.company !== l.who.company || stopped) return;
  const p = packed(form);
  if (p === undefined) return;
  const now = asText(form, p);
  if (now === l.last) return;   // nothing typed here since: another tab's newer words stay
  const key = keyOf(l.who, form, l.slot);
  if (!p) {   // emptied by hand, or closed: nothing to come back to
    if ((read(key) || {}).by === l.by) remove(key);
    l.last = now; l.data = "";
    return;
  }
  // The time it says is when something was typed, not when a save was tried.
  const data = JSON.stringify(p.data);
  if (data !== l.data || !l.at) l.at = Date.now();
  const by = `${tab}.${++made}`;
  if (write(key, { v: 1, ...l.who, form, slot: l.slot, at: l.at, by, label: String(p.label || ""), data: p.data, sends: sendsOf(form) })) l.by = by;
  l.last = now; l.data = data;
}
export function saveTyped() {
  clearTimeout(timer);
  timer = null; since = 0;
  Object.keys(live).forEach(keepOne);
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
export function forgetTyped(match = null) {
  const w = who();
  for (const form of Object.keys(live)) { delete live[form]; delete picked[form]; }
  if (!w) return;
  for (const k of keys()) { const e = read(k); if (e && (match ? match(e, w) : e.user === w.user)) remove(k); }
  if (match) return;
  stopped = true;
  store(s => { s.setItem(OUT, w.user); s.removeItem(OUT); });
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

// A save that went out and had no answer (sends.js). The server knows its id for a day (once.py KEEP_HOURS):
// within it, saving again can't record it twice; after, only looking can tell.
export function lostSave(entry, now = Date.now()) {
  const lost = (entry.sends || []).filter(s => s.lost && !String(s.path).startsWith("/api/import/"));
  return !lost.length ? "" : lost.every(s => now - s.at < 23 * 60 * 60 * 1000) ? "again" : "look";
}

// ---------- when it is kept ----------

beforeSessionEnd(() => {
  saveTyped();
  for (const form of Object.keys(live)) { delete live[form]; delete picked[form]; }
  stopped = false;
  arriving = false;
});
watchSends({
  changed: (form) => { if (live[form]) keepOne(form); },
  // Saved after the page moved on: what was kept of it isn't unsaved any more.
  saved: (form, id) => { for (const e of typedList(form)) if (!isLive(form, e.slot) && (e.sends || []).some(s => s.id === id)) remove(e.key); },
});
if (typeof document !== "undefined" && document.addEventListener) {
  for (const type of ["input", "change", "click"]) document.addEventListener(type, typedSoon);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") saveTyped(); });
}
if (typeof window !== "undefined" && window.addEventListener) {
  window.addEventListener("pagehide", saveTyped);
  window.addEventListener("storage", (e) => { if (e.key === OUT && e.newValue && e.newValue === (who() || {}).user) stopped = true; });
}
sweepTyped();
