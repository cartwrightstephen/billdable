// Tell us about the day, at the top of New job record: what someone says (the keyboard's microphone
// types it) or writes fills in the form below. The server reads the words (domain/record_words.py)
// and answers with a draft; this puts it in the form's own boxes, each with the words it came from,
// and the ones to look at marked Check. Nothing is saved until Save job record is pressed, and a box
// the person filled themselves is only replaced when they say so. fillFromText(text) is the way in
// for words from somewhere else, such as a photo of a diary.
import { esc, unesc } from "./format.js";
import { readJson, setNetBanner } from "./net.js";
import { localDay } from "./tasks.js";
import { formDraft, formMarks, formErrors, formValues, draftValue, refuseForm } from "./forms.js";
import { state, currentView } from "./state.js";
import { render, toast } from "./app-core.js";
import { askConfirm } from "./dom.js";
import { teamUsers } from "./views/jobs.js";
import { fixesHtml, pagesHtml } from "./daypage.js";
import { daily, dropRow, rememberDailyJob, OTHER_PERSON } from "./views/daily.js";

export const SAID_MAX = 5000;   // server: record_words.MAX_WORDS_TEXT

// said: the words filled in from so far. picks: figures that fit more than one schedule line.
// ask: the words name another job. result: what the last fill did, in words. page: words read off a
// photo, and fixes: the figures repaired or in doubt there (domain/page_words.py). fresh: a page's
// words not filled in yet: they add to what is there, however much they are like the page before.
export function blankWords() { return { said: [], picks: [], ask: null, result: "", page: "", fixes: [], fresh: false }; }

const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function dayWordsHtml() {
  const w = daily.words;
  const err = esc((formErrors.daily || {}).said || "");
  const ask = w.ask;
  const picked = ask && state.jobs.find(j => unesc(j.id) === ask.jobId);
  return `<section class="day-words" aria-labelledby="day-words-title">
      <h2 id="day-words-title">Tell us about the day</h2>
      <p class="sub" id="day-words-help">Tap the box, then the microphone on your phone or iPad's keyboard, and talk. Say who worked and their hours, what got done, deliveries, the weather. Or type it. Duracash gets the words, not a recording.</p>
      <textarea id="daily-said" data-field="said" rows="5" maxlength="${SAID_MAX}" aria-labelledby="day-words-title" aria-describedby="day-words-help daily-said-err" placeholder="Stephen 8 hours, Ben 6. Rained until 10. Set two toilets, bathroom tile is about 60 percent done. The owner asked us to move the vanity.">${esc(draftValue("daily", "said"))}</textarea>
      <span class="field-error" id="daily-said-err">${err}</span>
      ${fixesHtml(draftValue("daily", "said"))}
      <div class="form-inline"><button type="button" class="btn" id="daily-words-fill" data-action="daily-words-fill">Fill in the record</button>
        <span class="sub">You check it below. Nothing is saved until you press Save job record.</span></div>
      ${pagesHtml()}
      ${ask ? `<div class="words-ask" role="group" aria-labelledby="words-ask-text"><p id="words-ask-text">You said ${ask.named.map(n => `“${esc(n.from)}”`).join(" and ")}${picked ? `, but ${picked.name} is picked` : ""}. Which job is this for?</p>
        <div class="form-inline">${ask.named.map(n => `<button type="button" class="btn small" data-action="daily-words-job" data-id="${esc(n.job_id)}">${esc(n.name)}</button>`).join("")}
        ${picked ? `<button type="button" class="btn small secondary" data-action="daily-words-job" data-id="${picked.id}">${picked.name}</button>` : ""}</div></div>` : ""}
      <p class="words-result" role="status">${esc(w.result)}</p>
    </section>`;
}

// "2 sinks" with a kitchen and a bathroom sink on the schedule: the person says which line.
export function wordsPicksHtml() {
  return daily.words.picks.map((p, n) => `<div class="words-ask" role="group" aria-label="Which line?"><p><strong>${esc(p.said)}</strong> <span class="from-words">from: “${esc(p.from)}”</span> Which line is it?</p>
      <div class="form-inline">${p.candidates.map(c => `<button type="button" class="btn small secondary" data-action="daily-words-line" data-n="${n}" data-line="${esc(c.line_id)}">${esc(c.label)}</button>`).join("")}
      <button type="button" class="linkish" data-action="daily-words-line" data-n="${n}" data-line="">None of these</button></div></div>`).join("");
}

// ---------- putting a draft in the form ----------

// The form's rows a draft fills: the kind (daily.rows), its boxes, and how a draft's row fills them.
const ROWS = [
  { kind: "crew", key: "crew", bases: ["ts_pick_", "ts_name_", "ts_hours_"], to: (r, users) => {
    const user = r.member_id && users.find(u => unesc(u.id) === r.member_id);
    return user ? { ts_pick_: r.member_id, ts_hours_: r.hours } : { ts_pick_: OTHER_PERSON, ts_name_: r.name, ts_hours_: r.hours };
  }, shown: (v) => (v.ts_name_ ? "ts_name_" : "ts_pick_"), label: (r) => `${r.name || "Crew member"}'s hours` },
  { kind: "co", key: "co_work", bases: ["co_", "co_hours_", "co_desc_"], to: (r) => ({ co_: r.co_id, co_hours_: r.hours, co_desc_: r.description }), shown: () => "co_desc_" },
  { kind: "delivery", key: "deliveries", bases: ["delivery_supplier_", "delivery_number_", "delivery_what_"], to: (r) => ({ delivery_supplier_: r.supplier, delivery_number_: r.number, delivery_what_: r.what }), shown: () => "delivery_what_" },
  { kind: "conversation", key: "conversations", bases: ["conversation_text_", "conversation_next_on_"], to: (r) => ({ conversation_text_: r.text }), shown: () => "conversation_text_" },
  { kind: "inspections", key: "inspections", bases: ["inspections_who_", "inspections_outcome_"], to: (r) => ({ inspections_who_: r.who, inspections_outcome_: r.outcome }), shown: () => "inspections_outcome_" },
];
const LABELS = { date: "Date", notes: "Diary", weather: "Weather", weather_note: "Weather note", materials: "Materials", punch: "New punchlist items", photos_note_0: "What the photos show" };
const JOINED = { notes: ". ", materials: "\n", punch: "\n", weather_note: "; ", photos_note_0: "; " };

const tokens = (text) => String(text).toLowerCase().match(/[a-z0-9']+/g) || [];
// The words every telling has, whoever and whatever it is about.
const COMMON = new Set("a an the and or of to in on at for from with was were is are we i he she they it set installed hung ran put did worked hours hour hrs hr h today done one two three four five six seven eight nine ten".split(" "));
// The same words said again, corrected or carried on, take the place of the earlier ones; other
// words add to them. "Jack 8 hours, set 2 tubs" after "Ben 8 hours, set 2 toilets" is not the same:
// who and what it is about has to be there again, not only the words around them.
export function sameWords(before, now) {
  const share = (old, from) => {
    const have = {};
    for (const t of from) have[t] = (have[t] || 0) + 1;
    return old.length ? old.filter(t => have[t]-- > 0).length / old.length : 1;
  };
  const about = (list) => list.filter(t => !COMMON.has(t) && !/^[0-9]/.test(t));
  const old = tokens(before), next = tokens(now);
  return old.length > 0 && share(old, next) >= 0.6 && share(about(old), about(next)) >= 0.5;
}

// A box still holding what the words put there: it is theirs to change, not the person's.
const ours = (d, marks, name) => !!marks[name] && String(d[name] ?? "") === marks[name].value;
const rowEmpty = (d, bases, n) => bases.every(b => !String(d[`${b}${n}`] || "").trim());
const rowFiles = (kind, n) => (daily.files[`${kind}_${n}`] || []).length || daily.uploaded.some(u => u.key === `${kind}_${n}`);

// Take back what the earlier words filled in and nobody changed.
function takeBack(d, marks) {
  for (const row of ROWS) {
    for (let n = (daily.rows[row.kind] || 1) - 1; n >= 0; n--) {
      const names = row.bases.map(b => `${b}${n}`).filter(x => String(d[x] || "").trim());
      if (names.length && names.every(x => ours(d, marks, x)) && !rowFiles(row.kind, n)) dropRow(row.kind, n);
    }
  }
  for (const name of Object.keys(marks)) if (!/_\d+$/.test(name) || name === "photos_note_0" || name.startsWith("qty_")) {
    if (ours(d, marks, name)) delete d[name];
    delete marks[name];
  }
}

// What a draft puts in the form's single boxes: name -> {value, from, check, why}.
export function draftBoxes(draft, today = localDay(new Date())) {
  const out = {};
  const put = (name, value, r, over = {}) => { if (value) out[name] = { value: String(value), from: r.from || "", check: r.confidence !== "sure", why: r.why || "", ...over }; };
  const list = (name, rows, sep) => { if (rows.length) put(name, rows.map(r => r.text).join(sep), { from: rows.map(r => r.from).join(" … "), confidence: rows.every(r => r.confidence === "sure") ? "sure" : "check", why: rows.map(r => r.why).find(Boolean) }); };
  if (draft.day && draft.day.value <= today) put("date", draft.day.value, draft.day);
  if (draft.weather) put("weather", draft.weather.value, draft.weather);
  if (draft.weather_note) put("weather_note", draft.weather_note.value, draft.weather_note);
  list("materials", draft.materials || [], "\n");
  list("punch", draft.punch || [], "\n");
  if (draft.photos) put("photos_note_0", draft.photos.value, draft.photos);
  if (draft.notes) put("notes", draft.notes.value, draft.notes, { from: "" });
  for (const q of draft.quantities || []) if (q.line_id) out[`qty_${q.line_id}`] = { value: q.qty || "", from: q.from, check: q.confidence !== "sure", why: q.why || "", lump: q.to_date };
  return out;
}

// Put a draft in the form. again: the words are the earlier ones said again. ask(labels) is asked
// once when boxes the person filled hold something else: true replaces them, "alt" keeps them, false
// stops before anything changes. Returns {filled, check}, or null when stopped.
export async function applyWords(draft, { again = false, users = [], lines = {}, ask = async () => "alt" } = {}) {
  const d = (formDraft.daily ||= {});
  const marks = (formMarks.daily ||= {});
  const today = localDay(new Date());
  const boxes = draftBoxes(draft, today);
  const typed = (name) => String(d[name] ?? "").trim();
  const mine = (name) => typed(name) && !ours(d, marks, name) && !(name === "date" && d.date === today);
  const clash = [];
  for (const [name, b] of Object.entries(boxes)) if (b.value && mine(name) && typed(name) !== b.value) clash.push(name);
  // Someone already on the time sheet, with other hours.
  const crewAt = (row) => { for (let n = 0; n < (daily.rows.crew || 1); n++) if ((row.member_id && d[`ts_pick_${n}`] === row.member_id) || (!row.member_id && row.name && typed(`ts_name_${n}`).toLowerCase() === row.name.toLowerCase())) return n; return -1; };
  const crewClash = (draft.crew || []).filter(r => { const n = crewAt(r); return n >= 0 && r.hours && mine(`ts_hours_${n}`) && typed(`ts_hours_${n}`) !== r.hours; });
  let replace = false;
  if (clash.length || crewClash.length) {
    const labels = [...clash.map(n => LABELS[n] || lines[n.slice(4)] || "Quantity"), ...crewClash.map(ROWS[0].label)];
    const answer = await ask(labels);
    if (!answer) return null;
    replace = answer === true;
  }
  const theirs = new Set(Object.keys(d).filter(name => mine(name)));
  // A row the words made and the person then corrected isn't made a second time by the same words.
  const corrected = (row, r) => again && row.kind !== "crew" && Array.from({ length: daily.rows[row.kind] || 1 }, (_, n) => n).some(n => {
    const m = marks[`${row.shown({})}${n}`];
    return m && m.from === r.from && row.bases.some(b => marks[`${b}${n}`] && !ours(d, marks, `${b}${n}`));
  });
  if (again) takeBack(d, marks);
  let filled = 0, check = 0;
  const page = !!daily.words.page;   // read off a photo: every figure is to be checked
  const mark = (name, m) => { marks[name] = daily.words.page ? { ...m, page: true } : m; };
  for (const [name, b] of Object.entries(boxes)) {
    let { value } = b;
    if (typed(name) && !replace && clash.includes(name)) continue;
    if (b.value && typed(name) === b.value && theirs.has(name)) continue;   // the person had the same: it stays theirs
    if (!again && !clash.includes(name) && ours(d, marks, name) && typed(name) && typed(name) !== value) {
      // Said after the first words: a list goes on, a day's quantity adds up.
      if (JOINED[name]) value = `${typed(name)}${JOINED[name]}${value}`;
      else if (name.startsWith("qty_") && !b.lump && value) { value = String(+(Number(typed(name)) + Number(value)).toFixed(3)); b.check = true; b.why = "Added to what was said before"; }
      else if (value) { b.check = true; b.why = [`${typed(name)} was said before`, b.why].filter(Boolean).join("; "); }
    }
    if (!value && typed(name)) continue;
    d[name] = value;
    mark(name, { value, from: b.from, check: b.check, why: b.why });
    filled++;
    if (b.check) check++;
    if (name === "punch") daily.checked.add("punch");
    if (name === "photos_note_0") daily.open.add("photos");
  }
  for (const row of ROWS) {
    for (const r of draft[row.key] || []) {
      if (corrected(row, r)) continue;
      const values = row.to(r, users);
      let doubt = r.confidence !== "sure", why = r.why || "";
      let at = row.kind === "crew" ? crewAt(r) : -1;
      if (at >= 0 && crewClash.includes(r) && !replace) continue;
      if (at >= 0 && r.hours && typed(`ts_hours_${at}`) === r.hours && theirs.has(`ts_hours_${at}`)) continue;
      const before = at >= 0 && !crewClash.includes(r) ? Number(typed(`ts_hours_${at}`)) : 0;
      if (before && r.hours) {   // Ben's hours again, in other words
        values.ts_hours_ = String(+(before + Number(r.hours)).toFixed(2));
        doubt = true;
        why = "Added to the hours said before";
      }
      if (at < 0) {
        at = 0;
        while (at < (daily.rows[row.kind] || 1) && (!rowEmpty(d, row.bases, at) || rowFiles(row.kind, at))) at++;
        daily.rows[row.kind] = Math.max(daily.rows[row.kind] || 1, at + 1);
      }
      if (row.kind === "co") daily.checked.add("co_work"); else if (row.kind !== "crew") daily.open.add(row.kind);
      const shown = row.shown(values);
      for (const base of row.bases) {
        const value = String(values[base] || "");
        if (!value && base !== shown) { if (base === "ts_hours_" && !typed(`${base}${at}`)) mark(`${base}${at}`, { value: "", quiet: true, check: true, why: "Enter the hours" }); continue; }
        d[`${base}${at}`] = value;
        // A team member's doubt is about the hours; an outside worker's, about who it was.
        const hours = base === "ts_hours_" && (page || r.member_id) || base === "co_hours_" && r.co_id;
        mark(`${base}${at}`, base === shown ? { value, from: r.from, check: doubt, why }
          : hours && doubt ? { value, quiet: true, check: true, why: why || "Check the hours" } : { value, quiet: true });
      }
      filled++;
      if (doubt) check++;
    }
  }
  const picks = (draft.quantities || []).filter(q => !q.line_id && (q.candidates || []).length);
  daily.words.picks = again ? picks : [...daily.words.picks, ...picks];
  return { filled, check: check + picks.length };
}

// ---------- the buttons ----------

let filling = false;
export const wordsFilling = () => filling;

async function readWords(text, jobId) {
  let res;
  try {
    res = await fetch("/api/record-words", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, job_id: jobId, today: localDay(new Date()), ...(daily.words.page ? { page: true } : {}), ...(daily.words.fixes.length ? { fixes: daily.words.fixes } : {}) }) });
  } catch (_) {
    setNetBanner(true);
    toast("Can't reach Duracash. Your words are still here. Try again when you're back online.");
    return null;
  }
  setNetBanner(false);
  const data = await readJson(res);
  if (res.ok && data.draft) return data.draft;
  if (data.fields) refuseForm("daily", data.fields);
  else toast(data.error || "Your words couldn't be read. They are still here.");
  return null;
}

// Fill in the record: read the words for the picked job, ask which job if they name another, and
// fill in the form. settled: the job has been answered. false: another fill is still going.
export async function fillIn(settled = false) {
  if (filling) return false;
  const text = String(draftValue("daily", "said")).trim();
  if (!text) { refuseForm("daily", { said: "Say or type what happened today first." }); return; }
  const jobId = unesc(document.querySelector("#daily-job")?.value || "");
  const words = daily.words;
  filling = true;
  try {
    const draft = await readWords(text, jobId);
    // Saved, left, or on to changing another record while they were read: this form is gone.
    if (!draft || daily.words !== words || daily.editing || currentView !== "daily") return;
    if (unesc(document.querySelector("#daily-job")?.value || "") !== jobId) {
      toast("The job was changed while your words were being read. Press Fill in the record again.");
      return;
    }
    const named = (draft.jobs || []).filter(n => state.jobs.some(j => unesc(j.id) === n.job_id && !j.closed));
    if (!settled && named.length && !named.some(n => n.job_id === jobId)) {
      daily.words.ask = { named, jobId };
      daily.words.result = "";
      render();
      document.querySelector(".words-ask button")?.focus();
      return;
    }
    if (!jobId) { toast("Pick a job first, so your words go on the right one."); document.querySelector("#daily-job")?.focus(); return; }
    const j = state.jobs.find(x => unesc(x.id) === jobId);
    const lines = Object.fromEntries((((j && j.sov_view) || {}).lines || []).map(l => [unesc(l.id), unesc(l.description)]));
    const before = daily.words.said[daily.words.said.length - 1];
    const again = !words.fresh && before !== undefined && sameWords(before, text);
    const page = !!daily.words.page && sameWords(daily.words.page, text);
    formDraft.daily ||= {};
    if (!String(draftValue("daily", "said")).trim()) formDraft.daily.said = text;   // what was typed meanwhile stays
    const done = await applyWords(draft, { again, users: teamUsers(), lines, ask: (labels) =>
      askConfirm(`You already filled in ${labels.join(", ")}. Replace with what ${page ? "the page says" : "you said"}?`, "Replace", false, "Keep what I typed") });
    if (!done) return;
    if (again) daily.words.said.pop();
    daily.words.said.push(text);
    daily.words.fresh = false;
    daily.words.ask = null;
    daily.words.result = `Filled in ${count(done.filled, "thing")} from ${page ? "the page" : "your words"}.${done.check ? ` ${count(done.check, "is", "are")} marked Check.` : ""} ${page ? "Check it against your page" : "Look it over"}, then press Save job record.`;
    render();
  } finally { filling = false; }
}

// Words from somewhere else (a photo of a diary, once it is read): in the box, and into the form.
// fixes: what was repaired or in doubt in them. false: another fill is still going, so not now.
export async function fillFromText(text, fixes = []) {
  if (filling) return false;
  putWords(text, fixes);
  return fillIn();
}
export function putWords(text, fixes = []) {
  (formDraft.daily ||= {}).said = String(text || "").slice(0, SAID_MAX);
  daily.words.page = formDraft.daily.said;
  daily.words.fresh = true;
  daily.words.fixes = [...fixes, ...daily.words.fixes].slice(0, 40);
  daily.words.result = "";
  render();
}

// Which job is this for?: the picked one stays, or the form moves to the other.
export async function answerJob(id) {
  const was = document.querySelector("#daily-job")?.value || "";
  daily.words.ask = null;
  if (unesc(id) !== unesc(was)) {
    if (daily.uploaded.length) { daily.uploaded = []; toast("The files already uploaded stay on the job they went to."); }
    rememberDailyJob(id); daily.on = esc(unesc(id));
  }
  render();
  await fillIn(true);
}

// A line picked for a figure that fits several: it goes in that line's box.
export async function pickLine(n, lineId) {
  const p = daily.words.picks[n];
  if (!p) return;
  const c = p.candidates.find(x => x.line_id === lineId);
  if (c) {
    const d = (formDraft.daily ||= {});
    const name = `qty_${c.line_id}`;
    const has = String(d[name] || "").trim();
    if (has && c.qty && has !== c.qty && !(await askConfirm(`${c.label} already has ${has}. Replace it with ${c.qty}?`, "Replace"))) return;
    if (c.qty || !has) d[name] = c.qty || "";
    (formMarks.daily ||= {})[name] = { value: d[name], from: p.from, check: !!c.why, why: c.why || "" };
    daily.words.picks.splice(n, 1);
    render();
    document.getElementById(`daily-qty-${c.line_id}`)?.focus();
    return;
  }
  daily.words.picks.splice(n, 1);
  render();
}

// At Save: the words to keep with the record. With "stop", whether the save should wait: words
// typed and never read into an empty form, words changed since they were read, or a figure still without its line.
export async function saidToSave(v, step = "") {
  const box = String(v.said || "").trim();
  const said = daily.words.said;
  if (step === "stop") {
    if (box && !said.length && !String(v.notes || "").trim()) {
      refuseForm("daily", { said: "Press Fill in the record to put these words in the form, or clear them." });
      return true;
    }
    // Words changed since they were read: the form doesn't have the change ("Ben 7", and it says 8).
    const flat = (t) => String(t).split(/\s+/).join(" ").trim();
    if (box && said.length && flat(box) !== flat(said[said.length - 1])) {
      const answer = await askConfirm("Your words were changed after they were filled in, so the form doesn't have the change. Fill in again, or save the form as it is?", "Fill in again", false, "Save as the form is");
      if (answer === true) await fillIn();   // then the person looks it over and saves
      if (answer !== "alt") return true;
    }
    const left = daily.words.picks.length;
    return !!left && !(await askConfirm(`${count(left, "quantity has", "quantities have")} no line yet: ${daily.words.picks.map(p => `“${p.from}”`).join(", ")}. The words stay in the Diary. Save without ${left === 1 ? "it" : "them"}?`, "Save anyway"));
  }
  const all = said.slice();
  if (box && !(all.length && sameWords(all[all.length - 1], box))) all.push(box);
  return all.join("\n\n").slice(0, SAID_MAX);
}
