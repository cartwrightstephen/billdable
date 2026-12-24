// Browser steps for Dec 24: a payment recorded by mistake is taken off (and stays listed with who,
// when and why), and the person who must sign a pay app is told on their own To Do list. A company
// of its own, so the demo's data stays as the other steps expect it. Run by tests/e2e/smoke.mjs.
// DURACASH_SHOTS=<folder> also saves both pages at the iPad's two sizes, light and dark.
import assert from "node:assert/strict";

export default async function ({ browser, BASE, step, confirmIfAsked, errors }) {
  const stamp = Date.now();
  let owner, ana;
  const signedOut = async () => {
    const ctx = await browser.newContext({ viewport: { width: 1024, height: 768 } });
    const p = await ctx.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(BASE + "/");
    return p;
  };
  const api = (p, path, body) => p.evaluate(async ([path, body]) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return [r.status, await r.json()];
  }, [path, body]);
  const ok = async (p, path, body) => {
    const [status, out] = await api(p, path, body);
    assert.equal(status, 200, `${path}: ${JSON.stringify(out).slice(0, 300)}`);
    return out;
  };
  async function shots(p, name) {
    if (!process.env.DURACASH_SHOTS) return;
    for (const [w, h] of [[1024, 768], [768, 1024]]) for (const colorScheme of ["light", "dark"]) {
      await p.setViewportSize({ width: w, height: h });
      await p.emulateMedia({ colorScheme });
      await new Promise(done => setTimeout(done, 250));
      await p.screenshot({ path: `${process.env.DURACASH_SHOTS}/${name}-${w}x${h}-${colorScheme}.png` });
    }
    await p.setViewportSize({ width: 1024, height: 768 });
    await p.emulateMedia({ colorScheme: "light" });
  }
  // The owner's company, with Ana on the team, who only approves pay apps.
  async function company() {
    if (owner) return;
    owner = await signedOut();
    await ok(owner, "/api/auth/signup", { accept_terms: true, email: `own98-${stamp}@example.com`, password: "smoke test password", name: "Olive Owner", company_name: "Cedar & Sons" });
    const { profile } = await ok(owner, "/api/team/profiles", { name: "Checker", perms: ["approve_payapps"] });
    const [status, invite] = await api(owner, "/api/team/invite", { email: `ana98-${stamp}@example.com`, profile_id: profile.id });
    assert.equal(status, 200, JSON.stringify(invite));
    ana = await signedOut();
    const { user } = await ok(ana, "/api/auth/accept-invite", { accept_terms: true, token: invite.invite_path.split("#invite=")[1], name: "Ana", password: "smoke test password" });
    await ok(owner, "/api/approvers", { user_ids: [user.id] });
  }
  // A finished job whose pay app has its documents in: [job id, pay app id].
  async function readyDraft(name) {
    let st = await ok(owner, "/api/jobs", { phone: "(404) 555-0100", approver_confirmed: true, approver: "Bo Birch", name, address: "4 Birch St",
      customer: `${name} client`, role: "Owner", new_customer: true, ap_email: "pay@birch.example", contract_cents: 600000, retainage_pct: 0 });
    const jobId = st.jobs.find(j => j.name === name).id;
    st = await ok(owner, `/api/jobs/${jobId}/done`, { notes: "" });
    const draft = st.jobs.find(j => j.id === jobId).invoices.find(i => ["draft", "awaiting_approval"].includes(i.status));
    for (const item of draft.packet || []) await ok(owner, `/api/jobs/${jobId}/resolve/${item.id}`, { reason: "In hand" });
    return [jobId, draft.id];
  }
  const invoice = async (jobId, id) => (await ok(owner, `/api/jobs/${jobId}`)).job.invoices.find(i => i.id === id);
  const todo = async (p) => { await p.goto(`${BASE}/dashboard`); return p.locator(".todo-table .action-item"); };

  await step("To Do: the approver is asked to sign, the sender sees who it waits for, and both change when it is signed (Dec 24)", async () => {
    await company();
    const [jobId, id] = await readyDraft("Oak St");
    const { number } = await invoice(jobId, id);
    const waits = (await todo(owner)).filter({ hasText: "Waiting for Ana's signature" });
    await waits.waitFor();
    assert.equal(await owner.locator(".todo-table", { hasText: "Ready to send" }).count(), 0);
    await shots(owner, "todo-sender");
    const row = (await todo(ana)).filter({ hasText: `${number} for Oak St needs your signature` });
    await row.waitFor();
    assert.equal(await ana.locator(".todo-table", { hasText: "Waiting for" }).count(), 0, "one row, to sign");
    assert.equal(await row.locator("select").count(), 0, "nobody else can be given it");
    // Under Mine too, and the badge counts what is listed.
    await ana.click('[data-action="todo-who"][data-who="mine"]');
    await row.waitFor();
    assert.equal(await ana.locator(".action-queue .count-badge").innerText(), String(await ana.locator(".todo-table .action-item").count()));
    await shots(ana, "todo-approver");
    await row.getByRole("button", { name: "Review & sign" }).click();
    await ana.waitForURL(new RegExp(`/money/pay-app/${jobId}/${id}`));
    const form = ana.locator(".approve-sign");
    await form.waitFor();
    await ana.waitForFunction(() => { const r = document.querySelector(".approve-sign").getBoundingClientRect(); return r.top > 60 && r.top < innerHeight; });
    await shots(ana, "sign-page");
    await form.locator('input[name="signature"]').fill("Ana Ruiz");
    await form.locator('[data-action="payapp-approve"]').click();
    await form.waitFor({ state: "detached" });
    assert.equal(await (await todo(ana)).filter({ hasText: "needs your signature" }).count(), 0);
    await (await todo(owner)).filter({ hasText: "Ready to send" }).waitFor();
    // The pay app changes: her signature no longer counts, and she is asked again.
    await ok(owner, `/api/jobs/${jobId}/void-draft`, {});
    const st = await ok(owner, `/api/jobs/${jobId}/draft`, {});
    const again = st.jobs.find(j => j.id === jobId).invoices.find(i => ["draft", "awaiting_approval"].includes(i.status));
    for (const item of again.packet || []) await api(owner, `/api/jobs/${jobId}/resolve/${item.id}`, { reason: "In hand" });
    await (await todo(ana)).filter({ hasText: "Oak St needs your signature" }).waitFor();
  });

  await step("Payments: one recorded by mistake is taken off with a reason, the pay app is owed again, and it stays listed (Dec 24)", async () => {
    await company();
    const [jobId, id] = await readyDraft("Elm deck");
    let inv = await invoice(jobId, id);
    await ok(ana, `/api/jobs/${jobId}/payapp-approve`, { invoice_id: id, stamp: inv.approval.stamp, signature: "Ana Ruiz" });
    inv = await invoice(jobId, id);
    await ok(owner, `/api/jobs/${jobId}/send`, { reviewed: inv.email_preview.stamp });
    await ok(owner, `/api/jobs/${jobId}/match-payment`, { invoice_id: id, amount_cents: 600000, reference: "Check 1042" });
    assert.equal((await invoice(jobId, id)).status, "paid");
    await owner.goto(`${BASE}/money/pay-app/${jobId}/${id}`);
    const line = owner.locator(".payment-line", { hasText: "Check 1042" });
    await line.getByRole("button", { name: /Take off the/ }).click();
    const form = line.locator(".takeoff-confirm");
    await form.locator("li").first().waitFor();
    assert.match(await form.innerText(), /\$6,000\.00/);
    await shots(owner, "takeoff-confirm");
    // A finger's worth of button on an iPad, and nothing off the side of the page.
    for (const b of await form.locator("button").all()) assert.ok((await b.boundingBox()).height >= 40, "big enough to tap");
    assert.equal(await owner.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await form.locator('[data-action="takeoff-save"]').click();
    await form.getByText("Enter why it comes off, like the check bounced.").first().waitFor();
    assert.equal((await invoice(jobId, id)).status, "paid", "nothing happens without a reason");
    await form.locator("input").fill("The check bounced");
    await form.locator('[data-action="takeoff-save"]').click();
    const off = owner.locator(".taken-off", { hasText: "Check 1042" });
    await off.waitFor();
    assert.match(await off.innerText(), /Olive Owner.*The check bounced/s);
    inv = await invoice(jobId, id);
    assert.deepEqual([inv.status, inv.remaining_cents], ["sent", 600000]);
    await owner.locator("h1 + .sub .pill", { hasText: "Sent" }).waitFor();
    await shots(owner, "taken-off");
    // Out of the payments file and off the list of payments, and listed as taken off.
    await owner.goto(`${BASE}/money/payments`);
    await owner.locator(".taken-off", { hasText: "Elm deck" }).waitFor();
    assert.equal(await owner.locator("table", { hasText: "Check 1042" }).count(), 0);
    await shots(owner, "payments-list");
    // The right payment can be recorded after, and the list has its button too.
    await ok(owner, `/api/jobs/${jobId}/match-payment`, { invoice_id: id, amount_cents: 600000, reference: "Check 1050" });
    await owner.goto(`${BASE}/money/payments`);
    await owner.locator("table tr", { hasText: "Check 1050" }).locator('[data-action="takeoff-open"]').click();
    await owner.locator(".takeoff-row .takeoff-confirm li").first().waitFor();
    await shots(owner, "payments-list-confirm");
    await owner.locator('[data-action="takeoff-cancel"]').click();
    await owner.locator(".takeoff-row").waitFor({ state: "detached" });
    assert.equal((await invoice(jobId, id)).status, "paid");
  });

  await step("To Do and Payments: the client's changes are marked fixed, and a payment that may be there already is asked about (Dec 24)", async () => {
    await company();
    const [jobId, id] = await readyDraft("Fir gate");
    await ok(owner, `/api/jobs/${jobId}/pencil`, {});
    await ok(owner, `/api/jobs/${jobId}/pencil-response`, { agreed: false, note: "The address is 14 Pine St" });
    assert.equal(await (await todo(ana)).filter({ hasText: "Fir gate needs your signature" }).count(), 0);
    // On the pay app's page and on the To Do row.
    await owner.goto(`${BASE}/money/pay-app/${jobId}/${id}`);
    const onPage = owner.locator(".payapp-approvals").getByRole("button", { name: "Fixed, ask for signatures" });
    await onPage.waitFor();
    assert.ok((await onPage.boundingBox()).height >= 40, "big enough to tap");
    await onPage.scrollIntoViewIfNeeded();
    await shots(owner, "fixed-page");
    const row = (await todo(owner)).filter({ hasText: "Fir gate" }).filter({ hasText: "The client want" });
    await owner.locator('[data-action="queue-more"]').click();
    await shots(owner, "fixed-todo");
    await row.getByRole("button", { name: "Fixed, ask for signatures" }).click();
    await owner.getByText("Asked for signatures.").first().waitFor();
    await row.getByRole("button", { name: "Fixed, ask for signatures" }).waitFor({ state: "detached" });
    await (await todo(ana)).filter({ hasText: "Fir gate needs your signature" }).waitFor();
    let inv = await invoice(jobId, id);
    await ok(ana, `/api/jobs/${jobId}/payapp-approve`, { invoice_id: id, stamp: inv.approval.stamp, signature: "Ana Ruiz" });
    inv = await invoice(jobId, id);
    await ok(owner, `/api/jobs/${jobId}/send`, { reviewed: inv.email_preview.stamp });
    const typed = { invoice_id: id, amount_cents: 100000, reference: "", received_on: "2026-11-02" };
    const st = await ok(owner, `/api/jobs/${jobId}/match-payment`, typed);
    const first = st.jobs.find(j => j.id === jobId).payments[0].id;
    await ok(owner, `/api/jobs/${jobId}/payment-take-off`, { payment_id: first, reason: "Typed twice" });
    await ok(owner, `/api/jobs/${jobId}/match-payment`, typed);
    const payments = async () => (await ok(owner, "/api/state")).jobs.find(j => j.id === jobId).payments.length;
    await owner.goto(`${BASE}/money/pay-app/${jobId}/${id}`);
    const again = owner.locator('.taken-off [data-action="takeoff-again"]');
    const dialog = owner.locator("dialog.confirm-dialog[open]");
    for (const [answer, count] of [["Cancel", 1], ["It's another payment", 2]]) {
      await again.click();
      await dialog.getByRole("button", { name: "Record it again" }).click();
      const asked = dialog.filter({ hasText: "is already recorded on" });
      await asked.waitFor();
      await shots(owner, "same-payment");
      await asked.getByRole("button", { name: answer }).click();
      await asked.waitFor({ state: "detached" });
      if (count === 2) await again.waitFor({ state: "detached" });
      assert.equal(await payments(), count);
    }
  });

  await step("Payments: the retainage and pay app payments on a job can't be taken off by someone who can't record them (Dec 24)", async () => {
    await company();
    const st = await ok(owner, "/api/state");
    const job = st.jobs.find(j => j.name === "Elm deck");
    const [status] = await api(ana, `/api/jobs/${job.id}/payment-take-off`, { payment_id: job.payments[0].id, reason: "x" });
    assert.equal(status, 403);
    await ana.goto(`${BASE}/money/payments`);
    await ana.locator("table", { hasText: "Check 1050" }).waitFor();
    assert.equal(await ana.locator('[data-action="takeoff-open"]').count(), 0);
    await owner.context().close();
    await ana.context().close();
  });
}
