// Browser steps for Tell us about the day (New job record): what someone says fills in the form,
// each box with the words it came from; the person picks a line that fits more than one, checks,
// and saves. Words that name another job ask which. Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";

const SHOTS = process.env.DURACASH_SHOTS || "";   // a folder for screenshots, when looking at the page

export default async function ({ BASE, step, signedInPage }) {
  const makeJob = (p, name) => p.evaluate(async (n) => {
    const send = async (path, body) => (await (await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).json());
    const st = await send("/api/jobs", { name: n, address: "9 Elm St", customer: `${n} Owner`, client_type: "owner", approver: "Lou Vance",
      phone: "(404) 555-0100", ap_email: "lou@example.com", contract_cents: 1000000 });
    const id = st.jobs.find((j) => j.name === n).id;
    const r = await send(`/api/jobs/${id}/sov`, { op_pct: "0", lines: [
      { description: "Water closets", quantity: "2", unit: "EA", rate: "500" }, { description: "Kitchen sink", quantity: "2", unit: "EA", rate: "500" },
      { description: "Bathroom sinks", quantity: "3", unit: "EA", rate: "500" }, { description: "Drywall hang and finish", quantity: "1000", unit: "SF", rate: "3" },
      { description: "Bathroom tile", quantity: "1", unit: "LS", rate: "3500" }] });
    if (!r.jobs) throw new Error(JSON.stringify(r).slice(0, 300));
    return id;
  }, name);
  // The page redraws as its first answers come in: wait for it to settle, and pick until it sticks.
  const open = async (p, id) => {
    await p.goto(`${BASE}/jobs/daily`);
    await p.waitForLoadState("networkidle");
    for (let n = 0; n < 10; n++) {
      await p.selectOption("#daily-job", id).catch(() => {});
      await p.waitForTimeout(150);
      if (await p.inputValue("#daily-job") === id) return;
    }
    assert.equal(await p.inputValue("#daily-job"), id, "the job stays picked");
  };
  const say = async (p, words) => {
    await p.fill("#daily-said", words);
    await p.click('[data-action="daily-words-fill"]');
  };
  const shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }); };

  await step("Tell us about the day: the words fill in the form, nothing is saved until Save, and the record keeps them", async () => {
    const p = await signedInPage({ width: 820, height: 1180 });
    const name = `Voice job ${Date.now()}`;
    const id = await makeJob(p, name);
    await open(p, id);
    const words = "me 8 hours jose 4 hours rained till ten installed two toilets and 2 sinks hung 400 square feet of drywall bathroom tile is about 60 percent done got the vanity delivered the owner asked me to move the outlet electrical rough in passed";
    await say(p, words);
    await p.locator(".words-result", { hasText: "Filled in" }).waitFor();
    assert.equal(await p.inputValue("#daily-ts-hours-0"), "8");
    assert.equal(await p.inputValue("#daily-ts-name-1"), "Jose");
    assert.equal(await p.inputValue("#daily-ts-hours-1"), "4");
    assert.equal(await p.inputValue("#daily-weather"), "Rain");
    assert.equal(await p.inputValue('input[aria-label^="Water closets"]'), "2");
    assert.equal(await p.inputValue('input[aria-label^="Drywall"]'), "400");
    assert.equal(await p.inputValue('input[aria-label^="Bathroom tile"]'), "60");
    assert.equal(await p.inputValue("#daily-delivery-what-0"), "the vanity");
    assert.equal(await p.inputValue("#daily-conversation-text-0"), "the owner asked me to move the outlet");
    assert.equal(await p.inputValue("#daily-inspections-outcome-0"), "electrical rough in passed");
    assert.match(await p.innerText("#daily-ts-name-1-from"), /Check.*jose 4 hours.*Not on your team/s);
    assert.ok(await p.locator(".from-check #daily-ts-name-1").count(), "the outside worker is highlighted");
    // "2 sinks" fits two lines: neither is filled in until one is picked.
    assert.equal(await p.inputValue('input[aria-label^="Bathroom sinks"]'), "");
    await shot(p, "filled-ipad");
    await p.locator(".words-ask").getByRole("button", { name: "Bathroom sinks" }).click();
    await p.waitForFunction(() => document.querySelector('input[aria-label^="Bathroom sinks"]').value === "2");
    // Changing a box marked Check takes its highlight off.
    await p.fill("#daily-ts-name-1", "Jose Diaz");
    assert.equal(await p.locator(".from-check #daily-ts-name-1").count(), 0);
    const before = await p.evaluate(async () => (await (await fetch("/api/state")).json()).daily_records.length);
    await p.reload();   // nothing was saved, and nothing is left
    await p.waitForLoadState("networkidle");
    assert.equal(await p.evaluate(async () => (await (await fetch("/api/state")).json()).daily_records.length), before);
    await open(p, id);
    await say(p, words);
    await p.locator(".words-result", { hasText: "Filled in" }).waitFor();
    await p.locator(".words-ask").getByRole("button", { name: "Bathroom sinks" }).click();
    await p.getByRole("button", { name: "Save job record" }).click();
    await p.locator(".saved-result", { hasText: "1 diary entry" }).waitFor();
    const rec = await p.evaluate(async (jid) => (await (await fetch("/api/state")).json()).daily_records.filter((r) => r.job_id === jid).pop(), id);
    assert.equal(rec.said, words);
    assert.equal(rec.weather, "Rain");
    assert.equal(rec.crew_count, 2);
    assert.equal(rec.sections.quantities.length, 4);
    const said = p.locator(".card", { hasText: "Recent diary entries" }).locator(".said").first();
    await said.locator("summary").click();
    await said.getByText("me 8 hours jose 4 hours").waitFor();
    await shot(p, "saved-ipad");
    await p.context().close();
  });

  await step("Tell us about the day: another job named asks which, and a box already filled in asks before it changes", async () => {
    const p = await signedInPage({ width: 375, height: 812 });
    const stamp = Date.now();
    const picked = await makeJob(p, `Alder ${stamp}`);
    const other = await makeJob(p, `Birchmont ${stamp}`);
    await open(p, picked);
    await p.fill("#daily-notes", "My own note");
    await say(p, `at the Birchmont ${stamp} job we set two toilets and it was sunny`);
    await p.locator("#words-ask-text", { hasText: "Which job is this for?" }).waitFor();
    assert.equal(await p.inputValue('input[aria-label^="Water closets"]'), "", "nothing is filled in before the answer");
    await shot(p, "which-job-phone");
    await p.locator(".words-ask").getByRole("button", { name: `Birchmont ${stamp}` }).click();
    const dialog = p.locator("dialog.confirm-dialog");
    await dialog.getByText("You already filled in Diary").waitFor();
    await dialog.getByRole("button", { name: "Keep what I typed" }).click();
    await p.locator(".words-result", { hasText: "Filled in" }).waitFor();
    assert.equal(await p.inputValue("#daily-job"), other);
    assert.equal(await p.inputValue("#daily-notes"), "My own note");
    assert.equal(await p.inputValue('input[aria-label^="Water closets"]'), "2");
    assert.equal(await p.inputValue("#daily-weather"), "Clear");
    const wide = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(wide <= 0, `the page doesn't scroll sideways on a phone (${wide}px)`);
    // The words corrected and read again take the place of the first ones.
    await say(p, `at the Birchmont ${stamp} job we set one toilet and it was sunny`);
    await dialog.getByRole("button", { name: "Keep what I typed" }).click();
    await p.waitForFunction(() => document.querySelector('input[aria-label^="Water closets"]').value === "1");
    await shot(p, "refilled-phone");
    await p.context().close();
  });
}
