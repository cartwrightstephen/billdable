// A client's G703 or Excel schedule in the schedule editor: what was read is said, a question is
// asked instead of a guess, one read at a time, and the billed figures are only offered.
// node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom, stubEl } from "./fakedom.mjs";

const dom = installFakeDom();
globalThis.requestAnimationFrame ||= (fn) => fn();
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
await import("../../static/js/views/index.js");
const sovView = await import("../../static/js/views/job-sov.js");
const { takeRead, sheetHtml, columnsParam, offerFrom, offerHtml, carryFrom } = await import("../../static/js/sovfile.js");

const line = (description, rate, to_date = 0, previous = 0) => ({ item: "", description, quantity: "1", unit: "LS", rate, billed: { to_date_cents: to_date, previous_cents: previous } });
const read = (over = {}) => ({ lines: [line("Demo", "1000.00", 50000, 20000), line("Tile", "500.00")], warnings: [], notes: [], op_pct: "", header: true,
  check: { status: "match", read: "2 lines, $1,500.00", message: "That agrees with the sheet's total of $1,500.00.", sheet_cents: 150000 },
  columns: [{ n: 0, letter: "A", heading: "Work", samples: ["Demo"], field: "description" }, { n: 2, letter: "C", heading: "Value", samples: ["1,000"], field: "amount" }],
  used: "Amount from Value, column C. Description from Work, column A.", total_cents: 150000, billed: { to_date_cents: 50000, previous_cents: 20000, stored_cents: 0, retainage_cents: 5000 }, ...over });
const draft = () => ({ jobId: "j1", lines: [{ id: "", description: "", quantity: "", unit: "", rate: "" }], op_pct: "", warnings: [] });
const job = (over = {}) => ({ id: "j1", invoices: [], payments: [], change_orders: [], records: [], earlier_payapps: { count: 0, can_enter: true },
  sov_view: { present: true, editable: true, op_bp: 0, lines: [{ id: "l1", description: "Demo", scheduled_cents: 100000 }, { id: "l2", description: "Tile", scheduled_cents: 50000 }] }, ...over });

test("a read says what was read and whether it agrees; reading the same file again replaces its lines", () => {
  const d = draft();
  const file = { file: {}, name: "g703 <b>.xlsx" };
  takeRead(d, read(), file);
  assert.deepEqual(d.lines.map(l => l.description), ["Demo", "Tile"]);
  const html = sheetHtml(d);
  assert.match(html, /Read 2 lines, \$1,500\.00/);
  assert.match(html, /agrees with the sheet/);
  assert.match(html, /g703 &lt;b&gt;\.xlsx/);
  assert.match(html, /g703 &lt;b&gt;\.xlsx: \$500\.00 already billed/);
  takeRead(d, read({ lines: [line("Paint", "9.00")], billed: null }), file);
  assert.deepEqual(d.lines.map(l => l.description), ["Paint"]);
  takeRead(d, read(), { text: "x" });
  assert.deepEqual(d.lines.map(l => l.description), ["Paint", "Demo", "Tile"]);
  assert.match(sheetHtml(d), /added below the 1 line already here/);
});

test("a question leaves no lines from a wrong reading, and the sheet's words are escaped", () => {
  const d = draft();
  const src = { text: "x" };
  takeRead(d, read(), src);
  takeRead(d, { lines: [], warnings: [], ask: "Two columns could be it.", columns: [{ n: 0, letter: "A", heading: "<img src=x>", samples: ["<script>"], field: "" }] }, src);
  assert.equal(d.lines.length, 0);
  const html = sheetHtml(d);
  assert.match(html, /No lines were read/);
  assert.match(html, /data-sov-col="0"/);
  assert.doesNotMatch(html, /<img|<script/);
  takeRead(d, { lines: [], pick_sheet: "Which sheet?", sheets: ["Sep <i>", "Oct"], likely: [0, 1] }, src);
  assert.match(sheetHtml(d), /data-action="sov-sheet" data-n="1"[^>]*>Oct/);
  assert.doesNotMatch(sheetHtml(d), /<i>/);
});

test("every read says which columns it used, with the way to change them beside it, and the difference to the contract", () => {
  const d = draft();
  takeRead(d, read({ used: "Amount from <b>, column C." }), { text: "x" });
  assert.match(sheetHtml(d), /<p>Amount from &lt;b&gt;, column C\. <button[^>]*data-action="sov-columns">Change what each column is<\/button><\/p>\s*<p id="sov-read-diff">/);
  d.sheet.choosing = true;
  assert.match(sheetHtml(d), /data-sov-col="2"/);
  const refused = draft();
  takeRead(refused, read({ billed: { problem: "No column says plainly how much." } }), { file: {}, name: "g.xlsx" });
  assert.match(sheetHtml(refused), /enter the last pay app's totals by hand under Earlier pay apps/);
  assert.match(offerHtml(offerFrom(refused, refused.lines, job()), true), /Enter the last pay app's totals by hand/);
  assert.doesNotMatch(offerHtml(offerFrom(refused, refused.lines, job()), true), /sov-carry/);
});

test("the columns are sent in their places, the person's choice first", () => {
  const { columns } = read();
  assert.equal(columnsParam(columns, null), "description,,amount");
  assert.equal(columnsParam(columns, { 2: "previous", 0: "" }), ",,previous");
  assert.equal(columnsParam([], null), "");
});

test("billed work is offered only when the saved lines are still the sheet's", () => {
  const d = draft();
  takeRead(d, read(), { file: {}, name: "g.xlsx" });
  const offer = offerFrom(d, d.lines, job());
  assert.deepEqual(offer.lines.map(l => [l.id, l.to_date_cents]), [["l1", 50000], ["l2", 0]]);
  assert.match(offerHtml(offer, true), /Carry the total to date, \$500\.00/);
  assert.match(offerHtml(offer, true), /Nothing is entered until you do/);
  assert.doesNotMatch(offerHtml(offer, false), /sov-carry/);
  assert.deepEqual(carryFrom(offer, "to_date").lines, { l1: 50000 });
  assert.equal(carryFrom(offer, "to_date").retainage_cents, 5000);
  assert.deepEqual([carryFrom(offer, "previous").to_date_cents, carryFrom(offer, "previous").retainage_cents], [20000, null]);
  assert.match(offerFrom(d, d.lines.slice(1), job()).problem, /lines were changed/);
  assert.match(offerFrom(d, d.lines, job({ sov_view: { ...job().sov_view, op_bp: 1000 } })).problem, /Overhead and profit/);
  assert.match(offerFrom(d, d.lines, job({ earlier_payapps: { count: 1 } })).problem, /already/);
  assert.match(offerFrom(d, d.lines, job({ earlier_payapps: { count: 0, can_enter: false } })).problem, /before the first pay app/);
  const none = draft();
  takeRead(none, read({ billed: null }), { text: "x" });
  assert.equal(offerFrom(none, none.lines, job()), null);
});

test("two reads tapped together add their lines once, and an answer after Cancel is dropped", async () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  const j = job({ sov_view: { ...job().sov_view, auto: false, lines: [], totals: {} } });
  core.setState({ company: { name: "Pine" }, jobs: [j], payers: [], inbox: [], email_log: [], email_log_total: 0 });
  sovView.actions["sov-start"](stubEl({ dataset: { id: "j1" } }), "j1");
  let release;
  let gate = new Promise((r) => { release = r; });
  dom.answers = [async (p) => (p.startsWith("/api/sov/file") ? (await gate, { status: 200, body: read() }) : undefined)];
  const plain = globalThis.fetch;   // the fake reads a JSON body; a file isn't one
  globalThis.fetch = (path, init) => plain(path, { ...init, body: undefined });
  const file = { name: "g703.xlsx", size: 100 };
  dom.requests.length = 0;
  const a = sovView.sovReadFile(file), b = sovView.sovReadFile(file);
  release();
  await a; await b;
  assert.equal(dom.requests.length, 1);
  assert.match(sovView.sovCardHtml(j), /Read 2 lines/);
  await sovView.sovReadFile({ name: "big.xlsx", size: 6 * 1024 * 1024 });
  assert.equal(dom.requests.length, 1, "a file over 5 MB isn't sent");
  gate = new Promise((r) => { release = r; });
  const late = sovView.sovReadFile({ ...file, name: "later.xlsx" });
  sovView.actions["sov-cancel"](stubEl({ dataset: { id: "j1" } }));
  release();
  await late;
  assert.doesNotMatch(sovView.sovCardHtml(j), /Read 2 lines/);
  globalThis.fetch = plain;
});

// ---------- the review of Dec 24 ----------

const plainRead = (over = {}) => read({ lines: [{ ...line("Demo", "1000.00"), billed: undefined }, { ...line("Tile", "500.00"), billed: undefined }], billed: null, ...over });

test("overhead and profit a read filled in goes when the same file is read another way; one typed stays", () => {
  const d = draft();
  const src = { file: {}, name: "a.xlsx" };
  takeRead(d, plainRead({ op_pct: "10" }), src);
  assert.equal(d.op_pct, "10");
  takeRead(d, plainRead({ op_pct: "" }), src);
  assert.equal(d.op_pct, "");
  takeRead(d, plainRead({ op_pct: "10" }), src);
  takeRead(d, plainRead({ op_pct: "15" }), src);
  assert.equal(d.op_pct, "15");
  takeRead(d, { error: "The sheet is empty.", sheets: ["A", "B"] }, src);
  assert.equal(d.op_pct, "");
  takeRead(d, plainRead({ op_pct: "10" }), src);
  d.op_pct = "12";
  takeRead(d, plainRead({ op_pct: "" }), src);
  assert.equal(d.op_pct, "12");
});

test("the billed work of a sheet is still offered after something else is read", () => {
  for (const [other, source] of [[{ error: "That is a PDF." }, { file: {}, name: "x.pdf" }], [{ lines: [], ask: "Which?", columns: [] }, { text: "x" }], [plainRead({ lines: [{ ...line("Paint", "150.00"), billed: undefined }] }), { file: {}, name: "extra.csv" }]]) {
    const d = draft();
    takeRead(d, read(), { file: {}, name: "g.xlsx" });
    takeRead(d, other, source);
    assert.match(sheetHtml(d), /g\.xlsx: \$500\.00 already billed/);
    const saved = job();
    if (d.lines.length === 3) saved.sov_view.lines.push({ id: "l3", description: "Paint", scheduled_cents: 15000 });
    const offer = offerFrom(d, d.lines, saved);
    assert.equal(offer.problem, undefined);
    assert.deepEqual([offer.name, offer.to_date_cents, offer.lines[0].to_date_cents], ["g.xlsx", 50000, 50000]);
  }
  const d = draft();
  takeRead(d, read(), { file: {}, name: "g.xlsx" });
  takeRead(d, read(), { file: {}, name: "h.xlsx" });
  assert.match(offerFrom(d, d.lines, job()).problem, /Two sheets/);
  d.lines = d.lines.filter(l => l.from !== 1);   // the first sheet's lines taken off: one is left
  assert.equal(offerFrom(d, d.lines, job()).name, "h.xlsx");
});

// The editor on a job, with every answer to a read given by next().
function editor(j = job({ sov_view: { ...job().sov_view, auto: false, lines: [], totals: {} } })) {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  const st = (x) => ({ company: { name: "Pine" }, jobs: [x], payers: [], inbox: [], email_log: [], email_log_total: 0 });
  core.setState(st(j));
  sovView.actions["sov-start"](stubEl(), "j1");
  const e = { j, st, next: async () => ({ status: 200, body: read() }), save: null, tap: "Cancel", asked: [] };
  dom.byId.toast = e.toast = stubEl();
  dom.requests.length = 0;
  dom.answers = [async (p) => (p.startsWith("/api/sov/file") ? e.next(p) : p.endsWith("/sov") && e.save ? e.save() : undefined)];
  const fetchWas = globalThis.fetch, makeWas = document.createElement, body = document.body;
  globalThis.fetch = (path, init) => fetchWas(path, { ...init, body: typeof init?.body === "string" ? init.body : undefined });
  let made = [];
  document.createElement = (tag) => {
    if (tag === "textarea") return makeWas(tag);
    const el = stubEl({ tag, on: {}, append() {}, remove() {}, close() {}, setAttribute() {}, addEventListener(kind, fn) { this.on[kind] = fn; } });
    if (tag === "dialog") { made = []; el.showModal = () => { e.asked.push(made.find(x => x.id === "confirm-text").textContent); queueMicrotask(() => made.find(x => x.tag === "button" && x.textContent === e.tap).on.click()); }; }
    made.push(el);
    return el;
  };
  document.body ||= stubEl();
  document.body.append ||= () => {};
  e.end = () => { globalThis.fetch = fetchWas; document.createElement = makeWas; if (!body) delete document.body; sovView.actions["sov-cancel"](); sovView.actions["sov-offer-close"](); };
  return e;
}
const chosen = (name) => ({ name, size: 100 });
const names = () => sovView.sovDraft.lines.map(l => l.description);

test("the same file chosen again replaces its lines, or adds them, as the person says", async () => {
  const e = editor();
  try {
    await sovView.sovReadFile(chosen("g.xlsx"));
    await sovView.sovReadFile(chosen("other.xlsx"));
    assert.equal(e.asked.length, 0);
    e.next = async () => ({ status: 200, body: read({ lines: [line("Fixed", "7.00")] }) });
    await sovView.sovReadFile(chosen("g.xlsx"));
    assert.match(e.asked[0], /g\.xlsx was already read, and gave 2 lines/);
    assert.deepEqual(names(), ["Demo", "Tile", "Demo", "Tile"], "Cancel reads nothing");
    e.tap = "Replace the lines";
    await sovView.sovReadFile(chosen("g.xlsx"));
    assert.deepEqual(names(), ["Demo", "Tile", "Fixed"]);
    e.tap = "Add them as well";
    await sovView.sovReadFile(chosen("g.xlsx"));
    assert.deepEqual(names(), ["Demo", "Tile", "Fixed", "Fixed"]);
    e.tap = "Replace the lines";
    e.next = async () => ({ status: 409, body: { error: "That file has no rows." } });
    await sovView.sovReadFile(chosen("g.xlsx"));
    assert.equal(names().length, 4, "a file that can't be read replaces nothing");
  } finally { e.end(); }
});

test("a file chosen while another is read is said, not dropped", async () => {
  const e = editor();
  try {
    let go;
    e.next = async () => { await new Promise(r => { go = r; }); return { status: 200, body: read() }; };
    const first = sovView.sovReadFile(chosen("wrong.xlsx"));
    await sovView.sovReadFile(chosen("right.xlsx"));
    assert.match(e.toast.textContent, /Still reading wrong\.xlsx\. Choose the file again when it is done\./);
    while (!go) await new Promise(r => setTimeout(r, 1));
    go();
    await first;
    assert.equal(dom.requests.length, 1);
  } finally { e.end(); }
});

test("Cancel while the schedule is being saved leaves the offer, and nothing breaks", async () => {
  const e = editor();
  try {
    await sovView.sovReadFile(chosen("g.xlsx"));
    let go;
    e.save = async () => { await new Promise(r => { go = r; }); return { status: 200, body: e.st(job()) }; };
    const saving = sovView.actions["sov-save"](stubEl(), "j1");
    while (!go) await new Promise(r => setTimeout(r, 1));
    sovView.actions["sov-cancel"]();
    go();
    await saving;
    assert.match(sovView.sovCardHtml(job({ sov_view: { ...job().sov_view, totals: {} } })), /id="sov-offer"/);
  } finally { e.end(); }
});

test("a pay app drafted after the schedule was saved: the offer says why it can't be carried, and waits", async () => {
  const e = editor();
  try {
    await sovView.sovReadFile(chosen("g.xlsx"));
    e.save = async () => ({ status: 200, body: e.st(job()) });
    await sovView.actions["sov-save"](stubEl(), "j1");
    const view = { ...job().sov_view, totals: {} };
    assert.match(sovView.sovCardHtml(job({ sov_view: view })), /data-action="sov-carry"/);
    const drafted = job({ sov_view: view, earlier_payapps: { count: 0, can_enter: false } });
    core.setState(e.st(drafted));
    assert.doesNotMatch(sovView.sovCardHtml(drafted), /data-action="sov-carry"/);
    assert.match(sovView.sovCardHtml(drafted), /Delete the draft first/);
    sovView.actions["sov-carry"](stubEl({ dataset: { which: "to_date" } }));   // a button drawn before
    assert.match(e.toast.textContent, /Delete the draft first/);
    core.setState(e.st(job({ sov_view: view })));
    assert.match(sovView.sovCardHtml(job({ sov_view: view })), /data-action="sov-carry"/);
  } finally { e.end(); }
});

test("the picker offers every column the server knows, percent complete among them", async () => {
  const { readFileSync } = await import("node:fs");
  const { COLUMN_FIELDS } = await import("../../static/js/sovfile.js");
  const server = readFileSync(new URL("../../sov_sheet.py", import.meta.url), "utf8").match(/^FIELDS = \{([\s\S]*?)^\}/m)[1];
  const known = [...server.matchAll(/"([a-z_]+)": "/g)].map(m => m[1]);
  assert.deepEqual(COLUMN_FIELDS.map(([k]) => k).filter(Boolean).sort(), known.sort());
  assert.ok(COLUMN_FIELDS.some(([k, name]) => k === "pct" && name === "Percent complete"));
});
