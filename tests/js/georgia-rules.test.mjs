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
