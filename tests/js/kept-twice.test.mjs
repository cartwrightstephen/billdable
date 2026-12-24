// Typed work kept on the device, and saves whose answer was lost (review of Dec 24): nothing goes in twice,
// no line says more than the page can know, and a schedule read from a file comes back whole. Two tabs are
// two copies of the page's modules over one localStorage. At the end, a walk in random order.
// node --test tests/js     DURACASH_WALKS=2000 and DURACASH_SEED=7 for more of it.
import { test, after, beforeEach, mock } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { cpSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { installFakeDom } from "./fakedom.mjs";

const DAY = 24 * 60 * 60 * 1000, PATH = "/api/jobs/j1/daily-record";
const dom = installFakeDom();
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
const folder = mkdtempSync(join(tmpdir(), "duracash-tabs-"));
after(() => rmSync(folder, { recursive: true, force: true }));
writeFileSync(join(folder, "package.json"), '{"type":"module"}');

let cur = null;
const tabs = [];
const bare = globalThis.localStorage;
const tellOthers = (key, newValue) => {
  const from = cur;
  for (const t of tabs) if (t !== from) { cur = t; for (const [type, fn] of t.heard) if (type === "storage") fn({ key, newValue }); }
  cur = from;
};
globalThis.localStorage = {
  getItem: (k) => bare.getItem(k), key: (n) => bare.key(n), get length() { return bare.length; },
  setItem: (k, v) => { const was = bare.getItem(k); bare.setItem(k, v); if (was !== String(v)) tellOthers(k, String(v)); },
  removeItem: (k) => { const was = bare.getItem(k); bare.removeItem(k); if (was !== null) tellOthers(k, null); },
};
async function openTab(name) {
  const dir = join(folder, name), heard = [], was = globalThis.window;
  cpSync(fileURLToPath(new URL("../../static/js", import.meta.url)), dir, { recursive: true });
  globalThis.window = { ...was, addEventListener: (type, fn) => heard.push([type, fn]) };
  const m = (f) => import(pathToFileURL(join(dir, f)).href);
  const reg = await m("views/index.js");
  const t = { name, heard, reg, page: await m("state.js"), typed: await m("typed.js"), forms: await m("forms.js"), core: await m("app-core.js"), sov: await m("views/job-sov.js"),
    day: await m("views/daily.js"), sovfile: await m("sovfile.js"), sends: await m("sends.js") };
  globalThis.window = was;
  tabs.push(t);
  return t;
}
const A = await openTab("a"), B = await openTab("b");
const tick = () => new Promise(r => setTimeout(r, 1));

// ---------- the server: once.py, a job record, a new job, and sov.clean_lines ----------

let db, down;   // down: "" answers; "before": never arrives; "after": saved, no answer; "late": arrives when the next one does
const sum = (path, { today, over_ok, ...body }) => createHash("sha256").update(JSON.stringify([path, body])).digest("hex");
const view = () => structuredClone({ company: { name: "Reyes" }, payers: [], inbox: [], email_log: [], email_log_total: 0, totals: {}, files: [], daily_records: db.records,
  jobs: db.jobs.map(j => ({ id: j.id, name: j.name, invoices: [], payments: [], change_orders: [], records: [], money: {}, contract_cents: 0, earlier_payapps: { can_enter: true },
    sov_view: { present: j.lines.length > 0, editable: true, lines: j.lines, totals: {}, op_billed_cents: 0 } })) });
function cleanLines(raw, old) {
  return raw.map((l, n) => {
    const qty = l.quantity === "" ? 1000 : Math.round(Number(l.quantity) * 1000);
    return { id: old.some(o => o.id === l.id) ? l.id : `sov-${++db.made}`, item: String(l.item || "").trim().slice(0, 12) || String(n + 1), description: l.description.trim().slice(0, 200),
      unit: l.unit.trim().slice(0, 12) || (qty === 1000 ? "LS" : "ea"), qty_milli: qty, rate_cents: Math.round(Number(l.rate) * 100), scheduled_cents: Math.round(qty * Number(l.rate) / 10), done_milli: 0, to_date_cents: 0, billed_cents: 0 };
  });
}
function handle(path, body, id) {
  const sent = db.sent.get(id), s = sum(path, body);
  if (sent && Date.now() - sent.at < 15 * DAY) return sent.s === s ? { status: 200, body: { ...view(), repeated: true } } : { status: 409, body: { error: "Your first try was saved.", first_saved: true } };
  if (db.refuse) return { status: 409, body: { error: "No." } };
  if (path.endsWith("/daily-record")) db.records.push({ id: `dr-${++db.made}`, job_id: path.split("/")[3], notes: body.notes });
  else if (path === "/api/jobs") db.jobs.push({ id: `job-${++db.made}`, name: body.name, lines: [] });
  else { const j = db.jobs.find(x => path === `/api/jobs/${x.id}/sov`); j.lines = cleanLines(body.lines, j.lines); }
  db.sent.set(id, { s, at: Date.now() });
  return { status: 200, body: view() };
}
dom.answers = [async (path, init) => {
  if (path.startsWith("/api/state")) return { status: 200, body: view() };
  if (!init || init.method !== "POST" || !path.startsWith("/api/jobs")) return undefined;
  const id = init.headers[A.sends.SEND_HEADER], body = JSON.parse(init.body), how = down;
  down = "";
  if (how === "before") return "offline";
  if (how === "late") { db.late.push([path, body, id]); return "offline"; }
  const got = handle(path, body, id);
  while (db.late.length) handle(...db.late.shift());
  return how === "after" ? "offline" : got;
}];

const inTab = async (t, fn) => { cur = t; const got = await fn(t); await tick(); return got; };
// Opened, or a reload: the page's own memory goes, the device's stays.
const visit = (t, where = "daily", job = null) => inTab(t, () => {
  t.page.clearSession();
  t.day.resetDaily(); t.sends.forgetAllSends();
  t.page.setMe({ id: "u1", company_id: "co-a", role: "owner", name: "Ann" });
  t.core.setState(view());
  t.page.setLocation(where, job);
  localStorage.setItem("duracash-daily-job", "j1");
  t.typed.setArriving(true);
  return draw(t);
});
function draw(t) {
  const { currentView: v } = t.page;
  return v === "job" ? t.sov.sovCardHtml(t.page.state.jobs.find(j => j.id === t.page.currentJobId)) : t.reg.views[v]();
}
const type = (t, form, values) => inTab(t, () => { Object.assign(t.forms.formDraft[form] ||= {}, values); t.typed.saveTyped(); });
const save = (t, form = "daily", how = "") => inTab(t, async () => {
  down = how;
  const d = t.forms.formDraft[form] || {};
  const r = form === "daily" ? await t.core.post(PATH, { notes: d.notes, today: new Date().toISOString().slice(0, 10) }, { formKey: "daily" }) : await t.core.post("/api/jobs", { name: d.name }, { formKey: "newjob", close: "newjob" });
  await tick();
  if (r && r.ok && form === "daily") t.day.resetDaily();
  return r;
});
const said = (html) => String(html).replace(/<[^>]+>/g, " ").replace(/&#39;/g, "'").replace(/\s+/g, " ");
const device = () => Array.from({ length: bare.length }, (_, n) => bare.key(n)).filter(k => k.startsWith("duracash-typed:"));

function start(now = new Date(2026, 11, 24, 15, 0).getTime()) {
  mock.timers.reset();
  mock.timers.enable({ apis: ["Date"], now });
  for (const t of tabs) { cur = t; t.typed.forgetTyped(); t.page.clearSession(); t.day.resetDaily(); }
  for (const k of Array.from({ length: bare.length }, (_, n) => bare.key(n))) bare.removeItem(k);
  db = { jobs: [{ id: "j1", name: "Oak Street", lines: [] }], records: [], sent: new Map(), late: [], made: 0, refuse: false };
  down = "";
}
const later = (ms) => mock.timers.setTime(Date.now() + ms);
beforeEach(() => start());
after(() => mock.timers.reset());

// ---------- a job record ----------

test("overnight, with nothing changed, the save goes as the same one, and the line held true", async () => {
  await visit(A);
  await type(A, "daily", { notes: "Pulled wire" });
  await save(A, "daily", "after");
  later(15 * 60 * 60 * 1000);
  assert.match(said(await visit(A)), /The last save had no answer, so it may be saved already\. Save again: it won't be recorded twice\./);
  const r = await save(A);
  assert.equal(r.data.repeated, true);
  assert.equal(db.records.length, 1);
  assert.equal(device().length, 0);
});

test("a page left open past midnight, then reloaded: the record keeps the day it was typed on", async () => {
  await visit(A);
  await type(A, "daily", { notes: "Pulled wire" });
  later(12 * 60 * 60 * 1000);
  await inTab(A, () => A.typed.saveTyped());   // as the page does when it is closed
  assert.match(said(await visit(A)), /The date is Dec 24, 2026\. Change it if the record is for another day\./);
  later(DAY);
  await type(A, "daily", { notes: "Pulled wire, two rolls" });
  await visit(A);
  assert.equal(A.forms.formDraft.daily.date, "2026-12-24");
});

test("changed after a lost answer: refused, and from then on, after a reload too, it says the first try is in and asks before another", async () => {
  await visit(A);
  await type(A, "daily", { notes: "Pulled wire" });
  await save(A, "daily", "after");
  await visit(A);
  await type(A, "daily", { notes: "Pulled wire, two rolls" });
  assert.equal((await save(A)).status, 409);
  for (const html of [await inTab(A, draw), await visit(A)]) {
    assert.match(said(html), /Your first try was saved\. Check the job's records before you save this again\./);
    assert.doesNotMatch(said(html), /Nothing is saved yet|won't be recorded twice/);
  }
  assert.equal(A.typed.askFirst("daily"), true);
  assert.equal(A.forms.formDraft.daily.notes, "Pulled wire, two rolls");
  assert.equal(db.records.length, 1);
});

test("another job picked after a lost answer is still the same save", async () => {
  await visit(A);
  await type(A, "daily", { notes: "Pulled wire" });
  await save(A, "daily", "after");
  await visit(A);
  const r = await inTab(A, () => A.core.post("/api/jobs/j2/daily-record", { notes: "Pulled wire" }, { formKey: "daily" }));
  assert.equal(r.data.first_saved, true);
});

test("a refusal that comes before the save is tried says nothing of the one before it", async () => {
  await visit(A);
  await type(A, "daily", { notes: "Pulled wire" });
  await save(A, "daily", "after");
  const answers = dom.answers;
  for (const [status, body] of [[403, { error: "Read-only." }], [429, { error: "Too many." }], [409, { error: "Still working.", still_saving: true }]]) {
    dom.answers = [(p) => (p === PATH ? { status, body } : undefined), ...answers];
    await save(A);
    assert.equal(A.typed.liveState("daily"), "again", String(status));
  }
  dom.answers = answers;
  db.sent.clear(); db.refuse = true;
  await save(A);
  assert.equal(A.typed.liveState("daily"), "", "tried and refused: it isn't in");
});

test("two tabs on one record: saved in one, the other says so at once, and its Save is known for a repeat or refused", async () => {
  await visit(A);
  await type(A, "daily", { notes: "Poured footing" });
  assert.match(said(await visit(B)), /Nothing is saved yet/);
  let line = "";
  dom.byId["typed-at-daily"] = { dataset: {}, set innerHTML(v) { line = v; } };
  await save(A);
  delete dom.byId["typed-at-daily"];
  assert.match(said(line), /This was saved in another tab\. Check the job's records before you change it and save again\./);
  assert.equal(B.forms.formDraft.daily.notes, "Poured footing", "its boxes don't change");
  assert.equal(device().length, 0, "nor is it kept again");
  assert.equal((await save(B)).data.repeated, true);
  assert.equal(db.records.length, 1);
  // With a word more, it is kept, says so after a reload, and isn't recorded without asking.
  await visit(A);
  await type(A, "daily", { notes: "Set trusses" });
  await visit(B);
  await save(A);
  await type(B, "daily", { notes: "Set trusses, all" });
  assert.match(said(await visit(B)), /This was saved in another tab/);
  assert.equal((await save(B)).status, 409);
  assert.equal(B.typed.askFirst("daily"), true);
  assert.equal(db.records.length, 2);
});

test("cleared in another tab is not saved in another tab", async () => {
  await visit(A);
  await type(A, "daily", { notes: "Poured footing" });
  await visit(B);
  await inTab(A, () => A.typed.specOf("daily").startOver());
  assert.match(said(await inTab(B, draw)), /Nothing is saved yet/);
});

test("both tabs typed on from the same words: both are kept", async () => {
  await visit(A);
  await type(A, "daily", { notes: "Poured footing" });
  await visit(B);
  await type(B, "daily", { notes: "Poured footing in B" });
  later(1000);
  await type(A, "daily", { notes: "Poured footing in A" });
  assert.equal(device().length, 2);
  const html = await visit(A);
  assert.equal(A.forms.formDraft.daily.notes, "Poured footing in A");
  assert.match(said(html), /You have a job record for Oak Street that isn't saved/);
});

test("a new job typed in two tabs: the tab whose words were written over says so, until it is kept again", async () => {
  await visit(A, "jobs"); await visit(B, "jobs");
  for (const t of tabs) await inTab(t, () => { t.page.formOpen.newjob = true; draw(t); });
  await type(A, "newjob", { name: "Tab one" });
  await type(B, "newjob", { name: "Tab two" });
  const over = /This is being typed in another tab too, and this device keeps only that one now\./;
  assert.match(said(await inTab(A, draw)), over);
  assert.doesNotMatch(said(await inTab(B, draw)), over);
  await type(A, "newjob", { name: "Tab one again" });
  assert.doesNotMatch(said(await inTab(A, draw)), over);
  assert.match(said(await inTab(B, draw)), over);
});

test("logged out and in again in one tab: the other tab keeps what is typed; someone else signing in changes nothing", async () => {
  await visit(A); await visit(B);
  await inTab(A, () => { A.typed.forgetTyped(); A.page.clearSession(); });
  await type(B, "daily", { notes: "After the log out" });
  assert.equal(device().length, 0);
  await inTab(A, () => { A.page.setMe({ id: "u2", company_id: "co-a", role: "member" }); A.typed.setArriving(true); });
  await type(B, "daily", { notes: "After the log out, still" });
  assert.equal(device().length, 0);
  await inTab(A, () => A.page.clearSession());
  await visit(A);
  assert.equal(device().length, 1, "what was typed meanwhile too");
  await type(B, "daily", { notes: "A long day of typing" });
  await visit(B);
  assert.equal(B.forms.formDraft.daily.notes, "A long day of typing");
});

// ---------- files already uploaded ----------

test("an uploaded payroll, waiver or contract comes back as its own kind, without its name, its words or its file's name", async () => {
  for (const kind of ["payroll", "waiver", "contract"]) {
    start();
    await visit(A);
    await inTab(A, () => {
      A.day.daily.open.add("other");
      A.day.daily.uploaded.push({ key: "other_0", name: "Payroll Ben Ortiz 41 per hour.pdf", record_id: "rec-1", kind });
      A.sends.sendOf(`/api/import/file?job=j1&kind=${kind}`, { form: "daily", what: A.sends.fileKey({ name: "Payroll second.pdf", size: 9, lastModified: 5 }) });
    });
    await type(A, "daily", { other_kind_0: kind, other_label_0: "Week 9", other_note_0: "Ben 41" });
    assert.doesNotMatch(device().map(k => bare.getItem(k)).join(), /Ortiz|Payroll second|Week 9|Ben 41/);
    const html = said(await visit(A));
    assert.equal(A.forms.formDraft.daily.other_kind_0, kind);
    assert.match(html, /Only the file already uploaded is saved\./);
    assert.match(html, /A file you added may be in the job's records already/);
    assert.doesNotMatch(html, /Nothing is saved yet/);
    assert.equal(A.day.daily.uploaded[0].record_id, "rec-1");
  }
});

// ---------- odd things on the device ----------

test("an entry with a wrong type, or of another version, is dropped, that is said, and the page is drawn", async () => {
  const odd = [["words", { picks: 5 }], ["words", { said: "x" }], ["checked", 7], ["open", {}], ["fields", 3], ["marks", { notes: 4 }], ["uploaded", "x"], ["uploaded", [{}]], ["base", { lines: { l1: 5 } }], ["loose", [5]], ["files", [{}]], ["jobName", {}], ["today", 5]];
  const breaks = [...odd.map(([k, v]) => (e) => { e.data[k] = v; }), (e) => { e.v = 3; }, (e) => { e.data = 5; }, (e) => { e.sends = 5; }, (e) => { e.label = {}; }, (e) => { e.user = "u2"; }];
  for (const [n, spoil] of breaks.entries()) {
    start();
    await visit(A);
    await type(A, "daily", { notes: "Framed" });
    const [key] = device(), e = JSON.parse(bare.getItem(key));
    spoil(e);
    bare.setItem(key, JSON.stringify(e));
    const html = said(await visit(A));
    assert.match(html, /What you typed here before couldn't be brought back on this device\./, `${n}: ${spoil}`);
    assert.match(html, /Save job record/);
    assert.equal(device().length, 0);
    await type(A, "daily", { notes: "Again" });
    await visit(A);
    assert.equal(A.forms.formDraft.daily.notes, "Again");
  }
});

test("a new job and a schedule of an odd shape are dropped the same way", async () => {
  for (const spoil of [(d) => { d.fields = 5; }, (d) => { d.keptName = {}; }, (d) => { d.contract = 5; }]) {
    start();
    await visit(A, "jobs");
    await inTab(A, () => { A.page.formOpen.newjob = true; draw(A); });
    await type(A, "newjob", { name: "Elm" });
    const [key] = device(), e = JSON.parse(bare.getItem(key));
    spoil(e.data); bare.setItem(key, JSON.stringify(e));
    assert.match(said(await visit(A, "jobs")), /couldn't be brought back/);
  }
  for (const spoil of [(d) => { d.lines = 5; }, (d) => { d.lines[0].rate = 5; }, (d) => { d.base = 5; }, (d) => { d.kept = [5]; }, (d) => { d.warnings = 5; }, (d) => { d.op_pct = {}; }, (d) => { d.reads = {}; }]) {
    start();
    await sovOpen(A); await addLine(A, "Paint", "1000");
    const [key] = device(), e = JSON.parse(bare.getItem(key));
    spoil(e.data); bare.setItem(key, JSON.stringify(e));
    assert.match(said(await visit(A, "job", "j1")), /couldn't be brought back/, String(spoil));
    assert.equal(device().length, 0);
  }
});

test("too long to keep: the last good copy stays with what is known of its save, and says it isn't all", async () => {
  await visit(A);
  await type(A, "daily", { notes: "Framed" });
  await type(A, "daily", { notes: "x".repeat(A.typed.MAX_ONE + 1) });
  await save(A, "daily", "after");
  const html = said(await visit(A));
  assert.match(html, /The end of what you typed was too long to keep/);
  assert.match(html, /may be saved already/);
  assert.equal((await save(A)).data.first_saved, true);
});

// ---------- the schedule of values ----------

const edit = (t, fn) => inTab(t, () => { fn(t.sov.sovDraft); t.typed.saveTyped(); });
async function sovOpen(t) { await visit(t, "job", "j1"); return inTab(t, () => { if (!t.sov.sovDraft) t.reg.actions["sov-start"]({ dataset: {} }, "j1"); return draw(t); }); }
const addLine = (t, description, rate, more = {}) => edit(t, (d) => {
  const blank = d.lines.find(l => !l.description && !l.rate);
  const l = { id: "", item: "", description, quantity: "1", unit: "", rate, ...more };
  if (blank) Object.assign(blank, l); else d.lines.push(l);
});
const sovSave = (t, how = "") => inTab(t, async () => { down = how; await t.reg.actions["sov-save"]({ dataset: {} }, "j1"); await tick(); });
const names = () => db.jobs[0].lines.map(l => l.description);
const shown = (t) => t.sov.sovDraft.lines.filter(l => l.description).map(l => l.description);

test("a first schedule with blank item boxes and units, its answer lost: it is in, and nothing says otherwise", async () => {
  await sovOpen(A);
  await addLine(A, "Framing", "4000");
  await addLine(A, "Trim", "20", { quantity: "100" });
  await addLine(A, `${"Long ".repeat(50)}end`, "5", { item: "a very long item number" });
  await sovSave(A, "after");
  const html = said(await visit(A, "job", "j1"));
  assert.doesNotMatch(html, /weren't saved|set up|isn't saved|Nothing is saved/);
  assert.equal(device().length, 0);
  assert.equal(names().length, 3);
});

test("a line added with a blank item box, its answer lost: there once after a reload, and once after another save", async () => {
  await sovOpen(A);
  await addLine(A, "Framing", "4000"); await addLine(A, "Trim", "2000");
  await sovSave(A);
  await sovOpen(A);
  await addLine(A, "Paint", "1000");
  await sovSave(A, "after");
  assert.doesNotMatch(said(await visit(A, "job", "j1")), /Pick up|saved yet/);
  // The same, and someone else changed another line meanwhile.
  await sovOpen(A);
  await addLine(A, "Tile", "10"); await addLine(A, "Tile", "10");
  await sovSave(A, "after");
  db.jobs[0].lines[0].rate_cents = 999;
  db.jobs[0].lines.push({ ...db.jobs[0].lines[0], id: "x", item: "9", description: "Permits" });
  const html = said(await visit(A, "job", "j1"));
  assert.deepEqual(shown(A), ["Framing", "Trim", "Paint", "Tile", "Tile", "Permits"]);
  assert.match(html, /2 lines you typed are in the schedule already\. They aren't added again\./);
  assert.match(html, /one line was changed, one was added\./);
  await sovSave(A);
  assert.deepEqual(names(), ["Framing", "Trim", "Paint", "Tile", "Tile", "Permits"]);
});

test("two lines alike, one of them in the schedule since: the other is still added", async () => {
  await sovOpen(A);
  await addLine(A, "Framing", "4000"); await sovSave(A);
  await sovOpen(A);
  await addLine(A, "Tile", "10"); await addLine(A, "Tile", "10");
  db.jobs[0].lines.push({ ...db.jobs[0].lines[0], id: "x", item: "2", description: "Tile", rate_cents: 1000 });
  await visit(A, "job", "j1");
  assert.deepEqual(shown(A), ["Framing", "Tile", "Tile"]);
});

const G703 = { lines: [["Mobilization", "30000.00", 1500000, 900000], ["Rough-in", "60000.00", 1200000, 1200000]].map(([description, rate, to_date_cents, previous_cents], n) => ({ item: String(n + 1), description, quantity: "1", unit: "LS", rate, billed: { to_date_cents, previous_cents } })),
  billed: { to_date_cents: 2700000, previous_cents: 2100000, stored_cents: 0, retainage_cents: 270000 }, columns: [], notes: ["One row had no price."], check: { status: "differs", message: "The lines add up to $5.00 less than its total." },
  used: "Scheduled value from “SCHEDULED VALUE” (column C). Billed to date from “TOTAL COMPLETED” (column G)." };
const readFile = (t, name, data = G703, more = {}) => edit(t, (d) => t.sovfile.takeRead(d, structuredClone(data), { file: {}, name, ...more }));

test("a long file's warnings all come back after a reload, and whether it agreed with its total", async () => {
  await sovOpen(A);
  const warnings = Array.from({ length: 60 }, (_, n) => `Row ${n + 2} was read as a lump sum.`);
  await readFile(A, "Long.csv", { ...G703, warnings, check: { status: "match", message: "That agrees with the sheet's total of $90,000.00." } });
  const html = said(await visit(A, "job", "j1"));
  assert.deepEqual(A.sov.sovDraft.warnings, warnings);
  assert.match(html, /Row 61 was read as a lump sum\./);
  assert.match(html, /When Long\.csv was read: [^]*That agrees with the sheet's total of \$90,000\.00\./);
});

test("a schedule read from a file comes back whole: where each line came from, the reads, their count, the billed work, and fields yet to come", async () => {
  await sovOpen(A);
  await readFile(A, "G703 no 3.csv");
  await edit(A, (d) => { d.some_new_field = { a: [1, "b"] }; d.lines[0].some_line_field = "x"; d.password = "never"; d.photo = new Blob(["x"]); });
  assert.doesNotMatch(bare.getItem(device()[0]), /never|photo/);
  const html = said(await visit(A, "job", "j1")), d = A.sov.sovDraft;
  assert.deepEqual(d.lines.map(l => [l.from, l.billed.to_date_cents]), [[1, 1500000], [1, 1200000]]);
  assert.deepEqual([d.reads, d.kept.length, d.some_new_field, d.lines[0].some_line_field], [1, 1, { a: [1, "b"] }, "x"]);
  assert.deepEqual(A.sovfile.readBefore(d, "G703 no 3.csv"), { ids: [1], lines: 2 }, "the same file again is asked about");
  assert.match(html, /The lines read from G703 no 3\.csv are here/);
  assert.match(html, /When G703 no 3\.csv was read: Scheduled value from “SCHEDULED VALUE” \(column C\)\. Billed to date from “TOTAL COMPLETED” \(column G\)\. The lines add up to \$5\.00 less than its total\. One row had no price\./);
  assert.match(html, /\$27,000\.00 already billed\. Once the schedule is saved, you can carry it/);
  await readFile(A, "Another.csv", { ...G703, billed: null, lines: [{ item: "3", description: "Trim", quantity: "1", unit: "LS", rate: "5" }] });
  assert.equal(d.lines.at(-1).from, 2, "the next read has a number of its own");
  await edit(A, (x) => { x.lines.pop(); });
  await sovSave(A);
  assert.match(said(await inTab(A, draw)), /Work billed before Duracash.*Carry the total to date, \$27,000\.00/);
  // The offer is made once, so a reload doesn't lose it; taken up and not saved, it is made again.
  assert.match(said(await visit(A, "job", "j1")), /Carry the total to date/);
  await inTab(A, () => A.reg.actions["sov-carry"]({ dataset: { which: "to_date" } }));
  assert.doesNotMatch(said(await inTab(A, draw)), /Carry the total to date/);
  assert.match(said(await visit(A, "job", "j1")), /Carry the total to date/);
  await inTab(A, () => A.reg.actions["sov-offer-close"]());
  assert.doesNotMatch(said(await visit(A, "job", "j1")), /Carry the total to date/);
});

test("the save of a read schedule had no answer: it is in after a reload, and its billed work is still offered", async () => {
  await sovOpen(A);
  await readFile(A, "G703 no 3.csv");
  await sovSave(A, "after");
  assert.match(said(await visit(A, "job", "j1")), /Carry the total to date, \$27,000\.00/);
  assert.deepEqual(names(), ["Mobilization", "Rough-in"]);
});

test("why its billed work can't be carried comes back too, before the save and after it", async () => {
  for (const [billed, why] of [[{ problem: "No column says plainly how much." }, /by hand under Earlier pay apps\. No column says plainly how much\./], [{ ...G703.billed, previous_cents: 0, previous_problem: "Stored last time isn't shown." }, /Only the total to date can be carried\. Stored last time isn't shown\./]]) {
    start();
    await sovOpen(A);
    await readFile(A, "G703 no 3.csv", { ...G703, billed });
    const html = said(await visit(A, "job", "j1"));
    if (billed.problem) assert.match(html, why);
    await sovSave(A);
    assert.match(said(await visit(A, "job", "j1")), why);
  }
});

test("a read that no longer fits its lines says so instead of offering a part", async () => {
  await sovOpen(A);
  await readFile(A, "G703 no 3.csv");
  await edit(A, (d) => { d.lines.splice(0, 1); });
  await visit(A, "job", "j1");
  await sovSave(A);
  assert.match(said(await visit(A, "job", "j1")), /by hand under Earlier pay apps\. The lines were changed after the sheet was read/);
});

// ---------- any order ----------

// The person does what the page tells them: on "check first" they look, and take out what is there.
// Whole words only: a tab's random name or a save's id can hold a "w3" too.
const wordsIn = (text) => text.replace(/\\[nt]/g, " ").match(/\bw\d+\b/g) || [];
async function walk(seed) {
  let s = seed;
  const rnd = (n) => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return Math.floor((s / 4294967296) * n); };
  start();
  const log = [], cleared = new Set();
  let word = 0;
  const onServer = () => [...db.records.flatMap(r => r.notes.split(" ")), ...db.jobs.slice(1).map(j => j.name), ...names()].filter(w => /^w\d+$/.test(w));
  const why = () => `seed ${seed}: ${log.join(", ")}`;
  const once = () => { const all = onServer(); assert.equal(new Set(all).size, all.length, `twice: ${all} — ${why()}`); };
  const text = (t) => String((t.forms.formDraft.daily || {}).notes || "");
  const nowhere = () => {
    const kept = device().map(k => bare.getItem(k)).join(" "), here = tabs.map(t => `${text(t)} ${JSON.stringify(t.sov.sovDraft || "")}`).join(" ");
    const places = new Set(wordsIn(`${kept} ${here} ${onServer().join(" ")}`));
    for (let n = 1; n <= word; n++) if (!cleared.has(`w${n}`)) assert.ok(places.has(`w${n}`), `w${n} went without a word — ${why()}`);
  };
  const honest = (t, html) => {
    if (!/Nothing is saved yet|isn't saved yet/.test(html) || t.page.currentView !== "daily") return;
    const there = new Set(onServer());
    assert.ok(!text(t).split(" ").some(w => there.has(w)), `says nothing is saved, and it is: ${text(t)} — ${why()}`);
  };
  const look = async (t) => {
    const there = new Set(onServer()), missing = text(t).split(" ").filter(w => w && !there.has(w));
    if (missing.length === text(t).split(" ").filter(Boolean).length) { await inTab(t, () => t.typed.agreeAgain("daily")); await save(t); return; }   // none of it is there: Save this as well
    await inTab(t, () => { t.typed.specOf("daily").startOver(); draw(t); });
    // Typed again on a new record, but not what the other tab still has. The same record open there: that tab is done with too.
    const other = t === A ? B : A;
    if (missing.length && other.typed.liveRid("daily") && other.page.currentView === "daily" && text(other).split(" ").every(w => there.has(w) || missing.includes(w))) await inTab(other, () => { other.typed.specOf("daily").startOver(); draw(other); });
    // Nor what another record waiting on this device has: the page shows it, and typing it by hand again is the person's own doing.
    const waiting = new Set(wordsIn(device().map(k => bare.getItem(k)).join(" ") + text(other)));
    const again = missing.filter(w => !waiting.has(w));
    if (again.length) await type(t, "daily", { notes: again.join(" ") });
  };
  const lost = () => ["", "", "before", "after", "after", "late"][rnd(6)];
  await visit(A); await visit(B);
  for (let n = 0; n < 24; n++) {
    const t = tabs[rnd(2)], other = db.jobs[0].lines, what = rnd(12);
    const onDay = t.page.currentView === "daily", open = t === A && !!A.sov.sovDraft && A.page.currentView === "job";
    if (what <= 2) { if (!onDay) continue; const w = `w${++word}`; log.push(`${t.name} types ${w}`); await type(t, "daily", { notes: `${text(t)} ${w}`.trim() }); }
    else if (what <= 4) {
      if (!onDay || !text(t)) continue;
      if (t.typed.askFirst("daily")) { log.push(`${t.name} looks`); await look(t); }
      else { const how = lost(); log.push(`${t.name} saves ${how}`); db.refuse = rnd(8) === 0; await save(t, "daily", how); db.refuse = false; }
    }
    else if (what === 5) { log.push(`${t.name} reloads`); await visit(t, t.page.currentView, t.page.currentJobId); }
    else if (what === 6) { const ms = [60_000, 15 * 60 * 60 * 1000, 2 * DAY, -60 * 60 * 1000][rnd(4)]; log.push(`clock ${ms / 60000} min`); if (Date.now() + ms < new Date(2027, 0, 5).getTime()) later(ms); }
    else if (what === 7) { log.push(`${t.name} leaves and comes back`); await inTab(t, () => { t.core.nav("payapps"); t.core.nav("daily"); }); }
    else if (what === 8) { log.push("a to the schedule"); await visit(A, "job", "j1"); if (!A.sov.sovDraft) await inTab(A, () => A.reg.actions["sov-start"]({ dataset: {} }, "j1")); }
    else if (what === 9) { if (!open) continue; const w = `w${++word}`; log.push(`line ${w}`); await addLine(A, w, String(10 + rnd(90)), { quantity: ["", "1", "3"][rnd(3)] }); }
    else if (what === 10) { if (!open) continue; const how = ["", "before", "after"][rnd(3)]; log.push(`schedule saved ${how}`); await visitIfChanged();
      // Shown beside the editor to be copied: saving the schedule is being done with it.
      for (const w of wordsIn(((A.typed.pickedUp("sov") || {}).loose || []).join(" "))) if (!shown(A).includes(w)) cleared.add(w);
      await sovSave(A, how); }
    else if (rnd(2)) { log.push("someone adds a line"); other.push({ id: `sov-${++db.made}`, item: String(other.length + 1), description: `theirs ${db.made}`, unit: "LS", qty_milli: 1000, rate_cents: 100, scheduled_cents: 100, done_milli: 0 }); }
    else if (other.length) { const l = other[rnd(other.length)]; log.push(`someone changes ${l.description}`); l.rate_cents += 1; }
    once(); nowhere();
    for (const x of tabs) honest(x, said(await inTab(x, draw)));
  }
  // The end of the day: each tab saves what it has, with a signal.
  for (const t of tabs) {
    await visit(t);
    for (let n = 0; n < 6 && text(t); n++) { if (t.typed.askFirst("daily")) await look(t); else { await save(t); await inTab(t, draw); } }
    assert.equal(text(t), "", why());
    once(); nowhere();
  }
  // The page is up to date before a schedule is saved: that one tab's schedule replaces another's is the server's rule, not this one's.
  async function visitIfChanged() { await visit(A, "job", "j1"); if (!A.sov.sovDraft) await inTab(A, () => A.reg.actions["sov-start"]({ dataset: {} }, "j1")); }
}

test("typing, saves that lose their answer, reloads, the clock, a second tab and changes by others, in any order: nothing twice, nothing gone, nothing untrue", async () => {
  const first = Number(process.env.DURACASH_SEED) || 1, many = Number(process.env.DURACASH_WALKS) || 150;
  for (let seed = first; seed < first + many; seed++) await walk(seed);
});
