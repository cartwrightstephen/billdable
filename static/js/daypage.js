// Read a photo of the page, on New job record: a photo or PDF of a diary page goes up, the server
// reads it (day_pages.py, ocr.py), and its words go in the "Tell us about the day" box and fill in
// the form as spoken ones do (fillFromText in daywords.js). The page stays usable all the while:
// only the photo's own line changes until the words are there, and every way it can end says so in
// words with the form still to be filled in by hand. Nothing is on the job until Save job record,
// which files the photo with it. Offered only where the server reads photos (readsPhotos).
import { esc, unesc } from "./format.js";
import { readJson, sendFile, setNetBanner } from "./net.js";
import { formDraft, draftValue } from "./forms.js";
import { state, me, readsPhotos, currentView } from "./state.js";
import { render, toast } from "./app-core.js";
import { liveSlot } from "./typed.js";
import { daily } from "./views/daily.js";
import { fillFromText, putWords } from "./daywords.js";

const MAX_MB = 15;       // importer.MAX_FILE_BYTES
const MAX_PAGES = 5;     // on one job record
const KEPT = "duracash-day-pages";   // the photos on the form, by id, so a reload or a phone that closed the app finds them
export const timing = { poll: 1500, slow: 15_000, late: 180_000 };
const BUSY = ["sending", "waiting", "reading"];
const TYPES = { "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "application/pdf": ".pdf" };
const HEIC = "HEIC photos can't be read. Take the photo here with the camera, or save it as a JPEG first.";
const WRONG = "That file type can't be read. Use a JPEG, PNG or WebP photo, or a PDF.";
const BY_HAND = "You can fill in the form by hand.";

let made = 0;
let resumedFor = "";

// ---------- what is kept ----------

// A photo belongs to the record it was added to: page.slot is that filling of the form (typed.js), through a reload too, and
// another job's record never shows or sends it. page.job: its job, to find it again when nothing was typed beside it.
const slotNow = () => liveSlot("daily") || daily.slot;
const here = () => {
  const slot = slotNow();
  return daily.pages.filter(p => (p.slot ||= slot) === slot);   // one kept before photos had a slot is the first record's
};
// typedday.js: another tab's words took the slot; the job was changed; a slot of this job with photos only, no words kept.
export function pagesMoved(from, to) { daily.pages.forEach(p => { if (p.slot === from) p.slot = to; }); keep(); }
export function pagesOnJob(job) { here().forEach(p => { p.job = job; }); keep(); }
export const pagesSlot = (job, typed) => (daily.pages.find(p => p.slot && p.job === job && !typed.includes(p.slot)) || {}).slot || "";

const onForm = (page) => daily.pages.includes(page);

function keep() {
  const list = daily.pages.filter(p => p.id).map(p => ({ id: p.id, name: p.name, as: p.as, slot: p.slot, job: p.job }));
  try {
    if (list.length) localStorage.setItem(KEPT, JSON.stringify({ user: unesc((me && me.id) || ""), pages: list }));
    else localStorage.removeItem(KEPT);
  } catch (_) { /* private window: a reload forgets the photo, and the server deletes it in a day */ }
}

// The form's photos from before a reload: asked about again. Someone else's are left alone.
export function resumePages() {
  const user = unesc((me && me.id) || "");
  if (!readsPhotos || !user || resumedFor === user) return;
  resumedFor = user;
  let kept = null;
  try { kept = JSON.parse(localStorage.getItem(KEPT) || "null"); } catch (_) { /* not ours to read */ }
  if (!kept || kept.user !== user || !Array.isArray(kept.pages) || daily.pages.length) return;
  for (const p of kept.pages.slice(0, 4 * MAX_PAGES)) {
    const page = newPage(String(p.name || "Photo"), { id: String(p.id || ""), as: p.as === "delivery" ? "delivery" : "diary", state: "waiting", resumed: true, slot: String(p.slot || ""), job: String(p.job || "") });
    daily.pages.push(page);
    watch(page);
  }
}

// Log out: the names of photos still waiting go from this device, as what was typed does (auth.js).
const keptHere = () => { try { return (JSON.parse(localStorage.getItem(KEPT) || "null") || {}).user === unesc((me && me.id) || ""); } catch (_) { return false; } };
export function photosKept() { return !!me && keptHere(); }
export function forgetPhotosKept() { if (photosKept()) try { localStorage.removeItem(KEPT); } catch (_) { /* nothing was kept */ } }

// The record in this slot was saved with its photos, or (no slot) the session ended: nothing more is asked about them.
export function forgetPages(slot = null) {
  const stay = slot === null ? [] : daily.pages.filter(p => p.slot !== slot);
  daily.pages.forEach(p => p.stop && !stay.includes(p) && p.stop.abort());
  daily.pages = stay;
  if (slot !== null) keep();
  else resumedFor = "";
}

// The form was left and emptied: a page's words, read already, are a tap away again.
export function pagesAgain() { daily.pages.forEach(p => { if (p.state === "done" && p.text) Object.assign(p, { state: "ready", why: "" }); }); }

// Start over: the record's photos go with its words, here and on the server.
export function dropPages() { here().forEach(p => takeOff(p)); }

// The record picked up again (typed.js) already has a page's words in it: a tap would add them twice.
const filledIn = (p) => !!p.text.trim() && Object.values(formDraft.daily || {}).some(Boolean) && daily.words.said.some(s => s.includes(p.text.trim().slice(0, 200)));
export function pagesFilled() { daily.pages.forEach(p => { if (p.state === "ready" && filledIn(p)) Object.assign(p, { state: "done", why: "" }); }); }

function newPage(name, more = {}) {
  return { key: `p${++made}`, id: "", name, as: "diary", state: "sending", why: "", text: "", fixes: [], ahead: 0, since: Date.now(), ...more };
}

// ---------- how it looks ----------

const files = (n) => `${n} file${n === 1 ? "" : "s"}`;

function line(p) {
  const slow = Date.now() - p.since > timing.slow ? ` It can take a minute or two. ${BY_HAND.replace(".", " meanwhile.")}` : "";
  if (p.state === "sending") return "Sending the photo…";
  if (p.state === "waiting") return (p.ahead ? `The reader is busy: ${files(p.ahead)} before yours.` : "Waiting for the reader…") + slow;
  if (p.state === "reading") return `Reading the page…${slow}`;
  if (p.state === "ready") return "The page is read.";
  if (p.state === "done") return p.why || "Read. Its words are in the box above.";
  return p.why;
}

export function pagesHtml() {
  if (!readsPhotos) return "";
  const pages = here(), full = pages.length >= MAX_PAGES;
  const pick = (id, text, attrs) => `<label class="btn secondary file-pick">${text}<input type="file" class="visually-hidden" id="${id}" data-day-page="1" ${attrs}></label>`;
  return `<div class="day-pages">
      ${full ? "" : `<div class="form-inline">${pick("day-page-camera", pages.length ? "Read another page" : "Read a photo of the page", 'accept="image/*" capture="environment"')}
        ${pick("day-page-file", "Choose a photo or PDF", 'accept="image/jpeg,image/png,image/webp,application/pdf,.jpg,.jpeg,.png,.webp,.pdf"')}</div>`}
      <p class="sub">Printed or neatly hand-printed pages work best.</p>
      ${pages.map(p => {
    const busy = BUSY.includes(p.state);
    const name = esc(p.name);
    return `<div class="day-page${busy ? " busy" : ""}" role="group" aria-label="${name}">
        <p><strong>${name}</strong> <span id="day-page-${p.key}" role="status">${esc(line(p))}</span></p>
        <div class="form-inline">
          ${p.state === "ready" ? `<button type="button" class="btn small" data-action="day-page-fill" data-page="${p.key}">Fill in from this page</button>` : ""}
          ${p.state === "late" ? `<button type="button" class="btn small secondary" data-action="day-page-again" data-page="${p.key}">Check again</button>` : ""}
          ${p.id && !busy ? `<label class="inline-label" for="day-page-as-${p.key}">Save it as</label><select id="day-page-as-${p.key}" data-day-page-as="${p.key}"><option value="diary">Diary page</option><option value="delivery"${p.as === "delivery" ? " selected" : ""}>Delivery ticket</option></select>` : ""}
          <button type="button" class="linkish tall" data-action="day-page-remove" data-page="${p.key}" aria-label="${busy ? "Cancel" : "Remove"} ${name}">${busy ? "Cancel" : "Remove"}</button>
        </div></div>`;
  }).join("")}
    </div>`;
}

// What was put right in the page's words, and what couldn't be made out, while it is still in the box.
export function fixesHtml(text) {
  const flat = (s) => String(s).toLowerCase().split(/\s+/).join(" ");
  const here = (daily.words.fixes || []).filter(f => flat(text).includes(flat(f.now)));
  if (!here.length) return "";
  return `<div class="page-fixes" role="note"><p>Check these against your page:</p><ul>${here.map(f => f.was === f.now
    ? `<li>Not sure of “${esc(f.was)}”. Correct it in the box if it is wrong.</li>`
    : `<li>“${esc(f.was)}” was taken as “${esc(f.now)}”.</li>`).join("")}</ul></div>`;
}

// The photo's line changes where it stands, so whoever is typing below isn't disturbed.
function say(page) {
  const el = document.getElementById(`day-page-${page.key}`);
  if (el && el.textContent !== line(page)) el.textContent = line(page);
}
function become(page, now, why = "") {
  page.state = now;
  page.why = why;
  if (currentView === "daily" && state) render();
}

// ---------- sending and waiting ----------

function refusal(file) {
  const ext = (/\.[a-z0-9]+$/i.exec(file.name || "") || [""])[0].toLowerCase();
  const type = String(file.type || "").toLowerCase();
  if ([".heic", ".heif"].includes(ext) || /hei[cf]/.test(type)) return HEIC;
  if (ext ? !Object.values(TYPES).includes(ext) && ext !== ".jpeg" : !TYPES[type]) return WRONG;
  if (file.size > MAX_MB * 1024 * 1024) return `That file is larger than ${MAX_MB} MB. Use a smaller one.`;
  return "";
}

export async function readPage(file) {
  if (!file) return;
  const no = refusal(file);
  if (no) { toast(`${no} ${BY_HAND}`); return; }
  if (here().length >= MAX_PAGES) return;
  const name = /\.[a-z0-9]+$/i.test(file.name || "") ? file.name : `${file.name || "page"}${TYPES[file.type] || ""}`;
  const page = newPage(name, { typed: typedNow(), stop: new AbortController(), slot: slotNow(), job: unesc(daily.on) });
  daily.pages.push(page);
  render();
  const { ok, status, data } = await sendFile("/api/import/file?day_page=1", file, name, "", { form: "daily", signal: page.stop.signal });
  if (!status) {
    if (!onForm(page)) return;   // cancelled
    become(page, "failed", `The photo wasn't sent: can't reach Duracash. Remove it and try again when you're back online. ${BY_HAND}`);
    return;
  }
  const id = ok && data.day_page ? data.day_page.id : "";
  if (!onForm(page)) { if (id) remove(id); return; }
  if (!id) { become(page, "failed", `The photo wasn't sent. ${data.error || "Try again in a minute."} ${BY_HAND}`); return; }
  page.id = id;
  page.state = "waiting";
  page.since = Date.now();
  keep();
  say(page);
  await watch(page);
}

const typedNow = () => JSON.stringify(formDraft.daily || {});
const pause = (ms) => new Promise(done => setTimeout(done, ms));

// Ask how far it is until it is read, can't be, or has taken too long to stand and wait for.
async function watch(page) {
  page.since = Date.now();
  while (onForm(page)) {
    let res = null, data = {};
    try {
      res = await fetch(`/api/day-pages/${encodeURIComponent(page.id)}`);
      data = await readJson(res);
      setNetBanner(false);
    } catch (_) { setNetBanner(true); }   // it is asked again: the reading goes on without this page
    if (!onForm(page)) return;
    if (res && res.status === 401) return;
    if (res && res.status === 404) {
      if (page.resumed) { daily.pages = daily.pages.filter(p => p !== page); keep(); if (currentView === "daily" && state) render(); return; }
      page.id = "";
      keep();
      become(page, "failed", `${data.error || "That page isn't here any more."} ${BY_HAND}`);
      return;
    }
    if (res && res.ok && data.state === "read") { await arrived(page, data); return; }
    if (res && res.ok && data.state === "unread") {
      become(page, "unread", `This page couldn't be read. ${data.why || ""} Try a closer photo, straight on and in good light. ${BY_HAND}`.replace(/ +/g, " "));
      return;
    }
    if (Date.now() - page.since > timing.late) {
      become(page, "late", `The page still isn't read. Check again in a while, or fill in the form by hand: the photo is saved with it either way.`);
      return;
    }
    if (res && res.ok) { page.state = data.state === "reading" ? "reading" : "waiting"; page.ahead = Number(data.ahead) || 0; }
    say(page);
    await pause(timing.poll);
  }
}

// The words are here. They fill in the form at once, unless the person went on by hand or to
// another page meanwhile: then they wait for a tap, so nothing moves under anyone's fingers.
async function arrived(page, data) {
  Object.assign(page, { text: String(data.text || ""), fixes: Array.isArray(data.fixes) ? data.fixes : [], cut: data.cut === true, poor: data.poor === true });
  if (page.resumed || page.typed !== typedNow() || currentView !== "daily" || daily.editing || !here().includes(page)) { become(page, filledIn(page) ? "done" : "ready"); return; }
  await fillFromPage(page);
}

export async function fillFromPage(page) {
  // Words typed in the box and not filled in yet stay, above the page's.
  const box = String(draftValue("daily", "said")).trim();
  const text = box && !daily.words.said.includes(box) && box !== page.text ? `${box}\n\n${page.text}` : page.text;
  page.state = "done";
  page.why = page.poor ? "Much of this page couldn't be made out. Correct the words in the box, then press Fill in the record, or fill in the form by hand."
    : page.cut ? "Read. The page has more words than the box takes, so the last ones aren't there." : "";
  if (page.poor) { putWords(text, page.fixes); return; }
  if (await fillFromText(text, page.fixes) === false) become(page, "ready");
}

// ---------- taking it off, and the save ----------

const remove = (id) => fetch(`/api/day-pages/${encodeURIComponent(id)}/remove`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
  .catch(() => {});   // not reached: the server deletes it by itself in a day

function takeOff(page) {
  daily.pages = daily.pages.filter(p => p !== page);
  if (page.stop) page.stop.abort();
  if (page.id) remove(page.id);
  keep();
}

// For the save: the photos to file, each delivery ticket on a row of its own.
export function pagesToSave() {
  let row = 0;
  return here().filter(p => p.id).map(p => (p.as === "delivery" ? { file_id: p.id, as: "delivery", row: row++ } : { file_id: p.id, as: "diary" }));
}
export const pageSending = () => here().some(p => p.state === "sending");

// The buttons on a photo's line, by its key (daily.js actions).
const find = (key) => daily.pages.find(p => p.key === key);
export async function fillPage(key) { const p = find(key); if (p) await fillFromPage(p); }
export function askPageAgain(key) {
  const p = find(key);
  if (!p) return;
  p.typed = typedNow();
  p.since = Date.now();
  become(p, "waiting");
  watch(p);
}
export function removePage(key) {
  const p = find(key);
  if (!p) return;
  takeOff(p);
  render();
  document.getElementById("day-page-camera")?.focus();
}

if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("change", (e) => {
  const el = e.target;
  if (!el || !el.dataset) return;
  if (el.dataset.dayPage) readPage((el.files || [])[0]);
  else if (el.dataset.dayPageAs) {
    const p = daily.pages.find(x => x.key === el.dataset.dayPageAs);
    if (p) { p.as = el.value === "delivery" ? "delivery" : "diary"; keep(); }
  }
});
