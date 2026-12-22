// Browser steps for Import/Export, Import: Daily logs and time sheets from another app (field_import.py).
// A company of its own. The files are modelled on the apps' published columns (testdata/field-apps).
// Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const sample = (name) => fileURLToPath(new URL(`../../../testdata/field-apps/${name}`, import.meta.url));

export default async function ({ browser, BASE, step, errors }) {
  let p, jobId;
  const api = (path, body) => p.evaluate(async ([path, body]) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return [r.status, await r.json()];
  }, [path, body]);
  const card = () => p.locator("#field-import");
  async function choose(name) {
    await p.goto(`${BASE}/data/import`);
    await p.waitForLoadState("networkidle");
    const [chooser] = await Promise.all([p.waitForEvent("filechooser"), card().getByRole("button", { name: "Choose the file" }).click()]);
    await chooser.setFiles(sample(name));
  }

  await step("Field app import: a Raken file asks a job for the rows it can't place, then makes job records marked with the file", async () => {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    p = await ctx.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(BASE + "/");
    let status = await p.evaluate(async (email) => (await fetch("/api/auth/signup", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ accept_terms: true, email, password: "smoke test password", name: "Maria Reyes", company_name: "Field Build" }) })).status, `field-${Date.now()}@example.com`);
    assert.equal(status, 200);
    let st;
    [status, st] = await api("/api/jobs", { phone: "(404) 555-0100", approver_confirmed: true, approver: "Lee", name: "Oak Street Kitchen", street: "12 Oak St", city: "Decatur",
      state: "GA", zip: "30030", customer: "Lee Homes", role: "Owner", new_customer: true, ap_email: "pay@lee.example", contract_cents: 600000, retainage_pct: 0 });
    assert.equal(status, 200, JSON.stringify(st));
    jobId = st.jobs[0].id;
    await choose("raken-time-cards.csv");
    await card().getByText("1 row needs a job.").waitFor();
    assert.equal(await card().getByRole("button", { name: /^Import \d/ }).count(), 0);
    await card().getByLabel("Job for Mill Creek Clubhouse · 2602").selectOption("skip");
    await card().getByText("Maria Reyes, 9.5 h", { exact: true }).waitFor();
    await card().getByText("Ben Okafor, 8 h (not on your team)").waitFor();
    await card().getByRole("button", { name: "Import 1 job record", exact: true }).click();
    await card().getByRole("button", { name: /^Undo import: raken-time-cards\.csv/ }).waitFor();
    await p.goto(`${BASE}/jobs/${jobId}`);
    const records = p.locator("details.job-records");
    if (await records.getAttribute("open") === null) await records.locator(":scope > summary").click();
    await records.getByText("Imported from Raken (raken-time-cards.csv) ·").first().waitFor();
  });

  await step("Field app import: the same file again is already recorded, and Undo import takes the records off", async () => {
    await choose("raken-time-cards.csv");
    await card().getByLabel("Job for Mill Creek Clubhouse · 2602").waitFor();
    await card().getByText("Everything here is already on a job record for this day.").waitFor();
    await card().getByRole("button", { name: "Cancel" }).click();
    await card().getByRole("button", { name: /^Undo import/ }).click();
    await p.locator("dialog.confirm-dialog").getByRole("button", { name: "Undo import" }).click();
    await card().getByText("Undone", { exact: true }).waitFor();
    const [, st] = await api(`/api/jobs/${jobId}`);
    assert.equal((st.job.records || []).length, 0);
  });

  await step("Field app import: any other file asks which column is which, on a phone, and remembers it", async () => {
    await p.setViewportSize({ width: 375, height: 812 });
    await choose("other-app-daily-log.csv");
    await card().getByRole("button", { name: "Show the job records" }).click();
    await card().getByText("Pick the column with the date.").first().waitFor();
    for (const [box, name] of [["date", "When"], ["person", "Who"], ["hours", "Hrs"], ["job", "Site"], ["description", "Work done"], ["weather", "Sky"], ["deliveries", "Delivered"]]) {
      await p.selectOption(`#fi-${box}`, { label: name });
    }
    const wide = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(wide <= 0, `the page is ${wide}px wider than the phone`);
    await card().getByRole("button", { name: "Show the job records" }).click();
    await card().getByLabel("Job for The Annex").selectOption("skip");
    await card().getByText("Weather: Overcast, 48F").waitFor();
    await card().getByRole("button", { name: "Import 1 job record", exact: true }).click();
    await card().getByRole("button", { name: /^Undo import: other-app-daily-log\.csv/ }).waitFor();
    await choose("other-app-daily-log.csv");
    await card().getByText("Read with the columns you used").waitFor();
    await card().getByRole("button", { name: "Cancel" }).click();
    await p.context().close();
  });
}
