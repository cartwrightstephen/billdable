// Paperwork, lien waivers and retainage on the page (Stephen's Oct 29 review): the job's Retainage
// card, Closeout's one row per pay app and per release, the waiver page's checks, and Before you
// send's list of files. node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

const dom = installFakeDom();
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
const reg = await import("../../static/js/views/index.js");
const { moneyCardHtml, retainagePctText } = await import("../../static/js/views/job-money.js");
const { waiverRows } = await import("../../static/js/views/closeout.js");
const { beforeYouSendHtml, recordWaiverKind, setWaiverForms } = await import("../../static/js/views/paperwork.js");
const { retainageFacts, daysAgoText, waiverStageText } = await import("../../static/js/jobs.js");

const money = { contract_total_cents: 1000000, billed_cents: 900000, collected_cents: 900000, outstanding_cents: 0, unbilled_completed_cents: 0,
  retainage_held_cents: 100000, retainage_released_cents: 40000, retainage_open_cents: 60000, contract_cents: 1000000,
  approved_co_cents: 0, pending_co_cents: 0, short_paid_cents: 0 };
const job = (over = {}) => ({
  id: "j1", name: "Pine porch", address: "5 Pine St, Atlanta, GA 30307", payer: { name: "Lee GC", approver: "Dee", ap_email: "ap@lee.example", follow_up_days: 7 },
  payer_id: "p1", retainage_pct: 10, work_status: "complete", completed_at: "2026-10-01T12:00:00+00:00", money, records: [], change_orders: [],
  invoices: [
    { id: "i1", number: "PA-1", status: "paid", amount_cents: 450000, retainage_cents: 50000, waiver_due: true, waiver_sent: true, waiver_kind: "unconditional_progress", waiver_sent_at: "2026-10-05T12:00:00+00:00" },
    { id: "i2", number: "PA-2", status: "paid", amount_cents: 450000, retainage_cents: 50000, waiver_due: true, waiver_sent: false,
      waiver_stages: { conditional: { kind: "conditional_final", status: "Sent" }, unconditional: { kind: "unconditional_progress", status: "Needed" } } },
    { id: "i3", number: "PA-3", status: "void", amount_cents: 1, retainage_cents: 5 },
  ],
  retainage_chases: 2, last_retainage_chase_at: "2026-10-20T12:00:00+00:00",
  retainage_payments: [{ amount_cents: 40000, reference: "CHK-9", at: "2026-10-22T12:00:00+00:00", recorded_by: "Sam" }],
  retainage_waivers: [{ id: "rw-1", amount_cents: 40000, at: "2026-10-22T12:00:00+00:00", kind: "unconditional_progress", waiver_due: true, waiver_sent: false, on_file: false }],
  closeout_packet: [], closeout_missing: [],
  ...over,
});

test("retainage is one line in Money, its rate; there is no Retainage card (Yusuf, 10 Nov)", () => {
  core.setState({ company: { name: "Pine" }, jobs: [job()], payers: [], files: [] });
  const now = new Date("2026-10-30T12:00:00Z");
  const f = retainageFacts(job(), now);
  assert.deepEqual([f.pct, f.asked, f.doneDays, f.askedDays, f.payApps.map(i => i.number)], [10, 2, 29, 10, ["PA-1", "PA-2"]]);
  const html = moneyCardHtml(job());
  assert.match(html, /<div class="money-row retainage-rate"><span class="label">Retainage<\/span><span>10%<\/span><\/div>\s*<\/details>/);
  assert.doesNotMatch(html, /retainage-card|Times asked|Pay apps holding it|Releases/);
  assert.deepEqual([retainagePctText({ retainage_pct: 0 }), retainagePctText({ retainage_pct: 5 }), retainagePctText({ retainage_pct: 7.5 }), retainagePctText({})], ["0%", "5%", "7.5%", "0%"]);
  assert.equal(daysAgoText(1), "1 day ago");
});

test("Closeout has a row for each pay app and each retainage release", () => {
  const rows = waiverRows(job());
  assert.deepEqual(rows.map(r => [r.label, r.due, r.kind]), [["PA-1", false, "unconditional_progress"], ["PA-2", true, "unconditional_progress"],
    ["Retainage released Oct 22, 2026", true, "unconditional_progress"]]);
  core.setState({ company: { name: "Pine" }, jobs: [job()], payers: [], files: [] });
  const html = reg.views.waivers();
  assert.match(html, /<th>Pay app<\/th>/);
  assert.match(html, /<th>Times asked<\/th>/);
  assert.equal((html.match(/Choose type and send/g) || []).length, 2);
});

test("the waiver page asks for the signed form before it sends, and says what the form must show", () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  setWaiverForms({ states: { GA: { name: "Georgia", citation: "O.C.G.A. § 44-14-366", forms: { unconditional_progress: "Interim Waiver and Release Upon Payment" }, notes: [] } }, other: { notes: ["No state form."] } });
  core.setState({ company: { name: "Pine", legal_name: "Pine Builders LLC" }, jobs: [{ ...job(), waiver_state: "GA" }], payers: [], files: [] });
  const view = reg.views["waiver-detail"];
  page.setLocation("waiver-detail", "j1");
  const html = view();
  assert.match(html, /Add the signed unconditional waiver to the job records, then send\./);
  assert.match(html, /data-waiver-kind="unconditional_progress"/);
  // Approve & send stays on and the server says why in place, as on the pay app page (Round 1 acceptance, item 18).
  assert.match(html, /data-action="waiver" data-id="j1" data-inv="i2">Approve & send/);
  for (const want of ["Pine Builders LLC", "Amount covered: $4,500.00", "Not released: the $600.00 retainage held to date on this job", "O.C.G.A. § 44-14-366",
    "Interim Waiver and Release Upon Payment", "Conditional, final payment: Sent"]) assert.ok(html.includes(want), want);
  assert.equal(waiverStageText({ kind: "", status: "After payment" }), "After payment");
  assert.match(html, /Not needed, or handed over outside Duracash/);
  assert.match(html, /data-action="waiver-not-needed" data-id="j1" data-inv="i2"/);
  assert.match(html, /data-waiver-for="i2"/, "a waiver taken for this row is tied to its pay app (B1)");
});

test("a signed waiver not said to be for a pay app asks which; one not needed shows its reason (B1, B2)", () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  const which = { kind: "unconditional_progress", status: "Which pay app?", record_label: "Lien waiver signed", record_id: "rec-9", by_kind: { unconditional_progress: { record_id: "rec-9", label: "Lien waiver signed", which: true } } };
  const j = job({ waiver_state: "GA", invoices: [
    { id: "i1", number: "PA-1", status: "paid", amount_cents: 450000, waiver_due: false, waiver_sent: false, waiver_not_needed: { reason: "Handed to Dee on site", by: "Pat" },
      waiver_stages: { conditional: { kind: "conditional_progress", status: "Sent" }, unconditional: { kind: "", status: "Not needed", reason: "Handed to Dee on site" } } },
    { id: "i2", number: "PA-2", status: "paid", amount_cents: 450000, waiver_due: true, waiver_sent: false, waiver_stages: { conditional: {}, unconditional: which } },
  ], retainage_waivers: [{ id: "rw-1", amount_cents: 40000, at: "2026-10-22T12:00:00+00:00", kind: "unconditional_progress", waiver_due: true, waiver_sent: false,
    on_file: false, waiver_which: true, waiver_record_label: "Lien waiver signed", waiver_record_id: "rec-9", by_kind: { unconditional_progress: { record_id: "rec-9", label: "Lien waiver signed", which: true } } }] });
  core.setState({ company: { name: "Pine" }, jobs: [j], payers: [], files: [] });
  const rows = waiverRows(j);
  assert.deepEqual(rows.map(r => [r.label, r.due, r.notNeeded, r.which]), [["PA-1", false, "Handed to Dee on site", false], ["PA-2", true, "", true],
    ["Retainage released Oct 22, 2026", true, "", true]]);
  page.setLocation("waiver-detail", "j1");
  const html = reg.views["waiver-detail"]();
  assert.match(html, /Lien waiver signed is in the job records\. More than one waiver is due/);
  // Each row has its own picker, with its own row chosen (the same waiver shows on both rows).
  assert.match(html, /<select id="wfor-rec-9-i2"[^>]*><option value="i2" selected>PA-2<\/option><option value="rw-1">Retainage released/);
  assert.match(html, /<select id="wfor-rec-9-rw-1"[^>]*><option value="i2">PA-2<\/option><option value="rw-1" selected>Retainage released/);
  assert.match(html, /data-action="waiver-for" data-id="j1" data-record="rec-9" data-row="i2" data-kind="unconditional_progress"/);
  assert.match(html, /data-action="waiver-for" data-id="j1" data-record="rec-9" data-row="rw-1" data-kind="unconditional_progress"/);
  // The reason box and its button sit in a form row, like every other form.
  assert.match(html, /<div data-form-key="wnn-i2">[^]*?<div class="form-row">[^]*?data-action="waiver-not-needed" data-id="j1" data-inv="i2"/);
  assert.match(html, /Not needed<\/span> Handed to Dee on site/);
  assert.match(html, /Not needed: Handed to Dee on site/, "the By pay app table says why");
  assert.doesNotMatch(html, /style=|onclick=/);
  assert.match(reg.views.waivers(), /<span class="pill">Not needed<\/span>/);
  assert.match(reg.views.waivers(), /<td>PA-1<\/td>\s*<td>—<\/td>/, "a Not needed row has no type to choose");
});

test("This waiver is for it reads its own row's picker, not the first one on the page", async () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  dom.byId["wfor-rec-9-i2"] = { value: "i2" };
  dom.byId["wfor-rec-9-rw-1"] = { value: "rw-1" };
  dom.requests.length = 0;
  await reg.actions["waiver-for"]({ dataset: { record: "rec-9", row: "rw-1", kind: "unconditional_progress" } }, "j1");
  const sent = dom.requests.find(r => r.path === "/api/jobs/j1/waiver-type/rec-9");
  assert.deepEqual(sent.body, { kind: "unconditional_progress", for_id: "rw-1" });
});

test("an older job-level waiver still owed is its own row, and a choice in Which pay app?", () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  const which = { kind: "unconditional_progress", status: "Which pay app?", record_label: "Waiver signed", record_id: "rec-7", by_kind: { unconditional_progress: { record_id: "rec-7", label: "Waiver signed", which: true } } };
  const j = job({ waiver_state: "GA", retainage_waivers: [], legacy_waiver: { on_file: false, which: true, record_label: "Waiver signed", record_id: "rec-7", by_kind: { unconditional_progress: { record_id: "rec-7", label: "Waiver signed", which: true } } },
    invoices: [{ id: "i2", number: "PA-2", status: "paid", amount_cents: 450000, waiver_due: true, waiver_sent: false, waiver_stages: { conditional: {}, unconditional: which } }] });
  core.setState({ company: { name: "Pine" }, jobs: [j], payers: [], files: [] });
  assert.deepEqual(waiverRows(j).map(r => [r.label, r.due, r.which]), [["PA-2", true, true], ["Earlier payment", true, true]]);
  page.setLocation("waiver-detail", "j1");
  const html = reg.views["waiver-detail"]();
  assert.match(html, /<select id="wfor-rec-7-job"[^>]*><option value="i2">PA-2<\/option><option value="job" selected>Earlier payment<\/option>/);
  assert.match(html, /data-action="waiver-for" data-id="j1" data-record="rec-7" data-row="job"/);
});

test("Before you send lists each file with Leave out or Put back, and warns of an unconditional waiver", () => {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner" });
  const records = [{ id: "r1", kind: "photo", label: "Porch", file_ids: ["f1", "f2"] }, { id: "r2", kind: "waiver", label: "Unconditional waiver", file_ids: ["f3"] },
    { id: "r3", kind: "supplier_invoice", label: "Lumber", file_ids: ["f4"] }];
  const files = [["f1", "a.jpg"], ["f2", "b.jpg"], ["f3", "w.pdf"], ["f4", "l.pdf"]].map(([id, name]) => ({ id, name }));
  const inv = { id: "d1", number: "PA-3", status: "awaiting_approval", excluded_file_ids: ["f2"], extra_record_ids: [],
    packet: [{ label: "Photos", attachments: [{ record_id: "r1" }] }, { label: "Conditional waiver", waiver_kind: "conditional_progress", attachments: [{ record_id: "r2" }] }],
    unconditional_attached: [{ record_id: "r2", label: "Unconditional waiver", why: "Pat said it is the unconditional waiver", extra: false, file_ids: ["f3"], file_names: ["w.pdf"] }] };
  const j = job({ records, invoices: [inv] });
  core.setState({ company: { name: "Pine" }, jobs: [j], payers: [], files });
  const html = beforeYouSendHtml(j, inv);
  assert.match(html, /a\.jpg<\/a>[\s\S]*data-op="exclude_file" data-target="f1">Leave out/);
  assert.match(html, /b\.jpg<\/a>[\s\S]*left out[\s\S]*data-op="include_file" data-target="f2">Put back/);
  assert.match(html, /<option value="r3">Lumber<\/option>/);
  assert.match(html, /An unconditional waiver is attached: Unconditional waiver/);
  assert.match(html, /data-action="send-override"/);
  assert.match(html, /What Lee GC needs to pay/);
  assert.equal(recordWaiverKind({ label: "Unconditional final waiver" }), "unconditional_final");
});

test("Add your legal name opens Settings, Company at the legal-name box (D2)", async () => {
  const { waiverChecklistHtml } = await import("../../static/js/views/paperwork.js");
  core.setState({ company: { name: "Pine" }, jobs: [job()], payers: [], files: [] });
  const html = waiverChecklistHtml(job(), "unconditional_progress");
  assert.match(html, /<button class="linkish tall" data-action="onb-go" data-view="company" data-focus="#co-legal-name">Add your legal name<\/button>/);
  assert.ok(reg.views.company, "the page it opens exists");
  assert.ok(!reg.views.settings);
});
