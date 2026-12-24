// Typed work kept on the device (static/js/typed.js, typedday.js, typedsov.js): whose it is, what may
// be kept, how long, and putting it back against a job or a schedule that changed meanwhile.
// node --test tests/js
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

const dom = installFakeDom();
// What an older visit left is swept as the page loads, on the sign-in page too.
const day = 24 * 60 * 60 * 1000;
const old = (n) => JSON.stringify({ v: 2, user: `u${n === 15 ? 9 : 8}`, company: "co-9", form: "newjob", slot: "newjob", at: Date.now() - n * day, by: "x", label: "a new job", data: { fields: { name: "Old" } }, sends: [], rid: "a".repeat(32), tried: 0, first: "" });
localStorage.setItem("duracash-typed:u9:co-9:newjob:newjob", old(15));
localStorage.setItem("duracash-typed:u8:co-9:newjob:newjob", old(13));
localStorage.setItem("duracash-typed:u7:co-9:newjob:newjob", "not json");

const page = await import("../../static/js/state.js");
const typed = await import("../../static/js/typed.js");
const forms = await import("../../static/js/forms.js");
const sends = await import("../../static/js/sends.js");
const core = await import("../../static/js/app-core.js");
const { dayAgainst } = await import("../../static/js/typedday.js");
const { scheduleAgainst, linesText } = await import("../../static/js/typedsov.js");
const { daily, resetDaily } = await import("../../static/js/views/daily.js");
const { logoutQuestion } = await import("../../static/js/views/auth.js");
const reg = await import("../../static/js/views/index.js");

const all = () => Object.fromEntries(Array.from({ length: localStorage.length }, (_, n) => localStorage.key(n)).filter(k => k.startsWith("duracash-typed:")).map(k => [k, JSON.parse(localStorage.getItem(k))]));
const entries = () => Object.values(all());
const swept = Object.keys(all()), sweptOdd = all()["duracash-typed:u7:co-9:newjob:newjob"];
const clear = () => { for (const k of Object.keys(all())) localStorage.removeItem(k); };

test("what is older than 14 days, or can't be read, is gone as soon as the page loads", () => {
  assert.deepEqual(swept, ["duracash-typed:u8:co-9:newjob:newjob", "duracash-typed:u7:co-9:newjob:newjob"]);
  assert.equal(sweptOdd.gone, "broken", "of the odd one only the word that it can't be read stays, for the one who typed it");
  assert.equal(sweptOdd.data, undefined);
});

const line = (id, description, more = {}) => ({ id, item: "", description, unit: "ea", qty_milli: 100_000, rate_cents: 1000, done_milli: 0, ...more });
const job = (id, name, lines = [], more = {}) => ({ id, name, invoices: [], payments: [], change_orders: [], records: [], sov_view: { present: true, editable: true, lines }, money: {}, ...more });
const company = (jobs) => ({ company: { name: "Reyes" }, jobs, payers: [{ id: "p1", name: "Lee Homes" }], inbox: [], daily_records: [], email_log: [], email_log_total: 0, totals: {}, files: [] });
const LINES = [line("l1", "Rough-in wiring"), line("l2", "Bathroom tile", { unit: "LS", qty_milli: 1000, lump_sum: true, done_milli: 400 })];

function signIn(user = "u1", co = "co-a", jobs = [job("j1", "Oak Street", LINES), job("j2", "Birch porch")]) {
  page.clearSession();
  page.setMe({ id: user, company_id: co, role: "owner", name: "Ann" });
  core.setState(company(jobs));
  page.setLocation("daily");
  typed.setArriving(true);
}
const draw = (view = "daily") => reg.views[view]();
const type = (form, values) => { Object.assign(forms.formDraft[form] ||= {}, values); typed.saveTyped(); };
const onJob = (id) => localStorage.setItem("duracash-daily-job", id);

beforeEach(() => { page.clearSession(); clear(); resetDaily(); onJob("j1"); dom.answers = []; });

test("a job record comes back whole to the same person after the session ends: words, rows, ticks, sections and the job", () => {
  signIn(); draw();
  daily.checked.add("punch"); daily.open.add("delivery"); daily.rows.delivery = 2;
  daily.files.photos_0 = [{ name: "roof.jpg", size: 9 }];
  type("daily", { said: "Ben 8 hours", notes: "Framed the east wall", qty_l1: "12", punch: "Fix trim", delivery_what_1: "Drywall", ts_name_0: "Ben", ts_hours_0: "8", ts_pick_0: "__other" });
  assert.equal(entries().length, 1);
  page.clearSession();   // an idle sign-out
  assert.deepEqual(forms.formDraft, {});
  assert.equal(entries().length, 1, "it stays on the device");
  signIn();
  const html = draw();
  assert.match(html, /Pick up where you left off:<\/strong> typed today at \d{1,2}:\d\d [ap]m/);
  assert.match(html, /Start over/);
  assert.match(html, /Add the photo again: roof\.jpg\./);
  assert.equal(forms.formDraft.daily.notes, "Framed the east wall");
  assert.equal(forms.formDraft.daily.qty_l1, "12");
  assert.deepEqual([[...daily.checked], [...daily.open], daily.rows.delivery, daily.on], [["punch"], ["delivery"], 2, "j1"]);
  // The photo picked again is no longer asked for.
  daily.files.photos_0 = [{ name: "roof.jpg", size: 9 }];
  assert.doesNotMatch(draw(), /Add the photo again/);
});

test("another person, another company and the sample company never see it, and the sample company keeps nothing", () => {
  signIn(); draw();
  type("daily", { notes: "Ann's words" });
  for (const [user, co] of [["u2", "co-a"], ["u1", "co-b"]]) {
    signIn(user, co);
    assert.doesNotMatch(draw(), /Ann's words|Ann&#39;s words|Pick up where/);
    assert.equal(typed.typedList("daily").length, 0);
  }
  signIn("u1", page.DEMO_COMPANY_ID); draw();
  type("daily", { notes: "Looking around" });
  assert.deepEqual(entries().map(e => e.data.fields.notes), ["Ann's words"]);
  signIn(); draw();
  assert.equal(forms.formDraft.daily.notes, "Ann's words");
});

test("only what is on the list is kept: no notes with a gate code, no payroll, no password, no unknown box, no file", () => {
  assert.deepEqual(typed.mayKeep("newjob", { name: "Oak", note: "Gate 4411", password: "x", tax_id: "1", sov_desc_0: "Wire", sov_secret_0: "x", street: "", city: 4 }), { name: "Oak", sov_desc_0: "Wire" });
  assert.deepEqual(typed.mayKeep("daily", { notes: "a", ts_hours_0: "8", ts_pay_0: "30", ts_rate_0: "30", qty_l1: "2", code: "1" }), { notes: "a", ts_hours_0: "8", qty_l1: "2" });
  assert.deepEqual(typed.mayKeep("password", { current: "x" }), {});
  signIn(); draw();
  daily.rows.other = 2;
  daily.files.other_0 = [{ name: "payroll-week-9.pdf", size: 9 }];
  type("daily", { notes: "Framed", other_kind_0: "payroll", other_label_0: "Week 9", other_note_0: "Ben 480.00", other_label_1: "Site plan" });
  const kept = JSON.stringify(all());
  assert.doesNotMatch(kept, /Week 9|Ben|480\.00|payroll/);
  assert.match(kept, /Site plan/);
  signIn();
  assert.match(draw(), /isn't kept on this device\. Type it again\./);
  signIn(); page.formOpen.newjob = true; draw("jobs");
  type("newjob", { name: "Elm", note: "Gate 4411" });
  assert.doesNotMatch(JSON.stringify(all()), /Gate|"[^"]*\b4411\b/);
  signIn();
  assert.match(draw("jobs"), /Notes aren't kept on this device, since they can hold a gate code/);
});

test("a save clears it, Cancel clears it, Start over asks first, and a form emptied by hand leaves nothing", async () => {
  signIn(); draw();
  type("daily", { notes: "Framed" });
  forms.clearForm("daily");
  assert.deepEqual(entries(), []);
  resetDaily(); typed.setArriving(true); draw();
  type("daily", { notes: "Again" });
  type("daily", { notes: "" });
  assert.deepEqual(entries(), []);
  signIn(); page.formOpen.newjob = true; draw("jobs");
  type("newjob", { name: "Elm" });
  core.toggleForm("newjob");
  assert.deepEqual(entries(), []);
});

test("left for another page it is kept, and New job says it waits instead of opening by itself", () => {
  signIn(); page.setLocation("jobs"); page.formOpen.newjob = true; draw("jobs");
  type("newjob", { name: "Elm & Co", client_mode: "existing", customer: "Lee Homes" });
  core.nav("payapps");
  assert.deepEqual(forms.formDraft, {});
  core.nav("jobs");
  assert.match(draw("jobs"), /You have a new job, Elm &amp; Co, that isn't saved, typed today at/);
  assert.equal(page.formOpen.newjob, undefined);
  reg.actions["typed-open"]({ dataset: { form: "newjob", slot: "newjob" } });
  assert.match(draw("jobs"), /Pick up where you left off/);
  assert.equal(forms.formDraft.newjob.customer, "Lee Homes");
});

test("after 14 days it isn't offered; the total has a cap and the oldest goes first; one that is too big leaves the last good one", () => {
  signIn(); draw();
  type("daily", { notes: "Framed" });
  const [key, e] = Object.entries(all())[0];
  localStorage.setItem(key, JSON.stringify({ ...e, at: Date.now() - 14 * day - 1000 }));
  signIn();
  assert.equal(typed.typedList("daily").length, 0);
  typed.sweepTyped();
  assert.deepEqual(entries(), []);
  const big = "x".repeat(120_000);
  for (const [n, id] of ["a", "b", "c", "d"].entries()) {
    signIn();
    typed.startTyped("daily", id);
    type("daily", { notes: big });
    const k = Object.keys(all()).find(x => x.endsWith(`:${id}`));
    localStorage.setItem(k, JSON.stringify({ ...all()[k], at: Date.now() - (10 - n) * 1000 }));
  }
  assert.deepEqual(entries().filter(x => x.data).map(x => x.slot).sort(), ["b", "c", "d"]);
  assert.match(draw(), /isn't on this device any more: there was no more room for it/);
  assert.ok(JSON.stringify(entries()).length <= typed.MAX_ALL + 100);
  type("daily", { notes: "y".repeat(typed.MAX_ONE + 1) });
  assert.equal(entries().find(x => x.slot === "d").data.fields.notes, big);
});

test("a blocked or full store never gets in the way of typing or of Log out", () => {
  const real = globalThis.localStorage;
  const no = () => { throw new Error("SecurityError"); };
  try {
    globalThis.localStorage = { getItem: no, setItem: no, removeItem: no, key: no, get length() { return no(); } };
    signIn(); draw();
    type("daily", { notes: "Framed" });
    assert.equal(forms.formDraft.daily.notes, "Framed");
    assert.deepEqual(typed.typedLabels(), ["a job record"], "still said before it is cleared");
    typed.forgetTyped();
    globalThis.localStorage = { ...real, getItem: () => null, removeItem() {}, key: () => null, length: 0, setItem: no };
    signIn(); draw(); type("daily", { notes: "Framed" });
  } finally { globalThis.localStorage = real; }
});

test("Log out clears this person's, in every company, and leaves what another person was signed out of", () => {
  signIn("u2"); draw(); type("daily", { notes: "Bo's" });
  signIn("u1", "co-b", [job("j1", "Oak Street")]); draw(); type("daily", { notes: "Ann's, elsewhere" });
  signIn(); draw(); type("daily", { notes: "Ann's" });
  assert.deepEqual(typed.typedLabels(), ["a job record for Oak Street"]);
  typed.forgetTyped();
  type("daily", { notes: "typed after" });
  page.clearSession();
  assert.deepEqual(entries().map(e => e.user), ["u2"]);
  assert.equal(logoutQuestion(["a job record for Oak Street", "a new job, Elm"]), "You have typed work that isn't saved: a job record for Oak Street and a new job, Elm. Logging out clears it from this device.");
  assert.equal(logoutQuestion(["a new job"]), "You have typed work that isn't saved: a new job. Logging out clears it from this device.");
});

test("the company emptied or deleted: everyone's typed work for it goes from the device", () => {
  signIn("u2"); draw(); type("daily", { notes: "Bo's" });
  signIn("u2", "co-b", [job("j1", "Oak Street")]); draw(); type("daily", { notes: "Bo's, elsewhere" });
  signIn(); draw(); type("daily", { notes: "Ann's" });
  typed.forgetCompanyTyped();
  assert.deepEqual(entries().map(e => e.company), ["co-b"]);
});

test("two tabs: the newest typing is kept, and a tab where nothing was typed since doesn't put its own back or take the other's away", () => {
  signIn(); draw();
  type("daily", { notes: "First tab" });
  const [key, e] = Object.entries(all())[0];
  localStorage.setItem(key, JSON.stringify({ ...e, by: "other.1", at: e.at + 5, data: { ...e.data, fields: { notes: "Second tab" } } }));
  typed.saveTyped();   // leaving the first tab
  assert.equal(all()[key].data.fields.notes, "Second tab");
  assert.equal(forms.formDraft.daily.notes, "First tab", "what is on the screen isn't touched");
  forms.clearForm("daily");   // the first tab saves
  assert.equal(all()[key].data.fields.notes, "Second tab");
});

test("a save whose answer was lost keeps its one-time id through a reload, and a save that finishes later clears what was kept", async () => {
  signIn(); draw();
  type("daily", { notes: "Framed" });
  const body = { notes: "Framed" }, path = "/api/jobs/j1/daily-record";
  const seen = [];
  dom.answers = [(p, init) => { if (p === path) { seen.push(init.headers[sends.SEND_HEADER]); return "offline"; } return undefined; }];
  await core.post(path, body, { formKey: "daily" });
  assert.ok(entries()[0].tried > 1);
  signIn(); assert.equal(sends.sendsOf("daily").length, 0);
  const html = draw();
  assert.match(html, /The last save had no answer, so it may be saved already\. Save again: it won't be recorded twice\./);
  dom.answers = [(p, init) => { if (p === path) { seen.push(init.headers[sends.SEND_HEADER]); return { status: 409, body: { error: "No.", fields: {} } }; } return undefined; }];
  await core.post(path, body, { formKey: "daily" });
  assert.equal(seen[0], seen[1]);
  assert.equal(entries()[0].tried, 0, "refused: known not to be saved");
  // More than 14 days later, or with a clock set back, only looking can tell.
  assert.deepEqual([1, 13, 15, -1].map(d => typed.lostState({ tried: Date.now() - d * day })), ["again", "again", "look", "look"]);
  // The answer comes after the person has moved on.
  dom.answers = [async (p) => { if (p !== path) return undefined; core.nav("payapps"); return { status: 200, body: company([job("j1", "Oak Street", LINES)]) }; }];
  await core.post(path, body, { formKey: "daily" });
  assert.deepEqual(entries(), []);
});

test("another job's record waits under its own name, and never lands on the job opened", () => {
  signIn(); draw();
  type("daily", { notes: "Oak words" });
  onJob("j2"); core.nav("daily");
  let html = draw();
  assert.match(html, /You have a job record for Oak Street that isn't saved, typed today at/);
  assert.equal(forms.formDraft.daily, undefined);
  type("daily", { notes: "Birch words" });
  core.nav("payapps"); core.nav("daily"); draw();
  assert.equal(forms.formDraft.daily.notes, "Birch words");
  const oak = entries().find(e => e.data.job === "j1");
  reg.actions["typed-open"]({ dataset: { form: "daily", slot: oak.slot } });
  assert.deepEqual([forms.formDraft.daily.notes, daily.on], ["Oak words", "j1"]);
  assert.equal(entries().length, 2);
  // Saved: the other one is said to be waiting, not put in the empty form.
  forms.clearForm("daily"); resetDaily(); html = draw();
  assert.match(html, /You have a job record for Birch porch that isn't saved/);
  assert.equal(forms.formDraft.daily, undefined);
});

// ---------- against what changed since ----------

const kept = (more = {}) => ({ job: "j1", jobName: "Oak Street", today: "2026-12-24", fields: { notes: "Framed", qty_l1: "12", qty_l2: "60" }, marks: {}, loose: [],
  base: { lines: { l1: { what: "Rough-in wiring", unit: "ea", lump: false, done: 0 }, l2: { what: "Bathroom tile", unit: "LS", lump: true, done: 400 } }, cos: { c1: "CO 3" }, crew: { u5: "Ben" } }, ...more });

test("a job record goes back on the same lines; one taken off since is left to read, and one that moved on says so and is marked Check", () => {
  let r = dayAgainst(kept(), job("j1", "Oak Street", LINES), { today: "2026-12-24" });
  assert.deepEqual([r.notes, r.loose, r.fields.qty_l1, r.fields.date], [[], [], "12", "2026-12-24"]);
  r = dayAgainst(kept(), job("j1", "Oak Street", [line("l9", "Rough-in wiring"), { ...LINES[1], done_milli: 750 }]), { today: "2026-12-24" });
  assert.equal(r.fields.qty_l1, undefined);
  assert.equal(r.fields.qty_l9, undefined, "the same words on another line isn't the same line");
  assert.deepEqual(r.loose, ["Rough-in wiring: 12 ea"]);
  assert.match(r.notes.join(" "), /Bathroom tile is at 75% now\. It was at 40% when you typed 60% done to date\./);
  assert.match(r.notes.join(" "), /The schedule of values changed since you typed this: one quantity has no line now\./);
  assert.deepEqual([r.marks.qty_l2.check, r.marks.qty_l2.why], [true, "75% is recorded now"]);
  // A line that turned into a lump sum: 12 ea isn't 12%.
  r = dayAgainst(kept(), job("j1", "Oak Street", [{ ...LINES[0], unit: "LS", lump_sum: true }, LINES[1]]), { today: "2026-12-24" });
  assert.deepEqual(r.loose, ["Rough-in wiring: 12 ea"]);
});

test("a job finished since, a change order withdrawn, someone off the team and another day are each said", () => {
  let r = dayAgainst(kept(), { ...job("j1", "Oak Street", LINES), closed: true }, { today: "2026-12-26" });
  assert.match(r.notes.join(" "), /Oak Street was finished since you typed this\. Pick the job it is for now\./);
  assert.match(r.notes.join(" "), /The date is Dec 24, 2026\. Change it if/);
  assert.deepEqual(r.loose, ["Rough-in wiring: 12 ea", "Bathroom tile: 60% done to date"]);
  assert.equal(r.fields.notes, "Framed");
  r = dayAgainst(kept({ fields: { co_0: "c1", co_desc_0: "Moved the vanity", ts_pick_0: "u5", ts_hours_0: "8" } }), job("j1", "Oak Street", LINES, { change_orders: [{ id: "c1", number: 3, status: "withdrawn" }] }), { today: "2026-12-24", users: [{ id: "u1" }] });
  assert.deepEqual([r.fields.co_0, r.fields.co_desc_0, r.fields.ts_pick_0, r.fields.ts_name_0], [undefined, "Moved the vanity", "__other", "Ben"]);
  assert.match(r.notes.join(" "), /CO 3 can't be picked any more.*Ben isn't on your team any more/);
});

const sl = (id, description, quantity, rate, unit = "ea") => ({ id, item: "", description, quantity, unit, rate });
const base = { lines: [sl("a", "Wire", "100", "50.00"), sl("b", "Panel", "1", "1000.00", "LS"), sl("c", "Trim", "5", "20.00")], op_pct: "10" };

test("a schedule: the same back, the saved one done with, and a changed one never written over", () => {
  const mine = { lines: [sl("a", "Wire", "120", "50.00"), base.lines[1], sl("c", "Trim", "8", "20.00"), sl("", "Fixtures", "2", "75")], op_pct: "10", base };
  assert.equal(scheduleAgainst(mine, base).status, "same");
  // The save whose answer was lost: its new line has an id now, and figures are written the server's way.
  assert.equal(scheduleAgainst(mine, { lines: [sl("a", "Wire", "120", "50.00"), base.lines[1], base.lines[2] && sl("c", "Trim", "8", "20.00"), sl("d", "Fixtures", "2", "75.00")], op_pct: "10" }).status, "saved");
  // Someone changed Wire, took Trim off, and added Permits.
  const r = scheduleAgainst(mine, { lines: [sl("a", "Wire", "90", "50.00"), base.lines[1], sl("e", "Permits", "1", "300.00", "LS")], op_pct: "12" });
  assert.equal(r.status, "changed");
  assert.deepEqual(r.lines.map(l => [l.description, l.quantity]), [["Wire", "90"], ["Panel", "1"], ["Permits", "1"], ["Fixtures", "2"]]);
  assert.equal(r.op_pct, "12");
  assert.deepEqual(r.loose, linesText([sl("a", "Wire", "120", "50.00"), sl("c", "Trim", "8", "20.00")]));
  assert.match(r.notes.join(" "), /one line was changed, one was added, one was removed\. It shows the newer figures, and yours for the same lines are below/);
});

test("lines the server numbered again aren't somebody's change", () => {
  const num = (l, item) => ({ ...l, item });
  const was = { lines: base.lines.map((l, i) => num(l, String(i + 1))), op_pct: "" };
  const r = scheduleAgainst({ lines: [was.lines[0], was.lines[1], { ...was.lines[2], quantity: "8" }], op_pct: "", base: was }, { lines: [num(base.lines[0], "1"), num(base.lines[2], "2")], op_pct: "" });
  assert.deepEqual([r.lines.map(l => [l.item, l.quantity]), r.loose], [[["1", "100"], ["2", "8"]], []]);
  assert.match(r.notes[0], /typed this: one was removed\./);
});

test("a schedule that can't be changed any more, or was set up by someone else, leaves what was typed to be copied", () => {
  const typedRows = { lines: [sl("", "Wire", "100", "50")], op_pct: "", base: { lines: [], op_pct: "" } };
  const now = { lines: [sl("a", "Wiring", "1", "5000.00", "LS")], op_pct: "" };
  assert.equal(scheduleAgainst(typedRows, { lines: [], op_pct: "" }).status, "same");
  const r = scheduleAgainst(typedRows, now);
  assert.deepEqual([r.status, r.loose.at(-1)], ["fixed", "\tWire\t100\tea\t50"]);
  assert.match(r.notes[0], /This schedule was set up since you typed yours/);
  assert.equal(scheduleAgainst({ ...typedRows, base: now }, now, false).status, "fixed");
  // What couldn't be placed the first time is still there after another reload.
  assert.equal(scheduleAgainst({ ...now, base: now, loose: ["\tWire\t100\tea\t50"] }, now).status, "same");
  assert.deepEqual(scheduleAgainst({ ...now, base: now, loose: ["\tWire\t100\tea\t50"] }, now).loose, ["\tWire\t100\tea\t50"]);
});

test("when it was typed, in words", () => {
  const now = new Date(2026, 11, 24, 16, 0).getTime();
  assert.equal(typed.typedAt(new Date(2026, 11, 24, 14, 14).getTime(), now), "today at 2:14 pm");
  assert.equal(typed.typedAt(new Date(2026, 11, 23, 23, 59).getTime(), now), "yesterday at 11:59 pm");
  assert.equal(typed.typedAt(new Date(2026, 11, 20, 9, 5).getTime(), now), "Dec 20 at 9:05 am");
});
