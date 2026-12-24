// Answers that come after the person has gone on (static/js/saving.js, app-core.js post), the day of a record left open past
// midnight, billed work still on offer after another edit, and the numbers of finished saves. node --test tests/js
import { test, beforeEach, afterEach, mock } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom, stubEl } from "./fakedom.mjs";

const dom = installFakeDom();
const page = await import("../../static/js/state.js");
const typed = await import("../../static/js/typed.js");
const forms = await import("../../static/js/forms.js");
const core = await import("../../static/js/app-core.js");
const { whileSaving, isGoing } = await import("../../static/js/saving.js");
const { offerStill } = await import("../../static/js/sovfile.js");
const { daily, resetDaily, stayedWords } = await import("../../static/js/views/daily.js");
const reg = await import("../../static/js/views/index.js");

const DAY = 24 * 60 * 60 * 1000;
const job = (id, name) => ({ id, name, invoices: [], payments: [], change_orders: [], records: [], sov_view: {}, money: {} });
const view = () => ({ company: { name: "Reyes" }, jobs: [job("j1", "Oak Street"), job("j2", "Birch porch")], payers: [], inbox: [], daily_records: [], email_log: [], email_log_total: 0, totals: {}, files: [] });
const signIn = (user = "u1") => { page.clearSession(); page.setMe({ id: user, company_id: "co-a", role: "owner", name: "Ann" }); core.setState(view()); page.setLocation("daily"); };
const draw = () => reg.views.daily();
const type = (notes) => { Object.assign(forms.formDraft.daily ||= {}, { notes }); typed.saveTyped(); };
const kept = () => typed.typedList("daily").map(e => [e.data.job, e.data.fields.notes]);
const onJob = (id) => { reg.actions["daily-for-job"]({}, id); draw(); };
let toasted = "";
const held = () => { let go; const gate = new Promise(r => { go = r; }); dom.answers = [async (path) => (path.endsWith("/daily-record") ? (await gate, { status: 200, body: view() }) : undefined)]; return go; };
const save = (what = "your job record for Oak Street") => whileSaving("daily", (s) => core.post("/api/jobs/j1/daily-record", { notes: "x" }, { formKey: "daily", quiet: true, mark: s.mark, mine: s.mine, ended: () => s.ended, what }));

beforeEach(() => {
  page.clearSession();
  dom.answers = [];
  toasted = "";
  dom.byId.toast = stubEl({ set textContent(t) { toasted += t; }, append(...x) { toasted += x.map(n => n.textContent || n).join(""); } });
  for (const k of Array.from({ length: localStorage.length }, (_, n) => localStorage.key(n))) localStorage.removeItem(k);
  resetDaily(); signIn(); localStorage.setItem("duracash-daily-job", "j1");
});
afterEach(() => mock.timers.reset());

test("the answer to one job's record leaves another job's, opened meanwhile, as it is", async () => {
  draw(); type("Oak words");
  const go = held(), done = save();
  assert.equal(isGoing("daily"), true);
  assert.match(draw(), /data-form-key="daily" inert aria-busy="true"/);
  onJob("j2"); type("Birch words");
  assert.equal(isGoing("daily"), false, "this one isn't being saved");
  assert.match(draw(), /Saving a job record for Oak Street…/);
  go();
  const r = await done;
  assert.deepEqual([r.ok, r.mine], [true, false]);
  assert.equal(forms.formDraft.daily.notes, "Birch words");
  assert.deepEqual(kept(), [["j2", "Birch words"]]);
});

test("a refusal that comes late says whose it is, and marks nothing on the page", async () => {
  draw(); type("Oak words");
  let go; const gate = new Promise(r => { go = r; });
  dom.answers = [async (path) => (path.endsWith("/daily-record") ? (await gate, { status: 409, body: { error: "Check it.", fields: { notes: "Enter the diary entry." } } }) : undefined)];
  const done = save();
  onJob("j2"); type("Birch words");
  go();
  assert.equal((await done).mine, false);
  assert.equal(forms.formErrors.daily, undefined);
  assert.deepEqual(kept().sort(), [["j1", "Oak words"], ["j2", "Birch words"]]);
});

test("signed out while it saves: nothing of it is told to whoever signs in next, and theirs stays", async () => {
  draw(); type("Oak words");
  const go = held(), done = save();
  signIn("u2"); draw(); type("Bob's words");
  toasted = "";
  go();
  assert.equal(await done, undefined);
  assert.equal(toasted, "");
  assert.deepEqual(kept(), [["j1", "Bob's words"]]);
  signIn();
  assert.deepEqual(kept(), [], "and it is saved for the one who saved it");
});

test("a save that throws lifts the form again", async () => {
  draw(); type("Oak words");
  await assert.rejects(whileSaving("daily", async () => { throw new Error("x"); }));
  assert.equal(isGoing("daily"), false);
  assert.doesNotMatch(draw(), / inert /);
});

test("the record on the page stays on its job when another tab opens a record for another job", () => {
  draw(); type("Oak words");
  localStorage.setItem("duracash-daily-job", "j2");
  assert.match(draw(), /<option value="j1" selected>/);
  typed.saveTyped();
  assert.deepEqual(kept(), [["j1", "Oak words"]]);
});

test("a page left open past midnight: begun, it keeps its day and says so; empty, it is on today", () => {
  mock.timers.enable({ apis: ["Date"], now: new Date(2026, 11, 24, 23, 50).getTime() });
  const date = () => /id="daily-date"[^>]*value="([^"]*)"/.exec(draw())[1];
  assert.equal(date(), "2026-12-24");
  mock.timers.setTime(new Date(2026, 11, 25, 0, 5).getTime());
  assert.equal(date(), "2026-12-25");
  assert.doesNotMatch(draw(), /The date is/);
  type("Late pour");
  mock.timers.setTime(new Date(2026, 11, 26, 0, 5).getTime());
  assert.equal(date(), "2026-12-25");
  assert.match(draw(), /The date is .*25.*Change it if the record is for another day\./);
  forms.formDraft.daily.date = "2026-12-26";
  assert.doesNotMatch(draw(), /The date is/, "moved to today by the person");
  delete forms.formDraft.daily.date; type("");
  assert.equal(date(), "2026-12-26", "emptied, it is today's again");
  daily.files.photos_0 = [{ name: "roof.jpg", size: 1 }]; draw();
  mock.timers.setTime(new Date(2026, 11, 27, 0, 5).getTime());
  assert.equal(date(), "2026-12-26", "a picked photo begins it too");
});

test("billed work stays on offer after another edit while its lines are there with room for it", () => {
  const offer = { jobId: "j1", name: "g.xlsx", to_date_cents: 50000, previous_cents: 60000, lines: [{ id: "l1", to_date_cents: 50000, previous_cents: 60000 }, { id: "l2", to_date_cents: 0, previous_cents: 0 }] };
  const now = (lines, more = {}) => ({ id: "j1", sov_view: { lines, ...more } });
  const l = (id, scheduled_cents, description = "Renamed") => ({ id, scheduled_cents, description });
  assert.deepEqual(offerStill(offer, now([l("l1", 60000), l("l2", 1), l("l3", 5)])), offer);
  assert.match(offerStill(offer, now([l("l1", 59999), l("l2", 1)])).problem, /no longer fit/);
  assert.match(offerStill(offer, now([l("l1", 60000)])).problem, /no longer fit/);
  assert.match(offerStill(offer, now([l("l1", 60000), l("l2", 1)], { op_bp: 500 })).problem, /Overhead and profit/);
  assert.equal(offerStill(null, now([])), null);
  const problem = { jobId: "j1", name: "g.xlsx", problem: "No." };
  assert.equal(offerStill(problem, now([])), problem);
});

test("the numbers of finished saves go after 15 days, the next time the app is opened", () => {
  const SAVED = "duracash-typed-saved", at = (n) => Date.now() - n * DAY;
  localStorage.setItem(SAVED, JSON.stringify([["a".repeat(32), at(16)], ["b".repeat(32), at(14)]]));
  typed.sweepTyped();
  assert.deepEqual(JSON.parse(localStorage.getItem(SAVED)).map(([id]) => id[0]), ["b"]);
  localStorage.setItem(SAVED, JSON.stringify([["a".repeat(32), at(16)]]));
  typed.sweepTyped();
  assert.equal(localStorage.getItem(SAVED), null);
  localStorage.setItem(SAVED, "not json");
  typed.sweepTyped();
  assert.equal(localStorage.getItem(SAVED), null);
});

test("files left off a record are said with the server's reasons", () => {
  assert.equal(stayedWords([]), "");
  assert.equal(stayedWords([{ reason: "late", why: "waited longer than 15 days" }]), " One file stayed on the job's records and isn't on this one: waited longer than 15 days.");
  assert.equal(stayedWords([{ reason: "theirs", why: "someone else added it" }, { reason: "filed", why: "filed already" }, { reason: "gone" }]),
    " 2 files stayed on the job's records and aren't on this one: someone else added it, filed already. One file isn't on the job any more.");
});
