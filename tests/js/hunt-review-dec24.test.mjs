// The Dec 24 review of the Dec 23 hunt, in the page: a change made again after another isn't taken for
// a repeat, a New job saved again keeps its contract, the Inbox files the kind it shows, a time sheet
// with two photos is one sheet, and Closeout knows the waiver on file for the type picked.
// node --test tests/js
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom, stubEl } from "./fakedom.mjs";

const dom = installFakeDom();
const heard = {};
document.addEventListener = (type, fn) => { (heard[type] ||= []).push(fn); };
const say = (type, target) => heard[type].forEach(fn => fn({ target }));
const sends = await import("../../static/js/sends.js");
const net = await import("../../static/js/net.js");
const forms = await import("../../static/js/forms.js");
const page = await import("../../static/js/state.js");
const core = await import("../../static/js/app-core.js");
const { inboxKindSelect } = await import("../../static/js/today.js");
const { views, actions } = await import("../../static/js/views/index.js");
const daily = await import("../../static/js/views/daily.js");
const { waiverTypeChanged } = await import("../../static/js/views/closeout.js");
forms.watchForms();

const calls = [];   // [path, one-time id, headers]
const real = globalThis.fetch;
// A file or a contract's text goes as it is, not as JSON.
globalThis.fetch = (path, init = {}) => {
  calls.push([path, (init.headers || {})[sends.SEND_HEADER] || "", init.headers || {}]);
  return real(path, typeof init.body === "string" && init.body.startsWith("{") ? init : { ...init, body: undefined });
};
const ids = (path) => calls.filter(([p]) => p === path).map(([, id]) => id);
const money = { contract_cents: 0, unbilled_completed_cents: 0, retainage_open_cents: 0, outstanding_cents: 0, billed_cents: 0, received_cents: 0 };
const job = (id, name, over = {}) => ({ id, name, code: id, payer_id: "p1", invoices: [], payments: [], change_orders: [], records: [], blockers: [], close_blockers: [], money, ...over });
const company = (over = {}) => ({ company: { name: "Pine" }, jobs: [], payers: [{ id: "p1", name: "Oak Builders", ap_email: "ap@oak.example", approver: "Lee", phone: "(404) 555-0100", client_type: "gc" }], files: [], tasks: [], inbox: [], daily_records: [], today_rows: [], ...over });
const answer = (fn) => dom.answers.unshift(fn);

beforeEach(() => {
  calls.length = dom.answers.length = dom.requests.length = 0;
  dom.byId = {}; dom.bySelector = {}; dom.all = {};
  dom.byId.toast = stubEl({ append() {} });
  sends.forgetAllSends();
  forms.clearAllForms();
  page.closeForms();
  page.setMe({ id: "u1", name: "Pat", company_id: "co-p", role: "owner" });
  core.setState(company());
});

test("a role set back after another change is a new change, not a repeat of the one with no answer", async () => {
  const path = "/api/team/u2/role", set = (profile_id) => net.postJson(path, { profile_id });
  answer(() => "offline");
  await set("member");
  await set("member");
  answer(() => ({ status: 200, body: {} }));
  await set("owner");
  await set("member");
  const [lost, again, owner, back] = ids(path);
  assert.equal(lost, again, "sent again with nothing in between");
  assert.equal(new Set([lost, owner, back]).size, 3);
});

test("a document's file replaced and put back goes as a new upload; one still on its way elsewhere keeps its id", async () => {
  const file = (name) => ({ name, size: 3, lastModified: 1 });
  const path = "/api/compliance/docs/d1/file", send = (name, p = path) => net.sendFile(p, file(name), name);
  answer(() => "offline");
  await send("a.pdf");
  let go;
  const held = new Promise(done => { go = done; });
  dom.answers.length = 0;
  answer(async (p) => { if (p !== path) { await held; return "offline"; } return { status: 200, body: {} }; });
  const other = send("c.pdf", "/api/compliance/docs/d2/file");
  await send("b.pdf");
  go(); await other;
  await send("c.pdf", "/api/compliance/docs/d2/file");
  await send("a.pdf");
  const [a, , a2] = ids(path);
  assert.notEqual(a, a2);
  const [c, c2] = ids("/api/compliance/docs/d2/file");
  assert.equal(c, c2);
});

test("a file added to the Inbox with no answer is still that file after the others went up", async () => {
  const send = (name) => net.sendFile("/api/import/file", { name, size: 3, lastModified: 1 }, name);
  answer(() => "offline");
  await send("a.pdf");
  answer(() => ({ status: 200, body: {} }));
  await send("b.pdf");
  await send("a.pdf");
  const [a, , again] = ids("/api/import/file");
  assert.equal(a, again);
});

test("a team change the server had already says so, and an upload carries the person's own day", async () => {
  page.setTeamData({ users: [], profiles: [] });
  dom.byId["prof-u2"] = stubEl({ value: "member" });
  answer(() => ({ status: 200, body: { repeated: true } }));
  await actions["team-revoke"]({ dataset: { invite: "i1" } });
  assert.equal(dom.byId.toast.textContent, net.ALREADY);
  await net.sendFile("/api/x", { name: "a", size: 1 }, "a");
  assert.deepEqual(calls.at(-1)[2]["X-Duracash-Today"], core.dayHeader()["X-Duracash-Today"]);
});

// ----- New job and its contract -----

const FORM = '[data-form-key="newjob"] [data-field]';
// New job filled in for a saved client, with a contract's text read into it.
async function newJobWithContract() {
  page.setLocation("jobs");
  page.formOpen.newjob = true;
  const typed = { client_mode: "existing", customer: "Oak Builders", name: "Elm addition", street: "1 Elm St", city: "Atlanta", state: "GA", zip: "30303", contract_cents: "10000", retainage_pct: "0" };
  forms.formDraft.newjob = { ...typed };
  dom.all[FORM] = Object.entries(typed).map(([field, value]) => stubEl({ dataset: { field }, value }));
  dom.byId["contract-text-newjob"] = stubEl({ value: "Contract for the Elm addition, 1 Elm St" });
  dom.byId["nj-use-sov"] = dom.byId["nj-sov-total"] = null;
  document.getElementById = (id) => (id in dom.byId ? dom.byId[id] : stubEl());
  dom.bySelector['[data-same-job="newjob"]'] = stubEl({ hidden: true });
  answer((p) => (p === "/api/contract/read" ? { status: 200, body: { ok: true, fields: {}, notes: [] } } : p === "/api/state" ? { status: 200, body: company({ jobs: [job("j9", "Elm addition")] }) } : undefined));
  await actions["contract-paste"](stubEl({ dataset: { for: "newjob" } }));
}
const filed = () => dom.requests.filter(r => r.path === "/api/jobs/j9/add-record").map(r => r.body.kind);

test("New job saved again after a lost answer files its contract on the job the first try made", async () => {
  await newJobWithContract();
  core.setState(company({ jobs: [job("j9", "Elm addition")] }));   // read again after the lost answer: the job is there already
  answer((p) => (p === "/api/jobs" || p.endsWith("/add-record") ? { status: 200, body: { ...company({ jobs: [job("j9", "Elm addition")] }), repeated: true, job_id: "j9" } } : undefined));
  await actions["create-job"](stubEl());
  assert.deepEqual(filed(), ["contract"]);
  assert.deepEqual([page.currentView, page.currentJobId], ["job", "j9"]);
});

test("a New job changed after the first try saved offers to add the contract to that job", async () => {
  await newJobWithContract();
  const box = dom.bySelector['[data-same-job="newjob"]'];
  answer((p) => (p === "/api/jobs" ? { status: 409, body: { error: "Your first try was saved.", first_saved: true, job_id: "j9" } } : undefined));
  await actions["create-job"](stubEl());
  assert.equal(box.hidden, false);
  assert.match(box.innerHTML, /Your first try made the job Elm addition\. The contract isn't in its job records yet\./);
  assert.match(box.innerHTML, /data-action="nj-first-open" data-id="j9">Add the contract and open Elm addition</);
  assert.deepEqual(filed(), [], "nothing is added until it is asked for");
  // Saved again instead: the question about the same name leads there too.
  answer((p) => (p === "/api/jobs" ? { status: 409, body: { error: "Same?", same_job: { id: "j9", name: "Elm addition" } } } : undefined));
  await actions["create-job"](stubEl());
  assert.match(box.innerHTML, /data-action="nj-first-open" data-id="j9">Open Elm addition</);
  answer((p) => (p.endsWith("/add-record") ? { status: 200, body: company({ jobs: [job("j9", "Elm addition")] }) } : undefined));
  await actions["nj-first-open"](stubEl(), "j9");
  assert.deepEqual(filed(), ["contract"]);
  assert.deepEqual([page.currentView, page.currentJobId, !!page.formOpen.newjob], ["job", "j9", false]);
});

// ----- the Inbox's kind -----

const item = (over = {}) => ({ id: "i1", status: "new", kind: "note", source: "paste", subject: "", text: "Ben 40h", file_ids: [], suggested_job_id: "j1", match_reason: "names it", ...over });
const inbox = (over = {}, more = {}) => core.setState(company({ jobs: [job("j1", "Elm")], inbox: [item(over)], ...more }));
const row = { kind: "inbox", item_id: "i1", item_kind: "note", text: "Ben 40h", job_id: "j1" };
const chosen = (html) => /value="([^"]*)" ?selected/.exec(html)[1];
const sentTo = (path) => dom.requests.filter(r => r.path === path).map(r => r.body);

test("the kind picked on the Dashboard's row is what the Inbox card shows and what it sends", async () => {
  inbox();
  say("change", stubEl({ id: "inb-kind-i1", value: "payroll" }));
  assert.equal(chosen(inboxKindSelect(row)), "payroll", "the row keeps it through a redraw");
  assert.match(views.inbox(), /Change type \(Certified payroll\)/);
  await actions["inbox-file-suggested"](stubEl({ dataset: { item: "i1", job: "j1" } }));
  assert.deepEqual(sentTo("/api/inbox/i1/file"), [{ job_id: "j1", kind: "payroll" }]);
  await actions["inbox-file-all"]();
  assert.equal(sentTo("/api/inbox/i1/file")[1].kind, "payroll");
});

test("a pick is over once its item is filed or dismissed, and at sign-out", () => {
  for (const over of [() => inbox({ status: "filed" }), () => inbox({ status: "dismissed" }), () => { page.clearSession(); page.setMe({ id: "u2", company_id: "co-p", role: "owner" }); }]) {
    inbox();
    say("change", stubEl({ id: "inb-kind-i1", value: "payroll" }));
    inbox();
    assert.equal(chosen(inboxKindSelect(row)), "payroll", "another save leaves it");
    over();
    inbox();
    assert.equal(chosen(inboxKindSelect(row)), "note");
  }
});

test("an item undone starts on the kind it was filed as, unless the person picks another", () => {
  const undone = { kind: "ticket", subject: "week47.txt", text: "", hidden: true, filed_kind: "ticket", filed_ticket_type: "time_sheet" };
  inbox(undone);
  assert.equal(chosen(inboxKindSelect({ ...row, item_kind: "ticket", text: "week47.txt" })), "ticket:time_sheet");
  assert.match(views.inbox(), /Change type \(Time sheet\)/);
  inbox({ filed_kind: "payroll", filed_ticket_type: "" });
  assert.match(views.inbox(), /Change type \(Certified payroll\)/);
  inbox(undone);
  say("change", stubEl({ id: "inb-kind-i1", value: "ticket:delivery" }));
  assert.match(views.inbox(), /Change type \(Delivery ticket\)/);
});

// ----- a day's time sheets, and Closeout -----

test("Edit doesn't count another photo of the same sheet as another time sheet", () => {
  const sheet = (id, names, n) => ({ id, kind: "ticket", ticket_type: "time_sheet", label: `Time sheet: ${names.length} crew (${n} of 2)`, daily_record_id: "dr1", crew: names.map(name => ({ name, hours_milli: 8000 })) });
  const others = (...records) => daily.editPrefill(job("j1", "Elm", { records }), { id: "dr1", job_id: "j1", day: "2026-12-01", notes: "x", sections: {} }).editing.otherSheets;
  assert.equal(others(sheet("t1", ["Bob", "Ann"], 1), sheet("t2", ["Bob", "Ann"], 2)), 0);
  assert.equal(others(sheet("t0", ["Cy"], 1), sheet("t1", ["Bob"], 1), sheet("t2", ["Bob"], 2)), 1);
});

test("Closeout says which waiver goes for the type picked, and the line follows the list", () => {
  const by_kind = { conditional_progress: { record_id: "r1", label: "signed.txt", which: false } };
  const inv = { id: "v1", number: "PA-1", status: "paid", amount_cents: 1000, waiver_due: true, waiver_sent: false, waiver_stages: { conditional: {}, unconditional: { kind: "unconditional_progress", status: "Needed", by_kind } } };
  core.setState(company({ jobs: [job("j1", "Elm", { invoices: [inv], payer: { name: "Oak", ap_email: "ap@oak.example" } })] }));
  page.setLocation("waiver-detail", "j1");
  assert.match(views["waiver-detail"](), /Add the signed unconditional waiver/);
  forms.formDraft["waiver-v1"] = { kind: "conditional_progress" };
  const html = views["waiver-detail"]();
  assert.match(html, /Sends signed\.txt from the job records\./);
  assert.doesNotMatch(html, /Add the signed (un)?conditional waiver/);
  const line = dom.bySelector['[data-waiver-file="v1"]'] = stubEl();
  waiverTypeChanged("v1", "unconditional_progress");
  assert.match(line.innerHTML, /Add the signed unconditional waiver/);
  waiverTypeChanged("v1", "conditional_progress");
  assert.match(line.innerHTML, /Sends signed\.txt/);
});
