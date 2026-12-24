// The Dec 23 hunt on job records, second round: a day with two time sheets on Edit, and the same
// form saved twice. node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

const dom = installFakeDom();
globalThis.requestAnimationFrame ||= (fn) => fn();
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
const reg = await import("../../static/js/views/index.js");
const daily = await import("../../static/js/views/daily.js");

const job = (over = {}) => ({ id: "j1", name: "Oak & Sons job", code: "OAK", payer_id: "p1", closed: false, work_status: "in_progress", invoices: [], payments: [],
  change_orders: [], records: [], blockers: [], close_blockers: [],
  money: { contract_cents: 1000000, unbilled_completed_cents: 0, retainage_open_cents: 0, outstanding_cents: 0, billed_cents: 0, received_cents: 0 }, ...over });
const company = (jobs = [job()], extra = {}) => ({ company: { name: "Pine" }, jobs, payers: [{ id: "p1", name: "Oak Builders" }],
  inbox: [], daily_records: [], files: [], email_log: [], email_log_total: 0, ...extra });

test("Edit on a day with two time sheets shows the last one alone, and says the other stays", () => {
  const sheet = (id, names) => ({ id, kind: "ticket", ticket_type: "time_sheet", label: `Time sheet: ${names.length} crew`, daily_record_id: "dr1",
    crew: names.map(name => ({ name, hours_milli: 8000 })) });
  const j = job({ records: [sheet("t1", ["A", "B", "C"]), sheet("t2", ["D"])] });
  const p = daily.editPrefill(j, { id: "dr1", job_id: "j1", day: "2026-12-01", notes: "x", sections: {} });
  assert.deepEqual([p.rows.crew, p.draft.ts_name_0, p.draft.ts_name_1, p.editing.recordIds.time_sheets_0], [1, "D", undefined, "t2"]);
  assert.deepEqual(daily.recordEntries(p.draft, [], p.editing, []).map(e => [e.record_id, e.crew.map(c => c.name)]), [["t2", ["D"]]]);
  assert.equal(daily.otherSheetsText(p.editing), "This job record has 2 time sheets. This is the last one. The other stays as it is.");
  assert.equal(daily.otherSheetsText({ otherSheets: 0 }), "");
  assert.equal(daily.otherSheetsText(null), "");
});

test("the same form saved again: the page asks, and the person adds another, keeps one, or goes back to the form", async () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  const path = "/api/jobs/j1/daily-record";
  const run = async (press) => {
    core.setState(company());
    dom.bySelector["#daily-notes"] = { value: "Two pallets of block came" };
    dom.bySelector["#daily-job"] = { value: "j1" };
    dom.requests.length = 0;
    dom.answers = [(p, opts) => (p !== path ? undefined : JSON.parse(opts?.body || "{}").again ? { status: 200, body: company() }
      : { status: 409, body: { error: "Saved already.", saved_before: true, fields: { notes: "Saved already." } } })];
    const made = [], create = document.createElement;
    document.createElement = (tag) => {
      const el = create.call(document, tag), on = el.addEventListener;
      el.addEventListener = function (name, fn, ...rest) { (el.heard ||= {})[name] = fn; return on && on.call(el, name, fn, ...rest); };
      if (tag === "dialog") el.showModal = () => { queueMicrotask(() => made.find(b => b.textContent === press).heard.click()); };
      el.close ||= () => {}; el.remove ||= () => {}; el.focus ||= () => {}; el.append ||= () => {};
      made.push(el);
      return el;
    };
    try { await reg.actions["daily-save"](); } finally { document.createElement = create; }
    return { sent: dom.requests.filter(r => r.path === path).map(r => r.body.again === true), asked: made.find(e => e.id === "confirm-text")?.textContent };
  };
  const added = await run("Add another");
  assert.equal(added.asked, daily.savedBeforeText("Oak & Sons job"));
  assert.match(added.asked, /already saved to Oak & Sons job a few minutes ago, so it wasn't saved again\. Is this a second one just like it\?/);
  assert.deepEqual(added.sent, [false, true]);
  assert.deepEqual((await run("Keep the one saved")).sent, [false]);
  assert.deepEqual((await run("Cancel")).sent, [false]);
});

test("Revise after a field total was corrected: the page says what changed and opens the draft made in its place", async () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  const inv = (id, status) => ({ id, number: "PA-OAK-01", status, amount_cents: 10000, packet: [], lines: [] });
  core.setState(company([job({ invoices: [inv("i1", "sent")] })]));
  page.setLocation("payapp-detail", "j1", "i1");
  const said = "PA-OAK-01 went from $1,397.25 to $232.87: it bills the field totals corrected since it was sent.";
  dom.all['[data-form-key="revise-i1"] [data-field]'] = [{ dataset: { field: "reason" }, value: "Line 1" }];
  dom.answers = [(p) => (p === "/api/jobs/j1/revise/i1" ? { status: 200, body: { ...company([job({ invoices: [inv("i1", "void"), inv("i2", "awaiting_approval")] })]), draft_change: said } } : undefined)];
  const toastEl = { textContent: "", style: {}, append() {} };
  dom.byId.toast = toastEl;
  const create = document.createElement;
  document.createElement = (tag) => {
    const el = create.call(document, tag);
    el.close ||= () => {}; el.remove ||= () => {}; el.focus ||= () => {}; el.append ||= () => {};
    el.addEventListener = (name, fn) => { if (name === "click") queueMicrotask(() => { if (el.textContent === "Revise") fn(); }); };
    el.showModal = () => {};
    return el;
  };
  try { await reg.actions.revise({ dataset: { inv: "i1" } }, "j1"); } finally { document.createElement = create; }
  assert.equal(toastEl.textContent, said);
  assert.equal(page.currentDetailId, "i2");
  delete dom.byId.toast;
});
