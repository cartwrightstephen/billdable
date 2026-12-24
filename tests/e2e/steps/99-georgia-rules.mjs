// Browser steps for the Georgia rules (Dec 24 red flags): a public job under a general contractor shows
// the bond checklist, a waiver signed on paper gets its 90 days, a record after the work is done is asked
// about, a public client's retainage is asked, and a DBE certification needs checking. Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";

async function api(p, path, body) {
  return p.evaluate(async ([path, body]) => {
    const res = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return { status: res.status, data: await res.json().catch(() => null) };
  }, [path, body]);
}
const ok = (r) => { assert.equal(r.status, 200, JSON.stringify(r.data)); return r.data; };
const day = (back = 0) => { const d = new Date(Date.now() - back * 86400000); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

// No sideways scroll on a phone. Fonts are wider on some machines, so what sticks out is named.
const fitsPhone = async (p) => {
  const [page, out] = await p.evaluate(() => [document.documentElement.scrollWidth - innerWidth, [...document.querySelectorAll("body *")]
    .filter((e) => e.getBoundingClientRect().right > innerWidth + 1).map((e) => `${e.tagName} ${e.id || e.className}`).slice(0, 8)]);
  assert.ok(page <= 1, `no sideways scroll on a phone: ${page}px too wide, ${out.join(", ")}`);
};

export default async function ({ BASE, step, browser, errors, signedInPage, signFirst, confirmDialog }) {
  async function job(p, name, more = {}) {
    const st = ok(await api(p, "/api/jobs", { name, address: "12 Magnolia St, Atlanta, GA 30303", customer: `${name} GC`, approver: "Lee Park", ap_email: "ap@georgia99.example",
      phone: "(404) 555-0190", contract_cents: 4_000_000, retainage_pct: 10, client_type: "gc", new_customer: true, approver_confirmed: true, ...more }));
    return st.jobs.find((j) => j.name === name);
  }
  const read = async (p, id) => ok(await api(p, `/api/jobs/${id}`)).job;
  const openCard = async (p, id) => {
    await p.goto(`${BASE}/jobs/compliance`);
    const card = p.locator(`[data-more="lien-${id}"]`);
    await card.waitFor();
    if (await card.getAttribute("open") === null) await card.locator("> summary").click();
    return card;
  };

  await step("Georgia: who owns the property is asked, and a public owner shows the bond checklist in place of lien dates", async () => {
    const p = await signedInPage({ width: 390, height: 844 });
    const j = await job(p, `Oak school ${Date.now()}`);
    ok(await api(p, `/api/compliance/liens/${j.id}`, { last_furnished_on: day(60), waiver_signed_on: day(70) }));
    let card = await openCard(p, j.id);
    await card.locator(".lien-owner-ask", { hasText: "Who owns the property?" }).waitFor();
    await card.locator("tr", { hasText: "File the claim of lien" }).waitFor();
    await card.locator('[data-field="owner"]').selectOption("public");
    await card.locator('[data-action="compliance-lien-save"]').click();
    await card.locator(".lien-bond", { hasText: "payment bond" }).waitFor();
    assert.equal(await card.locator("tr", { hasText: "File the claim of lien" }).count(), 0);
    await card.locator("tr", { hasText: "Affidavit of nonpayment" }).waitFor();
    await card.locator('.lien-bond [data-key="copy"]').check();
    await p.waitForFunction(async (id) => (await (await fetch("/api/compliance")).json()).jobs.find((x) => x.job_id === id).bond[0].done, j.id);
    card = await openCard(p, j.id);
    assert.equal(await card.locator('.lien-bond [data-key="copy"]').isChecked(), true);
    assert.equal((await read(p, j.id)).prompt_pay.owner, "public", "prompt pay has the same answer");
    await fitsPhone(p);
    // 10% on a state or local job is said on the job page, and not changed.
    await p.goto(`${BASE}/jobs/${j.id}`);
    await p.locator(".retainage-public", { hasText: "13-10-80" }).first().waitFor();
    assert.equal((await read(p, j.id)).retainage_pct, 10);
    await p.context().close();
  });

  await step("Georgia: a waiver signed on paper is asked about, dated, and kept through a pull back", async () => {
    const p = await signedInPage({ width: 1024, height: 800 });
    const j = await job(p, `Paper waiver ${Date.now()}`);
    const line = (await read(p, j.id)).sov.lines[0].id;
    ok(await api(p, `/api/jobs/${j.id}/sov-progress`, { done: { [line]: "0.25" } }));
    const items = (await read(p, j.id)).invoices.at(-1).packet;
    const waiver = items.find((i) => i.waiver_kind);
    for (const item of items) if (item !== waiver) await api(p, `/api/jobs/${j.id}/resolve/${item.id}`, { reason: "On file" });
    const inv = (await read(p, j.id)).invoices.at(-1).id;
    // "I have this" on the waiver asks too.
    await p.goto(`${BASE}/money/pay-app/${j.id}/${inv}`);
    if (waiver && !waiver.present) {
      await p.locator(`[data-form="resolve-${waiver.id}"]`).first().click();
      const form = p.locator(`[data-form-key="resolve-${waiver.id}"]`).first();
      await form.locator('[data-field="reason"]').fill("Signed on paper");
      assert.equal(await form.locator('[data-field="waiver_dated_on"]').isVisible(), false);
      await form.locator('[data-field="waiver_answer"]').selectOption("yes");
      await form.locator('[data-field="waiver_dated_on"]').fill(day(3));
      await form.locator('[data-action="resolve"]').click();
      await p.waitForFunction(async ([id]) => (await (await fetch(`/api/jobs/${id}`)).json()).job.invoices.at(-1).waiver_list?.length === 1 || !!document.querySelector('[data-action="submit-another-way"]'), [j.id]);
    }
    await signFirst(p, j.id);
    await p.goto(`${BASE}/money/pay-app/${j.id}/${inv}`);
    await p.locator(".send-ways [data-action='toggle-form']").click();
    const out = p.locator(`[data-form-key="outside-${inv}"]`);
    await out.locator('[data-field="how"]').selectOption("paper");
    assert.equal(await out.locator('[data-field="waiver_answer"]').inputValue(), "yes", "as said on the waiver itself");
    await out.locator('[data-action="submit-another-way"]').click();
    await confirmDialog(p).locator(".confirm-actions .btn:not(.secondary)").click();
    const card = p.locator("#waiver-said-card");
    await card.getByText(/waiver dated/i).waitFor();
    const liens = await openCard(p, j.id);
    assert.match(await liens.locator(".waiver-clocks").innerText(), /dated .* takes effect .* unless you file an affidavit of nonpayment\. File by .* isn't settled/);
    // Pulled back: the clock goes on until the waiver is back.
    await p.goto(`${BASE}/money/pay-app/${j.id}/${inv}`);
    await p.locator(`[data-form="voidsent-${inv}"]`).click();
    await p.locator(".pull-back", { hasText: "doesn't undo the waiver" }).waitFor();
    assert.equal(await p.locator('.pull-back [data-field="waiver_answer"]').count(), 0, "answered already");
    ok(await api(p, `/api/jobs/${j.id}/void-sent/${inv}`, { reason: "Wrong quantity" }));
    await p.goto(`${BASE}/money/pay-app/${j.id}/${inv}`);
    await card.getByText("its 90 days go on").waitFor();
    await card.locator('[data-what="returned"]').click();
    await card.getByText("the client gave it back, recorded by").waitFor();
    // Said by mistake: put right, then given back after all.
    await card.getByRole("button", { name: "It is still with the client" }).click();
    await card.getByText("its 90 days go on").waitFor();
    await card.locator('[data-what="returned"]').click();
    await card.getByText("the client gave it back, recorded by").waitFor();
    assert.equal((await read(p, j.id)).invoices.find((i) => i.id === inv).waiver_out, false);
    await p.context().close();
  });

  // A job with a pay app submitted on paper, nothing said of a waiver.
  async function submitted(p, name, more) {
    const j = await job(p, name, more);
    const line = (await read(p, j.id)).sov.lines[0].id;
    ok(await api(p, `/api/jobs/${j.id}/sov-progress`, { done: { [line]: "0.25" } }));
    const d = (await read(p, j.id)).invoices.at(-1);
    for (const item of d.packet) await api(p, `/api/jobs/${j.id}/resolve/${item.id}`, { reason: "On file" });
    await signFirst(p, j.id);
    await onPaper(p, j.id, d.id);
    return { id: j.id, inv: (await read(p, j.id)).invoices.find((i) => i.id === d.id) };
  }
  async function onPaper(p, id, invId) {
    const stamp = (await read(p, id)).invoices.find((i) => i.id === invId).email_preview.stamp;
    ok(await api(p, `/api/jobs/${id}/submit-another-way`, { how: "paper", on: day(), today: day(), draft: invId, reviewed: stamp }));
  }
  const affidavits = (card) => card.locator("tr[data-waiver-row]");

  await step("Georgia: a replaced waiver asks for the new one, a second version for its own, and each affidavit is its own", async () => {
    const p = await signedInPage({ width: 390, height: 844 });
    const { id, inv } = await submitted(p, `Two waivers ${Date.now()}`);
    const open = async () => { await p.goto(`${BASE}/money/pay-app/${id}/${inv.id}`); await card.waitFor(); };
    const card = p.locator("#waiver-said-card"), one = (t) => card.locator(".waiver-one", { hasText: t });
    const fmt = (iso) => new Date(`${iso}T12:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
    await open();
    await card.getByText("Was a lien waiver signed for this pay app").waitFor();
    await card.getByRole("button", { name: "Answer" }).click();
    await card.locator('[data-field="waiver_answer"]').selectOption("yes");
    await card.locator('[data-field="waiver_dated_on"]').fill(day(75));
    await card.locator('[data-action="waiver-said-save"]').click();
    await one(`dated ${fmt(day(75))}`).waitFor();
    // Another took its place: its kind and date in the same step.
    await card.getByRole("button", { name: "Another waiver replaced it" }).click();
    await card.locator('[data-field="waiver_dated_on"]').fill(day(65));
    await card.locator('[data-action="waiver-replaced-save"]').click();
    await one("took another in its place").waitFor();
    assert.match(await one("took another in its place").innerText(), new RegExp(fmt(day(65))));
    let list = (await read(p, id)).invoices.find((i) => i.id === inv.id).waiver_list;
    assert.deepEqual(list.map((w) => [w.dated_on, w.live]), [[day(75), false], [day(65), true]]);
    // Revised and submitted again: the new version is asked about, the first waiver stays.
    ok(await api(p, `/api/jobs/${id}/revise/${inv.id}`, { reason: "Wrong quantity" }));
    await signFirst(p, id);
    await onPaper(p, id, inv.id);
    await open();
    await card.getByText("Was a new lien waiver signed").waitFor();
    await card.getByRole("button", { name: "Answer" }).click();
    await card.locator('[data-field="waiver_answer"]').selectOption("yes");
    await card.locator('[data-field="waiver_dated_on"]').fill(day(62));
    await card.locator('[data-action="waiver-said-save"]').click();
    await one(`dated ${fmt(day(62))}`).waitFor();
    await fitsPhone(p);
    // One row each on the lien dates; Done on one leaves the other.
    let liens = await openCard(p, id);
    await affidavits(liens).nth(1).waitFor();
    assert.equal(await affidavits(liens).count(), 2);
    assert.match(await affidavits(liens).first().innerText(), /notary[\s\S]*File by [\s\S]*isn't settled/);
    const ref = await affidavits(liens).first().getAttribute("data-waiver-row");
    const row = liens.locator(`tr[data-waiver-row="${ref}"]`);
    await row.locator('input[type="date"]').fill(day());
    await row.locator('[data-action="compliance-lien-done"]').click();
    await row.locator('[data-action="compliance-lien-undo"]').waitFor();
    assert.equal(await liens.locator('[data-action="compliance-lien-done"][data-key="affidavit_nonpayment"]').count(), 1, "the other is still to file");
    const todo = async () => ok(await api(p, "/api/state")).today_rows.filter((r) => r.job_id === id && r.kind === "affidavit").length;
    assert.equal(await todo(), 1);
    await row.locator('[data-action="compliance-lien-undo"]').click();
    await row.locator('[data-action="compliance-lien-done"]').waitFor();
    assert.equal(await todo(), 2);
    // A typed waiver has its own, and ends here.
    await liens.locator('[data-field="waiver_signed_on"]').fill(day(61));
    await liens.locator('[data-action="compliance-lien-save"]').click();
    await affidavits(liens).nth(2).waitFor();
    await liens.locator('[data-action="compliance-waiver-ended"]').click();
    await liens.getByText("paid or given back, recorded by").waitFor();
    assert.equal(await affidavits(liens).count(), 2);
    await fitsPhone(p);
    await p.context().close();
  });

  await step("Georgia: the retainage's final waiver stays out when it is taken off the closeout documents, and when the retainage is billed", async () => {
    const p = await signedInPage({ width: 390, height: 844 });
    const { id, inv } = await submitted(p, `Retainage waiver ${Date.now()}`, { contract_cents: 1_000_000 });
    ok(await api(p, `/api/jobs/${id}/match-payment`, { amount_cents: inv.amount_cents, reference: "first", invoice_id: inv.id }));
    const line = (await read(p, id)).sov.lines[0].id;
    ok(await api(p, `/api/jobs/${id}/sov-progress`, { done: { [line]: "1" } }));
    const last = (await read(p, id)).invoices.at(-1);
    for (const item of last.packet) await api(p, `/api/jobs/${id}/resolve/${item.id}`, { reason: "On file" });
    await signFirst(p, id);
    await onPaper(p, id, last.id);
    ok(await api(p, `/api/jobs/${id}/match-payment`, { amount_cents: last.amount_cents, reference: "second", invoice_id: last.id }));
    ok(await api(p, `/api/jobs/${id}/done`, { notes: "", today: day() }));
    const closeout = (await read(p, id)).closeout_packet, final = closeout.find((i) => i.waiver_kind || /waiver/i.test(i.label));
    for (const item of closeout) if (item !== final) await api(p, `/api/jobs/${id}/resolve/${item.id}`, { reason: "On file" });
    const up = await p.evaluate(async ([id, item]) => (await fetch(`/api/import/file?job=${id}&file=1&kind=waiver&attach=${item}`,
      { method: "POST", headers: { "Content-Type": "application/pdf", "X-Filename": "Final waiver.pdf" }, body: "%PDF-1.4 smoke" })).status, [id, final.id]);
    assert.equal(up, 200);
    ok(await api(p, `/api/jobs/${id}/packet-confirm/${final.id}`, { answer: "conditional", looked: true }));
    // This server sends no email, so a request here is marked not sent: the waiver was handed over on paper.
    ok(await api(p, `/api/jobs/${id}/waiver-signed/retainage`, { waiver_answer: "yes", waiver_kind: "final", waiver_dated_on: day(4) }));
    const clocks = async () => (ok(await api(p, "/api/compliance")).jobs.find((x) => x.job_id === id)).waiver_clocks.length;
    assert.equal(await clocks(), 1);
    // Off the closeout documents, by its own button there.
    const card = p.locator("#waiver-said-card");
    await p.goto(`${BASE}/money/packet/${id}/closeout`);
    await card.locator('[data-what="returned"]').waitFor();
    await p.locator(`[data-action="packet-detach"][data-item="${final.id}"]`).click();
    await p.locator(`[data-action="packet-detach"][data-item="${final.id}"]`).waitFor({ state: "detached" });
    await card.locator('[data-what="returned"]').waitFor();
    assert.equal(await clocks(), 1, "it is still out");
    // Billed on a pay app: nothing is held any more, and the waiver is still out.
    ok(await api(p, `/api/jobs/${id}/resolve/${final.id}`, { reason: "On file" }));
    ok(await api(p, `/api/jobs/${id}/retainage-release`, { stage: "final" }));
    const rel = (await read(p, id)).invoices.at(-1);
    for (const item of rel.packet) if (!item.present) await api(p, `/api/jobs/${id}/resolve/${item.id}`, { reason: "On file" });
    await signFirst(p, id);
    await onPaper(p, id, rel.id);
    assert.equal((await read(p, id)).money.retainage_open_cents, 0);
    await p.goto(`${BASE}/money/packet/${id}/closeout`);
    await card.locator('[data-what="returned"]').waitFor();
    assert.equal(await card.locator('[data-what="settled"]').count(), 0, "the release pay app isn't paid");
    assert.equal(await clocks(), 1);
    await fitsPhone(p);
    ok(await api(p, `/api/jobs/${id}/match-payment`, { amount_cents: rel.amount_cents, reference: "retainage", invoice_id: rel.id }));
    assert.equal(await clocks(), 0, "paid in full");
    await p.context().close();
  });

  await step("Georgia: lien dates saved from a page opened earlier leave a typed waiver alone, and leaving Georgia or deleting asks first", async () => {
    const p = await signedInPage({ width: 1024, height: 800 });
    const j = await job(p, `Two tabs ${Date.now()}`);
    const old = await openCard(p, j.id);   // opened before any waiver was typed
    const q = await p.context().newPage();
    const now = await openCard(q, j.id);
    await now.locator('[data-field="waiver_signed_on"]').fill(day(20));
    await now.locator('[data-action="compliance-lien-save"]').click();
    await affidavits(now).first().waitFor();
    const typed = async () => (ok(await api(q, "/api/compliance")).jobs.find((x) => x.job_id === j.id)).waiver_clocks.map((c) => c.sent_on || c.starts || c.dated_on || "one").length;
    await old.locator('[data-field="last_furnished_on"]').fill(day(2));
    const saved = p.waitForResponse((r) => r.url().includes("/api/compliance/liens/"));
    await old.locator('[data-action="compliance-lien-save"]').click();
    assert.equal((await saved).status(), 200);
    assert.equal(await typed(), 1, "the other page's waiver is still there");
    // The box changed on a page that shows another date than the one saved: refused beside it.
    ok(await api(q, `/api/compliance/liens/${j.id}`, { waiver_signed_on: day(21), waiver_was: day(20) }));
    const box = p.locator(`[data-form-key="lien-${j.id}"] [data-field="waiver_signed_on"]`);
    await box.fill(day(5));
    await old.locator('[data-action="compliance-lien-save"]').click();
    await old.getByText("has changed since this page was opened").first().waitFor();
    assert.equal(await typed(), 1);
    // Another state on the lien dates: said first. No leaves it, yes saves it.
    const fresh = await openCard(q, j.id);
    await fresh.locator('[data-field="state"]').fill("NY");
    await fresh.locator('[data-action="compliance-lien-save"]').click();
    await confirmDialog(q).getByText("still holds a lien waiver").waitFor();
    await confirmDialog(q).locator(".confirm-actions .btn.secondary").click();
    assert.equal(await typed(), 1);
    // Deleting the job: the usual question, then this one.
    await q.goto(`${BASE}/jobs/${j.id}`);
    await q.locator('[data-action="toggle-form"][data-form="editjob"]').click();
    await q.locator('[data-action="delete-job"]').click();
    await confirmDialog(q).locator(".confirm-actions .btn:not(.secondary)").click();
    await confirmDialog(q).getByText("If the job is deleted").waitFor();
    await confirmDialog(q).locator(".confirm-actions .btn:not(.secondary)").click();
    await q.waitForFunction(async (id) => !(await (await fetch("/api/state")).json()).jobs.some((x) => x.id === id), j.id);
    await p.context().close();
  });

  const clocks = async (p, id) => ok(await api(p, "/api/compliance")).jobs.find((x) => x.job_id === id).waiver_clocks.map((c) => c.sent_on).sort();
  const box = (card, name) => card.locator(`[data-field="${name}"]`), saveDates = (card) => card.locator('[data-action="compliance-lien-save"]').click();
  await step("Georgia: a second waiver date cleared and typed again leaves the first, and one with the same date is asked about", async () => {
    const p = await signedInPage({ width: 1024, height: 800 });
    const j = await job(p, `Typed twice ${Date.now()}`);
    ok(await api(p, `/api/compliance/liens/${j.id}`, { waiver_signed_on: day(60) }));
    const card = await openCard(p, j.id);
    const put = async (on, another) => {
      const saved = p.waitForResponse((r) => r.url().includes("/api/compliance/liens/"));
      await box(card, "waiver_signed_on").fill(on);
      if (another) await box(card, "waiver_another").check();
      await saveDates(card);
      return (await saved).status();
    };
    assert.equal(await put(day(20), true), 200);
    await affidavits(card).nth(1).waitFor();
    assert.equal(await put(""), 200);
    await p.waitForFunction((id) => document.querySelectorAll(`[data-more="lien-${id}"] tr[data-waiver-row]`).length === 1, j.id);
    assert.equal(await put(day(18)), 200);
    await affidavits(card).nth(1).waitFor();
    assert.deepEqual(await clocks(p, j.id), [day(60), day(18)]);
    assert.equal(await put(day(18), true), 409);
    await confirmDialog(p).getByText("same date").waitFor();
    await confirmDialog(p).locator(".confirm-actions .btn.secondary").click();
    assert.equal((await clocks(p, j.id)).length, 2);
    await saveDates(card);
    await confirmDialog(p).getByRole("button", { name: "Yes, another waiver" }).click();
    await affidavits(card).nth(2).waitFor();
    await p.context().close();
  });

  await step("Georgia: another waiver whose answer was lost is recorded once however often it is saved again, and a refusal stays up", async () => {
    const first = await signedInPage({ width: 1024, height: 800 });
    const ctx = await browser.newContext({ viewport: { width: 1024, height: 800 }, serviceWorkers: "block", storageState: await first.context().storageState() });   // so that a step can lose an answer
    await first.context().close();
    const p = await ctx.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(`${BASE}/jobs/compliance`);
    await job(p, `Before it ${Date.now()}`);   // a card before this one, with the same button
    const j = await job(p, `Lost waiver ${Date.now()}`);
    ok(await api(p, `/api/compliance/liens/${j.id}`, { waiver_signed_on: day(60) }));
    const card = await openCard(p, j.id);
    const lose = async (tap) => {
      let there; const had = new Promise((go) => { there = go; }), url = "**/api/compliance/liens/**";
      await p.route(url, async (r) => { await r.fetch(); there(); await r.abort(); });
      await tap(); await had;
      await p.getByText("Couldn't confirm that it saved").first().waitFor();
      await p.unroute(url);
      await p.waitForTimeout(400);
    };
    await box(card, "waiver_signed_on").fill(day(30));
    await box(card, "waiver_another").check();
    await lose(() => saveDates(card));
    await saveDates(card);
    await p.getByText(/already saved/i).first().waitFor();
    assert.deepEqual(await clocks(p, j.id), [day(60), day(30)]);
    // Another date typed before the second try: the first was saved, which is said under this job's button and stays.
    await box(card, "waiver_signed_on").fill(day(25));
    await box(card, "waiver_another").check();
    await lose(() => saveDates(card));
    await box(card, "noc_filed_on").fill(day(90));
    await saveDates(card);
    await card.locator(".action-error", { hasText: "Your first try was saved" }).waitFor();
    await p.waitForTimeout(1200);
    assert.equal(await card.locator(".action-error").count(), 1, "still there");
    assert.equal(await box(card, "waiver_signed_on").inputValue(), day(25), "the box as it is saved");
    assert.equal(await box(card, "waiver_another").isChecked(), false);
    assert.equal(await box(card, "noc_filed_on").inputValue(), day(90), "what was typed since stays");
    await saveDates(card);
    await p.waitForFunction(async ([id, on]) => (await (await fetch("/api/compliance")).json()).jobs.find((x) => x.job_id === id).saved.noc_filed_on === on, [j.id, day(90)]);
    assert.deepEqual(await clocks(p, j.id), [day(60), day(30), day(25)]);
    // A lost save of another box, then a waiver typed: it isn't in, so it stays typed, with its tick, and is saved next.
    await box(card, "last_furnished_on").fill(day(40));
    await lose(() => saveDates(card));
    await box(card, "waiver_signed_on").fill(day(10));
    await box(card, "waiver_another").check();
    await saveDates(card);
    await card.locator(".action-error", { hasText: "Your first try was saved" }).waitFor();
    assert.equal(await box(card, "waiver_signed_on").inputValue(), day(10));
    assert.equal(await box(card, "waiver_another").isChecked(), true);
    await saveDates(card);
    await p.waitForFunction(async (id) => (await (await fetch("/api/compliance")).json()).jobs.find((x) => x.job_id === id).waiver_clocks.length === 4, j.id);
    assert.deepEqual(await clocks(p, j.id), [day(60), day(30), day(25), day(10)]);
    // Its date lost, then put right before the second try: the right one stays typed and corrects it.
    await box(card, "waiver_signed_on").fill(day(9));
    await lose(() => saveDates(card));
    await box(card, "waiver_signed_on").fill(day(8));
    await saveDates(card);
    await card.locator(".action-error", { hasText: "Your first try was saved" }).waitFor();
    assert.equal(await box(card, "waiver_signed_on").inputValue(), day(8));
    await saveDates(card);
    await p.waitForFunction(async ([id, on]) => (await (await fetch("/api/compliance")).json()).jobs.find((x) => x.job_id === id).saved.waiver_signed_on === on, [j.id, day(8)]);
    assert.deepEqual(await clocks(p, j.id), [day(60), day(30), day(25), day(8)]);
    // A box changed elsewhere is refused; going to another page of the app and back shows what is saved.
    ok(await api(p, `/api/compliance/liens/${j.id}`, { contest_received_on: day(6) }));
    await box(card, "contest_received_on").fill(day(5));
    await saveDates(card);
    await card.locator(".field-error", { hasText: "Open the page again" }).waitFor();
    await p.evaluate(async () => { const { nav } = await import("/js/app-core.js"); nav("dashboard"); nav("compliance"); });
    await p.waitForFunction(([sel, on]) => (document.querySelector(sel) || {}).value === on, [`#lien-${j.id}-contest`, day(6)]);
    await p.context().close();
  });

  await step("Georgia: Save dates from a page opened earlier leaves every box someone else saved, and refuses only one changed on both", async () => {
    const p = await signedInPage({ width: 1024, height: 800 });
    const j = await job(p, `Lien boxes ${Date.now()}`);
    const card = await openCard(p, j.id);
    ok(await api(p, `/api/compliance/liens/${j.id}`, { last_furnished_on: day(30), contest_received_on: day(5), owner: "public" }));
    const saved = async () => ok(await api(p, "/api/compliance")).jobs.find((x) => x.job_id === j.id).saved;
    await box(card, "first_furnished_on").fill(day(80));
    const answer = () => p.waitForResponse((r) => r.url().includes("/api/compliance/liens/"));
    let r = answer(); await saveDates(card); assert.equal((await r).status(), 200);
    let now = await saved();
    assert.deepEqual([now.first_furnished_on, now.last_furnished_on, now.contest_received_on, now.owner], [day(80), day(30), day(5), "public"]);
    await card.locator(".lien-bond").waitFor();
    // Typed here, then saved elsewhere, then a row's button here brings the newer answers: still refused.
    await box(card, "contest_received_on").fill(day(4));
    ok(await api(p, `/api/compliance/liens/${j.id}`, { contest_received_on: day(3) }));
    r = answer(); await card.locator('.lien-bond [data-key="copy"]').check(); await r;
    assert.equal(await box(card, "contest_received_on").inputValue(), day(4));
    r = answer(); await saveDates(card); assert.equal((await r).status(), 409);
    await card.locator(".field-error", { hasText: "changed since the page was opened" }).waitFor();
    now = await saved();
    assert.deepEqual([now.contest_received_on, now.owner], [day(3), "public"]);
    await p.context().close();
  });

  await step("Georgia: pulling back before the waiver question is answered asks it there, and a No can be corrected", async () => {
    const p = await signedInPage({ width: 1024, height: 800 });
    const { id, inv } = await submitted(p, `Pulled first ${Date.now()}`);
    await p.goto(`${BASE}/money/pay-app/${id}/${inv.id}`);
    await p.locator(`[data-form="voidsent-${inv.id}"]`).click();
    const back = p.locator(".pull-back");
    await back.locator('[data-field="reason"]').fill("Wrong quantity");
    await back.locator('[data-field="waiver_answer"]').selectOption("no");
    await back.locator('[data-action="void-sent"]').click();
    await confirmDialog(p).locator(".confirm-actions .btn:not(.secondary)").click();
    const card = p.locator("#waiver-said-card");
    await card.getByText("No lien waiver was signed").waitFor();
    await card.getByRole("button", { name: "Change" }).click();
    await card.locator('[data-field="waiver_answer"]').selectOption("yes");
    await card.locator('[data-action="waiver-said-save"]').click();
    await card.getByText("its 90 days go on").waitFor();
    await p.context().close();
  });

  await step("Georgia: another state's pages have none of it, and someone with fewer rights sees no buttons", async () => {
    const p = await signedInPage({ width: 1280, height: 900 });   // a company of its own: the demo's team can't be changed
    ok(await api(p, "/api/auth/signup", { accept_terms: true, email: `ga99-${Date.now()}@example.com`, password: "smoke test password", name: "Gail Owner", company_name: "Georgia 99 Mechanical" }));
    const ny = await submitted(p, `Rochester ${Date.now()}`, { address: "12 Main St, Rochester, NY 14604" });
    await p.goto(`${BASE}/money/pay-app/${ny.id}/${ny.inv.id}`);
    await p.locator(`[data-form="voidsent-${ny.inv.id}"]`).click();
    await p.locator(".pull-back").waitFor();
    assert.equal(await p.locator('#waiver-said-card, [data-field="waiver_answer"]').count(), 0);
    const card = await openCard(p, ny.id);
    assert.equal(await affidavits(card).count(), 0);
    assert.doesNotMatch(await card.innerText(), /90 days|affidavit of nonpayment. File by/i);
    // Georgia, for a person who may neither send nor manage jobs.
    const ga = await submitted(p, `Fewer rights ${Date.now()}`);
    ok(await api(p, `/api/jobs/${ga.id}/waiver-signed/${ga.inv.id}`, { waiver_answer: "yes", waiver_kind: "interim", waiver_dated_on: day(70) }));
    const profs = ok(await api(p, "/api/team/profiles", { name: `Field ${Date.now()}`, perms: [] })).profiles;
    const invite = ok(await api(p, "/api/team/invite", { email: `ga-field-${Date.now()}@example.com`, profile_id: profs.at(-1).id }));
    const f = await signedInPage({ width: 1280, height: 900 });
    ok(await api(f, "/api/auth/accept-invite", { accept_terms: true, token: invite.invite_path.split("#invite=")[1], name: "Fay Field", password: "member password 1" }));
    await f.goto(`${BASE}/money/pay-app/${ga.id}/${ga.inv.id}`);
    await f.locator("h1").first().waitFor();
    assert.equal(await f.locator('[data-action="waiver-settled"], [data-action="waiver-said-save"], [data-action="void-sent"]').count(), 0);
    const seen = await openCard(f, ga.id);
    assert.equal(await seen.locator('[data-action^="compliance-lien-"], [data-action="compliance-waiver-ended"]').count(), 0);
    assert.equal((await api(f, `/api/jobs/${ga.id}/waiver-signed/${ga.inv.id}`, { waiver_id: "v1", waiver_settled: "returned" })).status, 403);
    // The company's export holds the record, and the job file downloads.
    const out = ok(await api(p, "/api/export"));
    assert.equal(out.jobs.find((x) => x.id === ga.id).invoices.at(-1).waiver_signed.waivers[0].dated_on, day(70));
    assert.equal(await p.evaluate(async (id) => (await fetch(`/api/jobs/${id}/archive/job-file.zip`)).status, ga.id), 200);
    await f.context().close();
    await p.context().close();
  });

  await step("Georgia: a record after the job was marked done keeps the earlier lien date and asks what it was", async () => {
    const p = await signedInPage({ width: 390, height: 844 });
    const j = await job(p, `Later visit ${Date.now()}`, { retainage_pct: 0 });
    const line = (await read(p, j.id)).sov.lines[0].id;
    ok(await api(p, `/api/jobs/${j.id}/daily-record`, { notes: "Hung the last grille", date: day(3), today: day() }));
    ok(await api(p, `/api/jobs/${j.id}/sov-progress`, { done: { [line]: "1" } }));
    ok(await api(p, `/api/jobs/${j.id}/done`, { notes: "", today: day(1) }));
    ok(await api(p, `/api/jobs/${j.id}/daily-record`, { notes: "Reset a loose grille", date: day(), today: day() }));
    const card = await openCard(p, j.id);
    const later = card.locator(".lien-later", { hasText: "Reset a loose grille" });
    await later.waitFor();
    const last = async () => (ok(await api(p, "/api/compliance")).jobs.find((x) => x.job_id === j.id)).inputs.last_furnished_on;
    assert.equal(await last(), day(3));
    await later.locator('[data-as="contract"]').click();
    await later.getByText("Before the later visit, the lien was to be filed by").waitFor();
    assert.equal(await last(), day());
    await later.locator('[data-as=""]').click();
    await later.locator('[data-as="repair"]').click();
    await later.getByText("A repair or warranty visit, said by").waitFor();
    assert.equal(await last(), day(3));
    await p.context().close();
  });

  await step("Georgia: New job asks a public client's retainage, and an imported contract's days after the client is paid", async () => {
    const p = await signedInPage({ width: 1280, height: 900 });
    const name = `School gym ${Date.now()}`;
    await p.goto(`${BASE}/jobs`);
    await p.click('[data-action="toggle-form"][data-form="newjob"]');
    if (!(await p.locator("#contract-text-newjob").isVisible())) {
      await p.locator('[data-more="nj-import"] > summary').click();
      await p.locator(".contract-paste > summary").click();
    }
    await p.fill("#contract-text-newjob", "Owner: Decatur City Schools. The Contract Sum is $9,000.00 for the tile work. Subcontractor shall be paid within 7 days after Contractor receives payment from Owner.");
    await p.click('[data-action="contract-paste"][data-for="newjob"]');
    const offer = p.locator("#nj-after-paid");
    await offer.waitFor();
    assert.equal(await offer.isChecked(), false);
    assert.equal(await p.inputValue("#nj-terms"), "");
    await offer.check();
    await p.fill("#nj-name", name);
    if (await p.locator("#nj-customer").isVisible() === false) await p.click('[data-action="nj-client-mode"][data-mode="new"]');
    await p.fill("#nj-customer", `${name} client`);
    await p.selectOption("#nj-client-type", "public");
    assert.equal(await p.inputValue("#nj-retainage"), "");
    await p.locator("#nj-public-retainage", { hasText: "0 is a normal answer" }).waitFor();
    await p.fill("#nj-approver", "Sam Reed"); await p.fill("#nj-email", "ap@school.example"); await p.fill("#nj-phone", "(404) 555-0101");
    await p.fill("#nj-street", "5 Elm St"); await p.fill("#nj-city", "Decatur"); await p.selectOption("#nj-state", "GA"); await p.fill("#nj-zip", "30030");
    await p.fill("#nj-amount", "9,000");
    await p.click('[data-action="create-job"]');
    await p.locator("#nj-retainage-err", { hasText: "0 is fine" }).waitFor();
    await p.fill("#nj-retainage", "0");
    await p.click('[data-action="create-job"]');
    await p.locator(".job-head h1", { hasText: name }).waitFor();
    const made = ok(await api(p, "/api/state")).jobs.find((x) => x.name === name);
    const full = await read(p, made.id);
    assert.equal(full.retainage_pct, 0);
    assert.deepEqual([full.prompt_pay.contract_days, full.prompt_pay.contract_from], [7, "paid"]);
    assert.equal(await p.locator(".retainage-public").count(), 0);
    await p.context().close();
  });

  await step("Georgia: a DBE certification needs checking until the certifier confirms it", async () => {
    const p = await signedInPage({ width: 1024, height: 800 });
    const doc = ok(await api(p, "/api/compliance/docs", { type: "dbe", issuer: "Certifier 99", expires_on: "2027-06-30" })).doc_id;
    await p.goto(`${BASE}/jobs/compliance`);
    const row = p.locator("#compliance-docs tr", { hasText: "Certifier 99" });
    await row.getByText("Needs checking").waitFor();
    await row.locator('[data-action="compliance-doc-checked"]').click();
    await row.locator(".field-error", { hasText: "Enter the day you checked" }).waitFor();
    await row.locator('[data-field="checked_on"]').fill(day());
    await row.locator('[data-action="compliance-doc-checked"]').click();
    await row.getByText("Confirmed with the certifier").waitFor();
    assert.match(await row.innerText(), /Current/);
    // The day corrected, then taken back, then confirmed again.
    await row.getByRole("button", { name: /^Change/ }).click();
    await row.locator('[data-field="checked_on"]').fill(day(1));
    await row.locator('[data-action="compliance-doc-checked"]').click();
    await p.waitForFunction(async ([id, on]) => (await (await fetch("/api/compliance")).json()).docs.find((d) => d.id === id).checked_on === on, [doc, day(1)]);
    await row.getByRole("button", { name: /^Undo/ }).click();
    await row.getByText("Needs checking").waitFor();
    await row.locator('[data-field="checked_on"]').fill(day(1));
    await row.locator('[data-action="compliance-doc-checked"]').click();
    await row.getByText("Confirmed with the certifier").waitFor();
    ok(await api(p, `/api/compliance/docs/${doc}/delete`, {}));
    await p.context().close();
  });

  // The live demo, on its own server as 86-demo.mjs; read-only there (as in production) saves nothing.
  const DEMO = process.env.DURACASH_DEMO_URL_UNDER_TEST || "";
  if (DEMO) await step("Georgia: the demo shows a pay app's waiver card, and a read-only one refuses a change in words", async () => {
    const p = await (await browser.newContext({ viewport: { width: 390, height: 844 } })).newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(DEMO + "/");
    ok(await api(p, "/api/auth/demo", {}));
    const jobs = [];
    for (const j of ok(await api(p, "/api/state")).jobs) jobs.push(ok(await api(p, `/api/jobs/${j.id}`)).job);
    const [j, inv] = jobs.flatMap((x) => x.invoices.map((i) => [x, i])).find(([, i]) => i.waiver_ask);
    await p.goto(`${DEMO}/money/pay-app/${j.id}/${inv.id}`);
    const card = p.locator("#waiver-said-card");
    await card.getByRole("button", { name: "Answer" }).last().click();
    await card.locator('[data-field="waiver_answer"]').selectOption("no");
    await card.locator('[data-action="waiver-said-save"]').click();
    await p.locator("body", { hasText: /No lien waiver was signed|read-only demo/ }).waitFor();
    await p.goto(`${DEMO}/jobs/compliance`);
    await p.locator(`[data-more="lien-${j.id}"]`).waitFor();
    await p.context().close();
  });
}
