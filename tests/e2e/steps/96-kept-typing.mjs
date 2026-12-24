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
  const kept = (on = p) => on.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith("duracash-typed:")).map(k => JSON.parse(localStorage.getItem(k))));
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
    await p.waitForFunction(() => Object.keys(localStorage).some(k => k.startsWith("duracash-typed:")));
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
    await p.waitForFunction(() => Object.keys(localStorage).filter(k => k.startsWith("duracash-typed:")).length === 1);
    assert.equal(await p.locator(".typed-line").count(), 0);
    // Edited again; meanwhile someone changes the same line and takes another off.
    await p.locator('[data-action="sov-start"]').click();
    await p.fill('[data-sov-row="0"][data-sov-field="quantity"]', "120");
    await p.fill('[data-sov-row="1"][data-sov-field="rate"]', "110");
    await p.waitForFunction(() => Object.keys(localStorage).filter(k => k.startsWith("duracash-typed:")).length === 2);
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

  const save = () => p.getByRole("button", { name: "Save job record" }).click();
  const losing = async (glob, fn) => {   // the server saves it, and its answer never comes
    await p.route(glob, async (r) => { await r.fetch(); await r.abort(); });
    await fn();
    await p.getByText("Couldn't confirm that it saved.").first().waitFor();
    await p.unroute(glob);
  };
  const records = async (words) => (await ok("/api/state")).daily_records.filter(r => r.notes.startsWith(words));
  const clearRecord = async (id) => { await openRecord(id); if (await line().count()) { await line().getByRole("button", { name: "Start over" }).click(); await dialog().getByRole("button", { name: "Start over" }).click(); await line().waitFor({ state: "detached" }); } };

  await step("A lost answer overnight: nothing changed, saved once and its quantity counted once; changed, refused, said at once and after a reload, and asked about", async () => {
    await clearRecord();
    await openRecord(otherId);
    const [deck] = (await ok(`/api/jobs/${otherId}`)).job.sov.lines;
    await p.fill("#daily-notes", "Overnight decking");
    await p.fill(`#daily-qty-${deck.id}`, "12");
    await losing("**/daily-record", save);
    await goIdle();   // as it is by morning
    await p.clock.setSystemTime(Date.now() + 15 * 60 * 60 * 1000);
    await signIn(email);
    await openRecord(otherId);
    await line().getByText("Save again: it won't be recorded twice.").waitFor();
    await settled();
    await save();
    await p.locator(".saved-result").waitFor();
    assert.equal((await records("Overnight")).length, 1);
    assert.equal((await ok(`/api/jobs/${otherId}`)).job.sov.lines[0].field_milli, 12000);
    await p.clock.setSystemTime(Date.now());
    await openRecord(otherId);
    await p.fill("#daily-notes", "Changed later");
    await losing("**/daily-record", save);
    await p.reload();
    await line().waitFor();
    await settled();
    await p.fill("#daily-notes", "Changed later, with a word more");
    await save();
    await line().getByText("Your first try was saved. Check the job's records before you save this again.").waitFor();
    await p.reload();
    await line().getByText("Your first try was saved. Check the job's records before you save this again.").waitFor();
    await settled();
    await shot("record-first-saved");
    await save();
    await dialog().getByText("An earlier save of this is in already. Check the job's records first. Save this as well?").waitFor();
    await dialog().getByRole("button", { name: "Cancel" }).click();
    assert.equal((await records("Changed")).length, 1);
    await clearRecord(otherId);
  });

  await step("One record in two tabs: saved in one, the other says so without a reload, and its Save makes no second record", async () => {
    await openRecord();
    await p.fill("#daily-notes", "Poured footing");
    await p.waitForFunction(() => Object.values(localStorage).some(v => v.includes("Poured footing")));
    const two = await ctx.newPage();
    two.on("pageerror", (e) => errors.push(e.message));
    await two.goto(BASE + "/jobs/daily");
    await two.locator("#typed-line-daily").waitFor();
    await settled(two);
    await save();
    await p.locator(".saved-result").waitFor();
    await two.getByText("This was saved in another tab. Check the job's records before you change it and save again.").waitFor();
    assert.equal(await two.getByText("Nothing is saved yet").count(), 0);
    assert.equal(await two.inputValue("#daily-notes"), "Poured footing");
    await two.getByRole("button", { name: "Save job record" }).click();
    await two.getByText("This was already saved. It wasn't recorded twice.").waitFor();
    assert.equal((await records("Poured")).length, 1);
    await two.close();
  });

  await step("A payroll file that went up before the save failed is still a payroll after a reload, and its name isn't kept", async () => {
    await openRecord();
    await p.locator('[data-action="daily-chip"][data-kind="other"]').click();
    await p.selectOption("#daily-other-kind-0", "payroll");
    await p.fill("#daily-other-note-0", "Ben 41 an hour");
    await p.setInputFiles("#daily-other_0-files", { name: "Payroll Ben Ortiz.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 x") });
    await p.getByText("Payroll Ben Ortiz.pdf").waitFor();
    await p.route("**/daily-record", (r) => r.abort());
    await save();
    await p.getByText("Couldn't confirm that it saved.").first().waitFor();
    await p.unroute("**/daily-record");
    assert.doesNotMatch(JSON.stringify(await kept()), /Ortiz|41 an hour/);
    await p.reload();
    await line().waitFor();
    await settled();
    assert.equal(await p.inputValue("#daily-other-kind-0"), "payroll");
    await p.getByText("A file, already uploaded").waitFor();
    await save();
    await p.locator(".saved-result").waitFor();
    assert.deepEqual((await ok(`/api/jobs/${jobId}`)).job.records.filter(r => r.kind === "payroll").length, 1);
  });

  await step("A schedule save whose answer was lost, item boxes blank: it is in, once, and nothing says otherwise", async () => {
    const st = await ok("/api/jobs", { ...jobBody("Cedar Den") });
    const id = st.jobs.find(j => j.name === "Cedar Den").id;
    const start = async () => { await p.goto(`${BASE}/jobs/${id}`); await p.locator("#sov-card").waitFor(); await settled(); if (await p.locator("details#sov-card:not([open])").count()) await p.locator("#sov-card > summary").click(); await p.locator('[data-action="sov-start"]').first().click(); };
    const row = async (n, what, rate) => { await p.fill(`.sov-desc[data-sov-row="${n}"]`, what); await p.fill(`[data-sov-row="${n}"][data-sov-field="rate"]`, rate); };
    await start();
    await row(0, "Framing", "4000"); await row(1, "Trim", "2000");
    await losing("**/sov", () => p.locator('[data-action="sov-save"]').click());
    await p.reload();
    await p.locator("#sov-card").waitFor();
    await settled();
    assert.equal(await p.locator(".typed-line").count(), 0);
    await start();
    await p.locator('[data-action="sov-add"]').click();
    await row(2, "Paint", "1000");
    await losing("**/sov", async () => { await p.locator('[data-action="sov-save-contract"]').click(); await dialog().getByRole("button", { name: "Change the contract" }).click(); });
    await p.reload();
    await p.locator("#sov-card").waitFor();
    await settled();
    assert.equal(await p.locator(".typed-line").count(), 0);
    const j = (await ok(`/api/jobs/${id}`)).job;
    assert.deepEqual([j.sov.lines.map(l => l.description), j.contract_cents], [["Framing", "Trim", "Paint"], 700000]);
  });

  await step("A G703 read, then a reload: its billed work is still offered after the save and after another reload, and the same file again is asked about", async () => {
    const st = await ok("/api/jobs", { ...jobBody("Clinic Wiring"), contract_cents: 10000000 });
    const id = st.jobs.find(j => j.name === "Clinic Wiring").id;
    const G703 = `ITEM NO.,DESCRIPTION OF WORK,SCHEDULED VALUE,FROM PREVIOUS APPLICATION,THIS PERIOD,MATERIALS PRESENTLY STORED,TOTAL COMPLETED AND STORED TO DATE,%,BALANCE TO FINISH,RETAINAGE
1,Mobilization,"$30,000.00","9,000.00","6,000.00",-,"15,000.00",50%,"15,000.00","1,500.00"
2,Rough-in wiring,"60,000.00","12,000.00",-,-,"12,000.00",20%,"48,000.00","1,200.00"
3,Trim out,"10,000.00",-,-,-,-,0%,"10,000.00",-
,GRAND TOTAL,"$100,000.00","21,000.00","6,000.00",-,"27,000.00",27%,"73,000.00","2,700.00"
`;
    const choose = async () => { const [c] = await Promise.all([p.waitForEvent("filechooser"), p.locator('[data-action="sov-choose-file"]').click()]); await c.setFiles({ name: "G703 no 3.csv", mimeType: "text/csv", buffer: Buffer.from(G703) }); };
    await p.goto(`${BASE}/jobs/${id}`);
    await p.locator('#sov-card [data-action="sov-start"]').first().click();
    await choose();
    await p.locator("#sov-read-said").waitFor();
    await p.reload();
    await line("sov").getByText(/^When G703 no 3\.csv was read: .*DESCRIPTION OF WORK.*Billed to date from/).waitFor();
    await line("sov").getByText("G703 no 3.csv: $27,000.00 already billed. Once the schedule is saved, you can carry it to Earlier pay apps.").waitFor();
    await settled();
    await shot("schedule-from-file");
    await choose();
    await dialog().getByText("G703 no 3.csv was already read, and gave 3 lines below.").waitFor();
    await dialog().getByRole("button", { name: "Cancel" }).click();
    await p.locator('[data-action="sov-save"]').click();
    await p.locator("#sov-offer").getByText("Carry it to Earlier pay apps").waitFor();
    await p.reload();
    await p.locator("#sov-offer").getByRole("button", { name: "Carry the total to date, $27,000.00" }).waitFor();
    await p.locator('[data-action="sov-offer-close"]').click();
    await p.locator("#sov-offer").waitFor({ state: "detached" });
  });

  await step("Something odd on the device is dropped, that is said, and the page is drawn", async () => {
    await openRecord();
    await p.fill("#daily-notes", "Second tab");
    await p.waitForFunction(() => Object.values(localStorage).some(v => v.includes("Second tab")));
    await p.goto(BASE + "/privacy");
    await p.evaluate(() => { for (const k of Object.keys(localStorage).filter(k => k.startsWith("duracash-typed:"))) { const e = JSON.parse(localStorage.getItem(k)); if (e.data.fields.notes === "Second tab") { e.data.words.picks = 5; localStorage.setItem(k, JSON.stringify(e)); } } });
    await p.goto(BASE + "/jobs/daily");
    await p.getByText("What you typed here before couldn't be brought back on this device.").waitFor();
    await settled();
    await p.fill("#daily-notes", "Second tab");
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
