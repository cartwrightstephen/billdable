// Browser steps for Georgia prompt pay (prompt_pay.py): the job's questions, the day the client was
// paid, the interest notice setting and its $0 without one, the line on Record a payment, and the
// reminder that is copied and never sent. Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";

async function api(p, path, body) {
  return p.evaluate(async ([path, body]) => {
    const day = { "X-Duracash-Today": new Date().toLocaleDateString("en-CA") };   // the person's day, as the page sends it
    const res = await fetch(path, body === undefined ? { headers: day } : { method: "POST", headers: { "Content-Type": "application/json", ...day }, body: JSON.stringify(body) });
    let data = null;
    try { data = await res.json(); } catch { data = null; }
    return { status: res.status, data };
  }, [path, body]);
}
const ok = (r) => { assert.equal(r.status, 200, JSON.stringify(r.data)); return r.data; };
const NOTE = /It is not legal advice\./;
const today = () => new Date().toLocaleDateString("en-CA");

// A Georgia job for a contractor with one pay app sent. Returns {jobId, invId, name, client}.
async function sentPayApp(p, tag, extra = {}) {
  const run = `${tag} ${Date.now().toString(36)}`;
  const client = `Dogwood Builders ${run}`;
  const made = ok(await api(p, "/api/jobs", { name: `Dogwood clinic ${run}`, address: "14 Dogwood Ave, Atlanta, GA 30303", customer: client, approver: "Lee Park",
    ap_email: "ap@dogwood99.example", phone: "(404) 555-0199", contract_cents: 2_000_000, retainage_pct: 0, role: "GC", client_type: "gc", new_customer: true, approver_confirmed: true, ...extra }));
  const job = made.jobs.find((j) => j.name === `Dogwood clinic ${run}`);
  ok(await api(p, `/api/jobs/${job.id}/sov-progress`, { done: { [job.sov.lines[0].id]: "1" }, notes: "", period_to: "" }));
  const get = async () => ok(await api(p, `/api/jobs/${job.id}`)).job;
  let view = await get();
  for (const item of view.invoices[0].packet) await api(p, `/api/jobs/${job.id}/resolve/${item.id}`, { reason: "Sent already" });
  view = await get();
  const approval = view.invoices[0].approval || {};
  if (approval.waiting) ok(await api(p, `/api/jobs/${job.id}/payapp-approve`, { invoice_id: view.invoices[0].id, stamp: approval.stamp || "", signature: "Test Signer" }));
  view = await get();
  ok(await api(p, `/api/jobs/${job.id}/send`, { reviewed: (view.invoices[0].email_preview || {}).stamp || "" }));
  return { jobId: job.id, invId: view.invoices[0].id, client };
}

export default async function ({ browser, BASE, step, signedInPage }) {
  await step("Prompt pay: questions first, then the clock waits for the day the client was paid", async () => {
    const p = await signedInPage({ width: 1024, height: 768 });
    await p.goto(`${BASE}/`);
    const { jobId, invId, client } = await sentPayApp(p, "99a");
    await p.goto(`${BASE}/money/pay-app/${jobId}/${invId}`);
    const card = p.locator("#prompt-pay-card");
    await card.getByText("the kind of property and who owns the property").waitFor();
    await card.locator('[data-action="prompt-pay-answer"]').click();
    await p.locator("#promptpay-property").waitFor();
    await p.selectOption("#promptpay-property", "commercial");
    await p.selectOption("#promptpay-owner", "private");
    await p.check("#promptpay-nodays");
    await p.click('[data-action="prompt-pay-save"]');
    const job = p.locator("#prompt-pay-job");
    await job.getByText("Clock not started: enter when they were paid").waitFor();
    assert.match(await job.innerText(), NOTE);
    await job.locator('[data-action="open-payapp"]').click();
    await card.getByText("Clock not started: enter when they were paid").waitFor();
    assert.doesNotMatch(await card.innerText(), /Payment due/, "no date until someone says when they were paid");
    // The day alone is asked how you know.
    await card.getByLabel(`When was ${client} paid?`).fill(today());
    await card.locator('[data-action="prompt-pay-dates"]').click();
    await p.locator(`#ppdates-${invId}-how-err`, { hasText: "Enter how you know" }).waitFor();
    await p.fill(`#ppdates-${invId}-how`, "Their office told us by phone");
    await card.locator('[data-action="prompt-pay-dates"]').click();
    await card.getByText("Payment due, Georgia's Prompt Pay Act").waitFor();
    assert.match(await card.innerText(), /Not due yet/);
    // A day before it went is asked about; $0 is kept, shown again, and nothing is called due.
    await card.locator(".prompt-pay-dates > summary").click();
    await p.fill(`#ppdates-${invId}-paid`, "2020-01-06");
    await card.locator('[data-action="prompt-pay-dates"]').click();
    await p.locator(`#ppdates-${invId}-paid-err`, { hasText: "If the money was for this work" }).waitFor();
    await p.check(`#ppdates-${invId}-early`);
    await p.fill(`#ppdates-${invId}-cents`, "0");
    await card.locator('[data-action="prompt-pay-dates"]').click();
    await card.getByText("they have not been paid for this work").first().waitFor();
    assert.match(await card.innerText(), /Nothing past due/);
    assert.doesNotMatch(await card.innerText(), /Payment due/);
    if (!(await p.locator(`#ppdates-${invId}-cents`).isVisible())) await card.locator(".prompt-pay-dates > summary").click();
    assert.match(await p.locator(`#ppdates-${invId}-cents`).inputValue(), /^\$?0\.00$/);
    assert.equal(await p.locator(`#ppdates-${invId}-early`).isChecked(), true);
    assert.match(await card.innerText(), NOTE);
    await p.context().close();
  });

  await step("Prompt pay: the notice setting is off, and says it awaits attorney-approved wording", async () => {
    // A company of its own: the demo's Company page leaves the switches out.
    const ctx = await browser.newContext({ viewport: { width: 1024, height: 768 }, serviceWorkers: "block" });
    const p = await ctx.newPage();
    await p.goto(`${BASE}/`);
    ok(await api(p, "/api/auth/signup", { accept_terms: true, email: `pp${Date.now()}@example.com`, password: "smoke test password", name: "Sam", company_name: "Dogwood Electric" }));
    await p.goto(`${BASE}/settings/company`);
    const box = p.locator('[data-company-switch="ga_interest_notice"]');
    await box.waitFor();
    assert.equal(await box.isChecked(), false);
    assert.match(await p.locator("#switches-card").innerText(), /Awaiting attorney-approved wording/);
    await box.check();
    await p.locator('[data-action="save-company"]').first().click();
    await p.waitForFunction(async () => (await (await fetch("/api/state")).json()).company.ga_interest_notice === true);
    await p.context().close();
  });

  await step("Prompt pay: late by the contract, no notice is $0; with one, interest, the payment line and the reminder", async () => {
    const first = await signedInPage({ width: 768, height: 1024 });
    // The service worker off, so the replies below pass through the route.
    const ctx = await browser.newContext({ viewport: { width: 768, height: 1024 }, serviceWorkers: "block", storageState: await first.context().storageState() });
    await first.context().close();
    const p = await ctx.newPage();
    await p.goto(`${BASE}/`);
    const { jobId, invId } = await sentPayApp(p, "99b");
    ok(await api(p, `/api/jobs/${jobId}/prompt-pay`, { property: "commercial", owner: "private", pay_terms: "none" }));
    // A pay app really late can't be made today (a day before it went is refused), so the page is
    // handed one: the server's own reply with its picture moved on.
    ok(await api(p, `/api/jobs/${jobId}/prompt-pay-dates/${invId}`, { paid_on: today(), paid_how: "Phone" }));
    let interest = 0, notice = "";
    const age = (inv) => { if (inv.id === invId && inv.prompt_pay_view) Object.assign(inv.prompt_pay_view, { status: "late", days_late: 50, notice, interest_cents: interest,
      interest_why: interest ? "Estimate: 1% a month on $20,000.00, whole months plus the days left over, not compounded." : "$0 under the Act: it needs a notice about interest given with the pay app (O.C.G.A. § 13-11-7(a)), and none is recorded for this one.",
      reminder: "Hi Lee Park,\n\nWhen can we expect the payment?" }); };
    const late = async (route) => {
      const res = await route.fetch();
      const data = await res.json().catch(() => null);
      if (!data) return route.fulfill({ response: res });
      [...(data.jobs || []), ...(data.job ? [data.job] : [])].forEach((j) => (j.invoices || []).forEach(age));
      return route.fulfill({ response: res, json: data });
    };
    await p.route("**/api/state*", late);
    await p.route(`**/api/jobs/${jobId}`, late);
    await p.goto(`${BASE}/money/pay-app/${jobId}/${invId}`);
    const card = p.locator("#prompt-pay-card");
    await card.getByText("50 days late").first().waitFor();
    assert.match(await card.innerText(), /\$0 under the Act/);
    interest = 32667; notice = "printed";
    await p.reload();
    await card.getByText("$326.67").waitFor();
    assert.match(await card.innerText(), NOTE);
    assert.match(await card.innerText(), /Nothing is sent\./);
    await p.context().grantPermissions(["clipboard-read", "clipboard-write"]).catch(() => {});
    await card.locator('[data-action="prompt-pay-copy"]').click();
    await p.getByText(/Copied\. Paste it|Copy blocked/).first().waitFor();
    await p.goto(`${BASE}/jobs/${jobId}`);
    await p.locator('[data-action="toggle-form"][data-form="match"]').first().click();
    await p.locator("#match-accept", { hasText: "may end your right to interest" }).waitFor();
    assert.equal(await p.locator('[data-action="match"]').isEnabled(), true, "it never stops the payment");
    // The payments import: the same line follows the tick box in place, both ways.
    const inv = ok(await api(p, `/api/jobs/${jobId}`)).job.invoices[0];
    await p.goto(`${BASE}/data/import`);
    await p.fill("#qbo-csv", `Date,Customer,Num,Amount\n${today()},Someone,77,${(inv.amount_cents / 100).toFixed(2)}\n`);
    await p.click('[data-action="qbo-read"]');
    const pick = p.locator("select[data-qbo-pick]").first();
    await p.locator("#import-accept").waitFor({ state: "attached" });
    if (await pick.count()) await pick.selectOption({ label: await pick.locator("option", { hasText: inv.number }).first().innerText() });
    const line = p.locator("#import-accept", { hasText: "may end your right to interest" });
    await line.waitFor();
    const tick = p.locator('[data-qbo-row="0"]');
    await tick.uncheck();
    await line.waitFor({ state: "detached" });
    await tick.check();
    await line.waitFor();
    const wide = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(wide <= 1, `the page scrolls sideways by ${wide}px`);
    await p.context().close();
  });

  await step("Prompt pay: Revise says what was typed stays with the version that went, and shows it there", async () => {
    const p = await signedInPage({ width: 768, height: 1024 });
    await p.goto(`${BASE}/`);
    const { jobId, invId } = await sentPayApp(p, "99r");
    ok(await api(p, `/api/jobs/${jobId}/prompt-pay`, { hired: "contractor", property: "commercial", owner: "private", no_days: "1" }));
    ok(await api(p, `/api/jobs/${jobId}/prompt-pay-dates/${invId}`, { paid_on: today(), paid_how: "Told us by phone", withheld_cents: 5000, withheld_why: "Cleanup backcharge" }));
    await p.goto(`${BASE}/money/pay-app/${jobId}/${invId}`);
    await p.locator(`[data-action="toggle-form"][data-form="revise-${invId}"]`).click();
    await p.locator(".revise-form", { hasText: "enter them again" }).waitFor();
    await p.locator(`#revise-reason-${invId}`).fill("Line 3");
    await p.locator('[data-action="revise"]').click();
    const box = p.locator("dialog.confirm-dialog");
    await box.filter({ hasText: "enter them again" }).waitFor();
    await box.locator(".confirm-actions .btn:not(.secondary)").click();
    await p.locator(".payapp-revisions .revision > summary").click();
    const kept = p.locator(".payapp-revisions", { hasText: "Told us by phone" });
    await kept.waitFor();
    assert.match(await kept.innerText(), /\$50\.00[\s\S]*Cleanup backcharge/);
    await p.context().close();
  });
}
