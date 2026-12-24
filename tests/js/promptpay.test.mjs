// Georgia prompt pay on the pay app, the job page and Record a payment (static/js/views/promptpay.js):
// what each status shows, the note wherever there is a date or interest, and who may change it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

installFakeDom();
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
const { promptPayPayAppHtml, promptPayJobHtml, acceptingLine, acceptingImportHtml, updateAcceptingImport, actions } = await import("../../static/js/views/promptpay.js");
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
  assert.match(acceptingImportHtml([{ invoice_id: "i1", ticked: false }]), /id="import-accept"[^>]*><\/p>/, "empty, and there for a tick to fill");
  const box = { textContent: "" }, real = document.getElementById;
  document.getElementById = (id) => (id === "import-accept" ? box : null);
  updateAcceptingImport([{ invoice_id: "i1", ticked: true }]);
  assert.match(box.textContent, /PA-01 may end your right/);
  updateAcceptingImport([{ invoice_id: "i1", ticked: false }]);
  assert.equal(box.textContent, "");
  document.getElementById = real;
  assert.equal(acceptingLine({ number: "PA-01", prompt_pay_view: { ...late, interest_cents: 0 } }), "");
  assert.equal(acceptingLine(undefined), "");
});

test("the Dashboard row opens the pay app at its dates, and the action table is whole", () => {
  assert.match(rowButtons({ kind: "prompt_pay", job_id: "ja", invoice_id: "i1", key: "prompt_pay:ja:i1", button: "See the dates", text: "" }, ["record_payments"]), /data-action="open-payapp".*data-focus="#prompt-pay-card"[\s\S]*Dismiss/);
  for (const name of ["prompt-pay-answer", "prompt-pay-save", "prompt-pay-dates", "prompt-pay-use-sent", "prompt-pay-copy"]) assert.equal(typeof actions[name], "function");
});

test("$0 comes back in the box, blank stays blank", () => {
  let { j, inv } = setUp({ ...late, entered: { ...late.entered, paid_cents: 0, withheld_cents: 0 } });
  let html = promptPayPayAppHtml(j, inv);
  assert.match(html, /id="ppdates-i1-cents"[^>]*value="\$?0\.00"/);
  assert.match(html, /id="ppdates-i1-held"[^>]*value="\$?0\.00"/);
  ({ j, inv } = setUp(late));
  html = promptPayPayAppHtml(j, inv);
  assert.doesNotMatch(html, /id="ppdates-i1-cents"[^>]*value="[^"]+"/);
});

test("a conditional 1% says so on the card and in the job's list", () => {
  const { j, inv } = setUp({ ...late, due_from: "contract", contract: { due: "2026-02-02", from: "job", words: "" }, interest_only_if: "only if they broke your contract's payment days willfully" });
  const only = /up to \$200\.00, only if they broke your contract(&#39;|')s payment days willfully/;
  assert.match(promptPayPayAppHtml(j, inv), only);
  assert.match(promptPayJobHtml(j), only);
  assert.doesNotMatch(promptPayJobHtml(j), /about/);
});

test("the client's payment terms aren't called the contract's", () => {
  const { j, inv } = setUp({ ...late, due_from: "client_terms", contract: { due: "2026-02-02", from: "client", words: "" } });
  assert.match(promptPayPayAppHtml(j, inv), /Payment due, from the client's payment terms/);
  assert.doesNotMatch(promptPayPayAppHtml(j, inv), /from your contract/);
});

test("nothing left to pay: why, no days late, no interest, never called due", () => {
  const { j, inv } = setUp({ ...late, status: "nothing_left", days_late: 0, interest_cents: 0, reminder: "", why: "Nothing is past due by what you entered: all of what is unpaid is held back or disputed." });
  const html = clean(promptPayPayAppHtml(j, inv));
  assert.match(html, /held back or disputed\./);
  assert.match(html, /The Act's date/);
  assert.doesNotMatch(html, /Payment due|Days late|Interest, an estimate|prompt-pay-copy/);
  assert.match(promptPayJobHtml(j), /all of what is unpaid is held back/);
  assert.doesNotMatch(promptPayJobHtml(j), /\d late|Due /);
});

test("a day before the pay app went asks if the money was for this work", () => {
  let { j, inv } = setUp(late);
  assert.doesNotMatch(promptPayPayAppHtml(j, inv), /-early"/);
  ({ j, inv } = setUp({ ...late, entered: { paid_on: "2026-02-10", paid_how: "x", paid_early: true }, early: "They were paid before this pay app went." }));
  const html = clean(promptPayPayAppHtml(j, inv));
  assert.match(html, /id="ppdates-i1-early"[^>]*checked/);
  assert.match(html, /They were paid before this pay app went\./);
});

test("Revise says the typed answers stay with the version that went, and Earlier versions shows them", async () => {
  const { promptPayReviseText, promptPayTypedHtml } = await import("../../static/js/views/promptpay.js");
  const saved = { paid_on: "2026-03-02", paid_how: "phone", withheld_cents: 5000, withheld_why: "backcharge for cleanup", entered_on: "2026-03-03", updated_by: "Pat" };
  assert.match(promptPayReviseText({ prompt_pay: saved }), /stay with that version, under Earlier versions\. Once it goes again, enter them again\./);
  assert.equal(promptPayReviseText({ prompt_pay: { entered_on: "2026-03-03" } }), "", "nothing was typed");
  assert.equal(promptPayReviseText({}), "");
  const html = clean(promptPayTypedHtml(saved));
  for (const words of [/Mar 2, 2026/, /phone/, /\$50\.00/, /backcharge for cleanup/]) assert.match(html, words);
  assert.equal(promptPayTypedHtml(undefined), "");
});
