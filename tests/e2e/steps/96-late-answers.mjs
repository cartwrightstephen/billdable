// Browser steps for answers that come late (the second Dec 24 review of kept typing): a job record still
// saving, or its photo still going up, while the person types another job's record; New job and the schedule
// while they save; the already-billed offer after another edit; a page left open past midnight; New job in
// two tabs. A company of its own. Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";

export default async function ({ browser, BASE, step, errors }) {
  let p, ctx, oak, birch;
  const api = (path, body, on = p) => on.evaluate(async ([path, body]) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return [r.status, await r.json()];
  }, [path, body]);
  const ok = async (...a) => { const [status, got] = await api(...a); assert.equal(status, 200, JSON.stringify(got).slice(0, 300)); return got; };
  const kept = () => p.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith("duracash-typed:")).map(k => JSON.parse(localStorage.getItem(k))).filter(e => e.data));
  const notesKept = async () => (await kept()).map(e => (e.data.fields || {}).notes).filter(Boolean);
  const settled = (on = p) => on.waitForLoadState("networkidle");
  const toast = (text) => p.locator("#toast", { hasText: text }).waitFor();
  const jobBody = (name) => ({ phone: "(404) 555-0100", approver_confirmed: true, approver: "Lee", name, street: "12 Oak St", city: "Decatur", state: "GA", zip: "30030",
    customer: "Lee Homes", role: "Owner", ap_email: "pay@lee.example", contract_cents: 600000, retainage_pct: 0 });
  // By the page's own links, so nothing on their way is lost with a reload.
  const recordOf = async (id) => {
    await p.locator('.tabs [data-tab="jobs"]').click();
    await p.locator(`[data-action="daily-for-job"][data-id="${id}"]`).first().click();
    await p.locator("#daily-notes").waitFor();
  };
  const type = async (words) => { await p.fill("#daily-notes", words); await p.waitForFunction((w) => Object.values(localStorage).some(v => v.includes(w)), words); };
  // The answers to this address wait until they are let go. answer: what is said instead of the server's own.
  const hold = async (glob, answer = null) => {
    let go, came;
    const gate = new Promise(r => { go = r; }), here = new Promise(r => { came = r; });
    await p.route(glob, async (r) => { const got = answer ? null : await r.fetch(); came(); await gate; await r.fulfill(answer ? { status: answer[0], contentType: "application/json", body: JSON.stringify(answer[1]) } : { response: got }); });
    return { here, go: async () => { go(); await p.waitForTimeout(400); await p.unroute(glob); } };
  };
  const save = () => p.locator('[data-action="daily-save"]').click();
  const records = async () => (await ok("/api/state")).daily_records || [];
  const inert = (sel) => p.locator(sel).evaluate(el => el.inert);
  const startOver = async () => { if (!(await p.locator('[data-action="typed-over"]').count())) { await p.reload(); await settled(); } await p.locator('[data-action="typed-over"]').click(); await p.locator("dialog.confirm-dialog").getByRole("button", { name: "Start over" }).click(); };

  await step("A job record's answer comes while another job's is typed: that one stays on the page and the device", async () => {
    ctx = await browser.newContext({ viewport: { width: 1024, height: 768 }, serviceWorkers: "block" });
    p = await ctx.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(BASE + "/");
    await ok("/api/auth/signup", { accept_terms: true, email: `late-${Date.now()}@example.com`, password: "smoke test password", name: "Maria Reyes", company_name: "Late Build" });
    let st = await ok("/api/jobs", { ...jobBody("Oak Kitchen"), new_customer: true });
    oak = st.jobs[0].id;
    st = await ok("/api/jobs", jobBody("Birch Porch"));
    birch = st.jobs.find(j => j.name === "Birch Porch").id;
    await p.goto(BASE + "/jobs");
    await settled();
    await recordOf(birch); await type("Birch words");
    await recordOf(oak); await type("Oak words");
    const h = await hold("**/daily-record");
    await save(); await h.here;
    assert.equal(await inert('[data-form-key="daily"]'), true);
    await recordOf(birch);
    assert.equal(await p.inputValue("#daily-notes"), "Birch words");
    assert.equal(await inert('[data-form-key="daily"]'), false, "this one isn't being saved");
    await h.go();
    await toast("Job record saved to Oak Kitchen.");
    assert.equal(await p.inputValue("#daily-notes"), "Birch words");
    assert.deepEqual(await notesKept(), ["Birch words"]);
    assert.deepEqual((await records()).map(r => [r.job_id, r.notes]), [[oak, "Oak words"]]);
    await save();
    await toast("Job record saved to Birch Porch.");
    assert.deepEqual((await records()).map(r => r.notes), ["Oak words", "Birch words"]);
    assert.deepEqual(await notesKept(), []);
  });

  await step("Another job's record is opened while the first one's photo goes up: the first is still sent, with its own words and photo", async () => {
    await recordOf(birch); await type("Birch second");
    await recordOf(oak); await type("Oak photo day");
    await p.locator('[data-action="daily-chip"][data-kind="photos"]').click();
    await p.setInputFiles("#daily-photos_0-files", [1, 2].map(n => ({ name: `oak${n}.jpg`, mimeType: "image/jpeg", buffer: Buffer.from(`oak${n}`) })));
    await p.getByText("oak2.jpg").waitFor();
    const h = await hold("**/api/import/file*");
    await save(); await h.here;
    await recordOf(birch);
    await h.go();
    await toast("Job record saved to Oak Kitchen.");
    assert.equal(await p.inputValue("#daily-notes"), "Birch second");
    const [entry, ...more] = await kept();
    assert.deepEqual([entry.data.fields.notes, entry.data.uploaded, entry.sends, entry.tried, more.length], ["Birch second", [], [], 0, 0]);
    const rec = (await records()).find(r => r.notes === "Oak photo day");
    const photos = (await ok(`/api/jobs/${oak}`)).job.records.filter(r => r.kind === "photo");
    assert.deepEqual(photos.map(r => r.daily_record_id), [rec.id, rec.id]);
    assert.equal((await records()).length, 3);
  });

  await step("A refusal and a lost answer that come late are said, and stay with their own record", async () => {
    await recordOf(oak); await type("Oak refused");
    let h = await hold("**/daily-record", [409, { error: "Check the form.", fields: { notes: "Enter the diary entry." } }]);
    await save(); await h.here;
    await recordOf(birch);
    await h.go();
    await toast("Not saved: your job record for Oak Kitchen.");
    assert.equal(await p.innerText("#daily-notes-err"), "", "it isn't Birch's");
    assert.deepEqual((await notesKept()).sort(), ["Birch second", "Oak refused"]);
    await recordOf(oak);
    assert.equal(await inert('[data-form-key="daily"]'), false);
    // The answer is lost after it saved: the line is on Oak's record, and saving it again is a repeat.
    await p.route("**/daily-record", async (r) => { await r.fetch(); await p.waitForTimeout(700); await r.abort(); });
    await save();
    await recordOf(birch);
    await toast("Couldn't confirm that it saved.");
    await p.unroute("**/daily-record");
    assert.deepEqual((await kept()).map(e => [e.data.fields.notes, !!e.tried]).sort(), [["Birch second", false], ["Oak refused", true]]);
    await recordOf(oak);
    await p.getByText("Save again: it won't be recorded twice.").waitFor();
    await save();
    await toast("This was already saved.");
    assert.equal((await records()).filter(r => r.notes === "Oak refused").length, 1);
  });

  await step("Back on the record that is still saving: it can't be typed in, and it is empty once it is in", async () => {
    await recordOf(oak); await type("Oak again");
    const h = await hold("**/daily-record");
    await save(); await h.here;
    await recordOf(birch); await recordOf(oak);
    assert.equal(await inert('[data-form-key="daily"]'), true);
    assert.equal(await p.innerText('[data-action="daily-save"]'), "Saving…");
    await h.go();
    await p.locator(".saved-result").waitFor();
    assert.equal(await p.inputValue("#daily-notes"), "");
    assert.equal(await inert('[data-form-key="daily"]'), false);
    assert.deepEqual(await notesKept(), ["Birch second"]);
  });

  await step("A photo the server knows and doesn't name is said to be on the job, not on this record", async () => {
    await recordOf(oak); await type("Oak unnamed");
    await p.locator('[data-action="daily-chip"][data-kind="photos"]').click();
    await p.setInputFiles("#daily-photos_0-files", { name: "roof.jpg", mimeType: "image/jpeg", buffer: Buffer.from("roof") });
    await p.route("**/api/import/file*", async (r) => { const got = await r.fetch(), data = await got.json(); delete data.uploaded_record_ids; await r.fulfill({ response: got, json: data }); });
    const h = await hold("**/daily-record", [409, { error: "Not now." }]);
    await save(); await h.here; await h.go();
    await p.getByText("Not now.").first().waitFor();
    await save();
    await toast("roof.jpg is on the job's records, but isn't attached to this one.");
    await p.unroute("**/api/import/file*");
    assert.equal(await p.locator(".daily-files").count(), 0);
  });

  await step("A page left open past midnight: a begun record keeps its day and says so, an untouched one moves on", async () => {
    await recordOf(birch); await startOver();
    // A window of its own: moving its clock back to now would sign it out for being idle.
    const day1 = p, own = await browser.newContext({ viewport: { width: 1024, height: 768 }, serviceWorkers: "block", storageState: await ctx.storageState() });
    p = await own.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(BASE + "/jobs"); await settled(); await recordOf(birch);
    const at = (h, m, add) => { const d = new Date(); d.setDate(d.getDate() - 1 + add); d.setHours(h, m, 0, 0); return d; };
    const day = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const punch = () => p.locator('[data-daily-section="punch"]').click();   // redraws the form
    await p.clock.setSystemTime(at(23, 50, 0));
    await punch();
    assert.equal(await p.inputValue("#daily-date"), day(at(0, 0, 0)));
    await p.clock.setSystemTime(at(0, 5, 1));
    await punch();
    assert.equal(await p.inputValue("#daily-date"), day(at(0, 0, 1)), "nothing typed yet");
    await p.clock.setSystemTime(at(23, 50, 0));
    await punch();
    await type("Late pour");
    await p.clock.setSystemTime(at(0, 10, 1));
    await punch();
    assert.equal(await p.inputValue("#daily-date"), day(at(0, 0, 0)));
    await p.getByText(/^The date is .* Change it if the record is for another day\.$/).waitFor();
    await save();
    await p.locator(".saved-result").waitFor();
    assert.equal((await records()).find(r => r.notes === "Late pour").day, day(at(0, 0, 0)));
    assert.equal(await p.inputValue("#daily-date"), day(at(0, 0, 1)), "the next one is today's");
    await own.close();
    p = day1;
  });

  const G703 = `ITEM NO.,DESCRIPTION OF WORK,SCHEDULED VALUE,FROM PREVIOUS APPLICATION,THIS PERIOD,MATERIALS PRESENTLY STORED,TOTAL COMPLETED AND STORED TO DATE,%,BALANCE TO FINISH,RETAINAGE
1,Mobilization,"$3,000.00","900.00","600.00",-,"1,500.00",50%,"1,500.00","150.00"
2,Rough-in wiring,"3,000.00","1,200.00",-,-,"1,200.00",40%,"1,800.00","120.00"
,GRAND TOTAL,"$6,000.00","2,100.00","600.00",-,"2,700.00",45%,"3,300.00","270.00"
`;
  const offer = () => p.locator("#sov-offer");
  await step("The already-billed offer stays through another edit of the schedule, and says so when it no longer fits", async () => {
    await p.goto(`${BASE}/jobs/${oak}`);
    await settled();
    await p.locator('#sov-card [data-action="sov-start"]').first().click();
    const [c] = await Promise.all([p.waitForEvent("filechooser"), p.locator('[data-action="sov-choose-file"]').click()]);
    await c.setFiles({ name: "G703 no 3.csv", mimeType: "text/csv", buffer: Buffer.from(G703) });
    await p.locator("#sov-read-said").waitFor();
    await p.locator('[data-action="sov-save"]').click();
    await offer().waitFor();
    const change = async (...boxes) => {
      await p.locator('#sov-card [data-action="sov-start"]').click();
      for (const [row, field, value] of boxes) await p.fill(`[data-sov-row="${row}"][data-sov-field="${field}"]`, value);
      await p.locator('[data-action="sov-save"]').click();
      await p.locator("#sov-paste").waitFor({ state: "detached" });
    };
    await change([0, "description", "Mobilization and permits"]);
    await offer().getByRole("button", { name: "Carry the total to date, $2,700.00" }).waitFor();
    await p.reload();
    await offer().getByRole("button", { name: "Carry the total to date, $2,700.00" }).waitFor();
    await settled();
    await change([0, "rate", "5000"], [1, "rate", "1000"]);   // less than the $1,200.00 billed on it
    await offer().getByText("no longer fit").waitFor();
    await p.reload();
    await offer().getByText("no longer fit").waitFor();
    await settled();
    await p.locator('[data-action="sov-offer-close"]').click();
    await offer().waitFor({ state: "detached" });
    await p.reload(); await settled();
    assert.equal(await offer().count(), 0);
  });

  await step("The schedule can't be typed in while it saves, through a redraw too, and can again after a refusal and after no answer", async () => {
    await p.locator('#sov-card [data-action="sov-start"]').click();
    await p.fill('[data-sov-row="0"][data-sov-field="description"]', "Permits");
    const button = p.locator('[data-action="sov-save"]');
    const redraw = () => p.evaluate(async () => (await import("/js/app-core.js")).render());
    for (const end of ["refused", "lost", "saved"]) {
      const h = await hold("**/sov", end === "refused" ? [409, { error: "Not now." }] : end === "lost" ? [503, {}] : null);
      await button.click(); await h.here;
      assert.equal(await inert("#sov-card"), true, end);
      await redraw();
      assert.equal(await inert("#sov-card"), true, end);
      assert.equal(await button.innerText(), "Saving…");
      await h.go();
      if (end === "saved") await p.locator("#sov-paste").waitFor({ state: "detached" });
      else { assert.equal(await button.innerText(), "Save schedule"); assert.equal(await p.inputValue('[data-sov-row="0"][data-sov-field="description"]'), "Permits"); }
      assert.equal(await inert("#sov-card"), false, end);
    }
  });

  await step("New job can't be typed in while it saves; left meanwhile, it saves and nobody is moved off the page they are on", async () => {
    const fill = async (name) => {
      await p.goto(`${BASE}/jobs?new=1`);
      await p.locator("#nj-name").waitFor(); await settled();
      for (const [id, v] of [["name", name], ["street", "1 Elm St"], ["city", "Decatur"], ["zip", "30030"], ["amount", "4800"]]) await p.fill(`#nj-${id}`, v);
      await p.selectOption("#nj-state", "GA").catch(() => p.fill("#nj-state", "GA"));
      await p.locator('[data-action="nj-client-mode"][data-mode="existing"]').click();
      await p.selectOption("#nj-client", "Lee Homes");
    };
    await fill("Elm Bath");
    const card = '[data-form-key="newjob"]', button = p.locator('[data-action="create-job"]');
    let h = await hold("**/api/jobs", [409, { error: "Not now." }]);
    await button.click(); await h.here;
    assert.equal(await inert(card), true);
    await p.evaluate(async () => (await import("/js/app-core.js")).render());
    assert.equal(await inert(card), true);
    assert.equal(await button.innerText(), "Saving…");
    await h.go();
    assert.equal(await inert(card), false);
    assert.equal(await button.innerText(), "Save job");
    h = await hold("**/api/jobs");
    await button.click(); await h.here;
    await recordOf(birch); await type("Birch while the job saves");
    await h.go();
    await toast("Job saved: Elm Bath.");
    assert.equal(await p.inputValue("#daily-notes"), "Birch while the job saves");
    assert.ok((await ok("/api/state")).jobs.some(j => j.name === "Elm Bath"));
    assert.deepEqual((await kept()).filter(e => e.form !== "sov" && e.form !== "sovoffer").map(e => e.form), ["daily"]);
    await startOver();
  });

  await step("New job typed in two tabs: the one written over says so", async () => {
    await p.goto(`${BASE}/jobs?new=1`); await p.locator("#nj-name").waitFor(); await settled();
    const two = await ctx.newPage();
    two.on("pageerror", (e) => errors.push(e.message));
    await two.goto(`${BASE}/jobs?new=1`); await two.locator("#nj-name").waitFor(); await settled(two);
    await p.fill("#nj-name", "Tab one job");
    await p.waitForFunction(() => Object.values(localStorage).some(v => v.includes("Tab one job")));
    await two.fill("#nj-name", "Tab two job");
    await p.getByText("This is being typed in another tab too, and this device keeps only that one now.").waitFor();
    assert.equal(await p.inputValue("#nj-name"), "Tab one job");
    assert.equal(await two.getByText("in another tab").count(), 0);
    await two.close();
    await ctx.close();
  });
}
