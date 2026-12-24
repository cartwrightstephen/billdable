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

const w = (extra = {}) => ({ id: "v1", label: "Interim waiver dated Sep 10, 2026", live: true, answer: "yes", kind: "interim", dated_on: "2026-09-10", signed_on: "", date_known: true, went: true, by: "Pat", at: "2026-09-12", ended: null, filed_on: "", ...extra });
test("a pay app with no word of a waiver asks; each waiver shows by itself, with the ways to end it", async () => {
  await compliance(null);
  const ask = waiverSignedCardHtml(gaJob(), { id: "i1", status: "sent", waiver_ask: true, waiver_asks: [{ id: "v1", words: "sent Sep 12, 2026" }], waiver_versions: 1, waiver_out: false, waiver_list: [] });
  assert.match(ask, /Was a lien waiver signed for this pay app/);
  assert.match(ask, />Answer</);
  assert.equal(waiverSignedCardHtml(gaJob({ waiver_georgia: undefined }), { id: "i1", status: "sent" }), "", "Georgia only");
  assert.equal(waiverSignedCardHtml(gaJob(), { id: "i1", status: "paid" }), "", "paid: nothing to ask");
  const back = waiverSignedCardHtml(gaJob(), { id: "i1", status: "void", waiver_ask: false, waiver_out: true, waiver_list: [w()] });
  assert.match(back, /Interim waiver dated Sep 10, 2026/);
  assert.match(back, /still with the client/);
  assert.match(back, /gave it back[\s\S]*Another waiver replaced it/);
  const settled = waiverSignedCardHtml(gaJob(), { id: "i1", status: "sent", waiver_out: true,
    waiver_list: [w({ live: false, ended: { what: "replaced", by: "Pat", at: "2026-10-02", replaced_by: "Interim waiver dated Oct 1, 2026" } }), w({ id: "x1", label: "Interim waiver dated Oct 1, 2026" })] });
  assert.match(settled, /took another in its place \(Interim waiver dated Oct 1, 2026\), recorded by Pat Oct 2, 2026/);
  assert.equal(settled.split(">Change<").length - 1, 2, "both can be corrected");
  const again = waiverSignedCardHtml(gaJob(), { id: "i1", status: "sent", waiver_out: false, waiver_asks: [{ id: "v2", words: "submitted on paper Oct 5, 2026" }], waiver_versions: 2,
    waiver_list: [w({ live: false, ended: { what: "returned", by: "Pat", at: "2026-10-02", replaced_by: "" } })] });
  assert.match(again, /new lien waiver signed for the version submitted on paper Oct 5, 2026/);
  const no = waiverSignedCardHtml(gaJob(), { id: "i1", status: "void", waiver_out: false, waiver_list: [w({ answer: "no", live: false })] });
  assert.match(no, /No lien waiver was signed, recorded by Pat[\s\S]*>Change</);
});

test("the affidavit rows are each waiver's own", async () => {
  const row = (extra) => ({ key: "affidavit_nonpayment", label: "Affidavit of nonpayment", cite: "c", help: "", note: "", status: "due_soon", file_by: "2026-12-08", from: "waiver dated", from_on: "2026-09-10", ...extra });
  const html = await compliance(lienJob({ ask_owner: false, saved: { waiver_signed_on: "2026-10-01" }, deadlines: [row({ waiver: "i1:v1", about: "PA-1: waiver dated Thu, Sep 10, 2026", status: "done", done_on: "2026-11-20" }), row({ waiver: "typed:t1", about: "Waiver: waiver dated Thu, Oct 1, 2026", typed: true })],
    typed_ended: [{ waiver: "typed:t2", dated_on: "2026-08-01", by: "Pat" }] }));
  assert.match(html, /compliance-lien-undo" data-job="ja" data-key="affidavit_nonpayment" data-waiver="i1:v1"/);
  assert.match(html, /id="lien-done-ja-affidavit_nonpayment-typed-t1"/);
  assert.equal(html.split("Paid or given back<").length - 1, 1, "a pay app's own ends on its page");
  assert.match(html, /data-back="1" data-job="ja" data-waiver="typed:t2"/);
  assert.match(html, /This is another waiver: keep the one dated Oct 1, 2026 too/);
});

test("the retainage's card shows while a waiver is out, whatever is still held, and takes that nothing more is owed", () => {
  const j = (extra) => gaJob({ money: { retainage_open_cents: 0 }, retainage_waiver_list: [w({ id: "e:1" })], retainage_waiver_out: true, retainage_waiver_owed: true, ...extra });
  assert.match(waiverSignedCardHtml(j(), null), /Interim waiver dated Sep 10, 2026[\s\S]*gave it back/);
  assert.doesNotMatch(waiverSignedCardHtml(j(), null), /Nothing more is owed/, "the release pay app is unpaid");
  assert.match(waiverSignedCardHtml(j({ retainage_waiver_owed: false }), null), /data-what="settled"[^>]*>Nothing more is owed on it/);
  assert.match(waiverSignedCardHtml(j({ closed: true }), null), /gave it back/, "a finished job too");
  const ended = w({ id: "e:1", live: false, ended: { what: "settled", by: "Pat", at: "2026-10-02", replaced_by: "" } });
  assert.match(waiverSignedCardHtml(j({ retainage_waiver_out: false, retainage_waiver_owed: false, retainage_waiver_list: [ended] }), null), /nothing more is owed on it, recorded by Pat[\s\S]*still with the client/);
  assert.equal(waiverSignedCardHtml(j({ retainage_waiver_out: false, retainage_waiver_list: [] }), null), "");
});

test("the lien dates send the waiver date only when it was changed, with what the box showed", async () => {
  const { waiverBox } = await import("../../static/js/views/compliance.js");
  assert.deepEqual(waiverBox({ waiver_signed_on: "2026-10-01" }, "2026-10-01"), {});
  assert.deepEqual(waiverBox({}, "2026-10-01"), {});
  assert.deepEqual(waiverBox({ waiver_signed_on: "" }, "2026-10-01"), { waiver_signed_on: "", waiver_was: "2026-10-01" });
  assert.deepEqual(waiverBox({ waiver_signed_on: "2026-10-01", waiver_another: "on" }, "2026-10-01"), { waiver_signed_on: "2026-10-01", waiver_was: "2026-10-01", waiver_another: true });
});

test("Save dates sends only the boxes that were changed, each with what it was showing", async () => {
  const { lienBody } = await import("../../static/js/views/compliance.js");
  const was = { turn: 3, state: "GA", tier: "", owner: "public", first_furnished_on: "", last_furnished_on: "2026-11-01", noc_filed_on: "", contest_received_on: "2026-12-01", waiver_signed_on: "2026-10-01" };
  const same = { ...was, turn: undefined };
  assert.deepEqual(lienBody({ ...same }, was), { seen: 3, was: {} });
  assert.deepEqual(lienBody({ ...same, first_furnished_on: "2026-03-01", contest_received_on: "" }, was),
    { seen: 3, first_furnished_on: "2026-03-01", contest_received_on: "", was: { first_furnished_on: "", contest_received_on: "2026-12-01" } });
  assert.deepEqual(lienBody({ ...same, waiver_signed_on: "2026-11-22", waiver_another: "on" }, was), { seen: 3, was: {}, waiver_signed_on: "2026-11-22", waiver_was: "2026-10-01", waiver_another: true });
});

test("a refusal finds the button that was tapped on its own job and row", () => {
  const b = (dataset) => ({ dataset }), save = (job) => b({ action: "compliance-lien-save", job });
  assert.equal(core.sameButton(save("j2"), [save("j1"), save("j2")]).dataset.job, "j2");
  const row = (waiver, more = {}) => b({ action: "compliance-lien-undo", job: "j1", key: "affidavit_nonpayment", waiver, ...more });
  assert.equal(core.sameButton(row("typed:t2"), [row("typed:t1"), row("typed:t2")]).dataset.waiver, "typed:t2");
  assert.equal(core.sameButton(row("typed:t2"), [row("typed:t1")]), null, "gone: said in a toast, not on another row");
  assert.equal(core.sameButton(b({ action: "x", id: "a", seen: "1" }), [b({ action: "x", id: "a", seen: "2" })]).dataset.seen, "2");
  assert.equal(core.sameButton(b({ action: "x", id: "a", as: "" }), [b({ action: "x", id: "a", as: "contract" })]).dataset.id, "a");
});

test("a confirmed DBE certification can be changed and undone, by someone who may", async () => {
  const doc = { id: "d1", type: "dbe", type_label: "DBE certification", status: "current", issuer: "Certifier", checked_on: "2026-12-02", checked_by: "Pat", checks: 1 };
  const html = await compliance(null, { docs: [doc] });
  assert.match(html, /Confirmed with the certifier Dec 2, 2026, Pat/);
  assert.match(html, /data-form="cdoc-check-d1"[^>]*>Change</);
  assert.match(html, /data-action="compliance-doc-unchecked" data-id="d1"[^>]*>Undo</);
  page.formOpen["cdoc-check-d1"] = true;
  const open = await compliance(null, { docs: [doc] });
  assert.match(open, /data-action="compliance-doc-checked" data-id="d1">Save</);
  assert.match(open, /value="2026-12-02"/);
  page.formOpen["cdoc-check-d1"] = false;
});

test("before a retainage request goes, a final waiver that went with a paid one is named", async () => {
  const closeout = readFileSync(new URL("../../static/js/views/closeout.js", import.meta.url), "utf8");
  assert.match(closeout, /went with the retainage request of \$\{j\.retainage_waiver_again\}, which was paid/);
});

test("accepting a short pay with a waiver out says its days stop showing", async () => {
  const { shortPayCardHtml } = await import("../../static/js/views/job.js");
  const state = await import("../../static/js/state.js");
  state.formOpen["shortpay-i1"] = true;
  const i = { id: "i1", number: "PA-1", amount_cents: 100000, remaining_cents: 1000, waiver_out: true };
  assert.match(shortPayCardHtml(gaJob(), i), /stop showing its 90 days\. If you may still claim the rest, ask a Georgia attorney first/);
  assert.doesNotMatch(shortPayCardHtml(gaJob(), { ...i, waiver_out: false }), /90 days/);
  assert.match(shortPayCardHtml(gaJob({ retainage_waiver_out: true }), { ...i, waiver_out: false, retainage_release: { stage: "final" } }), /90 days/, "the request's waiver ends with its release");
  state.formOpen["shortpay-i1"] = false;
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

const jobsjs = await import("../../static/js/jobs.js");
const { waiverChecklistHtml } = await import("../../static/js/views/paperwork.js");
const { readFileSync } = await import("node:fs");

test("a Georgia waiver is never said to count only once the payment clears", async () => {
  await compliance(null);
  for (const kind of ["conditional_progress", "conditional_final"]) {
    const ga = jobsjs.waiverHint(kind, "GA");
    assert.doesNotMatch(ga, /only once|clears/);
    assert.match(ga, /90 days after its date/);
    assert.match(ga, /affidavit of nonpayment/);
    assert.match(jobsjs.waiverHint(kind, "NY"), /clears/, "other states keep theirs");
    assert.doesNotMatch(jobsjs.waiverHint(kind, "NY"), /Georgia|90 days/);
    assert.match(jobsjs.waiverHint(kind, ""), /In Georgia/, "no state on the job: both");
  }
  assert.equal(jobsjs.waiverHint("unconditional_progress", "GA"), jobsjs.waiverHint("unconditional_progress", "NY"));
  const j = (st) => ({ id: "ja", name: "Oak", address: "", payer: { name: "N" }, waiver_law: st, money: {} });
  const ga = waiverChecklistHtml(j("GA"), "conditional_progress");
  assert.doesNotMatch(ga, /only once the payment clears/);
  assert.match(ga, /90 days after its date/);
  assert.match(ga, /Don't sign anything that says you were paid in full until the money is in/);
  assert.match(waiverChecklistHtml(j("NY"), "conditional_progress"), /it counts only once the payment clears/);
  assert.doesNotMatch(waiverChecklistHtml(j("NY"), "conditional_progress"), /paid in full/);
  const none = waiverChecklistHtml(j(""), "conditional_progress");   // no state said: both, and Georgia never as "only once"
  assert.doesNotMatch(none, /only once/);
  assert.match(none, /In Georgia a signed waiver takes effect/);
});

test("the helper and the Georgia form notes give the three ways a waiver takes effect", () => {
  const read = (p) => JSON.parse(readFileSync(new URL(`../../helper/${p}`, import.meta.url), "utf8"));
  const notes = read("waiver_forms.json").states.GA.notes.join(" ");
  const find = (o) => (Array.isArray(o) ? o.map(find).find(Boolean) : o && typeof o === "object" ? (o.id === "what-waiver" ? o : Object.values(o).map(find).find(Boolean)) : null);
  const answer = find(read("answers.json")).answer;
  for (const text of [notes, answer]) {
    assert.match(text, /90 days/);
    assert.match(text, /acknowledg/);
    assert.match(text, /paid in full/);
    assert.match(text, /affidavit of nonpayment/);
    assert.doesNotMatch(text, /only takes effect if the payment clears/);
  }
});
