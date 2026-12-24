// Read a photo of the page (static/js/daypage.js): the photo goes up, its line says how far it is,
// its words fill in the form, and every way it can end leaves the person able to carry on by hand.
import { test, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

const dom = installFakeDom();
globalThis.requestAnimationFrame ||= (fn) => fn();
const st = await import("../../static/js/state.js");
const forms = await import("../../static/js/forms.js");
const words = await import("../../static/js/daywords.js");
const page = await import("../../static/js/daypage.js");
const { daily } = await import("../../static/js/views/daily.js");

const photo = (over = {}) => ({ name: "IMG_1.jpg", type: "image/jpeg", size: 1000, ...over });
const reply = (status, body) => ({ ok: status < 300, status, json: async () => body });
const READ = { state: "read", text: "Ben 8 hrs", fixes: [{ was: "Ben B hrs", now: "Ben 8 hrs" }], cut: false, poor: false };
const draft = { said: "", day: null, weather: null, weather_note: null, photos: null, notes: null, crew: [{ name: "Ben", member_id: "", hours: "8", from: "Ben 8 hrs", confidence: "check", why: "The page read “Ben B hrs”" }],
  quantities: [], materials: [], deliveries: [], co_work: [], conversations: [], inspections: [], punch: [], jobs: [], other_job: false };
let calls, looks, upload;

beforeEach(() => {
  st.setMe({ id: "u1", company_id: "co-1" });
  st.setData({ jobs: [{ id: "j1", name: "Elm" }], company: {} });
  st.setLocation("daily");
  st.setAccount({ readsPhotos: true });
  forms.clearForm("daily");
  Object.assign(daily, { checked: new Set(), open: new Set(), rows: { co: 1, crew: 1 }, files: {}, uploaded: [], editing: null, words: words.blankWords(), pages: [] });
  localStorage.removeItem("duracash-day-pages");
  dom.byId = { "daily-job": { value: "j1", focus() {} } };
  Object.assign(page.timing, { poll: 1, slow: 15000, late: 1000 });
  calls = [];
  looks = [READ];
  upload = async () => reply(200, { day_page: { id: "file-0123456789abcdef", name: "IMG_1.jpg" } });
  globalThis.fetch = async (path, init = {}) => {
    calls.push(`${init.method || "GET"} ${path}`);
    if (path.startsWith("/api/import/file")) return upload(init);
    if (path === "/api/record-words") { calls.body = JSON.parse(init.body); return reply(200, { draft }); }
    if (path.endsWith("/remove")) return reply(200, { ok: true });
    const next = looks.length > 1 ? looks.shift() : looks[0];
    if (next === "offline") throw new TypeError("Failed to fetch");
    return next.status ? reply(next.status, next.body) : reply(200, next);
  };
});
afterEach(() => page.forgetPages());

test("without OCR on the server there is no button; with it, the camera, a file, and what works best", () => {
  st.setAccount({ readsPhotos: false });
  assert.equal(page.pagesHtml(), "");
  st.setAccount({ readsPhotos: true });
  const html = page.pagesHtml();
  assert.match(html, /Read a photo of the page<input type="file"[^>]*capture="environment"/);
  assert.match(html, /Choose a photo or PDF/);
  assert.match(html, /Printed or neatly hand-printed pages work best\./);
});

test("a photo is read, its words go in the box and fill in the form, and it waits to be saved", async () => {
  looks = [{ state: "waiting", ahead: 2 }, { state: "reading" }, READ];
  await page.readPage(photo());
  assert.equal(forms.formDraft.daily.said, "Ben 8 hrs");
  assert.equal(forms.formDraft.daily.ts_hours_0, "8");
  assert.match(forms.markHtml("daily", "ts_hours_0", "x"), /Check.*The page read “Ben B hrs”/, "the repaired hours say so at their own box");
  assert.deepEqual(calls.body.fixes, READ.fixes, "what was repaired goes with the words");
  assert.match(daily.words.result, /from the page\..*Check it against your page/);
  assert.match(page.fixesHtml("Ben 8 hrs"), /“Ben B hrs” was taken as “Ben 8 hrs”/);
  assert.equal(page.fixesHtml("Ben 6 hrs"), "", "corrected by hand, it isn't said any more");
  assert.deepEqual(page.pagesToSave(), [{ file_id: "file-0123456789abcdef", as: "diary" }]);
  assert.match(page.pagesHtml(), /Its words are in the box above.*Diary page.*Delivery ticket/s);
});

test("what couldn't be made out is said, not changed", () => {
  daily.words.fixes = [{ was: "Ben S <hrs>", now: "Ben S <hrs>" }];
  assert.match(page.fixesHtml("Ben S <hrs>"), /Not sure of “Ben S &lt;hrs&gt;”/);
});

test("words already in the box stay above the page's", async () => {
  forms.formDraft.daily = { said: "Rained till ten" };
  await page.readPage(photo());
  assert.equal(forms.formDraft.daily.said, "Rained till ten\n\nBen 8 hrs");
});

test("someone who went on by hand gets the words with a tap, not under their fingers", async () => {
  looks = [{ state: "reading" }, READ];
  upload = async () => { setTimeout(() => { forms.formDraft.daily = { notes: "Typing" }; }, 0); return reply(200, { day_page: { id: "file-0123456789abcdef" } }); };
  page.timing.poll = 10;
  await page.readPage(photo());
  assert.deepEqual(forms.formDraft.daily, { notes: "Typing" });
  assert.match(page.pagesHtml(), /The page is read\..*Fill in from this page/s);
  await page.fillPage(daily.pages[0].key);
  assert.equal(forms.formDraft.daily.said, "Ben 8 hrs");
  assert.equal(forms.formDraft.daily.notes, "Typing");
});

test("a page hardly any of which is words goes in the box to correct, and fills in nothing", async () => {
  looks = [{ ...READ, text: "lle re Lown", fixes: [], poor: true }];
  await page.readPage(photo());
  assert.equal(forms.formDraft.daily.said, "lle re Lown");
  assert.ok(!calls.includes("POST /api/record-words"));
  assert.match(page.pagesHtml(), /couldn&#39;t be made out|couldn't be made out/);
});

test("unreadable, too slow, gone, offline and refused each say so, and the form is still there to fill in", async () => {
  looks = [{ state: "unread", why: "No words were found on it." }];
  await page.readPage(photo());
  assert.equal(daily.pages[0].state, "unread");
  assert.match(daily.pages[0].why, /couldn't be read\. No words were found on it\. .*by hand/);
  assert.equal(page.pagesToSave().length, 1, "the photo is still saved with the record");

  daily.pages = [];
  page.timing.late = -1;
  looks = [{ state: "waiting", ahead: 3 }];
  await page.readPage(photo());
  assert.match(page.pagesHtml(), /still isn(&#39;|')t read.*Check again/s);
  page.timing.late = 1000;
  looks = [READ];
  page.askPageAgain(daily.pages[0].key);
  await new Promise(r => setTimeout(r, 20));
  assert.equal(forms.formDraft.daily.said, "Ben 8 hrs", "Check again picks it up");

  daily.pages = [];
  looks = [{ status: 404, body: { error: "That page isn't here any more. Add the photo again." } }];
  await page.readPage(photo());
  assert.deepEqual([daily.pages[0].state, page.pagesToSave()], ["failed", []]);

  for (const answer of [async () => { throw new TypeError("Failed to fetch"); }, async () => reply(409, { error: "Your company's file storage is full." })]) {
    daily.pages = [];
    upload = answer;
    await page.readPage(photo());
    assert.equal(daily.pages[0].state, "failed");
    assert.match(daily.pages[0].why, /wasn't sent.*by hand/);
  }
});

test("a lost connection while it is read is only waited out", async () => {
  looks = ["offline", { status: 503, body: {} }, READ];
  await page.readPage(photo());
  assert.equal(forms.formDraft.daily.said, "Ben 8 hrs");
});

test("types that can't be read are refused before anything is sent", async () => {
  for (const f of [photo({ name: "IMG_1.HEIC", type: "" }), photo({ name: "a", type: "image/heic" }), photo({ name: "a.gif", type: "image/gif" }), photo({ name: "a.docx", type: "" }), photo({ size: 16 * 1024 * 1024 })]) await page.readPage(f);
  assert.deepEqual([calls.length, daily.pages.length], [0, 0]);
  await page.readPage(photo({ name: "scan.PDF", type: "" }));
  await page.readPage(photo({ name: "image", type: "image/jpeg" }));
  assert.deepEqual(daily.pages.map(p => p.name), ["scan.PDF", "image.jpg"]);
});

test("Cancel while it is sent or read takes it off the form and the server", async () => {
  looks = [{ state: "reading" }];
  page.timing.poll = 5;
  const going = page.readPage(photo());
  await new Promise(r => setTimeout(r, 12));
  assert.match(page.pagesHtml(), /Reading the page.*Cancel/s);
  page.removePage(daily.pages[0].key);
  await going;
  assert.deepEqual([daily.pages.length, localStorage.getItem("duracash-day-pages")], [0, null]);
  assert.ok(calls.includes("POST /api/day-pages/file-0123456789abcdef/remove"));

  let answer;
  upload = () => new Promise(r => { answer = r; });
  const sending = page.readPage(photo());
  assert.ok(page.pageSending());
  page.removePage(daily.pages[0].key);
  calls = [];
  answer(reply(200, { day_page: { id: "file-0123456789abcdef" } }));
  await sending;
  assert.deepEqual(calls, ["POST /api/day-pages/file-0123456789abcdef/remove"], "one that arrived all the same is taken back");
});

test("after a reload the photo is still on the form, its words a tap away; not for someone else", async () => {
  await page.readPage(photo());
  daily.pages[0].as = "delivery";
  const kept = JSON.stringify({ user: "u1", pages: [{ id: "file-0123456789abcdef", name: "IMG_1.jpg", as: "delivery" }] });
  page.forgetPages();
  localStorage.setItem("duracash-day-pages", kept);
  forms.clearForm("daily");
  st.setMe({ id: "u2", company_id: "co-1" });
  page.resumePages();
  assert.equal(daily.pages.length, 0);
  st.setMe({ id: "u1", company_id: "co-1" });
  page.resumePages();
  await new Promise(r => setTimeout(r, 10));
  assert.deepEqual([daily.pages[0].state, daily.pages[0].as, forms.formDraft.daily], ["ready", "delivery", undefined]);
  page.forgetPages();
  looks = [{ status: 404, body: {} }];
  page.resumePages();
  await new Promise(r => setTimeout(r, 10));
  assert.deepEqual([daily.pages.length, localStorage.getItem("duracash-day-pages")], [0, null], "saved or deleted meanwhile, it just goes");
});

test("leaving the page while it is read: the words wait for the return", async () => {
  looks = [{ state: "reading" }, READ];
  upload = async () => { st.setLocation("dashboard"); return reply(200, { day_page: { id: "file-0123456789abcdef" } }); };
  await page.readPage(photo());
  assert.equal(forms.formDraft.daily, undefined);
  assert.equal(daily.pages[0].state, "ready");
});

// ---------- while the words are being read (Dec 23) ----------

const HELD = () => {   // the read of the words waits until let go
  let go;
  const wait = new Promise(r => { go = r; });
  const plain = globalThis.fetch;
  globalThis.fetch = async (path, init) => { if (path === "/api/record-words") await wait; return plain(path, init); };
  return go;
};
const tick = () => new Promise(r => setTimeout(r, 5));

test("words being read when the form is saved, left, or given to another record fill in nothing", async () => {
  for (const change of [() => { daily.words = words.blankWords(); }, () => { st.setLocation("dashboard"); }, () => { daily.editing = { jobId: "j1", files: {}, recordIds: {} }; }]) {
    st.setLocation("daily");
    daily.editing = null;
    daily.words = words.blankWords();
    forms.formDraft.daily = { said: "Ben 8 hrs" };
    const go = HELD();
    const going = words.fillIn();
    assert.equal(words.wordsFilling(), true);
    change();
    go();
    await going;
    assert.equal(forms.formDraft.daily.ts_hours_0, undefined);
    assert.equal(words.wordsFilling(), false);
  }
});

test("words being read when the job is changed aren't put on the other job, and what is typed meanwhile stays", async () => {
  forms.formDraft.daily = { said: "Ben 8 hrs" };
  let go = HELD();
  let going = words.fillIn();
  dom.byId["daily-job"].value = "j2";
  go();
  await going;
  assert.equal(forms.formDraft.daily.ts_hours_0, undefined);
  dom.byId["daily-job"].value = "j1";
  go = HELD();
  going = words.fillIn();
  forms.formDraft.daily.said = "Ben 8 hrs and Jack";
  go();
  await going;
  assert.deepEqual([forms.formDraft.daily.said, forms.formDraft.daily.ts_hours_0], ["Ben 8 hrs and Jack", "8"]);
});

test("a second page much like the first adds to it, and both pages' words are kept", async () => {
  await page.readPage(photo());
  looks = [{ ...READ, text: "Ben 8 hrs again" , fixes: [] }];
  await page.readPage(photo({ name: "IMG_2.jpg" }));
  assert.deepEqual(daily.words.said, ["Ben 8 hrs", "Ben 8 hrs again"]);
  assert.equal(forms.formDraft.daily.ts_hours_0, "16");
  assert.equal(forms.formMarks.daily.ts_hours_0.check, true);
});

test("the form left and emptied after a page was read: its words are a tap away again", async () => {
  await page.readPage(photo());
  forms.clearForm("daily");
  page.pagesAgain();
  assert.match(page.pagesHtml(), /The page is read\..*Fill in from this page/s);
});

test("a photo belongs to the record it was added to: another one doesn't show it, send it, or lose it when that one saves", async () => {
  daily.slot = "oak";
  await page.readPage(photo());
  daily.slot = "birch";
  upload = async () => reply(200, { day_page: { id: "file-00000000000000ff" } });
  assert.deepEqual([page.pagesToSave(), /IMG_1/.test(page.pagesHtml())], [[], false]);
  await page.readPage(photo({ name: "birch.jpg" }));
  assert.deepEqual(JSON.parse(localStorage.getItem("duracash-day-pages")).pages.map(p => p.slot), ["oak", "birch"], "kept with it, for a reload");
  page.forgetPages("oak");
  assert.deepEqual(page.pagesToSave(), [{ file_id: "file-00000000000000ff", as: "diary" }]);
  page.pagesMoved("birch", "birch2");
  assert.deepEqual(page.pagesToSave(), []);
  daily.slot = "birch2";
  page.dropPages();
  assert.deepEqual([daily.pages.length, localStorage.getItem("duracash-day-pages")], [0, null]);
  assert.ok(calls.includes("POST /api/day-pages/file-00000000000000ff/remove"));
});

test("a page read while another record is on the form waits for a tap there", async () => {
  daily.slot = "oak";
  looks = [{ state: "reading" }, READ];
  upload = async () => { daily.slot = "birch"; return reply(200, { day_page: { id: "file-0123456789abcdef" } }); };
  await page.readPage(photo());
  assert.deepEqual([daily.pages[0].state, forms.formDraft.daily], ["ready", undefined]);
});

test("photos with no words beside them are found again by their job, and an entry of the older kind goes to the first record", async () => {
  localStorage.setItem("duracash-day-pages", JSON.stringify({ user: "u1", pages: [{ id: "file-0123456789abcdef", name: "a.jpg", slot: "s1", job: "j1" }, { id: "file-00000000000000ff", name: "b.jpg" }] }));
  daily.slot = "s2";
  page.resumePages();
  assert.deepEqual([page.pagesSlot("j1", []), page.pagesSlot("j1", ["s1"]), page.pagesSlot("j2", [])], ["s1", "", ""]);
  assert.deepEqual(page.pagesToSave().map(p => p.file_id), ["file-00000000000000ff"]);
});

test("every figure off a photo says Check, though nothing on it was repaired", async () => {
  looks = [{ ...READ, fixes: [] }];
  await page.readPage(photo());
  assert.equal(calls.body.page, true, "the server is told the words are off a photo");
  assert.equal(forms.formMarks.daily.ts_hours_0.check, true);
});

// askConfirm's dialog, answered with the button whose words these are ("Cancel" too).
function answering(label, run) {
  const real = document.createElement, said = [];
  document.createElement = (tag) => {
    const el = real(tag), on = {};
    el.addEventListener = (name, fn) => { on[name] = fn; };
    el.showModal = () => {};
    el.close = () => {};
    el.remove = () => {};
    if (tag === "p") setTimeout(() => said.push(el.textContent), 0);
    if (tag === "button") setTimeout(() => { if (el.textContent === label) on.click(); }, 0);
    return el;
  };
  return Promise.resolve(run()).then((answer) => ({ answer, said })).finally(() => { document.createElement = real; });
}

test("words changed since they were read: Save asks, and Fill in again fills in and waits", async () => {
  forms.formDraft.daily = { said: "Ben 8 hrs" };
  await words.fillIn();
  forms.formDraft.daily.said = "Ben 7 hrs";
  const v = { said: "Ben 7 hrs", notes: "x" };
  calls = [];
  let got = await answering("Save as the form is", () => words.saidToSave(v, "stop"));
  assert.deepEqual([got.answer, calls.length, got.said.length], [false, 0, 1]);
  got = await answering("Cancel", () => words.saidToSave(v, "stop"));
  assert.deepEqual([got.answer, calls.length], [true, 0]);
  got = await answering("Fill in again", () => words.saidToSave(v, "stop"));
  assert.deepEqual([got.answer, calls.filter(c => c.includes("record-words")).length], [true, 1], "filled in, and not saved yet");
  got = await answering("Cancel", () => words.saidToSave(v, "stop"));
  assert.deepEqual([got.answer, got.said], [false, []], "the same words aren't asked about");
  got = await answering("Cancel", () => words.saidToSave({ said: "Ben  7 hrs\n", notes: "x" }, "stop"));
  assert.deepEqual(got.said, [], "nor a space more");
});
