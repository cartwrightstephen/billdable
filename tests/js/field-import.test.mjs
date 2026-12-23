// Import/Export, Import: Daily logs and time sheets from another app (views/fieldimport.js).
// node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom, stubEl } from "./fakedom.mjs";

const dom = installFakeDom();
globalThis.requestAnimationFrame = () => 0;
let onChange = () => {};
const changes = [];
document.addEventListener = (type, fn) => { if (type === "change") changes.push(fn); };
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
const fi = await import("../../static/js/views/fieldimport.js");
const data = await import("../../static/js/views/data.js");
onChange = (target) => changes.forEach(fn => fn({ target }));

const FIELDS = { date: "Date", person: "Person", first_name: "First name", last_name: "Last name", email: "Email", hours: "Hours", ot_hours: "Overtime hours",
  dt_hours: "Double time hours", start: "Start time", end: "End time", break: "Break, in minutes", job: "Job name", job_no: "Job number", address: "Job address",
  item: "Cost code or item number", description: "Cost code description or task", quantity: "Quantity", unit: "Unit", notes: "Notes", weather: "Weather",
  deliveries: "Deliveries", workers: "Number of workers", time_off: "Time off" };
const company = () => ({ company: { name: "Pine" }, jobs: [{ id: "ja", name: "Elm wiring", code: "ELM", closed: false, invoices: [], payments: [], change_orders: [] }],
  payers: [], inbox: [], email_log: [], email_log_total: 0, files: [{ id: "f1", name: "old.csv" }] });
const look = (sure) => ({ field_import: { id: "fim-1", name: "<b>time</b>.csv", columns: ["When", "<i>Who</i>", "Hrs"], sample: [["11/30/2026", "<img src=x>", "8"]], rows: 1,
  fields: FIELDS, mapping: sure ? { date: 0, person: 1, hours: 2, minutes: false } : { minutes: false }, app: "", saved: "", sure } });
const shown = (extra = {}) => ({ id: "fim-1", name: "<b>time</b>.csv", app: "", app_name: "", saved: "", columns: ["When", "Who", "Hrs"], mapping: { date: 0, person: 1, hours: 2, minutes: false },
  jobs: [{ key: "annex | | ", text: "The <Annex>", rows: 2, job_id: "", how: "No open job has this name, number or address." }],
  records: [{ key: "ja|2026-11-30", job_id: "ja", job: "Elm wiring", day: "2026-11-30", rows: [2], on: true, again: false, nothing_new: false, duplicates: 1,
    crew: [{ name: "<img src=x>", hours: "8", member: false, duplicate: false }, { name: "Al", hours: "8", member: true, duplicate: true }],
    quantities: [{ line: "1. Rough-in", add: "30 ea", duplicate: false }], notes: [], weather: "", deliveries: "", warnings: ["30 ea is more than the 10 ea left on 1. Rough-in."] }],
  left_out: [{ n: 9, what: "x", why: "It has no date." }], left_out_total: 1, waiting_rows: 2, skipped_rows: 0, warnings: [], can_import: 0, basis: "b1", ...extra });

let uploads = [];
function answer(map) {
  dom.requests.length = 0;
  dom.answers = [(path) => (map[path] ? (typeof map[path] === "function" ? map[path]() : map[path]) : undefined)];
}
const realFetch = globalThis.fetch;
globalThis.fetch = (path, init = {}) => {   // the upload's body is a file, not JSON
  if (path !== "/api/import/field/file") return realFetch(path, init);
  uploads.push([init.headers["X-Filename"], init.body]);
  return realFetch(path, { ...init, body: undefined });
};
const file = (name, size = 10) => ({ name, size, type: "text/csv" });
const tick = () => new Promise(r => setTimeout(r, 5));

test("the card is on Import, says how to export from each app and lists what was imported with Undo", async () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  core.setState(company());
  answer({ "/api/import/field": { status: 200, body: { imports: [{ id: "fim-0", name: "old.csv", source: "old.csv", file_id: "f1", by: "Pat", at: "2026-12-01T12:00:00+00:00", status: "done", records: 2, jobs: ["Elm <wiring>"], left_out: 0 }] } } });
  assert.match(data.views.import(), /id="field-import">\s*<h2 tabindex="-1">Daily logs and time sheets from another app<\/h2>/);
  await tick();
  const html = fi.fieldImportHtml();
  for (const app of ["HeavyJob", "Jobber", "Raken", "ClockShark", "QuickBooks Time", "Procore", "busybusy"]) assert.ok(html.includes(`<dt>${app}</dt>`), app);
  assert.match(html, /2 job records · Elm &lt;wiring&gt; · .* by Pat/);
  assert.match(html, /data-action="fi-undo" data-id="fim-0"/);
  page.setMe({ name: "Max", company_id: "co-p", role: "member", perms: [] });
  assert.doesNotMatch(fi.fieldImportHtml(), /fi-undo/, "undoing deletes job records: manage_jobs");
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
});

test("a file of another kind or too large isn't sent", async () => {
  uploads = [];
  await fi.takeFieldFile(file("log.pdf"));
  await fi.takeFieldFile(file("log.csv", 6 * 1024 * 1024));
  assert.equal(uploads.length, 0);
});

test("columns not known are asked for; the choice is sent as numbers and the preview is escaped", async () => {
  answer({ "/api/import/field/file": { status: 200, body: look(false) }, "/api/import/field/preview": { status: 200, body: shown() } });
  await fi.takeFieldFile(file("time.csv"));
  let html = fi.fieldImportHtml();
  assert.match(html, /<label for="fi-date">Date <span class="req">\*<\/span><\/label><select id="fi-date"/);
  assert.match(html, /<option value="1">&lt;i&gt;Who&lt;\/i&gt;<\/option>/);
  assert.doesNotMatch(html, /<img|<b>time|style=|onclick=/);
  assert.equal(dom.requests.some(r => r.path.endsWith("/preview")), false, "nothing is read until the columns are said");
  dom.all['[data-form-key="fieldmap"] [data-field]'] = [["date", "0"], ["person", "1"], ["hours", "2"], ["job", ""], ["minutes", "minutes"], ["day_first", "day"]].map(([field, value]) => ({ dataset: { field }, value }));
  await fi.actions["fi-columns-done"]();
  const sent = dom.requests.find(r => r.path.endsWith("/preview")).body;
  assert.deepEqual([sent.id, sent.mapping, sent.jobs, sent.off, sent.again], ["fim-1", { date: 0, person: 1, hours: 2, minutes: true, day_first: true }, {}, [], []]);
  assert.match(sent.today, /^\d{4}-\d\d-\d\d$/);
  html = fi.fieldImportHtml();
  assert.match(html, /The &lt;Annex&gt;/);
  assert.match(html, /2 rows need a job/);
  assert.doesNotMatch(html, /data-action="fi-import"/, "no import while rows wait for a job");
  assert.match(html, /&lt;img src=x&gt;, 8 h <span class="sub">\(not on your team\)<\/span>/);
  assert.match(html, /Al, 8 h <span class="pill amber">Already recorded<\/span>/);
  assert.match(html, /30 ea is more than the 10 ea left/);
  assert.match(html, /Row 9: It has no date\./);
  assert.doesNotMatch(html, /<img|<b>time|style=|onclick=/);
});

test("a pick, an unticked record and the recorded parts go with the next preview; Import sends what was shown", async () => {
  const ready = shown({ jobs: [{ key: "annex | | ", text: "The Annex", rows: 2, job_id: "ja", how: "Picked" }], waiting_rows: 0, can_import: 1, basis: "b2" });
  answer({ "/api/import/field/preview": { status: 200, body: ready },
    "/api/import/field/apply": { status: 200, body: { ...company(), field_import: { id: "fim-1", records: 1, jobs: ["Elm wiring"] } } },
    "/api/import/field": { status: 200, body: { imports: [] } } });
  onChange(stubEl({ dataset: { fiJob: "0" }, value: "ja" })); await tick();
  onChange(stubEl({ dataset: { fiAgain: "0" }, checked: true })); await tick();
  onChange(stubEl({ dataset: { fiOn: "0" }, checked: false })); await tick();
  onChange(stubEl({ dataset: { fiOn: "0" }, checked: true })); await tick();
  const asked = dom.requests.filter(r => r.path.endsWith("/preview")).map(r => [r.body.jobs, r.body.off, r.body.again]);
  const jobs = { "annex | | ": "ja" }, key = "ja|2026-11-30";
  assert.deepEqual(asked, [[jobs, [], []], [jobs, [], [key]], [jobs, [key], [key]], [jobs, [], [key]]]);
  assert.match(fi.fieldImportHtml(), /data-action="fi-import">Import 1 job record</);
  await fi.actions["fi-import"]();
  const sent = dom.requests.find(r => r.path.endsWith("/apply")).body;
  assert.deepEqual([sent.basis, sent.jobs, sent.again], ["b2", jobs, [key]]);
  assert.match(fi.fieldImportHtml(), /data-action="fi-choose"/, "back to the start");
});

test("known columns open on the preview; a changed preview is asked for again; Cancel takes the file off the server", async () => {
  const ready = shown({ jobs: [], waiting_rows: 0, can_import: 1 });
  answer({ "/api/import/field/file": { status: 200, body: look(true) }, "/api/import/field/preview": { status: 200, body: ready },
    "/api/import/field/apply": { status: 409, body: { error: "Something changed.", stale_preview: true } }, "/api/import/field/cancel": { status: 200, body: { ok: true } } });
  await fi.takeFieldFile(file("time.csv"));
  assert.match(fi.fieldImportHtml(), /data-action="fi-import"/);
  await fi.actions["fi-import"]();
  assert.equal(dom.requests.filter(r => r.path.endsWith("/preview")).length, 2);
  await fi.actions["fi-cancel"]();
  assert.deepEqual(dom.requests.at(-1).body, { id: "fim-1" });
  assert.match(fi.fieldImportHtml(), /data-action="fi-choose"/);
});

test("a record that may count work twice starts unticked and says why; ticking it asks for it; a likely job is offered first", async () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  const st = company();
  st.jobs.unshift({ ...st.jobs[0], id: "jz", name: "Ash bath" });
  core.setState(st);
  const rec = { ...shown().records[0], on: false, held: "Not ticked: this day already has other figures. Tick it to import it anyway." };
  const ready = shown({ jobs: [{ key: "elm | | ", text: "Elm wire", rows: 1, job_id: "", how: "Looks like Elm wiring. Pick it if it is.", guess: "ja" }], records: [rec], held: 1, waiting_rows: 1 });
  answer({ "/api/import/field/file": { status: 200, body: look(true) }, "/api/import/field/preview": { status: 200, body: ready } });
  await fi.takeFieldFile(file("time.csv"));
  const html = fi.fieldImportHtml();
  assert.match(html, /data-fi-on="0"> /, "unticked");
  assert.match(html, /Not ticked: this day already has other figures/);
  assert.match(html, /1 job record isn't ticked/);
  assert.match(html, /<option value="">Pick a job…<\/option><option value="ja">Elm wiring<\/option><option value="jz">/);
  onChange(stubEl({ dataset: { fiOn: "0" }, checked: true })); await tick();
  onChange(stubEl({ dataset: { fiOn: "0" }, checked: false })); await tick();
  const key = "ja|2026-11-30";
  assert.deepEqual(dom.requests.filter(r => r.path.endsWith("/preview")).map(r => [r.body.on, r.body.off]), [[[], []], [[key], []], [[], [key]]]);
});

test("dates: the order is a choice on both screens, offered beside the rows left out, and the ticks start over", async () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  core.setState(company());
  answer({ "/api/import/field/file": { status: 200, body: look(false) }, "/api/import/field/preview": { status: 200, body: shown({
    dates: { day_first: false, written: true, offer: true, message: "The dates in this file look day first, like 30/11/2026." } }) } });
  await fi.takeFieldFile(file("time.csv"));
  assert.match(fi.fieldImportHtml(), /<select id="fi-day-first"[^>]*><option value="month" selected>Month first, like 11\/3\/2026<\/option><option value="day">/);
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  answer({ "/api/import/field/file": { status: 200, body: look(true) }, "/api/import/field/preview": { status: 200, body: shown({
    dates: { day_first: false, written: true, offer: true, message: "The dates in this file look day first, like 30/11/2026." } }) } });
  await fi.actions["fi-cancel"]();
  dom.requests.length = 0;
  await fi.takeFieldFile(file("time.csv"));
  const html = fi.fieldImportHtml();
  assert.match(html, /look day first, like 30\/11\/2026\.<\/div><div><button class="btn small secondary" data-action="fi-dates">Read them day first</);
  assert.match(html, /· Mon, Nov 30, 2026<\/label>/);
  onChange(stubEl({ dataset: { fiOn: "0" }, checked: false })); await tick();
  await fi.actions["fi-dates"]();
  onChange(stubEl({ dataset: { fiDates: "1" }, value: "month" })); await tick();
  assert.deepEqual(dom.requests.filter(r => r.path.endsWith("/preview")).map(r => [r.body.mapping.day_first ?? false, r.body.off.length]), [[false, 0], [false, 1], [true, 0], [false, 0]]);
  await fi.actions["fi-cancel"]();
});
