// What the pages say under Georgia's rules (Dec 24 red flags): the public owner's bond checklist and
// question, waiver words, the visit after the work is done, retainage, DBE and stored materials.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

installFakeDom();
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
const reg = await import("../../static/js/views/index.js");
const { loadCompliance } = await import("../../static/js/views/compliance.js");

const lienJob = (extra = {}) => ({ job_id: "ja", job: "Oak school", state: "GA", state_name: "Georgia", supported: true, statute: "s", counting: "c", waiver_note: "", tier: "contractor",
  owner: "", public: false, ask_owner: true, bond: [], bond_note: "", inputs: {}, saved: {}, waiver_clocks: [], later_records: [],
  deadlines: [{ key: "lien_claim", label: "File the claim of lien", cite: "x", status: "due_soon", file_by: "2027-01-29", last_day: "2027-01-29", counted: "2027-01-29", help: "", note: "" }], ...extra });
async function compliance(job, extra = {}) {
  page.setMe({ name: "Pat", company_id: "co-p", role: "owner", perms: ["company", "manage_jobs", "send_payapps", "send_waivers"] });
  core.setState({ company: { name: "Pine" }, jobs: [{ id: "ja", name: "Oak school", payer_id: "p1", invoices: [], payments: [], change_orders: [], closed: false }],
    payers: [{ id: "p1", name: "Northline" }], inbox: [], email_log: [], email_log_total: 0 });
  const reply = { types: [], tiers: [["owner", "Hired by the owner"], ["contractor", "Hired by the general contractor"]], owners: [["private", "A private owner"], ["public", "The state or a city"], ["federal", "The federal government"]],
    remind_days: [30], docs: [], requirements: [], jobs: job ? [job] : [], warnings: {}, not_legal_advice: "Not legal advice.", ...extra };
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => structuredClone(reply) });
  await loadCompliance(true);
  return reg.views.compliance();
}

test("lien dates: an owner nobody has said is asked, with the dates left up", async () => {
  const html = await compliance(lienJob());
  assert.match(html, /<strong>Who owns the property\?<\/strong> These dates are for private property/);
  assert.match(html, /File the claim of lien/);
  assert.match(html, /name="owner"|data-field="owner"/);
  assert.doesNotMatch(await compliance(lienJob({ ask_owner: false, owner: "private" })), /These dates are for private property/);
});

test("a public job shows the bond checklist in place of lien dates, and keeps the affidavit", async () => {
  const html = await compliance(lienJob({ public: true, owner: "public", ask_owner: false, bond_note: "Liens don't attach to public property in Georgia.",
    bond: [{ key: "copy", text: "Ask for a copy of the payment bond.", done: true }, { key: "exists", text: "Make sure there is one.", done: false }],
    deadlines: [{ key: "lien_claim", label: "File the claim of lien", cite: "x", status: "not_needed", public: true, note: "", help: "" },
      { key: "affidavit_nonpayment", label: "Affidavit of nonpayment", cite: "x", status: "due_soon", file_by: "2026-12-08", last_day: "2026-12-08", counted: "2026-12-08", help: "", note: "" }] }));
  assert.doesNotMatch(html, /File the claim of lien/);
  assert.match(html, /Affidavit of nonpayment/);
  assert.match(html, /data-key="copy" checked/);
  assert.match(html, /data-key="exists">/);
  assert.match(html, /payment bond/);
});

const { waiverSignedCardHtml, waiverSaidFields } = await import("../../static/js/views/waiversigned.js");
const gaJob = (extra = {}) => ({ id: "ja", waiver_georgia: true, closed: false, money: { retainage_open_cents: 0 }, ...extra });

test("a pay app with no word of a waiver asks; an answer shows, with the ways to end it", async () => {
  await compliance(null);
  const ask = waiverSignedCardHtml(gaJob(), { id: "i1", status: "sent", waiver_ask: true, waiver_out: false });
  assert.match(ask, /Was a lien waiver signed for this pay app/);
  assert.match(ask, />Answer</);
  assert.equal(waiverSignedCardHtml(gaJob({ waiver_georgia: undefined }), { id: "i1", status: "sent" }), "", "Georgia only");
  assert.equal(waiverSignedCardHtml(gaJob(), { id: "i1", status: "paid" }), "", "paid: nothing to ask");
  const back = waiverSignedCardHtml(gaJob(), { id: "i1", status: "void", waiver_ask: false, waiver_out: true,
    waiver_signed: { said: [{ answer: "yes", kind: "interim", dated_on: "2026-09-10", by: "Pat", at: "2026-09-12" }] } });
  assert.match(back, /Interim waiver signed, dated Sep 10, 2026/);
  assert.match(back, /its 90 days go on/);
  assert.match(back, /data-what="returned"/);
  const settled = waiverSignedCardHtml(gaJob(), { id: "i1", status: "void", waiver_out: false, waiver_signed: { said: [], settled: { what: "returned", by: "Pat", at: "2026-09-12" } } });
  assert.match(settled, /gave the waiver back, recorded by Pat/);
});

test("the kind and dates show only with a Yes", () => {
  assert.match(waiverSaidFields("k1"), /data-waiver-yes hidden/);
  const yes = waiverSaidFields("k2", {}, { kind: "conditional_final", answer: "yes" });
  assert.doesNotMatch(yes, /data-waiver-yes hidden/);
  assert.match(yes, /value="final" selected/);
});

test("a record after the work was done is shown and asked about", async () => {
  const later = { id: "d1", day: "2026-10-20", text: "Reset a grille", as: "", by: "" };
  const html = await compliance(lienJob({ later_records: [later] }));
  assert.match(html, /Oct 20, 2026: Reset a grille/);
  assert.match(html, /data-as="contract">Work under the contract</);
  assert.match(html, /data-as="repair">A repair or warranty visit</);
  const moved = await compliance(lienJob({ later_records: [{ ...later, as: "contract", by: "Pat" }], earlier_lien: { last_on: "2026-09-08", file_by: "2026-12-07" } }));
  assert.match(moved, /was to be filed by Dec 7, 2026/);
  assert.match(moved, /said by Pat/);
});

test("a DBE certification nobody has confirmed says Needs checking, there and under what clients need", async () => {
  const doc = { id: "cdoc-1", type: "dbe", type_label: "DBE certification", status: "needs_check", expires_on: "2027-06-30", days_left: 188 };
  const html = await compliance(null, { docs: [doc], requirements: [{ id: "creq-1", payer: "Northline", type_label: "DBE certification", status: "needs_check" }] });
  assert.equal((html.match(/pill amber">Needs checking</g) || []).length, 2);
  assert.match(html, /Every DBE firm is being rechecked \(49 CFR 26\.111\)/);
  assert.match(html, /data-action="compliance-doc-checked"/);
  const done = await compliance(null, { docs: [{ ...doc, status: "current", checked_on: "2026-12-20", checked_by: "Pat" }] });
  assert.match(done, /Confirmed with the certifier Dec 20, 2026, Pat/);
  assert.doesNotMatch(done, /Still certified/);
});

const S = await import("../../static/js/submitted.js");
const { sheetHtml } = await import("../../static/js/views/another-way.js");
const line = (over = {}) => ({ item: "1", description: "Duct", scheduled: 1000000, previous: 0, this_period: 0, stored: 0, to_date: 0, pct: 0, balance: 0, retainage: 0, stored_change: 0, stored_received: 0, stored_installed: 0, ...over });
const sums = { original: 1, net_co: 0, unsigned_co: 0, contract_to_date: 1, completed: 1, retainage: 0, stored: 30000, earned: 1, previous: 0, due: 1, balance: 1 };

test("Figures to copy says stored materials is a balance, with what came in and went out where known", () => {
  const known = line({ stored: 50000, stored_change: 50000, stored_received: 50000 });
  const html = sheetHtml({ rows: [known, line()], totals: known, summary: sums }, "i1");
  assert.match(html, /Copy Stored materials, balance now: \$500\.00/);
  assert.match(html, /Copy Stored materials received this period: \$500\.00/);
  assert.match(html, /Stored materials is a balance/);
  assert.doesNotMatch(html, /from your own records/);
  const mixed = line({ stored: 30000, stored_change: -20000, stored_received: null, stored_installed: null });
  const half = sheetHtml({ rows: [mixed], totals: mixed, summary: sums }, "i1");
  assert.match(half, /Copy Stored materials, change this period: -?\$?-?200\.00/);
  assert.doesNotMatch(half, /Copy Stored materials received/);
  assert.match(half, /from your own records/);
  assert.match(S.sheetTsv({ rows: [mixed], totals: mixed }).split("\n")[0], /Stored materials, balance now\t.*Stored materials, change this period\tStored materials received this period\tStored materials installed this period$/);
  assert.doesNotMatch(sheetHtml({ rows: [line()], totals: line(), summary: { ...sums, stored: 0 } }, "i1"), /Stored materials is a balance/);
});
