// What a save may do to the page once its answer is in is settled in one place (app-core.js post): the third Dec 24 review of
// kept typing. The browser's half, over every form that saves, is tests/e2e/saves.mjs. node --test tests/js
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { installFakeDom, stubEl } from "./fakedom.mjs";

const dom = installFakeDom();
const page = await import("../../static/js/state.js");
const forms = await import("../../static/js/forms.js");
const core = await import("../../static/js/app-core.js");
const { postAsking } = await import("../../static/js/views/takeoff.js");
const { postUnlessWaiverOut } = await import("../../static/js/views/waiversigned.js");
const { STILL, SEND_HEADER } = await import("../../static/js/sends.js");

const DIR = new URL("../../static/js/", import.meta.url);

// ----- a caller doesn't clear, close or go to another page by itself -----
const SAVES = /\b(?:post|postAsking|postUnlessWaiverOut|save|saveRow|saveWaiver)\(/;
const MOVES = /\b(?:clearForm|clearAllForms|nav|toggleForm|resetDaily)\(|\b(?:formOpen|formDraft)(?:\.\w+|\[[^\]]+\])\s*=(?!=)|delete formDraft/;
// Let off: these hold their form themselves, and ask before they touch the page.
const HOLD = {
  "views/daily.js saveRecord": /r\.mine/,
  "views/settings.js resetData": /return;/,   // the demo's button saves and stops there; anyone else's only opens the form
};
// What a function hands over as `then` runs only when post says so: taken out before looking.
function withoutThen(text) {
  for (let at; (at = text.search(/\bthen: (?:async )?\(?\w*\)? ?=>/)) >= 0;) {
    let n = text.indexOf("=>", at) + 2, deep = 0;
    for (; n < text.length; n++) {
      if ("({[".includes(text[n])) deep++;
      else if (")}]".includes(text[n]) && --deep < 0) break;
      else if (text[n] === "," && !deep) break;
    }
    text = text.slice(0, at) + text.slice(at, n).replace(/[^\n]/g, "") + text.slice(n);
  }
  return text;
}
// Each function or button's action of a file: from its first line to the next one's.
function parts(text) {
  const out = [];
  for (const line of withoutThen(text).split("\n")) {
    const m = line.match(/^(?:export )?(?:async )?function (\w+)|^(?:export )?const (\w+) =|^ {2}(?:async )?"?([\w-]+)"?(?:: |\()/);
    if (m || !out.length) out.push({ name: m ? m[1] || m[2] || m[3] : "", lines: [] });
    out[out.length - 1].lines.push(line.replace(/^\s*\/\/.*/, ""));
  }
  return out;
}
function movers(file, text, hold = HOLD) {
  return parts(text).flatMap(({ name, lines }) => {
    const from = lines.findIndex(l => SAVES.test(l)), rest = from < 0 ? "" : [lines[from].slice(lines[from].search(SAVES)), ...lines.slice(from + 1)].join("\n");
    if (!MOVES.test(rest)) return [];
    const why = hold[`${file} ${name}`];
    return why && why.test(rest) ? [] : [`${file} ${name}`];
  });
}

test("no caller of post() clears, closes or goes to another page by itself after a save", () => {
  assert.deepEqual(movers("x.js", `  "a": async (el, id) => {\n    const r = await post("/x");\n    if (r.ok) nav("job");\n  },\n  "b": () => nav("jobs"),`), ["x.js a"], "one that does is found");
  assert.deepEqual(movers("x.js", `  "a": async (el, id) => {\n    await post("/x", {}, { then: () => {\n      formOpen.x = false; nav("job", id);\n    } });\n  },\n  "b": () => nav("jobs"),`), [], "handed over, it is fine");
  assert.deepEqual(movers("x.js", `async function go() {\n  await postAsking("/x", {}); formOpen["x"] = false;\n}`), ["x.js go"]);
  const files = [...readdirSync(DIR).map(f => f), ...readdirSync(new URL("views/", DIR)).map(f => `views/${f}`)].filter(f => f.endsWith(".js") && f !== "app-core.js");
  const bare = files.flatMap(f => movers(f, readFileSync(new URL(f, DIR), "utf8"), {}));
  assert.deepEqual(Object.keys(HOLD).filter(k => !bare.some(b => b === k)), [], "none is let off that needn't be");
  assert.deepEqual(files.flatMap(f => movers(f, readFileSync(new URL(f, DIR), "utf8"))), []);
});

// ----- what post does with a late answer -----
const job = (id, name) => ({ id, name, invoices: [], payments: [], change_orders: [], records: [], sov_view: {}, money: {} });
const view = () => ({ company: { name: "Reyes" }, jobs: [job("j1", "Oak Kitchen"), job("j2", "Birch Porch")], payers: [], inbox: [], daily_records: [], email_log: [], email_log_total: 0, totals: {}, files: [] });
const signIn = (user = "u1") => { page.clearSession(); page.setMe({ id: user, company_id: "co-a", role: "owner", name: "Ann" }); core.setState(view()); page.setLocation("job", "j1"); };
let toasted = [], sent = [];
// The next save waits for what it is told: go(answer), or go("lost").
const hold = () => { let go; const gate = new Promise(r => { go = r; }); dom.answers = [async (path, init) => {
  if (!init || init.method !== "POST") return undefined;
  sent.push({ path, id: init.headers[SEND_HEADER], body: JSON.parse(init.body) });
  const a = await gate; if (a === "lost") throw new TypeError("no network"); return a;
}]; return (a = { status: 200, body: view() }) => go(a); };
const pay = (opts = {}) => core.post("/api/jobs/j1/match-payment", { amount_cents: 25000 }, { formKey: "match", close: "match", ...opts });
const type = (v = "250") => { page.formOpen.match = true; Object.assign(forms.formDraft.match ||= {}, { amount_cents: v }); };
const leave = () => { page.setLocation("history"); forms.clearAllForms(); };
const said = () => toasted.join(" | ");

beforeEach(() => {
  toasted = []; sent = []; dom.answers = [];
  dom.byId.toast = Object.defineProperty(stubEl(), "textContent", { set(t) { if (t) toasted.push(t); } });
  forms.clearAllForms(); signIn();
});

test("still on the form: it is cleared and closed, and the caller's own step runs", async () => {
  type(); const go = hold(); let ran = 0;
  const done = pay({ then: () => { ran++; } });
  go(); assert.equal((await done).mine, true);
  assert.deepEqual([ran, page.formOpen.match, (forms.formDraft.match || {}).amount_cents], [1, false, undefined]);
});

test("gone on: only a toast with its name, and the same form opened for another job stays", async () => {
  type(); const go = hold(); let ran = 0;
  const done = pay({ then: () => { ran++; } });
  leave(); type("99");
  go(); assert.equal((await done).mine, false);
  assert.deepEqual([ran, page.formOpen.match, forms.formDraft.match.amount_cents], [0, true, "99"]);
  assert.match(said(), /^\$250(\.00)? payment saved for Oak Kitchen\.$/);
  toasted = [];
  const no = hold(), next = pay();
  leave(); type("98");
  no({ status: 409, body: { error: "More than is open.", fields: { amount_cents: "Too much." } } }); await next;
  assert.match(said(), /^Not saved: your \$250(\.00)? payment for Oak Kitchen\. .*More than is open\./);
  assert.equal(forms.formErrors.match, undefined);
});

test("signed out meanwhile: the caller stops there, and nothing is said, asked or cleared", async () => {
  type(); const go = hold(); let ran = 0;
  const done = pay({ then: () => { ran++; } });
  signIn("u2"); type("7"); toasted = [];
  go();
  await assert.rejects(done, page.SessionEnded);
  assert.deepEqual([ran, said(), page.formOpen.match, forms.formDraft.match.amount_cents], [0, "", true, "7"]);
});

test("the same again while the first is on its way waits, and says so; another payment goes", async () => {
  type(); const go = hold(), done = pay();
  leave(); type();
  assert.equal(await pay(), undefined);
  assert.equal(said(), STILL); assert.equal(sent.length, 1);
  const other = core.post("/api/jobs/j1/match-payment", { amount_cents: 100 }, { formKey: "match" });
  await new Promise(r => setTimeout(r, 0));
  assert.equal(sent.length, 2);
  go(); await Promise.all([done, other]);
});

test("no answer, left, and entered again: the same id goes once more, and then a new one", async () => {
  type(); let go = hold(), done = pay();
  go("lost"); await done;
  leave(); type(); go = hold(); done = pay(); go(); await done;
  type(); go = hold(); done = pay(); go(); await done;
  const [a, b, c] = sent.map(s => s.id);
  assert.equal(b, a, "that one is still the first"); assert.notEqual(c, a, "this one is another");
});

test("no answer, and someone else enters the same: it is theirs, under its own id", async () => {
  type(); let go = hold(), done = pay();
  go("lost"); await done;
  signIn("u2"); type(); go = hold(); done = pay(); go(); await done;
  assert.notEqual(sent[1].id, sent[0].id);
});

test("a double tap is held back; the same button on another filling of its form isn't", async () => {
  const runs = []; let go; const wait = new Promise(r => { go = r; });
  const card = { dataset: { formKey: "match" } }, el = { dataset: { action: "match", id: "j1" }, closest: () => card };
  const run = () => { runs.push(1); return wait; };
  core.runAction(run, el); core.runAction(run, el);
  assert.equal(runs.length, 1);
  forms.clearForm("match");
  core.runAction(run, el);
  assert.equal(runs.length, 2);
  go();
});

test("whether it is another payment is asked only of the one who tapped, still on that form", async () => {
  const real = document.createElement; let asked = 0;
  document.createElement = (tag) => { if (tag === "dialog") asked++; return real ? real(tag) : stubEl(); };
  try {
    const same = { status: 409, body: { error: "$250.00 (88) is already recorded.", same_payment: true } };
    for (const [path, key, name] of [["match-payment", "match", "payment"], ["retainage-paid", "retpay", "retainage payment"]]) {
      let go = hold(), done = postAsking(`/api/jobs/j1/${path}`, { amount_cents: 25000 }, { formKey: key, close: key });
      leave(); toasted = []; go(same); await done;
      assert.match(said(), new RegExp(`^Not (saved|recorded): your .*${name} for Oak Kitchen\\. .*already recorded`));
      go = hold(); done = postAsking(`/api/jobs/j1/${path}`, { amount_cents: 25100 }, { formKey: key, close: key });
      signIn("u2"); toasted = []; go(same);
      await assert.rejects(done, page.SessionEnded);
      assert.equal(said(), "");
      signIn();
    }
    assert.equal(asked, 0);
    assert.equal(sent.length, 4, "and none is sent again as another payment");
  } finally { document.createElement = real; }
});

test("whether to go on with a waiver still out is asked only of the one who tapped, still on that page; a date saved since is told by name", async () => {
  const real = document.createElement; let asked = 0;
  document.createElement = (tag) => { if (tag === "dialog") asked++; return real ? real(tag) : stubEl(); };
  try {
    const stop = { status: 409, body: { error: "As far as Duracash knows, the client still holds a lien waiver.", waivers_stop: true } };
    for (const [path, opts, name] of [["/api/jobs/j1/delete", {}, "record"], ["/api/jobs/j1/edit", { formKey: "editjob", close: "editjob" }, "change"], ["/api/compliance/liens/j1", { formKey: "lien-j1" }, "lien deadlines"]]) {
      let moved = 0, go = hold(), done = postUnlessWaiverOut(path, { a: path }, { ...opts, then: () => { moved++; } });
      leave(); toasted = []; go(stop); assert.equal((await done).mine, false);
      assert.match(said(), new RegExp(`^Not (saved|deleted): your ${name} for Oak Kitchen\\. .*still holds a lien waiver`));
      go = hold(); done = postUnlessWaiverOut(path, { a: `${path}2` }, opts);
      signIn("u2"); toasted = []; go(stop);
      await assert.rejects(done, page.SessionEnded);
      assert.deepEqual([said(), moved], ["", 0]);
      signIn();
    }
    assert.equal(asked, 0); assert.equal(sent.length, 6, "and nothing goes again");
    const go = hold(), done = postUnlessWaiverOut("/api/compliance/liens/j1", { waiver_signed_on: "2026-10-01" }, { formKey: "lien-j1" });
    leave(); toasted = [];
    go({ status: 409, body: { error: "The waiver date saved here has changed since this page was opened.", fields: { waiver_signed_on: "Open the page again." } } }); await done;
    assert.match(said(), /^Not saved: your lien deadlines for Oak Kitchen\. .*has changed since/);
    assert.equal(forms.formErrors["lien-j1"], undefined);
  } finally { document.createElement = real; }
});

test("an answer about the retainage's waiver has its job in its form's name", async () => {
  const { waiverSignedCardHtml } = await import("../../static/js/views/waiversigned.js");
  page.setMe({ id: "u1", company_id: "co-a", role: "owner", name: "Ann", perms: ["send_waivers"], job_actions: ["waiver-signed"] });
  const card = (id) => waiverSignedCardHtml({ ...job(id, id), waiver_georgia: true, money: { retainage_open_cents: 100 }, retainage_waiver_list: [] }, null);
  assert.match(card("j1"), /data-form="waiver-said-retainage-j1-new"/);
  assert.match(card("j2"), /data-form="waiver-said-retainage-j2-new"/);
});

// The last check of Dec 25: an id kept after a lost answer is only for the same thing added again, while it is still there.
const lose = async (path, body, opts = {}) => { const go = hold(), done = core.post(path, body, opts); go("lost"); await done; leave(); };
const save = async (path, body, opts = {}) => { const go = hold(), done = core.post(path, body, opts); go(); await done; leave(); };
const ids = (path) => sent.filter(s => s.path === path).map(s => s.id);

test("no answer, a setting changed, and changed back: each is its own save", async () => {
  for (const [path, a, b] of [["/api/company", { license: "A1" }, { license: "B2" }], ["/api/compliance/settings", { remind_days: "40" }, { remind_days: "45" }],
    ["/api/tasks/assign", { id: "t", to: "bo" }, { id: "t", to: "maria" }], ["/api/jobs/j1/revise/i1", { reason: "Wrong" }, { reason: "Other" }]]) {
    await lose(path, a, { formKey: "x" }); await save(path, b, { formKey: "x" }); await save(path, a, { formKey: "x" });
    assert.equal(new Set(ids(path)).size, 3, path);
  }
});

test("no answer, another payment, and the first again: still the first one", async () => {
  const path = "/api/jobs/j1/match-payment";
  await lose(path, { amount_cents: 25000 }, { formKey: "match" }); await save(path, { amount_cents: 10000 }, { formKey: "match" });
  await save("/api/jobs/j2/payment-take-off", { payment_id: "p9" });   // another job's
  await save("/api/jobs/j1/revise/i1", { reason: "x" });   // of the same job, and nothing to do with it
  await save(path, { amount_cents: 25000 }, { formKey: "match" });
  const [a, b, c] = ids(path);
  assert.equal(c, a); assert.notEqual(b, a);
});

test("no answer, taken back, and added again: a new one, the form left or not", async () => {
  for (const [path, body, back] of [["/api/jobs/j1/match-payment", { amount_cents: 25000 }, "/api/jobs/j1/payment-take-off"], ["/api/jobs/j1/add-co", { title: "Extra" }, "/api/jobs/j1/withdraw-co/c1"],
    ["/api/tasks", { title: "Call" }, "/api/tasks/t1/delete"], ["/api/compliance/docs", { number: "1" }, "/api/compliance/docs/d1/delete"], ["/api/team/invite", { email: "a@b.example" }, "/api/team/invites/i1/revoke"]]) {
    await lose(path, body, { formKey: "x" }); await save(back, {}); await save(path, body, { formKey: "x" });
    assert.equal(new Set(ids(path)).size, 2, path);
  }
  sent = [];
  let go = hold(), done = pay(); go("lost"); await done;
  go = hold(); done = core.post("/api/jobs/j1/payment-take-off", { payment_id: "p1" }); go(); await done;
  go = hold(); done = pay(); go(); await done;
  assert.equal(new Set(ids("/api/jobs/j1/match-payment")).size, 2);
});
