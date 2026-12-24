// The Dec 23 hunt's review: a pay app's sent day is the sender's own (sent_on) wherever the app
// shows it, whoever reads it; a change order signed on a US evening isn't counted a day later; and
// Compliance, Financials and the helper are asked with the person's own day. node --test tests/js
process.env.TZ = "America/New_York";

const { test } = await import("node:test");
const assert = (await import("node:assert/strict")).default;
const { installFakeDom } = await import("./fakedom.mjs");
installFakeDom();
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
const reg = await import("../../static/js/views/index.js");
const { sentDay, fmtWhen } = await import("../../static/js/format.js");
const { waitingText, coSignature } = await import("../../static/js/jobs.js");
const { sentPayAppRow } = await import("../../static/js/views/data.js");
const { signedText } = await import("../../static/js/views/payapps.js");
const { coSignedOn, coContractHtml } = await import("../../static/js/views/changeorders.js");
const { loadCompliance } = await import("../../static/js/views/compliance.js");
const { loadFinancials } = await import("../../static/js/views/financials.js");

const LATE = "2026-12-23T01:30:00+00:00";   // 8:30 pm on Dec 22 in Atlanta
const sent = { id: "i1", number: "PA-1", status: "sent", amount_cents: 100, sent_at: LATE, sent_on: "2026-12-22", lines: [], packet: [] };

// Read from a time zone where the clock already says Dec 23; the zone is put back after.
function inIstanbul(fn) {
  process.env.TZ = "Europe/Istanbul";
  try { return fn(); } finally { process.env.TZ = "America/New_York"; }
}

test("the sent day is the sender's, for a reader anywhere", () => {
  assert.equal(sentDay(sent), "2026-12-22");
  assert.equal(sentDay({ sent_at: LATE }), LATE, "from before it was kept: its time");
  assert.equal(sentDay({ sent_at: null }), "");
  inIstanbul(() => {
    assert.match(waitingText({ payer: { approver: "Sam" }, invoices: [sent] }, new Date("2026-12-24T00:00:00Z")), /Sent Dec 22, 2026;/);
    assert.match(sentPayAppRow({ ...sent, job_id: "j1", invoice_id: "i1", job: "Oak" }), /<td>Dec 22, 2026<\/td>/);
  });
});

test("a time beside a kept day is shown only where the two agree", () => {
  assert.match(fmtWhen(LATE, "2026-12-22"), /^Dec 22, 2026.*8:30/);
  inIstanbul(() => {
    assert.equal(fmtWhen(LATE, "2026-12-22"), "Dec 22, 2026");
    assert.match(fmtWhen(LATE, ""), /^Dec 23, 2026.*4:30/, "none kept: the time as before");
    assert.match(signedText({ name: "Ana Ruiz", approved_at: LATE, approved_on: "2026-12-22" }), / · Dec 22, 2026$/);
  });
});

test("a change order signed on a US evening counts for the earliest day it could be; a typed day as typed", () => {
  assert.equal(coSignedOn({ signature: { at: LATE } }), "2026-12-22");
  assert.equal(coSignedOn({ signed_evidence: { signed_on: "2026-12-23", signed_at: LATE } }), "2026-12-22", "DocuSign");
  assert.equal(coSignedOn({ signed_evidence: { signed_on: "2026-12-23", at: LATE } }), "2026-12-23", "typed");
  assert.equal(coSignedOn({ signed_evidence: { at: LATE } }), "2026-12-22");
  assert.equal(coSignedOn({ status: "approved", approved_at: LATE }), "2026-12-22");
  assert.equal(coSignedOn({ status: "approved", approved_at: "2026-12-23" }), "2026-12-23", "a day with no time is that day");
  assert.equal(coSignedOn({ status: "pending" }), "");
  // CO 1 signed online that evening, CO 2 on paper the same day: CO 2's contract sum counts CO 1.
  const first = { id: "c1", number: 1, status: "approved", amount_cents: 500_00, signature: { at: LATE } };
  const second = { id: "c2", number: 2, status: "approved", amount_cents: 100_00, signed_evidence: { signed_on: "2026-12-22" } };
  const html = coContractHtml({ change_orders: [first, second], money: { contract_cents: 1000_00, contract_total_cents: 1600_00 } }, second);
  assert.match(html, /\$1,600\.00/);
  assert.match(coSignature({ signed_evidence: { signer_name: "Kim", signed_on: "2026-12-23", signed_at: LATE, at: LATE, label: "x", by: "Pat" } }), /Kim, Dec 22, 2026/);
});

test("Compliance and Financials are asked with the person's own day", async () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  core.setState({ company: { name: "Pine" }, jobs: [], payers: [], inbox: [], email_log: [], email_log_total: 0 });
  const asked = {};
  globalThis.fetch = async (path, init = {}) => { asked[path] = (init.headers || {})["X-Duracash-Today"]; return { ok: false, status: 500, json: async () => ({}) }; };
  await loadCompliance(true);
  await loadFinancials();
  const today = core.dayHeader()["X-Duracash-Today"];
  assert.match(today, /^\d{4}-\d{2}-\d{2}$/);
  assert.deepEqual(asked, { "/api/compliance": today, "/api/financials": today });
  assert.equal(typeof reg.views.financials, "function");
});
