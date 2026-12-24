// The Payments page's QuickBooks import (R5-03): node --test tests/js
// Picking a pay app on a row that needs one, splitting a payment larger than its pay app, and what
// stays on the page after Record.
import { test } from "node:test";
import assert from "node:assert/strict";
import { canRecord, needsPick, pickPayApp, splitTooMuch, picksFrom, afterRecord, refreshOwed, whyText } from "../../static/js/payimport.js";

const cand = (n, owed = 100000) => ({ job_id: `j${n}`, job: `Job ${n}`, invoice_id: `inv-${n}`, number: `PA-J${n}-01`, owed_cents: owed });
const row = (over = {}) => ({ line: 2, date: "2026-10-14", ref: "4471", customer: "Ironleaf", amount_cents: 100000, memo: "",
  status: "match", reason: "", job_id: "j1", invoice_id: "inv-1", number: "PA-J1-01", job: "Job 1", candidates: [cand(1), cand(2)], ...over });

test("a pick-one row can be ticked once a pay app is picked", () => {
  const r = row({ status: "pick one", job_id: null, invoice_id: null, number: null });
  assert.equal(canRecord(r), false);
  assert.equal(needsPick(r), true);
  const picked = pickPayApp(r, "1");
  assert.equal(canRecord(picked), true);
  assert.equal(picked.invoice_id, "inv-2");
  assert.equal(picked.ticked, true);
  assert.equal(canRecord(pickPayApp(picked, "")), false);
});

test("a no-match row with no open pay apps has nothing to pick", () => {
  assert.equal(needsPick(row({ status: "no match", job_id: null, invoice_id: null, candidates: [] })), false);
  assert.equal(needsPick(row()), false, "a match keeps its pay app");
});

test("too much splits into what is owed and the rest", () => {
  const r = row({ status: "too much", job_id: null, invoice_id: null, number: null, amount_cents: 150000, split: cand(1, 100000) });
  const rows = splitTooMuch([r], 0);
  assert.equal(rows.length, 2);
  assert.deepEqual([rows[0].status, rows[0].amount_cents, rows[0].invoice_id], ["match", 100000, "inv-1"]);
  assert.deepEqual([rows[1].status, rows[1].amount_cents, rows[1].ref], ["no match", 50000, "4471 (rest)"]);
  assert.deepEqual(rows[1].candidates.map(c => c.invoice_id), ["inv-2"]);
  assert.match(rows[0].reason, /the rest, \$500\.00, is on the next line/);
});

test("what may be the same money stays on both lines of a split, and on a refused one", () => {
  const also = "$1,500.00 (ACH) of Oct 6, 2026 is already recorded on PA-J3-01. Leave this one out if it is the same money.";
  const r = row({ status: "too much", job_id: null, invoice_id: null, number: null, amount_cents: 150000, split: cand(1, 100000), also });
  const rows = splitTooMuch([r], 0);
  assert.deepEqual(rows.map(x => x.also), [also, also]);
  assert.deepEqual([r, ...rows].map(x => whyText(x).endsWith(also)), [true, true, true]);
  assert.match(whyText(rows[0]), /is on the next line\. \$1,500\.00 \(ACH\)/);
  assert.ok(whyText(afterRecord(rows, [{ key: 0, ok: false, error: "Not now." }]).rows[0]).startsWith("Not now. $1,500.00"));
  assert.equal(whyText(row({ reason: "Fine." })), "Fine.");
});

test("a line is sent as naming its pay app only when it goes to that one", () => {
  const names = row({ named_id: "inv-1" });
  assert.equal(picksFrom([names])[0].named, true);
  assert.equal(picksFrom([pickPayApp(names, "1")])[0].named, undefined, "another one picked");
  assert.equal(picksFrom([row()])[0].named, undefined, "matched by its amount");
});

test("only ticked rows with a pay app are sent, each with its row number", () => {
  const rows = [row(), row({ status: "no match", job_id: null, invoice_id: null }), row({ ref: "9", ticked: false })];
  assert.deepEqual(picksFrom(rows).map(p => [p.key, p.reference]), [[0, "4471"]]);
});

test("after Record: recorded rows go, a refused one stays with the reason", () => {
  const rows = [row(), row({ ref: "2", status: "pick one", job_id: null, invoice_id: null }), row({ ref: "3", invoice_id: "inv-2" }), row({ ref: "4" })];
  const out = afterRecord(rows, [{ key: 0, ok: true }, { key: 2, ok: false, error: "Use another reference." }, { key: 3, ok: true }]);
  assert.deepEqual(out.rows.map(r => [r.ref, r.status]), [["2", "pick one"], ["3", "not recorded"]]);
  assert.equal(out.rows[1].reason, "Use another reference.");
  assert.equal(out.toast, "2 recorded. 1 not recorded; the reason is on its line below. 1 needs a pay app picked below.");
});

test("the import closes once everything is recorded", () => {
  const out = afterRecord([row(), row({ ref: "5", status: "already recorded", job_id: null, invoice_id: null })], [{ key: 0, ok: true }]);
  assert.equal(out.rows, null);
  assert.equal(out.toast, "1 recorded.");
  assert.equal(afterRecord([row(), row({ ref: "2", status: "pick one", job_id: null })], [{ key: 0, ok: true }]).toast,
    "1 recorded. 1 needs a pay app picked below.");
});

test("after Record the lists show what is owed now, and a paid pay app drops out", () => {
  const jobs = [
    { id: "j1", invoices: [{ id: "inv-1", status: "paid", amount_cents: 100000 }], payments: [{ invoice_id: "inv-1", amount_cents: 100000 }] },
    { id: "j2", invoices: [{ id: "inv-2", status: "partial", amount_cents: 100000 }], payments: [{ invoice_id: "inv-2", amount_cents: 40000 }] },
  ];
  const picked = pickPayApp(row({ status: "no match", job_id: null, invoice_id: null }), "1");
  const [r] = refreshOwed([picked], jobs);
  assert.deepEqual(r.candidates.map(c => [c.invoice_id, c.owed_cents]), [["inv-2", 60000]]);
  assert.equal(r.picked, "0", "the pick follows its pay app to its new place");
  assert.equal(r.invoice_id, "inv-2");
  const gone = refreshOwed([pickPayApp(row({ status: "no match" }), "0")], jobs)[0];
  assert.equal(canRecord(gone), false, "a pick of a paid pay app is cleared");
  const much = refreshOwed([row({ status: "too much", job_id: null, invoice_id: null, split: cand(1) })], jobs)[0];
  assert.equal(much.status, "no match");
  assert.equal(much.split, null);
  assert.deepEqual(splitTooMuch([row({ status: "too much", split: cand(1, 0) })], 0).length, 1, "nothing to split when nothing is owed");
});

test("both lines of a split QuickBooks payment carry its id and whole amount, so the server records the rest", () => {
  const r = row({ status: "too much", job_id: null, invoice_id: null, number: null, amount_cents: 150000, split: cand(1, 100000),
    qbo_id: "123", qbo_total_cents: 150000 });
  const rows = splitTooMuch([r], 0);
  const picked = [rows[0], pickPayApp(rows[1], "0")];
  assert.deepEqual(picksFrom(picked).map(p => [p.amount_cents, p.qbo_id, p.qbo_total_cents]), [[100000, "123", 150000], [50000, "123", 150000]]);
  assert.equal(picksFrom([row()])[0].qbo_total_cents, undefined, "a CSV row has no QuickBooks id");
});

test("a row told of a payment already recorded, and picked all the same, is sent as another payment", () => {
  const told = row({ status: "no match", told: true, job_id: null, invoice_id: null });
  const plain = row({ status: "pick one", job_id: null, invoice_id: null, qbo_id: "9" });
  assert.deepEqual(picksFrom([pickPayApp(told, "0"), pickPayApp(plain, "0"), row()]).map(p => [p.separate, p.chosen]), [[true, undefined], [undefined, true], [undefined, undefined]]);
  // Split by hand: less than QuickBooks has on that pay app, because a person said so.
  const split = splitTooMuch([row({ status: "too much", job_id: null, invoice_id: null, amount_cents: 500, qbo_id: "9", split: { job_id: "j", invoice_id: "i", number: "PA-1", job: "J", owed_cents: 300 } })], 0);
  assert.equal(picksFrom(split)[0].chosen, true);
  // Refused because one like it is there: the next pick is the answer.
  const { rows } = afterRecord([row()], [{ key: 0, ok: false, error: "Already there.", same_payment: true }]);
  assert.equal(picksFrom([pickPayApp(rows[0], "0")])[0].separate, true);
});
