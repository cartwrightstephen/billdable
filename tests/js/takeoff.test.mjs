// A payment taken off (takeoff.js), and the pay app that waits for a signature on the To Do list
// (today.js, tasks.js). node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

const dom = installFakeDom();
const core = await import("../../static/js/app-core.js");
const page = await import("../../static/js/state.js");
const reg = await import("../../static/js/views/index.js");
const off = await import("../../static/js/views/takeoff.js");
const { rowButtons, assignSelect } = await import("../../static/js/today.js");
const { todoItems } = await import("../../static/js/tasks.js");
const { nextStep, jobStatus } = await import("../../static/js/jobs.js");
const { signatureWords } = await import("../../static/js/format.js");

const pay = { id: "pay-1", amount_cents: 250000, reference: "Check 88", matched_at: "2026-11-02T12:00:00", invoice_id: "i1" };
const gone = { id: "pay-0", amount_cents: 90000, reference: "Check 87", number: "PA-OAK-01", taken_off_at: "2026-11-03T12:00:00", taken_off_by: "Ana", taken_off_reason: "The check bounced", qbo_payment_id: "77" };
const job = (over = {}) => ({ id: "j1", name: "Oak porch", code: "OAK", payer_id: "p1", closed: false, invoices: [], payments: [pay], money: {}, ...over });
const signIn = (perms) => page.setMe({ name: "Pat", id: "u1", company_id: "co-p", role: perms ? "member" : "owner", ...(perms ? { perms } : {}) });

test("the button is there for whoever can record payments, and not on an imported payment or a finished job", () => {
  signIn();
  assert.match(off.takeOffButton(job(), pay), /data-action="takeoff-open" data-id="j1" data-payment="pay-1".*Take this payment off/);
  assert.match(off.takeOffButton(job(), { ...pay, id: "ret-1" }, true), /data-retainage="1"/);
  assert.equal(off.takeOffButton(job(), { ...pay, imported: true }), "");
  assert.equal(off.takeOffButton(job({ closed: true }), pay), "");
  signIn(["send_payapps"]);
  assert.equal(off.takeOffButton(job(), pay), "");
  signIn();
});

test("taking one off asks the server what changes, needs a reason, and sends it", async () => {
  signIn();
  const state = { company: { name: "Pine" }, jobs: [job()], payers: [], inbox: [], email_log: [] };
  core.setState(state);
  const sent = [];
  dom.answers = [(p, o) => {
    if (!p.endsWith("/payment-take-off")) return undefined;
    const body = JSON.parse(o.body);
    sent.push(body);
    return { status: 200, body: body.check_only ? { ...state, take_off: { changes: ["PA-OAK-01 goes back to Sent & <open>."] } } : state };
  }];
  const el = { dataset: { id: "j1", payment: "pay-1" } };
  await reg.actions["takeoff-open"](el, "j1");
  assert.deepEqual(sent, [{ payment_id: "pay-1", retainage: false, check_only: true }]);
  const html = off.paymentLineHtml(job(), pay);
  assert.match(html, /goes back to Sent &amp; &lt;open&gt;\./);
  assert.match(html, /Why it comes off/);
  assert.doesNotMatch(html, /data-action="takeoff-open"/);
  await reg.actions["takeoff-save"](el, "j1");
  assert.equal(sent.length, 1, "no reason: nothing sent");
  reg.actions["takeoff-cancel"]({ dataset: { form: "takeoff-j1-pay-1" } });
  assert.doesNotMatch(off.paymentLineHtml(job(), pay), /Why it comes off/);
});

test("one taken off stays listed with who, when and why, and QuickBooks' copy is named", () => {
  signIn();
  const html = off.takenOffLineHtml(job(), gone);
  assert.match(html, /Taken off.*\$900\.00.*Check 87/s);
  assert.match(html, /Ana, Nov 3, 2026: The check bounced/);
  assert.match(html, /QuickBooks may still show it/);
  assert.match(html, /data-action="takeoff-again"/);
  assert.match(off.takenOffLineHtml(job(), { ...gone, qbo_seen: { on: "2026-11-05", cents: 90000 } }), /QuickBooks still shows it \(\$900\.00, checked Nov 5, 2026\)/);
  const again = off.takenOffLineHtml(job(), { ...gone, again_at: "2026-11-06T12:00:00" });
  assert.match(again, /recorded again Nov 6, 2026/);
  assert.doesNotMatch(again, /takeoff-again|QuickBooks/);
  assert.doesNotMatch(off.takenOffLineHtml(job(), { ...gone, qbo_payment_id: "" }), /QuickBooks/);
});

const sign = { key: "sign:j1:i1:u1", kind: "sign", rank: 1, label: "To sign", text: "PA-OAK-01 for Oak porch needs your signature.", button: "Review & sign",
  job_id: "j1", job: "Oak porch", invoice_id: "i1", for_user: "u1", assignee_id: "u1", assignee_name: "Pat", ball_in_court: "us", due: "" };

test("the row to sign opens the signing form, is under Mine, and can't be handed to someone else", () => {
  assert.match(rowButtons(sign), /data-action="open-payapp" data-job="j1" data-inv="i1" data-focus="\.payapp-approvals">Review & sign</);
  assert.doesNotMatch(rowButtons(sign), /open-job/);
  const waits = { ...sign, key: "ready:j2:i2", kind: "ready", label: "Waiting for Ana's signature", rank: 2.2, for_user: undefined, assignee_id: "" };
  const items = todoItems({ jobs: [], today_rows: [waits, sign] }, {}, "2026-11-05");
  assert.deepEqual(items.map(i => i.key), [sign.key, waits.key], "most urgent first");
  assert.deepEqual(todoItems({ jobs: [], today_rows: [waits, sign] }, { who: "mine", meId: "u1" }, "2026-11-05").map(i => i.key), [sign.key]);
  const people = [{ id: "u1", name: "Pat" }, { id: "u2", name: "Ana" }];
  assert.equal(assignSelect(items[0], people), '<span class="todo-signer">Pat</span>');
  assert.match(assignSelect(items[1], people), /<select/);
});

test("the job page and its status wait for the signature too", () => {
  const draft = { id: "i1", number: "PA-OAK-01", status: "awaiting_approval", amount_cents: 100000, approval: { waiting: ["Ana", "Ben"] } };
  const j = job({ invoices: [draft], payer: { approver: "Dee", ap_email: "d@x.example" }, blockers: [], blocker_items: [] });
  assert.equal(nextStep(j), "PA-OAK-01 for $1,000.00 to Dee needs Ana's and Ben's signatures. Review & send once it is signed.");
  assert.equal(jobStatus(j)[0], "Waiting for signature");
  draft.approval.waiting = [];
  assert.match(nextStep(j), /is ready\. Review & send\.$/);
  assert.deepEqual([["A"], ["A", "B"], ["A", "B", "C"]].map(signatureWords), ["A's signature", "A's and B's signatures", "3 signatures"]);
});

// askConfirm's dialog, answered with the button whose words these are.
function answering(label, run) {
  const real = document.createElement, said = [];
  document.createElement = (tag) => {
    const el = real(tag), on = {};
    el.addEventListener = (name, fn) => { on[name] = fn; };
    el.showModal = el.close = el.remove = () => {};
    if (tag === "p") setTimeout(() => said.push(el.textContent), 0);
    if (tag === "button") setTimeout(() => { if (el.textContent === label) on.click(); }, 0);
    return el;
  };
  return Promise.resolve(run()).then(() => said).finally(() => { document.createElement = real; });
}

test("a payment that may be recorded already is asked about, and sent again only when it is another", async () => {
  signIn();
  const state = { company: { name: "Pine" }, jobs: [job()], payers: [], inbox: [], email_log: [] };
  for (const [label, times] of [["Cancel", 1], ["It's another payment", 2]]) {
    core.setState(state);
    const sent = [];
    dom.answers = Array(4).fill((p, o) => {
      if (!p.endsWith("/match-payment")) return undefined;
      sent.push(JSON.parse(o.body));
      return sent.at(-1).separate ? { status: 200, body: state } : { status: 409, body: { error: "$900.00 (88) is already recorded.", same_payment: true } };
    });
    const said = await answering(label, () => off.postAsking("/api/jobs/j1/match-payment", { amount_cents: 90000 }));
    assert.deepEqual([said[0], sent.length, sent.at(-1).separate], ["Your $900.00 payment for Oak porch: $900.00 (88) is already recorded.", times, times === 2 ? true : undefined]);
  }
  dom.answers = [];
});

test("the client's changes said to be fixed: a button on the To Do row and the pay app while it waits", async () => {
  signIn();
  const { awaitsFix } = await import("../../static/js/jobs.js");
  const { approvalHtml } = await import("../../static/js/views/payapps.js");
  const draft = { id: "i1", job_id: "j1", number: "PA-1", status: "awaiting_approval", pencil_status: "corrections", pencil_note: "The address", amount_cents: 1,
    approval: { required: [{ id: "u2", name: "Ana", approved_at: "" }], waiting: ["Ana"] } };
  assert.equal(awaitsFix(draft), true);
  assert.match(approvalHtml(draft, "u1", true), /The client wants changes: The address\..*data-action="pencil-fixed" data-id="j1">Fixed, ask for signatures/s);
  assert.match(rowButtons({ kind: "ready", job_id: "j1", invoice_id: "i1", button: "Review & send", fix: "1" }), /data-action="pencil-fixed" data-id="j1"/);
  for (const over of [{ pencil_fixed: true }, { pencil_status: "agreed" }, { approval: { required: [], waiting: [] } }]) {
    assert.equal(awaitsFix({ ...draft, ...over }), false);
    assert.doesNotMatch(approvalHtml({ ...draft, ...over }, "u1", true), /pencil-fixed/);
  }
  assert.doesNotMatch(rowButtons({ kind: "ready", job_id: "j1", invoice_id: "i1", button: "Review & send" }), /pencil-fixed/);
});
