// New job record kept on the device (typed.js): what of the form is kept, and putting it back when
// the person returns, against the job as it is by then. A quantity goes back only on the schedule line
// it was typed for, by the line's id. Edit on a saved record isn't kept: the record is still there.
import { esc, unesc, fmtDate } from "./format.js";
import { defaultJobId } from "./jobs.js";
import { fmtQty } from "./sov.js";
import { localDay } from "./tasks.js";
import { formDraft, formMarks, clearForm } from "./forms.js";
import { putBackSends } from "./sends.js";
import { state, onSessionEnd } from "./state.js";
import { render, nav } from "./app-core.js";
import { blankWords } from "./daywords.js";
import { dropPages, pagesFilled, pagesMoved, pagesSlot } from "./daypage.js";
import { teamUsers } from "./views/jobs.js";
import { daily, resetDaily, rememberDailyJob, lumpSum, OTHER_PERSON, SECTIONS, RECORD_SECTIONS } from "./views/daily.js";
import { keepsForm, mayKeep, startTyped, isLive, isOpening, liveSlot, isSavingSlot, newSlot, typedList, pickedUp, putBackSafely, texts, rowsOf, mapOf, textOf } from "./typed.js";
import { typedLineHtml, typedWaitingHtml, looseHtml } from "./typedline.js";

// Other documents: the kinds whose words may stay on the device. Certified payroll, lien waivers and
// contracts are the papers the server shows only to some (H2); one of those is typed again.
const OTHER_KEPT = new Set(["note", "conversation", "photo", "change_order", "ticket", "supplier_invoice", "insurance", "inspection", "stored", "punch", "completion", "asbuilt", "warranty", "other"]);
const TYPED_AGAIN = "What you typed about a payroll, lien waiver, contract or pay app under Other documents isn't kept on this device. Type it again.";
// Alone, these aren't typed work: the form starts with some of them, and a tap sets the rest.
const NOT_WORK = /^(date|other_kind_\d+|co_\d+)$/;

const WORDS = /^(?:said|notes|materials|punch|(?:co_desc|delivery_what|conversation_text|inspections_outcome|photos_note|other_note)_\d+)$/;

const typed = (v) => String(v ?? "").trim();
const jobOf = (id) => state.jobs.find(j => unesc(j.id) === id);
const linesOf = (j) => Object.fromEntries((((j && j.sov_view) || {}).lines || []).map(l => [unesc(l.id), l]));
const files = new Map();   // slot -> the files picked on a form left since, for as long as the page is open
onSessionEnd(() => files.clear());
let typedOn = { slot: "", day: "" };   // the day the record on the page was begun: a page left open past midnight doesn't move it
const dayNote = (day) => `The date is ${fmtDate(day)}. Change it if the record is for another day.`;
// Date starts on that day, and on today while nothing is filled in. Something may just have been, on a page drawn before
// midnight: its box is put right with it.
export function recordDay() {
  try { pack(); } catch (_) { /* as typed.js packed(): never the typing's problem */ }
  const day = typedOn.day || localDay(new Date());
  const box = document.getElementById("daily-date");
  if (box && box.value && box.value !== day && !daily.editing && !(formDraft.daily || {}).date) { box.max = localDay(new Date()); box.value = day; }
  return day;
}

function pack() {
  const draft = formDraft.daily || {};
  const isPrivate = (n) => { const k = draft[`other_kind_${n}`]; return !!k && !OTHER_KEPT.has(k); };
  const row = (name) => (/^other_(kind|label|note)_(\d+)$/.exec(name) || [])[2];
  // A file of that kind already on the job: the row keeps its Kind, nothing else, so Save doesn't file it as a note.
  const hidden = (u) => (u.kind && !OTHER_KEPT.has(u.kind)) || (u.key.startsWith("other_") && isPrivate(u.key.slice(6)));
  const keepsKind = (name) => name.startsWith("other_kind_") && daily.uploaded.some(u => u.key === `other_${row(name)}`);
  const fields = Object.fromEntries(Object.entries(mayKeep("daily", draft)).filter(([name]) => row(name) === undefined || !isPrivate(row(name)) || keepsKind(name)));
  if (!Object.entries(fields).some(([k, v]) => !NOT_WORK.test(k) && typed(v)) && !daily.uploaded.length) {
    if (!Object.values(daily.files).some(list => list.length)) typedOn = { slot: "", day: "" };   // a picked photo begins it too
    else if (!typedOn.day) typedOn = { slot: liveSlot("daily"), day: localDay(new Date()) };
    return null;
  }
  if (!typedOn.day || typedOn.slot !== liveSlot("daily")) typedOn = { slot: liveSlot("daily"), day: localDay(new Date()) };
  const before = pickedUp("daily") || {};
  const j = jobOf(unesc(daily.on));
  const lines = linesOf(j), users = teamUsers();
  const base = { lines: {}, cos: {}, crew: {} };
  for (const [name, value] of Object.entries(fields)) {
    if (!typed(value)) continue;
    const l = name.startsWith("qty_") && lines[unesc(name.slice(4))];
    if (l) base.lines[unesc(l.id)] = { what: unesc(l.description), unit: unesc(l.unit), lump: lumpSum(l), done: l.done_milli };
    const co = /^co_\d+$/.test(name) && ((j && j.change_orders) || []).find(c => unesc(c.id) === value);
    if (co) base.cos[value] = `CO ${unesc(String(co.number))}`;
    const user = name.startsWith("ts_pick_") && users.find(u => unesc(u.id) === value);
    if (user) base.crew[value] = unesc(user.name || user.email || "");
  }
  const w = daily.words;
  const names = Object.entries(daily.files).filter(([key]) => !(key.startsWith("other_") && isPrivate(key.slice(6)))).flatMap(([, list]) => list.map(f => String(f.name || "photo")));
  return {
    label: `a job record${j ? ` for ${unesc(j.name)}` : ""}`,
    data: {
      job: unesc(daily.on), jobName: j ? unesc(j.name) : "", today: typedOn.day,
      fields, marks: Object.fromEntries(Object.entries(formMarks.daily || {}).filter(([name]) => name in fields)),
      checked: [...daily.checked], open: [...daily.open], rows: { ...daily.rows }, uploaded: daily.uploaded.map(({ key, name, record_id, ...u }) => ({ key, record_id, name: hidden({ key, ...u }) ? "" : String(name || ""), ...(u.kind ? { kind: u.kind } : {}) })),
      files: [...new Set([...names, ...(before.filesLeft ? before.filesLeft() : [])])].slice(0, 50),
      words: { said: w.said, picks: w.picks, page: w.page, fixes: w.fixes, fresh: w.fresh },
      base, loose: before.loose || [],
      left: Object.keys(draft).some(name => row(name) !== undefined && !name.startsWith("other_kind") && isPrivate(row(name)) && typed(draft[name])) || !!(before.left || []).length,
    },
  };
}

// What a kept record comes back as, against the job as it is now: {fields, marks, notes, loose}. Pure,
// for the tests. notes are HTML. users: the team, or [] while it isn't known.
export function dayAgainst(d, j, { today = localDay(new Date()), users = [] } = {}) {
  const fields = mayKeep("daily", d.fields), marks = { ...(d.marks || {}) };
  const notes = [], loose = [...(d.loose || [])];
  const base = { lines: {}, cos: {}, crew: {}, ...(d.base || {}) };
  const open = !!j && !j.closed;
  const lines = open ? linesOf(j) : {};
  const name = esc(d.jobName || "Its job");
  if (d.job && !open) notes.push(`${name} ${j ? "was finished" : "isn't in your open jobs any more"} since you typed this. Pick the job it is for now.`);
  let removed = 0;
  for (const key of Object.keys(fields).filter(k => k.startsWith("qty_") && typed(fields[k]))) {
    const id = unesc(key.slice(4)), was = base.lines[id], l = lines[id];
    const figure = was && was.lump ? `${fields[key]}% done to date` : `${fields[key]} ${was ? was.unit : ""}`.trim();
    if (!l || (was && (was.lump !== lumpSum(l) || was.unit !== unesc(l.unit)))) {
      loose.push(`${was ? was.what : "A line"}: ${figure}`);
      delete fields[key]; delete marks[key];
      if (open) removed++;
      continue;
    }
    if (!was) continue;
    if (was.what !== unesc(l.description)) notes.push(`“${esc(was.what)}” is called “${l.description}” now.`);
    if (was.done !== l.done_milli) {
      const say = (milli) => (was.lump ? `${+(milli / 10).toFixed(1)}%` : `${fmtQty(milli)} ${l.unit}`);
      notes.push(`${l.description} is at ${say(l.done_milli)} now. It was at ${say(was.done)} when you typed ${esc(figure)}. Check it before you save.`);
      // Marked Check, as a figure read from someone's words is. value: null, so it stays the person's own.
      marks[key] = { ...(marks[key] || { from: "", value: null, quiet: true }), check: true, why: `${say(l.done_milli)} is recorded now` };
    }
  }
  if (removed) notes.push(`The schedule of values changed since you typed this: ${removed === 1 ? "one quantity has" : `${removed} quantities have`} no line now.`);
  const cos = open ? (j.change_orders || []).filter(c => c.status !== "withdrawn").map(c => unesc(c.id)) : [];
  for (const key of Object.keys(fields).filter(k => /^co_\d+$/.test(k) && fields[k] && !cos.includes(fields[k]))) {
    notes.push(`${esc(base.cos[fields[key]] || "The change order you picked")} can't be picked ${open ? "any more" : "for another job"}. Pick the change order for that work again.`);
    delete fields[key];
  }
  for (const key of Object.keys(fields).filter(k => k.startsWith("ts_pick_") && fields[k] !== OTHER_PERSON)) {
    const n = key.slice(8), known = base.crew[fields[key]];
    if (known) fields[`ts_name_${n}`] = known;   // as Edit does while the team list is on its way
    if (!users.length || users.some(u => unesc(u.id) === fields[key])) continue;
    fields[key] = OTHER_PERSON;
    notes.push(`${esc(known || "Someone on the time sheet")} isn't on your team any more, so the name is typed in instead.`);
  }
  // The day it was typed on, not the day it is picked up again.
  if (!fields.date && d.today) fields.date = d.today;
  if (fields.date && d.today && d.today !== today) notes.push(dayNote(fields.date));
  const known = new Set(Object.keys(lines));
  const picks = rowsOf(mapOf(d.words).picks).map(p => ({ ...p, candidates: rowsOf(p.candidates).filter(c => known.has(c.line_id)) })).filter(p => p.candidates.length);
  return { fields, marks, notes, loose, picks, open };
}

// Whether the entry can be put back at all: a wrong type throws (typed.js putBackSafely).
function shape(d) {
  [d.job, d.jobName, d.today].forEach(textOf);
  [d.checked, d.open, d.files, d.loose].forEach(texts);
  [d.fields, d.rows, d.words, d.base].forEach(mapOf);
  if (Object.entries(d.marks || {}).some(([k, m]) => !mayKeep("daily", { [k]: "x" })[k] || mapOf(m) !== m)) mapOf(null);
  for (const u of rowsOf(d.uploaded)) [u.key || null, u.record_id || null, u.name, u.kind].forEach(textOf);
  const base = mapOf(d.base);
  Object.values(mapOf(base.lines)).forEach(l => { mapOf(l); [l.what, l.unit].forEach(textOf); });
  [base.cos, base.crew].forEach(m => Object.values(mapOf(m)).forEach(textOf));
  const blank = blankWords(), w = mapOf(d.words);
  for (const [k, v] of Object.entries(w)) if (v !== null && blank[k] !== null && blank[k] !== undefined && (typeof v !== typeof blank[k] || Array.isArray(v) !== Array.isArray(blank[k]))) mapOf(null);
  texts(w.said);
  rowsOf(w.picks).forEach(p => rowsOf(p.candidates));
}
function putBack(entry) {
  return putBackSafely("daily", entry, () => fill(entry), () => { resetDaily(); delete formDraft.daily; delete formMarks.daily; });
}
function fill(entry) {
  const d = entry.data;
  shape(d);
  const j = jobOf(d.job);
  const users = teamUsers();
  const now = dayAgainst(d, j, { users });
  formDraft.daily = now.fields;
  formMarks.daily = now.marks;
  daily.checked = new Set((d.checked || []).filter(k => SECTIONS.some(([key]) => key === k)));
  daily.open = new Set((d.open || []).filter(k => RECORD_SECTIONS.some(s => s.key === k)));
  daily.photosDone = new Set();
  daily.rows = { co: 1, crew: 1 };
  for (const [kind, n] of Object.entries(d.rows || {})) if (n > 0 && n <= 50) daily.rows[kind] = Math.floor(n);
  daily.files = files.get(entry.slot) || {};
  files.delete(entry.slot);
  daily.uploaded = now.open && Array.isArray(d.uploaded) ? d.uploaded : [];
  daily.words = { ...blankWords(), ...(d.words || {}), picks: now.picks };
  pagesFilled();
  // A finished job stays the one last used, so the page leaves the job to be picked (daily.js "gone").
  rememberDailyJob(d.job);
  daily.on = esc(d.job);
  typedOn = { slot: entry.slot, day: d.today || localDay(new Date()) };
  if (now.open) putBackSends("daily", entry.slot, entry.sends);
  // The rows of a file already up keep the kind it went up as.
  for (const u of daily.uploaded) if (u.kind && /^other_\d+$/.test(u.key)) formDraft.daily[`other_kind_${u.key.slice(6)}`] ||= u.kind;
  const up = daily.uploaded.length, maybe = entry.sends.some(s => s.lost);
  if (maybe) now.notes.unshift("A file you added may be in the job's records already. Check there before you add it again.");
  const here = () => new Set([...Object.values(daily.files).flat().map(f => f.name), ...daily.uploaded.map(u => u.name)].filter(Boolean));
  startTyped("daily", entry.slot, entry, {
    at: entry.at, notes: now.notes,
    where: now.open ? "" : `${esc(d.jobName || "the job")}'s records`,
    none: () => (daily.uploaded.length ? `Only ${daily.uploaded.length === 1 ? "the file" : `the ${daily.uploaded.length} files`} already uploaded ${daily.uploaded.length === 1 ? "is" : "are"} saved.` : up || maybe ? "The job record isn't saved yet." : ""),
    loose: now.loose, left: d.left ? [TYPED_AGAIN] : [],
    filesLeft: () => { const have = here(); return (d.files || []).filter(n => !have.has(n)); },
    crew: users.length ? null : d,
  });
}

// The form is about to be drawn for a new record. last: the job last used on this device.
export function pickUpDay(last, openJobs) {
  const p = pickedUp("daily");
  if (p && p.crew && teamUsers().length) {   // the team is here now: who left it since is a typed name
    const now = dayAgainst({ ...p.crew, fields: formDraft.daily || {}, base: { crew: (p.crew.base || {}).crew }, today: "", job: "" }, null, { users: teamUsers() });
    for (const [k, v] of Object.entries(now.fields)) if (k.startsWith("ts_")) formDraft.daily[k] = v;
    p.notes.push(...now.notes.filter(n => n.includes("isn't on your team")));
    p.crew = null;
  }
  if (isLive("daily")) return;
  const kept = typedList("daily");
  // What an earlier form had ticked, open and picked is that form's: it waits with its words.
  const before = daily.slot;
  const hit = isOpening() && !formDraft.daily && (kept.find(e => e.data.job === last) || kept.find(e => e.data.job === unesc(defaultJobId(openJobs, esc(last)))));
  if (before && (!hit || hit.slot !== before) && (kept.some(e => e.slot === before) || isSavingSlot("daily", before))) {
    files.set(before, daily.files);
    Object.assign(daily, { checked: new Set(), open: new Set(), photosDone: new Set(), rows: { co: 1, crew: 1 }, files: {}, uploaded: [] });
  } else if (hit && hit.slot === before) files.set(before, daily.files);
  // A photo of a page with no words beside it is work too: its record goes on.
  const kepts = kept.map(e => e.slot), photos = !hit && isOpening() && !formDraft.daily ? pagesSlot(last, kepts) || pagesSlot(unesc(defaultJobId(openJobs, esc(last))), kepts) : "";
  if (!hit || !putBack(hit)) startTyped("daily", photos && !isSavingSlot("daily", photos) ? photos : newSlot());
  daily.slot = liveSlot("daily");
}

export function typedDayHtml() {
  // With no job open there is no form to put it in: the words can still be read and copied.
  const words = state.jobs.some(j => !j.closed) ? [] : Object.entries(formDraft.daily || {}).filter(([k, v]) => WORDS.test(k) && typed(v)).map(([, v]) => v);
  const waiting = typedList("daily").filter(e => !isLive("daily", e.slot)).slice(0, 3);
  return typedLineHtml("daily") + looseHtml("daily-words", words, "This is what you typed. Copy what you need:") + waiting.map(e => typedWaitingHtml(e, `a job record${e.data.jobName ? ` for ${esc(String(e.data.jobName))}` : ""}`)).join("");
}

keepsForm("daily", {
  pack,
  moved: (slot) => { pagesMoved(daily.slot, slot); daily.slot = typedOn.slot = slot; },
  // Left open past midnight: said when the page is still on the day it was begun.
  says: () => {
    const now = localDay(new Date()), day = (formDraft.daily || {}).date || typedOn.day;
    return !daily.editing && typedOn.day && typedOn.slot === liveSlot("daily") && typedOn.day !== now && day !== now ? dayNote(day) : "";
  },
  saves: (path) => /^\/api\/jobs\/[^/]+\/daily-record$/.test(path),   // the job may be changed after a lost answer: still that save
  // The one on the page, if anything is typed in it, is kept as it is and waits its turn.
  open: (entry) => {
    rememberDailyJob(String(entry.data.job || ""));
    nav("daily");
    if (!isLive("daily", entry.slot)) { clearLeft(); if (!putBack(entry)) startTyped("daily", newSlot()); daily.slot = liveSlot("daily"); render(); }
  },
  startOver: () => { dropPages(); resetDaily(); clearForm("daily"); },
});
// Two forms kept for the same job: nav opened the newest, and the older one was asked for.
function clearLeft() { files.set(daily.slot, daily.files); }
