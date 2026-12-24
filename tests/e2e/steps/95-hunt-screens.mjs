// Browser steps for the Dec 23 hunt in the screens: a save whose answer is lost is said to be
// unsure and recorded once, the waiver type picked stays and is the one sent, the day's record
// can't be typed in while it saves, a date is taken when its box is left, and ticks, chosen files
// and the Inbox's picks stay when something else on the page saves; and from the Dec 24 review, the
// Inbox files the kind it shows and a New job saved again keeps its contract. Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";

// A request from inside the signed-in page: { status, data }.
async function api(p, path, body) {
  return p.evaluate(async ([path, body]) => {
    const res = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return { status: res.status, data: await res.json().catch(() => null) };
  }, [path, body]);
}
async function ok(p, path, body) {
  const r = await api(p, path, body);
  assert.equal(r.status, 200, `${path}: ${JSON.stringify(r.data).slice(0, 300)}`);
  return r.data;
}
const toast = (p, text) => p.locator("#toast", { hasText: text }).waitFor();
const UNSURE = "Couldn't confirm that it saved";
const TWICE = "This was already saved. It wasn't recorded twice.";

export default async function ({ browser, BASE, step, errors }) {
  // A company of its own, so nothing here changes the demo's figures.
  const company = async (viewport = { width: 1280, height: 900 }) => {
    const ctx = await browser.newContext({ viewport, serviceWorkers: "block" });
    const p = await ctx.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(BASE + "/");
    await ok(p, "/api/auth/signup", { accept_terms: true, email: `hunt95-${Date.now()}@example.com`, password: "smoke test password", name: "Rae Screens", company_name: "Screens Builders" });
    const job = async (name) => (await ok(p, "/api/jobs", { name, address: "12 Peach St, Atlanta, GA 30303", customer: "Peachline Builders", client_type: "gc", role: "GC",
      approver: "Mara Lee", approver_confirmed: true, ap_email: "ap@peachline.example", phone: "(404) 555-0142", contract_cents: 1_000_000, retainage_pct: 0 })).jobs.find(j => j.name === name).id;
    return { p, elm: await job("Elm addition"), oak: await job("Oak porch") };
  };
  // PA-01 of a job, approved and marked sent.
  const sentPayApp = async (p, jobId) => {
    const line = (await ok(p, `/api/jobs/${jobId}`)).job.sov_view.lines[0].id;
    await ok(p, `/api/jobs/${jobId}/sov-progress`, { done: { [line]: "0.4" }, notes: "", period_to: "" });
    const draft = (await ok(p, `/api/jobs/${jobId}`)).job.invoices[0];
    for (const item of draft.packet || []) if (item.required && !item.present) await ok(p, `/api/jobs/${jobId}/resolve/${item.id}`, { reason: "Browser test" });
    const ready = (await ok(p, `/api/jobs/${jobId}`)).job.invoices[0];
    await ok(p, `/api/jobs/${jobId}/payapp-approve`, { invoice_id: ready.id, stamp: ready.approval.stamp, signature: "Smoke Signer" });
    await ok(p, `/api/jobs/${jobId}/send`, { reviewed: (ready.email_preview || {}).stamp || "" });
    return ready.id;
  };
  // The next save to this address goes through on the server and its answer is lost on the way back.
  const loseAnswer = (p, url) => p.route(url, async (route) => { await route.fetch(); await route.abort("connectionreset"); }, { times: 1 });

  await step("A payment whose answer was lost says it couldn't be confirmed, and Record again doesn't record it twice", async () => {
    const { p, elm } = await company();
    await sentPayApp(p, elm);
    await p.goto(`${BASE}/jobs/${elm}`);
    const open = () => p.locator('[data-action="record-payment"], [data-action="toggle-form"][data-form="match"]').first().click();
    await open();
    const form = p.locator('[data-form-key="match"]');
    await form.waitFor();
    await p.fill("#match-amt", "1000");
    await loseAnswer(p, "**/match-payment");
    await form.locator('[data-action="match"]').click();
    await toast(p, UNSURE);
    const paid = async () => (await ok(p, `/api/jobs/${elm}`)).job.payments.map(x => x.amount_cents);
    assert.deepEqual(await paid(), [100_000], "it did save");
    assert.match(await p.inputValue("#match-amt"), /1,?000/, "what was typed is still there");
    await form.locator('[data-action="match"]').click();
    await toast(p, TWICE);
    assert.deepEqual(await paid(), [100_000]);
    // A second one of the same amount is asked about, and recorded once a person says it is another payment.
    await form.waitFor({ state: "detached" });
    await open();
    await p.fill("#match-amt", "1000");
    await form.locator('[data-action="match"]').click();
    const asked = p.locator("dialog.confirm-dialog[open]", { hasText: "is already recorded on" });
    await asked.waitFor();
    assert.equal((await paid()).length, 1);
    await loseAnswer(p, "**/match-payment");   // and that answer lost too: Record again asks nothing and records nothing more
    await asked.getByRole("button", { name: "It's another payment" }).click();
    await toast(p, UNSURE);
    assert.equal((await paid()).length, 2);
    await form.locator('[data-action="match"]').click();
    await toast(p, TWICE);
    assert.equal(await asked.count(), 0);
    assert.equal((await paid()).length, 2);
    await p.context().close();
  });

  await step("A job record changed after a save with no answer: the page says the first one was saved and keeps the changed one", async () => {
    const { p, elm } = await company();
    await p.goto(`${BASE}/jobs/daily`);
    await p.selectOption("#daily-job", elm);
    await p.fill("#daily-notes", "Hung the doors");
    await loseAnswer(p, "**/daily-record");
    await p.locator('[data-action="daily-save"]').click();
    await toast(p, UNSURE);
    await p.fill("#daily-notes", "Hung the doors and trim");
    await p.locator('[data-action="daily-save"]').click();
    await p.locator(".action-error", { hasText: "Your first try was saved" }).waitFor();
    assert.equal(await p.inputValue("#daily-notes"), "Hung the doors and trim");
    const notes = async () => (await ok(p, "/api/state")).daily_records.map(r => r.notes);
    assert.deepEqual(await notes(), ["Hung the doors"]);
    await p.locator('[data-action="daily-save"]').click();
    await p.locator("dialog.confirm-dialog", { hasText: "An earlier save of this is in already." }).getByRole("button").last().click();
    await p.locator(".saved-result").waitFor();
    assert.deepEqual(await notes(), ["Hung the doors", "Hung the doors and trim"]);
    await p.context().close();
  });

  await step("Closeout keeps the waiver type picked, files the signed copy as it and sends it", async () => {
    const { p, elm } = await company();
    const inv = await sentPayApp(p, elm);
    await ok(p, `/api/jobs/${elm}/match-payment`, { amount_cents: 150_000, reference: "R95", invoice_id: inv });
    await p.goto(`${BASE}/money/waiver/${elm}`);
    const select = p.locator(`#waiver-kind-${inv}`);
    assert.equal(await select.inputValue(), "unconditional_progress");
    await select.selectOption("conditional_progress");
    await p.locator('[data-action="waiver-state"]').click();
    await p.locator(`[data-waiver-hint="${inv}"]`, { hasText: "Before the money arrives" }).waitFor();
    assert.equal(await select.inputValue(), "conditional_progress", "Show redrew the page");
    const upload = p.waitForRequest(r => r.url().includes("/api/import/file"));
    const [chooser] = await Promise.all([p.waitForEvent("filechooser"), p.locator('.waiver-row [data-action="pick-files"]:not([data-capture])').click()]);
    await chooser.setFiles({ name: "signed.txt", mimeType: "text/plain", buffer: Buffer.from("Conditional waiver, Elm addition") });
    assert.match((await upload).url(), /waiver_kind=conditional_progress/);
    await toast(p, "added to the job records");
    assert.equal(await select.inputValue(), "conditional_progress", "the upload redrew the page");
    // The line is about the type picked: this one is on file, the suggested one isn't.
    const line = p.locator(`[data-waiver-file="${inv}"]`);
    await line.getByText("Sends signed.txt from the job records.").waitFor();
    await select.selectOption("unconditional_progress");
    await line.getByText("Add the signed unconditional waiver to the job records, then send.").waitFor();
    await select.selectOption("conditional_progress");
    await line.getByText("Sends signed.txt from the job records.").waitFor();
    const asked = p.waitForRequest(r => r.url().endsWith("/waiver"));
    await p.locator(`[data-action="waiver"][data-inv="${inv}"]`).click();
    assert.equal(JSON.parse((await asked).postData()).kind, "conditional_progress");
    await p.context().close();
  });

  await step("The day's record says Saving… and can't be typed in until it has saved", async () => {
    const { p, elm } = await company();
    await p.goto(`${BASE}/jobs/daily`);
    await p.selectOption("#daily-job", elm);
    await p.fill("#daily-notes", "Set the tubs");
    let go;
    const held = new Promise(done => { go = done; });
    await p.route("**/daily-record", async (route) => { await held; await route.continue(); }, { times: 1 });
    await p.locator('[data-action="daily-save"]').click();
    await p.locator('[data-action="daily-save"]', { hasText: "Saving…" }).waitFor();
    assert.equal(await p.locator('[data-form-key="daily"]').evaluate(el => el.inert), true);
    await p.locator("#daily-notes").evaluate(el => el.focus());
    await p.keyboard.type(" and more");
    assert.equal(await p.inputValue("#daily-notes"), "Set the tubs", "nothing goes in that the save would lose");
    go();
    await p.locator(".saved-result").waitFor();
    assert.equal(await p.locator('[data-form-key="daily"]').evaluate(el => el.inert), false);
    await p.fill("#daily-notes", "The next one");
    // Refused: what was typed is there to put right.
    await p.route("**/daily-record", (route) => route.fulfill({ status: 409, contentType: "application/json", body: '{"error":"No.","fields":{"notes":"Say more."}}' }), { times: 1 });
    await p.locator('[data-action="daily-save"]').click();
    await p.locator("#daily-notes-err", { hasText: "Say more." }).waitFor();
    assert.equal(await p.locator('[data-form-key="daily"]').evaluate(el => el.inert), false);
    assert.equal(await p.inputValue("#daily-notes"), "The next one");
    assert.equal(await p.evaluate(() => document.activeElement.id), "daily-notes");
    await p.context().close();
  });

  await step("Hours typed as 7,5 or 7:30 stay as typed and are asked for again, never saved as another number", async () => {
    const { p, elm } = await company();
    await p.goto(`${BASE}/jobs/daily`);
    await p.selectOption("#daily-job", elm);
    await p.selectOption("#daily-ts-pick-0", { index: 1 });
    for (const typed of ["7,5", "7:30", "-8"]) {
      await p.fill("#daily-ts-hours-0", typed);
      assert.equal(await p.inputValue("#daily-ts-hours-0"), typed);
      await p.locator('[data-action="daily-save"]').click();
      await p.locator("#daily-ts-hours-0-err", { hasText: "Enter hours like 7.5." }).waitFor();
    }
    assert.equal(((await ok(p, "/api/state")).daily_records || []).length, 0);
    await p.fill("#daily-ts-hours-0", "7.5");
    await p.locator("#daily-ts-total", { hasText: "Total: 7.5 h" }).waitFor();
    await p.context().close();
  });

  await step("A date typed is taken when its box is left or on Enter, and the cursor stays in it", async () => {
    const { p } = await company();
    // Due shows once the team is two people.
    const invite = await ok(p, "/api/team/invite", { email: `two95-${Date.now()}@example.com`, profile_id: "member" });
    const second = await (await browser.newContext()).newPage();
    await second.goto(BASE + "/");
    await ok(second, "/api/auth/accept-invite", { token: String(invite.invite_link || invite.invite_path).split("invite=")[1], name: "Ben Second", password: "smoke test password", accept_terms: true });
    await second.context().close();
    await ok(p, "/api/tasks", { title: "Order the panel", job_id: "", due: "2026-12-26", assignee_id: "", ball_in_court: "us" });
    await p.goto(`${BASE}/dashboard`);
    await p.locator('[data-action="todo-period"][data-period="range"]').click();   // no dates yet: every task
    const saves = [];
    p.on("request", r => { if (r.method() === "POST" && r.url().includes("/api/tasks/")) saves.push(JSON.parse(r.postData()).due); });
    const due = p.locator('.todo-due-date[data-todo-due="task"]');
    await due.focus();
    await p.keyboard.type("02022027", { delay: 60 });   // the same day first or month first
    assert.deepEqual(saves, [], "nothing is saved at the first key");
    await p.keyboard.press("Enter");
    await toast(p, "Due Feb 2, 2027.");
    assert.deepEqual(saves, ["2027-02-02"]);
    assert.equal(await p.evaluate(() => document.activeElement.dataset.todoDue), "task", "the redraw keeps the cursor there");
    // Picked from the calendar: a change with no key pressed is taken at once.
    await due.evaluate(el => { el.value = "2027-03-01"; el.dispatchEvent(new Event("change", { bubbles: true })); });
    await toast(p, "Due Mar 1, 2027.");
    assert.deepEqual(saves, ["2027-02-02", "2027-03-01"]);
    // The range of dates: the whole date goes in, then the list follows it.
    await p.focus("#todo-from");
    await p.keyboard.type("01012027", { delay: 60 });
    assert.equal(await p.inputValue("#todo-from"), "2027-01-01");
    await p.keyboard.press("Enter");
    assert.equal(await p.inputValue("#todo-from"), "2027-01-01");
    assert.equal(await p.evaluate(() => document.activeElement.id), "todo-from");
    // Half a date is not "no date": leaving it saves nothing.
    await due.focus();
    await p.keyboard.press("Backspace");
    await due.evaluate(el => el.blur());
    await p.waitForTimeout(200);
    assert.equal(saves.length, 2);
    await p.context().close();
  });

  await step("A tick and a chosen file stay when another form on the page saves, and go with their own save", async () => {
    const { p } = await company();
    await p.goto(`${BASE}/jobs/compliance`);
    await p.locator("details.compliance-add summary").click();
    await p.selectOption("#cdoc-type", { index: 0 });
    await p.fill("#cdoc-holder", "Screens Builders");
    await p.check("#cdoc-ai");
    await p.setInputFiles("#cdoc-file", { name: "coi.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 test") });
    await p.locator('details[data-more="creq-add"] summary').click();
    await p.selectOption("#creq-payer", { index: 1 });
    await p.locator('[data-action="compliance-add-req"]').click();
    await toast(p, "Saved");
    await p.locator('[data-action="compliance-delete-req"]').waitFor();
    assert.equal(await p.inputValue("#cdoc-holder"), "Screens Builders");
    assert.equal(await p.isChecked("#cdoc-ai"), true);
    assert.equal(await p.locator("#cdoc-file").evaluate(el => el.files[0] && el.files[0].name), "coi.pdf");
    const pick = (await ok(p, "/api/compliance")).types.find(t => /insurance/i.test(t.label)).key;
    await p.selectOption("#cdoc-type", pick);
    await p.selectOption("#cdoc-payer", { index: 1 });
    await p.fill("#cdoc-expires", "2027-12-31");
    await p.locator('[data-action="compliance-add-doc"]').click();
    await p.locator("a", { hasText: "Open file" }).waitFor();
    const doc = (await ok(p, "/api/compliance")).docs[0];
    assert.deepEqual([doc.additional_insured, !!doc.file_id], [true, true]);

    // New job: "This job already has pay apps" stays through a redraw of the form.
    await p.goto(`${BASE}/jobs`);
    await p.locator('[data-action="toggle-form"][data-form="newjob"]').first().click();
    await p.check("#nj-earlier");
    await p.locator('[data-action="nj-client-mode"][data-mode="new"]').click();
    assert.equal(await p.isChecked("#nj-earlier"), true);

    // A new profile's ticks, through an invite sent from the same page.
    await p.goto(`${BASE}/settings/team`);
    await p.locator('[data-action="profile-new"]').click();
    await p.fill("#profile-name", "Office");
    await p.locator("[data-perm]").nth(0).check();
    await p.locator("[data-perm]").nth(2).check();
    const ticked = () => p.locator("[data-perm]:checked").count();
    assert.equal(await ticked(), 2);
    await p.fill("#invite-email", "mo@example.com");
    await p.locator('[data-action="team-invite"]').click();
    await p.locator(".invite-result").waitFor();
    assert.equal(await ticked(), 2);
    await p.context().close();
  });

  await step("The Inbox keeps the job and kind picked on each card, and Import the job files go to", async () => {
    const { p, elm, oak } = await company();
    for (const text of ["Receipt from the yard", "Tile delivered", "A third note"]) await ok(p, "/api/import/text", { text, source: "paste", job_id: "" });
    await p.goto(`${BASE}/communications`);
    await p.locator(".inbox-item").nth(2).waitFor();
    const ids = await p.locator(".inbox-item").evaluateAll(els => els.map(e => e.dataset.item));
    await p.selectOption(`#inb-job-${ids[0]}`, elm);
    await p.selectOption(`#inb-kind-${ids[0]}`, "photo");
    await p.selectOption(`#inb-job-${ids[1]}`, oak);
    await p.locator(`[data-action="inbox-file"][data-item="${ids[1]}"]`).click();
    await p.locator(`.inbox-item[data-item="${ids[1]}"]`).waitFor({ state: "detached" });
    assert.deepEqual([await p.inputValue(`#inb-job-${ids[0]}`), await p.inputValue(`#inb-kind-${ids[0]}`)], [elm, "photo"]);
    await p.goto(`${BASE}/data/import`);
    await p.selectOption("#upload-job", oak);
    for (const name of ["one.txt", "two.txt"]) {
      const [chooser] = await Promise.all([p.waitForEvent("filechooser"), p.locator('.pointer-only [data-action="pick-files"]').click()]);
      await chooser.setFiles({ name, mimeType: "text/plain", buffer: Buffer.from(name) });
      await p.locator("#toast", { hasText: "1 file in the Inbox." }).waitFor();
      await p.evaluate(() => { document.getElementById("toast").textContent = ""; });
      assert.equal(await p.inputValue("#upload-job"), oak);
    }
    const jobs = (await ok(p, "/api/state")).inbox.filter(i => /\.txt$/.test(i.subject)).map(i => i.suggested_job_id);
    assert.deepEqual(jobs, [oak, oak]);
    await p.context().close();
  });

  await step("A kind picked on the Dashboard's Inbox row is on the Inbox card and is what Add files, and Undo starts on it again", async () => {
    const { p, elm } = await company();
    await ok(p, "/api/import/text", { text: "Elm addition week: Ben 40h at 41.50", source: "paste", job_id: elm });
    const item = async () => (await ok(p, "/api/state")).inbox[0];
    const { id } = await item();
    await p.goto(`${BASE}/dashboard`);
    await p.locator('[data-action="todo-period"][data-period="range"]').click();
    if (await p.locator('[data-action="queue-more"]').count()) await p.locator('[data-action="queue-more"]').click();
    await p.selectOption(`#inb-kind-${id}`, "payroll");
    await p.evaluate(() => window.nav("inbox"));
    const card = p.locator(`.inbox-item[data-item="${id}"]`);
    await card.getByText("Change type (Certified payroll)").waitFor();
    await card.locator('[data-action="inbox-file-suggested"]').first().click();
    await card.waitFor({ state: "detached" });
    assert.equal((await item()).filed_kind, "payroll");
    await p.locator(`[data-received="${id}"] [data-action="inbox-undo"]`).click();
    await card.getByText("Change type (Certified payroll)").waitFor();
    await p.context().close();
  });

  // New job for a client, with the contract's text pasted and read, and the answer to its first Save lost.
  const jobWithContract = async (p, name, client) => {
    await p.goto(`${BASE}/jobs`);
    await p.locator('[data-action="toggle-form"][data-form="newjob"]').first().click();
    await p.locator('[data-form-key="newjob"] summary', { hasText: "Import contract" }).click();
    await p.locator(".contract-paste summary").click();
    await p.fill("#contract-text-newjob", "Subcontract agreement between the parties for the work described in the attached scope.");
    await p.locator('[data-action="contract-paste"]').click();
    await p.locator(".contract-status", { hasText: "the pasted text" }).waitFor();
    await p.locator(`[data-action="nj-client-mode"][data-mode="${client ? "new" : "existing"}"]`).click();
    if (client) {
      await p.fill("#nj-customer", client);
      await p.selectOption("#nj-client-type", "gc");
      await p.fill('[data-form-key="newjob"] [data-field="approver"]', "Dee Park");
      await p.fill('[data-form-key="newjob"] [data-field="ap_email"]', "ap@park.example");
      await p.fill('[data-form-key="newjob"] [data-field="phone"]', "(404) 555-0177");
    } else await p.selectOption("#nj-client", { index: 1 });
    for (const [field, value] of Object.entries({ name, street: "4 Pine St", city: "Atlanta", zip: "30303", contract_cents: "25000" })) await p.fill(`[data-form-key="newjob"] [data-field="${field}"]`, value);
    await p.selectOption("#nj-state", "GA");
    await loseAnswer(p, "**/api/jobs");
    await p.locator('[data-action="create-job"]').click();
    await toast(p, UNSURE);
    // The page reads what is true again, so the job is on it when Save is tapped the second time. Asked of
    // the page itself: on GitHub's runner the answer can go by without its response event.
    const there = (n) => p.evaluate(async (n) => (await import("/js/state.js")).state.jobs.some(j => j.name === n), n);
    for (let i = 0; i < 50 && !(await there(name)); i += 1) await p.waitForTimeout(100);
    assert.ok(await there(name), "the page read the job its first try made");
    await p.locator('[data-action="create-job"]').click();
  };
  const contracts = async (p, name) => {
    const jobs = (await ok(p, "/api/state")).jobs.filter(j => j.name === name);
    assert.equal(jobs.length, 1, "one job");
    return (await ok(p, `/api/jobs/${jobs[0].id}`)).job.records.filter(r => r.kind === "contract").length;
  };

  await step("A New job saved again after a lost answer is one job, with its contract in the job records", async () => {
    const { p } = await company();
    await jobWithContract(p, "Pine deck", "");
    await p.waitForURL(/\/jobs\/job-/);
    assert.equal(await contracts(p, "Pine deck"), 1);
    await p.context().close();
  });

  await step("A New job for a new client whose first try saved offers to add the contract to it", async () => {
    const { p } = await company();
    await jobWithContract(p, "Fern deck", "Park Holdings");
    const offer = p.locator('[data-same-job="newjob"]');
    await offer.getByText("Your first try made the job Fern deck. The contract isn't in its job records yet.").waitFor();
    assert.equal(await contracts(p, "Fern deck"), 0);
    await offer.locator('[data-action="nj-first-open"]').click();
    await p.waitForURL(/\/jobs\/job-/);
    assert.equal(await contracts(p, "Fern deck"), 1);
    await p.context().close();
  });

  await step("Back with a question open closes it and stays on the page", async () => {
    const { p, elm } = await company();
    await p.goto(`${BASE}/jobs/compliance`);
    await p.evaluate((id) => window.nav("job", id), elm);
    await p.evaluate(async () => { (await import("/js/dom.js")).askConfirm("Delete it?", "Delete").then(a => { window.said = a; }); });
    await p.locator("dialog.confirm-dialog").waitFor();
    await p.evaluate(() => history.back());
    await p.locator("dialog.confirm-dialog").waitFor({ state: "detached" });
    assert.equal(await p.evaluate(() => window.said), false, "as Cancel");
    assert.equal(new URL(p.url()).pathname, `/jobs/${elm}`);
    await p.evaluate(() => history.back());
    await p.waitForFunction(() => location.pathname === "/jobs/compliance");
    await p.locator("#compliance-docs").waitFor();
    await p.context().close();
  });
}
