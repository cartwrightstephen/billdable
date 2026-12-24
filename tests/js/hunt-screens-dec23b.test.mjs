// The Dec 23 hunt in the screens: one-time ids on saves, answers that come out of order, lists that
// don't load, ticks and files kept through a redraw, hours, and the question a Back closes.
// node --test tests/js
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom, stubEl } from "./fakedom.mjs";

const dom = installFakeDom();
const heard = {};   // what the modules listen for on the page
document.addEventListener = (type, fn) => { (heard[type] ||= []).push(fn); };
const say = (type, target, more = {}) => heard[type].forEach(fn => fn({ target, ...more }));
const sends = await import("../../static/js/sends.js");
const net = await import("../../static/js/net.js");
const forms = await import("../../static/js/forms.js");
const page = await import("../../static/js/state.js");
const core = await import("../../static/js/app-core.js");
const { checkFields } = await import("../../static/js/validate.js");
const { focusSignature, cancelConfirm } = await import("../../static/js/dom.js");
const { views, actions } = await import("../../static/js/views/index.js");
forms.watchForms();

const ME = { id: "u1", name: "Pat", company_id: "co-p", role: "owner" };
const company = (over = {}) => ({ company: { name: "Pine" }, jobs: [], payers: [], files: [], tasks: [], inbox: [], daily_records: [], today_rows: [], ...over });
const ids = [];   // the id each request went with
const real = globalThis.fetch;
globalThis.fetch = (path, init = {}) => { ids.push((init.headers || {})[sends.SEND_HEADER] || ""); return real(path, init); };
const wait = () => new Promise(done => setTimeout(done, 0));

beforeEach(() => {
  ids.length = dom.answers.length = dom.requests.length = 0;
  sends.forgetAllSends();
  forms.clearAllForms();
  dom.byId.toast = stubEl();
  page.setMe(ME);
  core.setState(company());
});

test("a form's save keeps its id until it has saved or the form is cleared", () => {
  const id = () => sends.sendOf("/api/x", { form: "match", what: "a" }).id;
  const first = id();
  assert.match(first, /^[0-9a-f]{32}$/);
  assert.equal(id(), first, "sent again");
  assert.notEqual(sends.sendOf("/api/x", { form: "other", what: "a" }).id, first);
  forms.clearForm("match");
  const second = id();
  assert.notEqual(second, first);
  sends.sendOf("/api/x", { form: "match", what: "a" }).done();
  assert.notEqual(id(), second);
});

test("with no answer the page says it isn't sure, and the same id goes again", async () => {
  dom.answers.push((path) => (path === "/api/pay" ? "offline" : undefined));
  forms.formDraft.match = { amount: "5" };
  assert.equal(await core.post("/api/pay", { amount: 5 }, { formKey: "match" }).then(r => !!(r && r.ok)), false);
  assert.match(dom.byId.toast.textContent, /^Couldn't confirm that it saved\./);
  assert.deepEqual(forms.formDraft.match, { amount: "5" }, "what was typed stays");
  dom.answers.length = 0;
  dom.answers.push((path) => (path === "/api/pay" ? { status: 200, body: { ...company(), repeated: true } } : undefined));
  await core.post("/api/pay", { amount: 5 }, { formKey: "match" });
  const [a, b] = dom.requests.map((r, i) => [r.path, ids[i]]).filter(([p]) => p === "/api/pay").map(([, id]) => id);
  assert.ok(a);
  assert.equal(a, b);
  assert.equal(dom.byId.toast.textContent, "This was already saved. It wasn't recorded twice.");
  assert.equal(forms.formDraft.match, undefined);
});

test("signing in and out goes with no id", async () => {
  dom.answers.push(() => ({ status: 200, body: {} }));
  await net.postJson("/api/auth/login", {});
  await net.postJson("/api/tasks", {});
  assert.equal(ids[0], "");
  assert.ok(ids[1]);
});

test("an older answer that comes late is not put over a newer one", async () => {
  let late;
  const slow = new Promise(done => { late = done; });
  let first = true;
  dom.answers.push(async (path) => {
    if (path !== "/api/state") return undefined;
    if (first) { first = false; await slow; return { status: 200, body: company({ jobs: [{ id: "j1", name: "Old", invoices: [] }] }) }; }
    return undefined;
  });
  const loading = core.load();
  dom.answers.push((path) => (path === "/api/x" ? { status: 200, body: company({ jobs: [{ id: "j1", name: "New", invoices: [] }] }) } : undefined));
  await core.post("/api/x", {});
  assert.equal(page.state.jobs[0].name, "New");
  late();
  await loading;
  assert.equal(page.state.jobs[0].name, "New");
});

test("a list that didn't load says so with Try again, once, and is asked for again after a change", async () => {
  let status = 500;
  dom.answers.push((path) => (path.startsWith("/api/outbox") ? { status, body: { entries: [{ id: "e1" }], total: 1 } } : undefined));
  const asked = () => dom.requests.filter(r => r.path.startsWith("/api/outbox")).length;
  assert.equal(core.listPage("outbox"), null);
  assert.match(core.listWaiting("outbox"), /Loading…/);
  await wait();
  assert.equal(core.listPage("outbox"), null);
  assert.match(core.listWaiting("outbox"), /Couldn't load this\. <button[^>]*data-action="list-retry" data-kind="outbox">Try again/);
  assert.equal(asked(), 1, "a redraw doesn't ask again");
  status = 200;
  core.setState(company());
  core.listPage("outbox");
  await wait();
  assert.equal(core.listPage("outbox").entries.length, 1);
});

test("a change saved while a list loads leaves the list to be asked for again", async () => {
  let go;
  const held = new Promise(done => { go = done; });
  dom.answers.push(async (path) => { if (!path.startsWith("/api/audit")) return undefined; await held; return { status: 200, body: { entries: [{ id: "a1" }], total: 1 } }; });
  core.listPage("audit");
  core.setState(company());
  go();
  await wait(); await wait();
  const asked = dom.requests.length;
  core.listPage("audit");
  assert.equal(dom.requests.length, asked + 1);
  await wait();
});

test("Client wants changes stays open with its words when the save fails", async () => {
  dom.answers.push((path) => (path.includes("pencil-response") ? "offline" : undefined));
  dom.byId["pencil-note"] = stubEl({ value: "Fix the quantities" });
  page.formOpen.pencilchanges = true;
  await actions["pencil-changes"](stubEl(), "j1");
  assert.equal(page.formOpen.pencilchanges, true);
  page.formOpen.pencilchanges = false;
});

test("a tick of tickBox and a file of keptFileInput are remembered; an agreement and a password never", () => {
  const form = { dataset: { formKey: "f1" }, querySelectorAll: () => [] };
  const box = (type, data, over = {}) => ({ type, dataset: data, value: "1", checked: true, id: "", closest: (sel) => (sel === "[data-form-key]" ? form : null), removeAttribute() {}, getAttribute: () => null, ...over });
  assert.doesNotMatch(forms.tickBox({ form: "f1", name: "ai", id: "x", label: "Names <us>" }), / checked/);
  say("input", box("checkbox", { field: "ai", keep: "" }));
  say("input", box("checkbox", { field: "accept_terms" }));
  say("input", box("password", { field: "password" }, { value: "secret" }));
  assert.deepEqual(forms.formDraft.f1, { ai: "1" });
  const html = forms.tickBox({ form: "f1", name: "ai", id: "x", label: "Names <us>" });
  assert.match(html, /data-keep value="1" checked> Names &lt;us&gt;/);
  say("input", box("checkbox", { field: "ai", keep: "" }, { checked: false }));
  assert.doesNotMatch(forms.tickBox({ form: "f1", name: "ai", id: "x", label: "", checked: true }), / checked/, "unticked stays unticked");
  const file = { name: "coi.pdf" };
  say("input", box("file", { keepFile: "file" }, { files: [file] }));
  assert.equal(forms.chosenFile("f1", "file"), file);
  forms.clearForm("f1");
  assert.equal(forms.chosenFile("f1", "file"), null);
});

test("agreements and confirmations are never drawn with tickBox", async () => {
  const { readFileSync } = await import("node:fs");
  const src = (f) => readFileSync(new URL(`../../static/js/${f}`, import.meta.url), "utf8");
  for (const f of ["views/auth.js", "views/settings.js"]) assert.doesNotMatch(src(f), /tickBox/, f);
});

test("hours are taken as 7.5 only: a comma, a colon and a minus are asked about", () => {
  for (const bad of ["7,5", "7:30", "-8", "8h"]) assert.deepEqual(Object.keys(checkFields({ h: bad }, { h: "hours" })), ["h"], bad);
  for (const good of ["7.5", "8", ".5", ""]) assert.deepEqual(checkFields({ h: good }, { h: "hours" }), {}, good);
});

test("the Inbox draws the job and kind picked on a card after a redraw", () => {
  const jobs = [{ id: "j1", name: "Elm", invoices: [] }, { id: "j2", name: "Oak", invoices: [] }];
  const item = { id: "inb-1", status: "new", kind: "note", source: "paste", subject: "Note", body: "x", received_at: "2026-12-23T10:00:00+00:00", file_ids: [], suggested_job_id: "" };
  core.setState(company({ jobs, inbox: [item] }));
  page.setLocation?.("inbox", null, null);
  const card = () => { const html = views.inbox(); return html.slice(html.indexOf('id="inb-job-inb-1"')); };
  assert.doesNotMatch(card().split("</select>")[0], /value="j2" selected/);
  say("change", stubEl({ id: "inb-job-inb-1", value: "j2" }));
  say("change", stubEl({ id: "inb-kind-inb-1", value: "photo" }));
  assert.match(card().split("</select>")[0], /value="j2" selected/);
  assert.match(card(), /value="photo" selected/);
});

test("a control known by data-key alone is found again after a redraw", () => {
  assert.deepEqual(focusSignature({ tagName: "INPUT", dataset: { todoDue: "task", key: "task-1" } }), { tag: "input", data: { todoDue: "task", key: "task-1" } });
  assert.equal(focusSignature({ tagName: "A", dataset: {} }), null);
});

test("Back answers an open question with Cancel, and says when there is none", () => {
  const got = [];
  assert.equal(cancelConfirm(), false);
  dom.bySelector["dialog.confirm-dialog[open]"] = { dispatchEvent: (e) => got.push(e.type) };
  assert.equal(cancelConfirm(), true);
  assert.deepEqual(got, ["cancel"]);
  delete dom.bySelector["dialog.confirm-dialog[open]"];
});
