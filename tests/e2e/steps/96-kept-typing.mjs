// Browser steps for typed work kept on the device (Dec 24, static/js/typed.js): New job record, New job
// and the schedule of values through a reload, an idle sign-out, another person on the same iPad, a save
// whose answer was lost, Start over and Log out. Companies of their own. Run by tests/e2e/smoke.mjs.
// DURACASH_SHOTS=<folder> saves pictures of each.
import assert from "node:assert/strict";
import { join } from "node:path";

export default async function ({ browser, BASE, step, errors }) {
  const PASSWORD = "smoke test password";
  let p, ctx, email, jobId, otherId, lines;
  const api = (path, body, on = p) => on.evaluate(async ([path, body]) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return [r.status, await r.json()];
  }, [path, body]);
  const ok = async (path, body, on) => { const [status, got] = await api(path, body, on); assert.equal(status, 200, JSON.stringify(got).slice(0, 300)); return got; };
  const kept = (on = p) => on.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith("duracash-typed")).map(k => JSON.parse(localStorage.getItem(k))));
  const settled = (on = p) => on.waitForLoadState("networkidle");
  const dialog = () => p.locator("dialog.confirm-dialog");
  const line = (form = "daily") => p.locator(`#typed-line-${form}`);
  const shot = async (name) => {
    if (!process.env.DURACASH_SHOTS) return;
    for (const [w, h] of [[1024, 768], [768, 1024]]) for (const colorScheme of ["light", "dark"]) {
      await p.setViewportSize({ width: w, height: h });
      await p.emulateMedia({ colorScheme });
      await p.waitForTimeout(500);   // the menu slides away on the narrow layout
      await p.evaluate(() => { const at = document.querySelector(".typed-line"); if (at) at.scrollIntoView({ block: "center" }); else scrollTo(0, 0); });
      await p.screenshot({ path: join(process.env.DURACASH_SHOTS, `${name}-${w}-${colorScheme}.png`) });
    }
    await p.setViewportSize({ width: 1024, height: 768 });
    await p.emulateMedia({ colorScheme: "light" });
  };
  const jobBody = (name) => ({ phone: "(404) 555-0100", approver_confirmed: true, approver: "Lee", name, street: "12 Oak St", city: "Decatur", state: "GA", zip: "30030",
    customer: "Lee Homes", role: "Owner", ap_email: "pay@lee.example", contract_cents: 600000, retainage_pct: 0 });
  // The page's own idle sign-out, without the hour's wait.
  const goIdle = async () => {
    await p.evaluate(async () => { const m = await import("/js/idle.js"); m.startIdleWatch(0.0005); await new Promise(r => setTimeout(r, 100)); m.idleCheck(); });
    await p.locator("#signup h2", { hasText: "Sign in" }).waitFor();
  };
  const signIn = async (as) => {
    await p.fill("#auth-form input[name=email]", as);
    await p.fill("#auth-form input[name=password]", PASSWORD);
    await p.click("#auth-form button[type=submit]");
    await p.locator("#logout").waitFor({ state: "attached" });
    await settled();
  };
  const openRecord = async (id = jobId) => { await p.evaluate((i) => localStorage.setItem("duracash-daily-job", i), id); await p.goto(BASE + "/jobs/daily"); await p.locator("#daily-notes").waitFor(); await settled(); };

  await step("A job record typed and not saved is there after a reload: the words, hours, quantities, ticks, sections and the job, with the photo asked for again", async () => {
    ctx = await browser.newContext({ viewport: { width: 1024, height: 768 }, serviceWorkers: "block" });   // a step below loses an answer
    p = await ctx.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(BASE + "/");
    email = `kept-${Date.now()}@example.com`;
    await ok("/api/auth/signup", { accept_terms: true, email, password: PASSWORD, name: "Maria Reyes", company_name: "Kept Build" });
    let st = await ok("/api/jobs", { ...jobBody("Oak Street Kitchen"), new_customer: true });
    jobId = st.jobs[0].id;
    st = await ok("/api/jobs", jobBody("Birch Porch"));
    otherId = st.jobs.find(j => j.name === "Birch Porch").id;
    await ok(`/api/jobs/${jobId}/sov`, { lines: [{ item: "1", description: "Rough-in wiring", unit: "ea", quantity: "100", rate: "50" }, { item: "2", description: "Panel", unit: "LS", quantity: "1", rate: "1000" }], op_pct: "0" });
    lines = (await ok(`/api/jobs/${jobId}`)).job.sov.lines.map(l => l.id);
    await openRecord();
    await p.fill("#daily-notes", "Framed the east wall");
    await p.selectOption("#daily-weather", "Rain");
    await p.fill(`#daily-qty-${lines[0]}`, "12");
    await p.fill(`#daily-qty-${lines[1]}`, "40");
    await p.selectOption("#daily-ts-pick-0", "__other");
    await p.fill("#daily-ts-name-0", "Ben");
    await p.fill("#daily-ts-hours-0", "8");
    await p.locator('[data-daily-section="punch"]').check();
    await p.fill("#daily-punch", "Fix the trim");
    await p.locator('[data-action="daily-chip"][data-kind="delivery"]').click();
    await p.fill("#daily-delivery-what-0", "24 sheets of drywall");
    await p.setInputFiles("#daily-delivery_0-files", { name: "ticket.jpg", mimeType: "image/jpeg", buffer: Buffer.from("x") });
    await p.getByText("ticket.jpg").waitFor();
    await p.reload();
    await line().getByText(/Pick up where you left off: typed today at \d{1,2}:\d\d [ap]m\. Nothing is saved yet\./).waitFor();
    await settled();
    await line().getByText("Add the photo again: ticket.jpg.").waitFor();
    assert.equal(await p.inputValue("#daily-job"), jobId);
    assert.deepEqual(await Promise.all(["#daily-notes", "#daily-weather", `#daily-qty-${lines[0]}`, `#daily-qty-${lines[1]}`, "#daily-ts-name-0", "#daily-ts-hours-0", "#daily-punch", "#daily-delivery-what-0"].map(s => p.inputValue(s))),
      ["Framed the east wall", "Rain", "12", "40", "Ben", "8", "Fix the trim", "24 sheets of drywall"]);
    await p.getByText("Total: 8 h").waitFor();
    assert.equal(((await ok("/api/state")).daily_records || []).length, 0, "nothing was saved by itself");
    await shot("record");
  });

  await step("Signed out for being idle, the sign-in page shows none of it, another person on the same iPad gets none of it, and it is there for the one who typed it", async () => {
    const invite = await ok("/api/team/invite", { email: `two-${email}`, profile_id: "member" });
    const theirs = await browser.newContext();
    const q = await theirs.newPage();
    await q.goto(BASE + "/");
    await ok("/api/auth/accept-invite", { token: String(invite.invite_link || invite.invite_path).split("invite=")[1], name: "Bo Second", password: PASSWORD, accept_terms: true }, q);
    await theirs.close();
    // Typed a moment before the end: it is kept too.
    await p.fill("#daily-materials", "Romex");
    await goIdle();
    assert.doesNotMatch(await p.innerText("body"), /Framed|Oak Street|typed|left off|drywall/i);
    await shot("signed-out");
    await signIn(`two-${email}`);
    await openRecord();
    assert.equal(await p.inputValue("#daily-notes"), "");
    assert.equal(await p.locator(".typed-line").count(), 0);
    await p.fill("#daily-notes", "Bo's words");
    await goIdle();
    await signIn(email);
    await openRecord();
    await line().waitFor();
    assert.equal(await p.inputValue("#daily-notes"), "Framed the east wall");
    assert.equal(await p.inputValue("#daily-materials"), "Romex");
  });

  await step("The schedule changed since: a quantity whose line is gone is left to copy, one that moved on is marked Check, and nothing lands on another line", async () => {
    await p.waitForFunction(() => Object.keys(localStorage).some(k => k.startsWith("duracash-typed")));
    await ok(`/api/jobs/${jobId}/sov-progress`, { done: { [lines[1]]: "0.25" } });
    await ok(`/api/jobs/${jobId}/sov`, { lines: [{ id: lines[1], item: "2", description: "Panel", unit: "LS", quantity: "1", rate: "1000" }, { item: "1", description: "Rough-in wiring", unit: "ea", quantity: "100", rate: "50" }], op_pct: "0" });
    await p.reload();
    await line().getByText("one quantity has no line now").waitFor();
    await settled();
    assert.equal(await p.innerText("#typed-loose-daily"), "Rough-in wiring: 12 ea");
    await line().getByText("Panel is at 25% now. It was at 0% when you typed 40% done to date.").waitFor();
    assert.equal(await p.locator(`#daily-qty-${lines[1]}-from .from-look`).count(), 1);
    assert.equal(await p.inputValue(`#daily-qty-${lines[1]}`), "40");
    const fresh = (await ok(`/api/jobs/${jobId}`)).job.sov.lines.find(l => l.description === "Rough-in wiring").id;
    assert.notEqual(fresh, lines[0]);
    assert.equal(await p.inputValue(`#daily-qty-${fresh}`), "");
    await shot("record-changed");
  });

  await step("A save whose answer was lost, then a reload: saving again says it was saved already, and there is one record; saved, nothing is kept", async () => {
    await p.route("**/daily-record", async (r) => { await r.fetch(); await r.abort(); });
    await p.getByRole("button", { name: "Save job record" }).click();
    await p.getByText("Couldn't confirm that it saved.").waitFor();
    await p.unroute("**/daily-record");
    await p.reload();
    await line().getByText("The last save had no answer, so it may be saved already. Save again: it won't be recorded twice.").waitFor();
    await settled();
    await shot("record-lost-answer");
    await p.getByRole("button", { name: "Save job record" }).click();
    await p.locator(".saved-result").waitFor();
    const records = (await ok("/api/state")).daily_records;
    assert.equal(records.length, 1, JSON.stringify(records.map(r => r.notes)));
    assert.equal(await p.inputValue("#daily-notes"), "");
    assert.deepEqual((await kept()).map(e => e.data.fields.notes), ["Bo's words"], "only the other person's is left");
    await p.reload();
    await p.locator("#daily-notes").waitFor();
    assert.equal(await p.locator(".typed-line").count(), 0);
  });

  await step("Another job's record waits under its own name; Start over asks, then empties the form", async () => {
    await openRecord();
    await p.fill("#daily-notes", "Oak again");
    await p.selectOption("#daily-job", jobId);
    await p.locator('.tabs [data-tab="jobs"]').click();
    await p.locator(`[data-action="daily-for-job"][data-id="${otherId}"]`).first().click();
    const waits = p.locator(".typed-line.waiting");
    await waits.getByText(/You have a job record for Oak Street Kitchen that isn't saved, typed today at/).waitFor();
    assert.equal(await p.inputValue("#daily-job"), otherId);
    assert.equal(await p.inputValue("#daily-notes"), "");
    await waits.getByRole("button", { name: "Pick up where you left off" }).click();
    await line().waitFor();
    assert.deepEqual([await p.inputValue("#daily-job"), await p.inputValue("#daily-notes")], [jobId, "Oak again"]);
    await line().getByRole("button", { name: "Start over" }).click();
    await dialog().getByText("Clear what you typed and start over?").waitFor();
    await dialog().getByRole("button", { name: "Cancel" }).click();
    assert.equal(await p.inputValue("#daily-notes"), "Oak again");
    await line().getByRole("button", { name: "Start over" }).click();
    await dialog().getByRole("button", { name: "Start over" }).click();
    await line().waitFor({ state: "detached" });
    assert.equal(await p.inputValue("#daily-notes"), "");
    assert.equal((await kept()).length, 1);
  });

  await step("New job comes back after a reload with its client and schedule lines, not its notes, and saves once", async () => {
    await p.goto(BASE + "/jobs");
    await p.locator('.top [data-action="toggle-form"]').click();
    await p.fill("#nj-name", "Elm Street Bath");
    await p.fill("#nj-street", "9 Elm St");
    await p.fill("#nj-city", "Decatur");
    await p.fill("#nj-zip", "30030");
    await p.fill("#nj-amount", "4800");
    await p.locator('[data-action="nj-client-mode"][data-mode="existing"]').click();
    await p.selectOption("#nj-client", "Lee Homes");
    await p.fill("#nj-note", "Gate code 4411");
    await p.locator("details.nj-sov > summary").click();
    await p.fill("#nj-sov-desc-0", "Tile");
    await p.fill("#nj-sov-qty-0", "1");
    await p.fill("#nj-sov-rate-0", "4800");
    await p.locator('[data-action="nj-sov-add"]').click();
    await p.reload();
    await line("newjob").getByText("Notes aren't kept on this device, since they can hold a gate code. Type them again.").waitFor();
    await settled();
    assert.ok(!JSON.stringify(await kept()).includes("4411"));
    assert.deepEqual(await Promise.all(["#nj-name", "#nj-amount", "#nj-client", "#nj-sov-desc-0", "#nj-note"].map(s => p.inputValue(s))), ["Elm Street Bath", "$4,800.00", "Lee Homes", "Tile", ""]);
    assert.equal(await p.locator("#nj-sov-desc-3").count(), 1, "the line added is there");
    await shot("newjob");
    // In the app, it waits: Open jobs says so, and New job opens it.
    await p.locator('.tabs [data-tab="daily"]').click();
    await p.locator('.tabs [data-tab="jobs"]').click();
    await p.getByText(/You have a new job, Elm Street Bath, that isn't saved, typed today at/).waitFor();
    await shot("newjob-waiting");
    await p.getByRole("button", { name: "Pick up where you left off" }).click();
    await p.selectOption("#nj-state", "GA");
    await p.locator('[data-action="create-job"]').click();
    await p.getByRole("heading", { name: "Elm Street Bath" }).waitFor();
    assert.equal((await kept()).length, 1);
  });

  await step("The schedule editor comes back with typed and pasted rows; another person's newer figure stays, and what was typed for it is there to copy", async () => {
    await p.goto(`${BASE}/jobs/${otherId}`);
    await p.locator("#sov-card").waitFor();
    if (await p.locator('details#sov-card:not([open])').count()) await p.locator("#sov-card > summary").click();
    await p.locator('[data-action="sov-start"]').click();
    await p.fill("#sov-paste", "Decking\t100\tSF\t40\nRailing\t20\tLF\t100");
    await p.locator('[data-action="sov-read"]').click();
    await p.waitForFunction(() => document.querySelector('.sov-desc[data-sov-row="1"]')?.value === "Railing");
    await p.fill("#sov-paste", "Stairs\t1\tLS\t500");
    await p.reload();
    await line("sov").waitFor();
    await settled();
    assert.deepEqual(await p.locator(".sov-edit .sov-desc").evaluateAll(els => els.map(e => e.value)), ["Decking", "Railing"]);
    assert.equal(await p.inputValue("#sov-paste"), "Stairs\t1\tLS\t500", "the rows not read yet too");
    await p.locator('[data-action="sov-read"]').click();
    await p.locator('.sov-desc[data-sov-row="2"]').waitFor();
    await p.fill('[data-sov-row="2"][data-sov-field="rate"]', "0.01");
    await p.fill('[data-sov-row="0"][data-sov-field="rate"]', "39.9999");
    await p.fill('[data-sov-row="0"][data-sov-field="rate"]', "40");
    await shot("schedule");
    await p.locator('[data-action="sov-save-contract"]').click();
    await dialog().getByRole("button", { name: "Change the contract" }).click();
    await p.locator(".sov-edit").waitFor({ state: "detached" });
    await p.waitForFunction(() => Object.keys(localStorage).filter(k => k.startsWith("duracash-typed")).length === 1);
    assert.equal(await p.locator(".typed-line").count(), 0);
    // Edited again; meanwhile someone changes the same line and takes another off.
    await p.locator('[data-action="sov-start"]').click();
    await p.fill('[data-sov-row="0"][data-sov-field="quantity"]', "120");
    await p.fill('[data-sov-row="1"][data-sov-field="rate"]', "110");
    await p.waitForFunction(() => Object.keys(localStorage).filter(k => k.startsWith("duracash-typed")).length === 2);
    const saved = (await ok(`/api/jobs/${otherId}`)).job.sov.lines;
    await ok(`/api/jobs/${otherId}/sov`, { lines: [{ id: saved[0].id, description: "Decking", unit: "SF", quantity: "90", rate: "40" }, { id: saved[2].id, description: "Stairs", unit: "LS", quantity: "1", rate: "0.01" }], op_pct: "", update_contract: true });
    await p.reload();
    await line("sov").getByText(/The schedule changed since you typed this: one line was changed, one was removed\./).waitFor();
    await settled();
    assert.equal(await p.inputValue('[data-sov-row="0"][data-sov-field="quantity"]'), "90");
    assert.equal(await p.innerText("#typed-loose-sov"), "Item\tDescription\tQty\tUnit\tUnit rate\n1\tDecking\t120\tSF\t40.00\n2\tRailing\t20\tLF\t110");
    await shot("schedule-changed");
    await p.locator('[data-action="sov-cancel"]').click();
    assert.equal(await p.locator(".typed-line").count(), 0, "Cancel drops it");
    assert.equal((await kept()).length, 1);
  });

  await step("Two tabs on New job record: the newest typing is kept, and neither tab's boxes change", async () => {
    await openRecord();
    await p.fill("#daily-notes", "First tab");
    await p.waitForFunction(() => Object.values(localStorage).some(v => v.includes("First tab")));
    const two = await ctx.newPage();
    two.on("pageerror", (e) => errors.push(e.message));
    await two.goto(BASE + "/jobs/daily");
    await two.locator("#typed-line-daily").waitFor();
    await settled(two);
    await two.fill("#daily-notes", "Second tab");
    await two.waitForFunction(() => Object.values(localStorage).some(v => v.includes("Second tab")));
    assert.equal(await p.inputValue("#daily-notes"), "First tab");
    await p.reload();
    await line().waitFor();
    await settled();
    assert.equal(await p.inputValue("#daily-notes"), "Second tab");
    await two.close();
  });

  await step("Log out says what isn't saved, and clears it from the device; the one who typed it finds an empty form", async () => {
    await p.locator("#logout").click();
    await dialog().getByText("You have typed work that isn't saved: a job record for Oak Street Kitchen. Logging out clears it from this device.").waitFor();
    if (process.env.DURACASH_SHOTS) await p.screenshot({ path: join(process.env.DURACASH_SHOTS, "log-out.png") });
    await dialog().getByRole("button", { name: "Cancel" }).click();
    assert.equal(await p.inputValue("#daily-notes"), "Second tab");
    await p.locator("#logout").click();
    await dialog().getByRole("button", { name: "Log out" }).click();
    await p.locator("#signup h2", { hasText: "Sign in" }).waitFor();
    assert.deepEqual((await kept()).map(e => e.data.fields.notes), ["Bo's words"]);
    await signIn(email);
    await openRecord();
    assert.equal(await p.inputValue("#daily-notes"), "");
    assert.equal(await p.locator(".typed-line").count(), 0);
    await ctx.close();
  });
}
