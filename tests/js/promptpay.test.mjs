// Georgia prompt pay on the pay app, the job page and Record a payment (static/js/views/promptpay.js):
// what each status shows, the note wherever there is a date or interest, and who may change it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

installFakeDom();
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
const { promptPayPayAppHtml, promptPayJobHtml, acceptingLine, acceptingImportHtml, actions } = await import("../../static/js/views/promptpay.js");
const { rowButtons } = await import("../../static/js/today.js");

const NOTE = "This is an estimate based on the Act. It is not legal advice.";
const late = { status: "late", why: "", hired: "contractor", entered: { paid_on: "2026-03-02", paid_how: "Phone & email" }, sent_on: "2026-02-20", notice: "printed",
  reasons: ["Due: 10 days from Mar 2, 2026."], cites: ["O.C.G.A. § 13-11-4(b)", "O.C.G.A. § 13-11-7(a)"],
  statute: { due: "2026-02-02", raw: "2026-01-31", moved: true, days: 10, note: "The 10th day is Sat, Jan 31, 2026." },
  due: "2026-02-02", due_from: "statute", days_late: 28, interest_cents: 20000, interest_why: "Estimate: 1% a month on $20,000.00.", reminder: "Hi Sam,\n\nWhen can we expect it?" };

function setUp(view, perms = ["manage_jobs", "record_payments"], job = {}) {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner", perms });
  const inv = { id: "i1", number: "PA-01", status: "sent", amount_cents: 2000000, prompt_pay_view: view };
  const j = { id: "ja", name: "Oak", payer_id: "p1", payer: { name: "Pine & Co" }, invoices: [inv], payments: [], change_orders: [], closed: false,
    prompt_pay_view: { state: "GA", saved: {}, missing: [], excluded: "", hired: "contractor", hired_from: "client" }, ...job };
  core.setState({ company: { name: "Pine" }, jobs: [j], payers: [{ id: "p1", name: "Pine & Co" }], inbox: [], email_log: [],
    prompt_pay_words: { not_legal_advice: NOTE, notice_line: "x", hired: [["owner", "The owner"], ["contractor", "The general contractor"]], property: [["commercial", "Not residential"]],
      owner: [["private", "A private owner"]], contract_from: [["payapp", "The pay app"]], pay_clause: [], rate_per: [["month", "a month"]] } });
  const shown = page.state.jobs[0];
  return { j: shown, inv: shown.invoices[0] };
}
const clean = (html) => { assert.doesNotMatch(html, /style=|onclick=|undefined|NaN|\bcustomer/i); return html; };

test("a late pay app: both days, days late, the estimate, what it rests on, and the note", () => {
  const { j, inv } = setUp(late);
  const html = clean(promptPayPayAppHtml(j, inv));
  assert.match(html, /28 days late/);
  assert.match(html, /Feb 2, 2026/);
  assert.match(html, /The 10th day itself[\s\S]*Jan 31, 2026/);
  assert.match(html, /Interest, an estimate[\s\S]*\$200\.00/);
  assert.ok(html.includes(NOTE));
  assert.match(html, /13-11-4\(b\)/);
  assert.match(html, /data-action="prompt-pay-copy"/);
  assert.match(html, /value="Phone &amp; email"/, "escaped once");
  assert.match(html, /When was Pine &amp; Co paid\?/);
});

test("the clock not started: no due date, and the owner's form offers the sent day without filling it", () => {
  let { j, inv } = setUp({ status: "not_started", why: "Clock not started: enter when they were paid", hired: "contractor", entered: {}, sent_on: "2026-02-20", reasons: [], cites: [] });
  let html = clean(promptPayPayAppHtml(j, inv));
  assert.match(html, /Clock not started: enter when they were paid/);
  assert.doesNotMatch(html, /Payment due|prompt-pay-use-sent/);
  assert.ok(html.includes(NOTE));
  ({ j, inv } = setUp({ status: "not_started", why: "Clock not started: enter when they received it", hired: "owner", entered: {}, sent_on: "2026-02-20", reasons: [], cites: [] }));
  html = clean(promptPayPayAppHtml(j, inv));
  assert.match(html, /Same day it was sent, Feb 20, 2026/);
  assert.doesNotMatch(html, /value="2026-02-20"/, "a suggestion, not an answer");
});

test("left out or not answered: why, and no figures", () => {
  let { j, inv } = setUp({ status: "excluded", why: "No prompt pay dates: a federal job." });
  let html = clean(promptPayPayAppHtml(j, inv));
  assert.match(html, /a federal job/);
  assert.doesNotMatch(html, /Due|Interest|\$/);
  ({ j, inv } = setUp({ status: "ask", missing: [{ key: "property", label: "the kind of property" }, { key: "owner", label: "who owns the property" }] }));
  assert.match(promptPayPayAppHtml(j, inv), /the kind of property and who owns the property/);
});

test("who may: a payments person enters the day but not the job's answers; neither, no form", () => {
  let { j, inv } = setUp(late, ["record_payments"]);
  assert.match(promptPayPayAppHtml(j, inv), /data-action="prompt-pay-dates"/);
  assert.doesNotMatch(promptPayPayAppHtml(j, inv), /prompt-pay-answer/);
  assert.doesNotMatch(promptPayJobHtml(j), /prompt-pay-save/);
  ({ j, inv } = setUp(late, ["manage_jobs"]));
  assert.match(promptPayPayAppHtml(j, inv), /data-action="prompt-pay-dates"/, "either permission");
  ({ j, inv } = setUp(late, []));
  assert.doesNotMatch(promptPayPayAppHtml(j, inv), /data-action="prompt-pay-dates"/);
});

test("the job page: its pay apps with the note, the questions, what is known already said", () => {
  const { j } = setUp(late);
  const html = clean(promptPayJobHtml(j));
  assert.match(html, /PA-01/);
  assert.match(html, /interest about \$200\.00/);
  assert.ok(html.includes(NOTE));
  assert.match(html, /From the client&#39;s type: The general contractor|From the client's type: The general contractor/);
  assert.equal(promptPayJobHtml({ ...j, closed: true }), "");
  const other = setUp(late, undefined, { invoices: [], prompt_pay_view: { state: "TN", saved: {}, missing: [], excluded: "No prompt pay dates: this job is in TN." } }).j;
  assert.doesNotMatch(promptPayJobHtml(other), /<select/, "nothing to answer for another state");
});

test("accepting a payment: one line, only while interest shows", () => {
  const { inv } = setUp(late);
  assert.equal(acceptingLine(inv), "Accepting a payment on PA-01 may end your right to interest on it.");
  assert.match(acceptingImportHtml([{ invoice_id: "i1" }]), /may end your right/);
  assert.equal(acceptingImportHtml([{ invoice_id: "i1", ticked: false }]), "");
  assert.equal(acceptingLine({ number: "PA-01", prompt_pay_view: { ...late, interest_cents: 0 } }), "");
  assert.equal(acceptingLine(undefined), "");
});

test("the Dashboard row opens the pay app at its dates, and the action table is whole", () => {
  assert.match(rowButtons({ kind: "prompt_pay", job_id: "ja", invoice_id: "i1", key: "prompt_pay:ja:i1", button: "See the dates", text: "" }, ["record_payments"]), /data-action="open-payapp".*data-focus="#prompt-pay-card"[\s\S]*Dismiss/);
  for (const name of ["prompt-pay-answer", "prompt-pay-save", "prompt-pay-dates", "prompt-pay-use-sent", "prompt-pay-copy"]) assert.equal(typeof actions[name], "function");
});
