// Client helpers that need no browser: node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";
import { centsFrom, commaProblem, percentFrom, dollarsText, plainNumber, esc, unesc, escDeep, money, words, emailStatusHtml, emailOutcome } from "../../static/js/format.js";
import { sovNum } from "../../static/js/sov.js";
import { setAccount } from "../../static/js/state.js";

setAccount({ mailReady: true });   // Send again shows only where the server sends mail (payapp-page.test.mjs)

test("centsFrom reads dollars the way people type them", () => {
  assert.equal(centsFrom("$12,500.50").cents, 1250050);
  assert.equal(centsFrom("48,500").cents, 4850000);
  assert.equal(centsFrom(" 48500.5 ").cents, 4850050);
  assert.equal(centsFrom(".75").cents, 75);
  assert.equal(centsFrom("0.10").cents, 10);
  assert.equal(centsFrom("-5").cents, -500);
  assert.equal(centsFrom("1,250,000.07").cents, 125000007, "no floating-point drift");
});

test("centsFrom refuses what is not an amount", () => {
  for (const bad of ["abc", "", "   ", "12.345", "1.2.3", "12a", "$", "--5"]) {
    const r = centsFrom(bad);
    assert.ok(r.error, `"${bad}" should be refused`);
    assert.equal(r.cents, null);
  }
});

test("a comma is read only between thousands, a space never inside a number", () => {
  assert.deepEqual(["1,200", "12,000.5", "$1,234,567.89", "-1,200", "$ 12"].map(t => centsFrom(t).cents), [120000, 1200050, 123456789, -120000, 1200]);
  for (const bad of ["30,5", "7,50", "1,2345", "12,34", "1234,567", "1,00,000", ",500", "1,", "(30,5)", "1.200,5"]) {
    assert.deepEqual(centsFrom(bad), { cents: null, error: "Use a comma only between thousands, like 12,500.50." }, bad);
    assert.ok(Number.isNaN(sovNum(bad)), bad);
    assert.ok(percentFrom(bad).error, bad);
  }
  assert.ok(commaProblem("30,5"));
  assert.deepEqual(["", "1,200", "abc", "a,b", "12"].map(commaProblem), ["", "", "", "", ""]);
  for (const bad of ["30 5", "1 200"]) { assert.ok(centsFrom(bad).error, bad); assert.ok(Number.isNaN(sovNum(bad)), bad); }
  assert.deepEqual(["1,200", "12,000.5", "5 %", "-3"].map(sovNum), [1200, 12000.5, 5, -3]);
});

test("dollarsText writes what centsFrom reads back", () => {
  assert.equal(dollarsText(4850000), "$48,500.00");
  assert.equal(dollarsText(-1250), "-$12.50");
  assert.equal(dollarsText(null), "");
  for (const c of [0, 1, 99, 4850000, 125000007]) assert.equal(centsFrom(dollarsText(c)).cents, c);
});

test("percentFrom takes one decimal", () => {
  assert.equal(percentFrom("5").value, 5);
  assert.equal(percentFrom("7.5 %").value, 7.5);
  assert.ok(percentFrom("7.25").error);
  assert.ok(percentFrom("ten").error);
  assert.ok(percentFrom("-5").error);
});

test("the schedule of values strips the same characters", () => {
  assert.equal(plainNumber("$1,200 %"), "1200");
  assert.equal(sovNum("$1,200.5"), 1200.5);
  assert.ok(Number.isNaN(sovNum("abc")));
});

test("unesc gives back what esc wrote, without a page", () => {
  for (const raw of [`Oak "St" <b>&co</b>`, "O'Brien & Sons", "&lt; stays literal", "plain"]) assert.equal(unesc(esc(raw)), raw);
  assert.equal(unesc("&amp;lt;"), "&lt;", "one pass: decoded once, like the browser");
  assert.equal(unesc("&#233;t&#xE9;"), "été");
  assert.equal(unesc("&bogus; & alone"), "&bogus; & alone");
});

test("escDeep escapes every string inside, and only strings", () => {
  const out = escDeep({ name: "<i>", n: 5, list: ["a&b", null], nested: { ok: true, s: '"' } });
  assert.deepEqual(out, { name: "&lt;i&gt;", n: 5, list: ["a&amp;b", null], nested: { ok: true, s: "&quot;" } });
});

test("money and words", () => {
  assert.equal(money(4850000), "$48,500.00");
  assert.equal(money(-1250), "-$12.50");
  assert.equal(money(null), "$0.00");
  assert.equal(words("in_progress"), "In progress");
  assert.equal(words("awaiting_<b>"), "Awaiting &lt;b&gt;", "words() output goes into HTML, so it is escaped");
});

test("an email sent with a copy address refused says so, with no Send again", () => {
  const e = { id: "eml-1", to: "ap@gc.com", status: "sent", delivered_at: "2026-10-29T10:00:00+00:00", refused: ["pm@gc.con (550)"] };
  const html = emailStatusHtml(e);
  assert.match(html, /Not delivered to the copy address pm@gc\.con \(550\)/);
  assert.doesNotMatch(html, /Send again/);
  assert.match(emailOutcome([e]), /Emailed ap@gc\.com\. Not delivered to the copy address pm@gc\.con \(550\)\./);
  assert.equal(emailOutcome([{ to: "ap@gc.com", status: "sent" }]), "Emailed ap@gc.com.");
});

// outbox.retry_email refuses a stuck email that no longer applies (domain.email_moot), so the
// row says why instead of offering a Send again that would always be refused.
test("a stuck email that no longer needs to go out says why, with no Send again", () => {
  const at = new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString();
  const stuck = { id: "eml-2", to: "ap@gc.com", status: "sending", sending_at: at, moot: "PA-03 is paid." };
  const html = emailStatusHtml(stuck);
  assert.match(html, /No need to send it now: PA-03 is paid\./);
  assert.doesNotMatch(html, /Send again/);
  assert.match(emailStatusHtml({ ...stuck, moot: undefined }), /Send again/, "a stuck one that still matters can go again");
  const inFlight = { ...stuck, sending_at: new Date().toISOString() };
  assert.doesNotMatch(emailStatusHtml(inFlight), /No need to send it now|Send again/, "one still going out shows only its status");
});
