// Browser steps for a pay app submitted another way (Dec 24): the Client playbook says the client takes
// pay apps through a portal, Review & send leads with recording it and copies the figures, nothing is
// emailed, and pulling it back says what to do in the portal. Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";

export default async function ({ BASE, step, signedInPage, confirmDialog, signFirst }) {
  const call = (p, path, body) => p.evaluate(async ([to, what]) => {
    const r = await fetch(to, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(what || {}) });
    return { status: r.status, data: await r.json() };
  }, [path, body]);
  const read = (p, id) => p.evaluate(async (jobId) => (await (await fetch(`/api/jobs/${jobId}`)).json()).job, id);
  const emails = (p) => p.evaluate(async () => (await (await fetch("/api/state")).json()).email_log_total || 0);
  const yes = (p) => confirmDialog(p).locator(".confirm-actions .btn:not(.secondary)").click();

  // A job with a draft that is signed and has all it needs.
  async function readyDraft(p, name) {
    const st = (await call(p, "/api/jobs", { name, customer: `${name} client`, client_type: "gc", contract_cents: 4000000, retainage_pct: 10,
      address: "7 Test St, Atlanta, GA 30307", approver: "Dee", phone: "(404) 555-0100", ap_email: "dee@another.example", new_customer: true })).data;
    const job = st.jobs.find((j) => j.name === name);
    const line = (await read(p, job.id)).sov.lines[0].id;
    await call(p, `/api/jobs/${job.id}/sov-progress`, { done: { [line]: "0.25" } });
    for (const item of (await read(p, job.id)).invoices.at(-1).packet) await call(p, `/api/jobs/${job.id}/resolve/${item.id}`, { reason: "On file" });
    await signFirst(p, job.id);
    return { id: job.id, payer: job.payer_id, inv: (await read(p, job.id)).invoices.at(-1).id };
  }

  await step("another way: a portal client's pay app is recorded as submitted, with its figures and proof, and nobody is emailed", async () => {
    const p = await signedInPage({ width: 1024, height: 768 });
    const { id, payer, inv } = await readyDraft(p, "Smoke Portal");
    // The Client playbook: portal, its name and its link.
    await p.goto(`${BASE}/jobs/clients`);
    const card = p.locator(`[data-payer-card="${payer}"]`);
    await card.waitFor();
    if (await card.getAttribute("open") === null) await card.locator("> summary").click();
    const form = card.locator(`[data-form-key="payer-${payer}"]`);
    assert.equal(await form.locator('[data-field="portal_name"]').isVisible(), false);
    await form.locator('[data-field="takes_payapps"]').selectOption("portal");
    await form.locator('[data-field="portal_name"]').fill("Textura");
    await form.locator('[data-field="portal_url"]').fill("javascript:alert(1)");
    await form.locator('[data-action="save-playbook"]').click();
    await form.locator(".field-error", { hasText: "web address" }).waitFor();
    await form.locator('[data-field="portal_url"]').fill("portal.example.com/login");
    await form.locator('[data-action="save-playbook"]').click();
    await card.locator('a[href="https://portal.example.com/login"]').waitFor();

    const before = await emails(p);
    await p.goto(`${BASE}/money/pay-app/${id}/${inv}`);
    const review = p.locator(".send-check");
    await review.locator("h3", { hasText: "takes pay apps through Textura" }).waitFor();
    const link = review.locator(".portal-link a");
    assert.equal(await link.getAttribute("rel"), "noopener noreferrer");
    assert.equal(await review.locator('[data-action="send"]').isVisible(), false, "the email is in its fold");
    await review.locator(".email-instead > summary").click();
    await review.locator('[data-action="send"]').waitFor();

    // The figures: one value, and all of them.
    await p.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE });
    await p.locator(".figures-copy > summary").click();
    const tile = p.locator(".figure-line", { hasText: "Totals" }).last().locator(".copy-tile", { hasText: "This period" });
    await tile.click();
    await p.locator(".toast", { hasText: "Copied" }).waitFor();
    assert.equal(await p.evaluate(() => navigator.clipboard.readText()), "10000.00");
    assert.ok((await tile.boundingBox()).height >= 44);
    await p.locator('[data-action="copy-sheet"]').click();
    const all = (await p.evaluate(() => navigator.clipboard.readText())).split("\n").map((r) => r.split("\t"));
    assert.ok(all.every((r) => r.length === all[0].length));
    assert.equal(all.at(-1)[1], "Totals");
    // Refused by the browser: said, with the text to copy by hand.
    await p.evaluate(() => { navigator.clipboard.writeText = () => Promise.reject(new Error("no")); document.execCommand = () => false; });
    await tile.click();
    await p.locator(".copy-refused", { hasText: "didn't let Duracash copy" }).waitFor();
    assert.equal(await p.locator(".copy-refused textarea").inputValue(), "10000.00");

    // A day still to come is refused under its box; then it is recorded with its proof.
    const out = p.locator(`[data-form-key="outside-${inv}"]`);
    assert.equal(await out.locator('[data-field="portal"]').inputValue(), "Textura");
    const today = await out.locator('[data-field="on"]').inputValue();
    await out.locator('[data-field="on"]').fill("2099-01-01");
    await out.locator('[data-action="submit-another-way"]').click();
    await out.locator(".field-error", { hasText: "already happened" }).waitFor();
    await out.locator('[data-field="on"]').fill(today);
    await out.locator('[data-field="confirmation"]').fill("TX-123");
    await out.locator('[data-keep-file="proof"]').setInputFiles({ name: "receipt.png", mimeType: "image/png",
      buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64") });
    await out.locator('[data-action="submit-another-way"]').click();
    await confirmDialog(p).filter({ hasText: "submitted through Textura" }).waitFor();
    assert.match(await confirmDialog(p).innerText(), /confirmation TX-123\? It locks the figures\. Duracash emails nobody\./);
    await yes(p);
    await p.locator(".submitted-card h2", { hasText: "Submitted through Textura on" }).waitFor();
    await p.locator(".submitted-card a", { hasText: "receipt.png" }).waitFor();
    const job = await read(p, id), sent = job.invoices.find((i) => i.id === inv);
    assert.equal(sent.status, "sent");
    assert.equal(sent.sent_on, today);
    assert.equal(await emails(p), before, "no email was queued");
    assert.doesNotMatch(await p.locator("#main, main").first().innerText(), /emailed to|was delivered|opened it/i);

    // Pull back: the person withdraws it in the portal, and still nobody is emailed.
    await p.locator(`[data-action="toggle-form"][data-form="voidsent-${inv}"]`).click();
    await p.locator(".pull-back", { hasText: "withdraw it in Textura yourself" }).waitFor();
    await p.locator(`#voidsent-reason-${inv}`).fill("Wrong quantity");
    await p.locator('[data-action="void-sent"]').click();
    await confirmDialog(p).filter({ hasText: "in Textura yourself" }).waitFor();
    await yes(p);
    await p.locator(".pulled-back", { hasText: "withdraw it in Textura yourself" }).waitFor();
    assert.equal(await emails(p), before);
    await p.context().close();
  });

  await step("another way: beside Send for a client who takes email, and one double tap records it once", async () => {
    const p = await signedInPage({ width: 768, height: 1024 });
    const { id, inv } = await readyDraft(p, "Smoke Paper");
    await p.goto(`${BASE}/money/pay-app/${id}/${inv}`);
    const ways = p.locator(".send-ways");
    await ways.locator('[data-action="send"]').waitFor();
    await ways.locator("button", { hasText: "I submitted it another way" }).click();
    const out = p.locator(`[data-form-key="outside-${inv}"]`);
    await out.locator('[data-action="submit-another-way"]').click();
    await out.locator(".field-error", { hasText: "Pick how you submitted it" }).waitFor();
    await out.locator('[data-field="how"]').selectOption("paper");
    assert.equal(await out.locator('[data-field="portal"]').isVisible(), false);
    await out.locator('[data-action="submit-another-way"]').click();
    await confirmDialog(p).waitFor();
    await confirmDialog(p).locator(".confirm-actions .btn:not(.secondary)").dblclick();
    await p.locator(".submitted-card h2", { hasText: "Submitted on paper on" }).waitFor();
    const job = await read(p, id);
    assert.equal(job.invoices.filter((i) => i.status === "sent").length, 1);
    const wide = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(wide <= 0, "nothing runs off the side");
    await p.context().close();
  });
}
