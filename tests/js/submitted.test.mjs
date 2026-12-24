// A pay app submitted another way (Dec 24): its words (the same table as
// tests/test_submitted_another_way.py), the portal link, the figures as text to copy, and where the
// other way sits on Review & send. node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

installFakeDom();
globalThis.requestAnimationFrame ||= (fn) => fn();
await import("../../static/js/app-core.js");
const S = await import("../../static/js/submitted.js");
const { sendWaysHtml, sheetHtml, submittedHtml, outsideConfirmText, isRecorded, takesText, takesFieldsHtml } = await import("../../static/js/views/another-way.js");
const { setData, setMe, formOpen } = await import("../../static/js/state.js");
const { deleteDraftText } = await import("../../static/js/payapp-text.js");
const { invoicePill } = await import("../../static/js/format.js");
const { jobStatus, followUpDue } = await import("../../static/js/jobs.js");

test("how it went, in the server's words", () => {
  for (const [went, words] of [
    [{ how: "portal", name: "Textura", confirmation: "123" }, "Submitted through Textura on Dec 24, 2026, confirmation 123"],
    [{ how: "portal" }, "Submitted through their portal on Dec 24, 2026"],
    [{ how: "paper" }, "Submitted on paper on Dec 24, 2026"],
    [{ how: "own_email" }, "Submitted by email outside Duracash on Dec 24, 2026"],
    [{ how: "other", name: "Fax" }, "Submitted another way (Fax) on Dec 24, 2026"],
    [{ how: "other" }, "Submitted another way on Dec 24, 2026"],
  ]) assert.equal(S.submittedText({ submitted: { ...went, on: "2026-12-24" } }), words);
  assert.equal(S.submittedText({ sent_on: "2026-12-24" }), "");
  assert.equal(S.wentText({ sent_on: "2026-12-24" }), "sent Dec 24, 2026");
  assert.equal(S.wentText({ sent_on: "2026-12-24", submitted: { how: "paper", on: "2026-12-24" } }), "submitted on paper Dec 24, 2026");
  assert.match(invoicePill({ status: "sent", submitted: { how: "paper" } }), />Submitted</);
  assert.match(invoicePill({ status: "sent" }), />Sent</);
});

test("only a plain web address becomes a link, and it shows its host", () => {
  for (const bad of ["javascript:alert(1)", "data:text/html,x", "https://u:p@a.example.com", "a.example.com", "", null]) assert.equal(S.safePortal(bad), null, String(bad));
  const html = S.portalLinkHtml({ takes_payapps: "portal", portal_name: "Tex&amp;tura", portal_url: "https://a.example.com/?a=1&amp;b=2" });
  assert.match(html, /href="https:\/\/a\.example\.com\/\?a=1&amp;b=2" target="_blank" rel="noopener noreferrer">Open Tex&amp;tura</);
  assert.match(html, />a\.example\.com</);
  assert.equal(S.portalLinkHtml({ takes_payapps: "portal", portal_url: "javascript:alert(1)" }), "");
  assert.equal(S.portalLinkHtml({ portal_url: "https://a.example.com" }), "", "a client who takes email has no portal");
});

const row = (over = {}) => ({ item: "1", description: "Rough", scheduled: 1800000, previous: 0, this_period: 540005, stored: 0, to_date: 540005, pct: 30, balance: 1259995, retainage: 54001, ...over });
const summary = { original: 1800000, net_co: 0, unsigned_co: 0, contract_to_date: 1800000, completed: 540005, retainage: 54001, stored: 0, earned: 486004, previous: 0, due: 486004, balance: 1313996 };

test("figures copy as plain numbers, exact to the cent", () => {
  for (const [cents, text] of [[0, "0.00"], [5, "0.05"], [-5, "-0.05"], [-120010, "-1200.10"], [123456789012, "1234567890.12"]]) assert.equal(S.plainFigure("previous", cents), text);
  assert.equal(S.plainFigure("pct", 30), "30");
  assert.equal(S.plainFigure("balance", null), "");
});

test("Copy all is one row a line, whatever is in the descriptions, and runs nothing in a spreadsheet", () => {
  const sheet = { rows: [row({ description: "Tab\there\nand \"there\"" }), row({ item: "=1+1", description: "\"quoted" })], totals: row({ item: undefined, description: undefined }) };
  const lines = S.sheetTsv(sheet).split("\n").map(l => l.split("\t"));
  assert.equal(lines.length, 4);
  assert.ok(lines.every(l => l.length === 10));
  assert.deepEqual(lines[0].slice(0, 5), ["Item", "Description", "Scheduled value", "Previous", "This period"]);
  assert.equal(lines[1][1], "Tab here and \"there\"");
  assert.equal(lines[2][0], "'=1+1");
  assert.equal(lines[2][1], "'\"quoted");
  assert.equal(lines[3][1], "Totals");
  const plain = S.sheetTsv({ rows: [row({ scheduled: null })], totals: row({ scheduled: null }) }).split("\n");
  assert.equal(plain[0], "Item\tDescription\tAmount");
});

test("each figure is a button that copies the plain number, and what is typed is escaped", () => {
  const html = sheetHtml({ rows: [row({ description: "<img src=x>" })], totals: row(), summary }, "inv-1");
  assert.match(html, /data-copy="5400\.05"[^>]*aria-label="Copy This period: \$5,400\.05"/);
  assert.match(html, /data-action="copy-sheet"/);
  assert.doesNotMatch(html, /<img/);
  assert.doesNotMatch(html, /worked out line by line/);
  assert.match(sheetHtml({ rows: [row()], totals: row(), summary: { ...summary, retainage: 1 } }, "inv-1"), /worked out line by line/);
});

const job = (payer = {}) => ({ id: "job-1", name: "Elm", payer: { name: "Elm GC", ap_email: "ap@elm.example", ...payer }, records: [], invoices: [] });
const inv = (over = {}) => ({ id: "inv-1", number: "PA-1", amount_cents: 486004, status: "awaiting_approval", email_preview: { stamp: "s1" }, ...over });

test("beside Send for a client who takes email; first, with the email in a fold, for a portal or paper client", () => {
  setMe({ perms: ["send_payapps"], role: "member" });
  setData({ jobs: [], files: [], payers: [] });
  const ways = { blocked: false, email: "EMAIL", button: "SEND" };
  const email = sendWaysHtml(job(), inv(), ways);
  assert.ok(email.indexOf("SEND") < email.indexOf("I submitted it another way"));
  assert.doesNotMatch(email, /Record as submitted/);
  formOpen["outside-inv-1"] = true;
  assert.match(sendWaysHtml(job(), inv(), ways), /data-action="submit-another-way"[^>]*data-reviewed="s1"/);
  formOpen["outside-inv-1"] = false;
  for (const [payer, words] of [[{ takes_payapps: "portal", portal_name: "Textura" }, "takes pay apps through Textura"], [{ takes_payapps: "paper" }, "takes pay apps on paper"]]) {
    const html = sendWaysHtml(job(payer), inv(), { ...ways, blocked: true });
    assert.ok(html.includes(words));
    assert.match(html, /data-action="submit-another-way"[^>]*data-blocked="1"/);
    assert.ok(html.indexOf("Record as submitted") < html.indexOf("Email it instead") && html.indexOf("Email it instead") < html.indexOf("SEND"));
  }
  setMe({ perms: ["manage_jobs"], role: "member" });
  assert.equal(sendWaysHtml(job({ takes_payapps: "paper" }), inv(), ways), "EMAILSEND");
});

test("the confirm, the page once it is recorded, and what to do in the portal", () => {
  const v = { how: "portal", portal: "Textura", on: "2026-12-24", confirmation: "9" };
  assert.equal(outsideConfirmText(inv(), v), "Record PA-1 for $4,860.04 as submitted through Textura on Dec 24, 2026, confirmation 9? It locks the figures. Duracash emails nobody.");
  const went = inv({ status: "sent", submitted: { how: "portal", name: "Textura", on: "2026-12-24", at: "2026-12-24T15:00:00Z", by: "Pat" } });
  const html = submittedHtml(job(), went);
  assert.match(html, /can't tell whether the client has it/);
  assert.doesNotMatch(html, /delivered|opened it/);
  const told = (what) => `Elm GC is emailed that ${what} is withdrawn.`;
  assert.match(S.withdrawText(went, told), /^Duracash didn't email it, so nobody is told: withdraw it in Textura yourself\.$/);
  assert.match(S.reviseText({ submitted: { how: "paper" } }, "So far."), /withdraw it with the client yourself, then submit the corrected one/);
  assert.match(deleteDraftText({ invoices: [inv({ revisions: [{ submitted: went.submitted }] })] }), /nobody is told: withdraw it in Textura yourself/);
  assert.doesNotMatch(deleteDraftText({ invoices: [inv()] }), /withdraw/);
});

test("taking it back looks at every version that went, whichever came first", () => {
  const told = (what) => `Elm GC is emailed that ${what} is withdrawn.`;
  const portal = { how: "portal", name: "Textura", on: "2026-12-22" }, emailed = { sent_at: "2026-12-20T15:00:00+00:00", sent_on: "2026-12-20" };
  const plain = inv({ status: "sent", ...emailed });
  assert.equal(S.withdrawText(plain, told), told("it"));
  assert.equal(S.reviseText(plain, "So far."), "So far.");
  // Emailed, corrected, submitted: the client holds the emailed one.
  const after = inv({ status: "sent", sent_at: "2026-12-22T12:00:00+00:00", sent_on: "2026-12-22", submitted: portal, revisions: [emailed] });
  const said = "The version submitted through Textura is still out: withdraw it in Textura yourself.";
  assert.equal(S.withdrawText(after, told), `${told("the version sent Dec 20, 2026")} ${said}`);
  // Submitted, corrected, emailed: the portal still holds one.
  const before = inv({ status: "sent", ...emailed, revisions: [{ submitted: portal }] });
  assert.equal(S.withdrawText(before, told), `${told("it")} ${said}`);
  assert.equal(S.reviseText(before, "So far."), `So far. ${said}`);
  // Two portals' worth, and the draft it became.
  const both = inv({ revisions: [{ submitted: portal }, { submitted: { how: "paper" } }] });
  assert.match(S.withdrawText(both, told), /withdraw it in Textura and with the client yourself/);
  assert.match(deleteDraftText({ invoices: [inv({ revisions: [emailed, { submitted: portal }] })] }), /The client is emailed that the version sent Dec 20, 2026 is withdrawn\. The version submitted through Textura is still out/);
});

test("proof is listed under the submission it was added to", () => {
  const first = { how: "portal", name: "Textura", confirmation: "111", on: "2026-12-20", at: "2026-12-20T15:00:00+00:00" };
  const now = { ...first, confirmation: "222", on: "2026-12-22", at: "2026-12-22T15:00:00+00:00" };
  const went = inv({ status: "sent", submitted: now, sent_at: now.at, revisions: [{ n: 1, submitted: first }] });
  const j = job();
  j.records = [{ id: "r1", label: "c111.pdf", proof_invoice_id: "inv-1", proof_submitted_at: first.at, added_at: "2026-12-23T15:00:00+00:00", file_ids: [] },
    { id: "r2", label: "old.pdf", proof_invoice_id: "inv-1", added_at: "2026-12-21T15:00:00+00:00", file_ids: [] }];   // from before it was noted
  const html = submittedHtml(j, went);
  assert.doesNotMatch(html, /c111\.pdf|old\.pdf|Add more proof/);
  assert.deepEqual(S.proofsOf(j, went, first).map(r => r.id), ["r1", "r2"]);
  j.records.push({ id: "r3", label: "c222.pdf", proof_invoice_id: "inv-1", proof_submitted_at: now.at, file_ids: [] });
  assert.match(submittedHtml(j, went), /c222\.pdf/);
});

test("the job's pill and the follow-up's date go by how it went and when it was recorded", () => {
  const out = (over) => ({ ...job(), change_orders: [], blockers: [], money: {}, ...over });
  const paper = { id: "a", status: "sent", sent_at: "2026-12-20T12:00:00+00:00", submitted: { how: "paper", on: "2026-12-20", at: "2026-12-24T15:00:00+00:00" } };
  assert.deepEqual(jobStatus(out({ invoices: [paper] })), ["Submitted", "amber"]);
  assert.deepEqual(jobStatus(out({ invoices: [paper, { id: "b", status: "sent" }] })), ["Sent", "amber"]);
  // A date noted on Dec 22 was about the pay app before: this one was recorded on Dec 24.
  const due = followUpDue(out({ invoices: [paper], expected_payment_on: "2027-02-02", contact_noted_at: "2026-12-22T15:00:00+00:00" }));
  assert.equal(due.due.toISOString(), "2026-12-27T12:00:00.000Z");
  assert.ok(followUpDue(out({ invoices: [paper], expected_payment_on: "2027-02-02", contact_noted_at: "2026-12-24T16:00:00+00:00" })).noted);
});

test("a save with no answer is known by what was typed", () => {
  const body = { how: "portal", name: " Tex  & tura ", confirmation: "9", on: "2026-12-24" };
  const kept = { how: "portal", name: "Tex &amp; tura", confirmation: "9", on: "2026-12-24" };
  assert.ok(isRecorded({ submitted: kept }, body));
  assert.ok(!isRecorded({ submitted: { ...kept, confirmation: "8" } }, body));
  assert.ok(!isRecorded({ status: "sent" }, body), "a colleague emailed it");
});

test("a waiver that went with a submitted pay app isn't one Duracash sent", async () => {
  const { jobLienCard } = await import("../../static/js/views/compliance.js");
  const html = jobLienCard({ job_id: "j", job: "Elm", state: "GA", supported: true, inputs: {}, saved: {}, deadlines: [],
    waiver_clocks: [{ what: "PA-1", went: "submitted on paper", sent_on: "2026-10-15", takes_effect: "2027-01-13" }] });
  assert.match(html, /Waivers out with the client, still unpaid:<ul class="plain-list"><li>PA-1, submitted on paper Oct 15, 2026/);
  assert.doesNotMatch(html, /Duracash sent/);
});

test("the Client playbook's boxes: the portal's only for a portal", () => {
  const f = (o) => `[${o.name}]`;
  assert.match(takesFieldsHtml({ id: "p1" }, f), /data-when="portal" hidden>\[portal_name\]/);
  assert.match(takesFieldsHtml({ id: "p1", takes_payapps: "portal" }, f), /data-when="portal">\[portal_name\]/);
  assert.equal(takesText({}), "By email");
  assert.match(takesText({ takes_payapps: "portal", portal_name: "GCPay" }), /^Through a portal: GCPay/);
});
