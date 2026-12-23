// Browser steps for a job record an open draft pay app bills (Dec 23): Delete, and a lower quantity on
// Edit, say so first, bring the draft in line and say what it went from and to. A company of its own.
// Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";

export default async function ({ browser, BASE, step, errors }) {
  let p, jobId, lineId, number;
  const api = (path, body) => p.evaluate(async ([path, body]) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return [r.status, await r.json()];
  }, [path, body]);
  const ok = async (path, body) => { const [status, got] = await api(path, body); assert.equal(status, 200, JSON.stringify(got).slice(0, 300)); return got; };
  const draft = async () => (await ok(`/api/jobs/${jobId}`)).job.invoices.find(i => ["draft", "awaiting_approval"].includes(i.status));
  const card = () => p.locator("details.job-records");
  async function openRecords() {
    await p.goto(`${BASE}/jobs/${jobId}`);
    await card().waitFor();
    if (await card().getAttribute("open") === null) await card().locator(":scope > summary").click();
  }

  await step("Delete a job record an open draft bills: the question names the draft, and the page says what it went from and to", async () => {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    p = await ctx.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(BASE + "/");
    await ok("/api/auth/signup", { accept_terms: true, email: `record-draft-${Date.now()}@example.com`, password: "smoke test password", name: "Maria Reyes", company_name: "Record Build" });
    let st = await ok("/api/jobs", { phone: "(404) 555-0100", approver_confirmed: true, approver: "Lee", name: "Oak Street Kitchen", street: "12 Oak St", city: "Decatur",
      state: "GA", zip: "30030", customer: "Lee Homes", role: "Owner", new_customer: true, ap_email: "pay@lee.example", contract_cents: 600000, retainage_pct: 0 });
    jobId = st.jobs[0].id;
    st = await ok(`/api/jobs/${jobId}/sov`, { lines: [{ item: "1", description: "Rough-in wiring", unit: "ea", quantity: "100", rate: "50" }, { item: "2", description: "Panel", unit: "LS", quantity: "1", rate: "1000" }], op_pct: "0" });
    lineId = (await ok(`/api/jobs/${jobId}`)).job.sov.lines[0].id;
    for (const qty of ["10", "30"]) await ok(`/api/jobs/${jobId}/daily-record`, { notes: `Pulled ${qty}`, sections: { quantities: [{ line_id: lineId, qty }] } });
    await ok(`/api/jobs/${jobId}/sov-progress`, { done: {} });
    const was = await draft();
    number = was.number;
    assert.equal(was.amount_cents, 200000);
    await openRecords();
    await card().getByRole("button", { name: /^Delete Diary entry .*: 30 ea Rough-in wiring/ }).click();
    const dialog = p.locator("dialog.confirm-dialog");
    await dialog.getByText(`The open draft ${number} bills this work and will be updated.`).waitFor();
    await dialog.getByRole("button", { name: "Delete" }).click();
    await card().locator(".saved-result").getByText(`${number} went from $2,000.00 to $500.00.`, { exact: true }).waitFor();
    const now = await draft();
    assert.deepEqual([now.number, now.amount_cents], [number, 50000]);
    await p.goto(`${BASE}/money/pay-app/${jobId}/${now.id}`);
    await p.locator("#main").getByText("$500.00").first().waitFor();
  });

  await step("Lower a quantity on a job record an open draft bills: the form names the draft first, and the job page says what it went from and to", async () => {
    await openRecords();
    await card().getByRole("button", { name: /^Edit Diary entry .*: 10 ea Rough-in wiring/ }).click();
    await p.locator("#daily-draft-note").getByText(`The open draft ${number} bills this work.`).waitFor();
    await p.fill(`#daily-qty-${lineId}`, "4");
    await p.getByRole("button", { name: "Save changes" }).click();
    await card().locator(".saved-result").getByText(`${number} went from $500.00 to $200.00.`, { exact: true }).waitFor();
    assert.equal((await draft()).amount_cents, 20000);
    // What was said goes with the page; words alone change nothing on the draft.
    await openRecords();
    assert.equal(await card().locator(".saved-result").count(), 0);
    await p.context().close();
  });
}
