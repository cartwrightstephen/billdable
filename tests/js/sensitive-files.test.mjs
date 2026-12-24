// Security review, Nov 26 (H2, L1): payroll, time sheets, lien waivers and contracts are shown
// without a link to someone without "See payroll and sensitive documents"; the job file zip too.
// node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

installFakeDom();
globalThis.requestAnimationFrame = (f) => f();
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
const record = await import("../../static/js/views/job-record.js");
const daily = await import("../../static/js/views/daily.js");
const reg = await import("../../static/js/views/index.js");
const forms = await import("../../static/js/forms.js");
const comms = await import("../../static/js/views/communications.js");

const owner = { name: "Pat", company_id: "co-p", role: "owner" };
const field = { name: "Bob", company_id: "co-p", role: "member", perms: ["record_payments"] };
const office = { ...field, perms: ["record_payments", "sensitive_docs"] };
const files = [{ id: "f-pay", name: "wh-347.pdf", sensitive: true }, { id: "f-photo", name: "wall.jpg" }];
function as(me) {
  page.setMe(me);
  core.setState({ company: { name: "Pine" }, jobs: [], payers: [], inbox: [], email_log: [], files });
}

test("a sensitive file is a name without a link to someone without the permission", () => {
  as(field);
  assert.equal(core.mayOpenFile("f-pay"), false);
  assert.equal(core.mayOpenFile("f-photo"), true);
  const html = core.fileLink("f-pay", "wh-347.pdf");
  assert.doesNotMatch(html, /href=/);
  assert.match(html, /wh-347\.pdf <span class="sub">\(private\)<\/span>/);
  assert.match(core.fileLink("f-photo", "wall.jpg"), /<a href="\/api\/files\/f-photo" target="_blank" rel="noopener">wall\.jpg<\/a>/);
  assert.doesNotMatch(record.recordFiles({ file_ids: ["f-pay", "f-photo"] }), /api\/files\/f-pay/);
  assert.doesNotMatch(comms.attachmentsHtml({ attachments: ["f-pay"] }), /href=/);
});

test("an owner, or a profile given it, opens them", () => {
  for (const me of [owner, office]) {
    as(me);
    assert.equal(core.mayOpenFile("f-pay"), true);
    assert.match(core.fileLink("f-pay", "wh-347.pdf", "file-link"), /<a class="file-link" href="\/api\/files\/f-pay"/);
    assert.match(record.recordFiles({ file_ids: ["f-pay"] }), /href="\/api\/files\/f-pay"/);
  }
});

const rec = (over) => ({ id: "r1", kind: "note", label: "wk 47b", note: "", file_ids: [], added_at: "2026-12-01T12:00:00+00:00", ...over });
const jobWith = (records) => ({ id: "j1", name: "Oak job", code: "OAK", payer_id: "p1", closed: false, work_status: "in_progress", invoices: [], payments: [], change_orders: [],
  records, blockers: [], close_blockers: [], money: { contract_cents: 0, unbilled_completed_cents: 0, retainage_open_cents: 0, outstanding_cents: 0, billed_cents: 0, received_cents: 0 } });

test("Edit says a note is hidden instead of showing an empty box, and still sends the row", () => {
  page.setMe(field);
  for (const [r, section, box] of [
    [rec({ kind: "ticket", ticket_type: "delivery", label: "Delivery ticket: ABC #7", hidden: true }), "delivery", "delivery_what_0"],
    [rec({ kind: "conversation", label: "Conversation with Kim", hidden: true }), "conversation", "conversation_text_0"],
    [rec({ hidden: true }), "other", "other_note_0"]]) {
    const j = jobWith([r]);
    core.setState({ company: { name: "Pine" }, jobs: [j], payers: [{ id: "p1", name: "Oak Builders" }], inbox: [], daily_records: [], email_log: [], files: [] });
    const p = daily.recordPrefill(j, r);
    page.setLocation("daily");
    Object.assign(daily.daily, { checked: p.checked, open: p.open, rows: p.rows, editing: p.editing });
    forms.formDraft.daily = p.draft;
    const html = reg.views.daily();
    assert.match(html, /The text is hidden\. Reading it needs the permission/, section);
    assert.doesNotMatch(html, new RegExp(`name="${box}"`), section);
    const sent = daily.recordEntries(p.draft, [], p.editing, []);
    assert.deepEqual(sent.map(e => [e.section, e.record_id]), [[section, "r1"]]);
    // The same record with a note they may read has its box.
    daily.daily.editing = daily.recordPrefill(j, { ...r, hidden: undefined, note: "40 boxes" }).editing;
    assert.match(reg.views.daily(), new RegExp(`name="${box}"`), section);
  }
  forms.clearForm("daily");
  Object.assign(daily.daily, { checked: new Set(), open: new Set(), rows: { co: 1, crew: 1 }, editing: null });
});

test("the job records list says a record's text is hidden", () => {
  as(field);
  assert.match(record.recordGroupsHtml(jobWith([rec({ hidden: true })])), /text hidden/);
  assert.doesNotMatch(record.recordGroupsHtml(jobWith([rec({})])), /text hidden/);
});
