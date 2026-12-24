// Browser steps for Read a photo of the page (New job record). The server under test usually has no
// OCR (CI's browser job has none): there the button isn't shown. The rest runs on a server of this
// file's own, on a free port with a fresh data folder, with the stand-in programs OCR's tests use
// (tests/ocr_help.py) in place of tesseract and pdftoppm. Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../../../", import.meta.url));
const SHOTS = process.env.DURACASH_SHOTS || "";   // a folder for screenshots, when looking at the page
const PAGE = "Tuesday log\nWill B hrs, Jose 6 hrs. Rained till 10.\nSet 2 toilets. Hung 4OO SF of dry-\nwall on the east wall. The owner asked us to move the vanity.\n";

export default async function ({ browser, BASE, step, signedInPage, errors }) {
  await step("New job record: with no OCR on the server, no photo button is shown and the words box is there", async () => {
    const p = await signedInPage({ width: 1024, height: 768 });
    await p.goto(`${BASE}/jobs/daily`);
    await p.locator("#daily-said").waitFor();
    await p.waitForLoadState("networkidle");
    const reads = await p.evaluate(async () => (await (await fetch("/api/auth/me")).json()).reads_photos);
    assert.equal(await p.getByText("Read a photo of the page").count(), reads ? 1 : 0);
    assert.equal(reads, false, "the demo's files are never read");
    await p.context().close();
  });

  const folder = mkdtempSync(join(tmpdir(), "duracash-day-page-"));
  const bin = join(folder, "bin");
  const set = (name, value) => (value ? writeFileSync(join(bin, name), value) : rmSync(join(bin, name), { force: true }));
  let server = null, url = "";
  const png = Buffer.concat([Buffer.from("89504e470d0a1a0a0000000d49484452", "hex"), Buffer.from("0000032000000258", "hex"), Buffer.from("080000000000000000", "hex")]);   // 800 x 600
  const photo = (name = "IMG_0412.png") => ({ name, mimeType: "image/png", buffer: png });

  const company = async (viewport) => {
    const ctx = await browser.newContext({ viewport, serviceWorkers: "block" });   // so that a step can hold an answer
    const p = await ctx.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(url + "/");
    const id = await p.evaluate(async () => {
      const send = async (path, body) => (await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).json();
      await send("/api/auth/signup", { accept_terms: true, email: `will-${Date.now()}@example.com`, password: "smoke test password", name: "Will Page", company_name: "Page Builders" });
      const st = await send("/api/jobs", { name: "Elm addition", address: "9 Elm St", customer: "Elm Owner", client_type: "owner", approver: "Lou Vance", phone: "(404) 555-0100", ap_email: "lou@example.com", contract_cents: 1000000 });
      await send(`/api/jobs/${st.jobs[0].id}/sov`, { op_pct: "0", lines: [{ description: "Water closets", quantity: "2", unit: "EA", rate: "500" }, { description: "Drywall hang and finish", quantity: "1000", unit: "SF", rate: "9" }] });
      return st.jobs[0].id;
    });
    await open(p, id);
    return { p, id };
  };
  // The page redraws as its first answers come in: wait for it to settle, and pick until it sticks.
  const open = async (p, id) => {
    await p.goto(`${url}/jobs/daily`);
    await p.waitForLoadState("networkidle");
    for (let n = 0; n < 10 && await p.inputValue("#daily-job").catch(() => "") !== id; n++) {
      await p.selectOption("#daily-job", id).catch(() => {});
      await p.waitForTimeout(150);
    }
    assert.equal(await p.inputValue("#daily-job"), id, "the job stays picked");
  };
  const shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }); };

  try {
    await step("Read a photo of the page: its own server with stand-in OCR programs starts", async () => {
      execFileSync("python3", ["-c", "import sys; sys.path.insert(0, 'tests'); from pathlib import Path; from ocr_help import StandIns; StandIns(Path(sys.argv[1]))", bin], { cwd: ROOT });
      const port = await new Promise((done, fail) => { const s = createServer(); s.on("error", fail); s.listen(0, "127.0.0.1", () => { const { port: free } = s.address(); s.close(() => done(free)); }); });
      const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith("OCR_") && !k.startsWith("DURACASH_")));
      server = spawn("python3", ["server.py"], { cwd: ROOT, stdio: "ignore", env: { ...env, DURACASH_DATA_DIR: join(folder, "data"), BACKUP_HOURS: "0", HOST: "127.0.0.1", PORT: String(port),
        DURACASH_DEMO: "readonly", OCR_ENABLED: "1", OCR_PAGE_SECONDS: "3", OCR_TESSERACT: join(bin, "tesseract"), OCR_PDFTOPPM: join(bin, "pdftoppm") } });
      const at = `http://127.0.0.1:${port}`;
      for (let n = 0; n < 100 && !url; n++) {
        await new Promise(r => setTimeout(r, 200));
        if (await fetch(`${at}/healthz`).then(r => r.ok, () => false)) url = at;
      }
      assert.ok(url, "the server answers");
    });
    if (!url) return;

    await step("Read a photo of the page: its words fill in the form, repairs are shown, and Save files the photo", async () => {
      set("text", PAGE);
      const { p, id } = await company({ width: 820, height: 1180 });
      await p.getByText("Printed or neatly hand-printed pages work best.").waitFor();
      await p.setInputFiles("#day-page-camera", photo());
      await p.locator(".words-result", { hasText: "from the page" }).waitFor();
      assert.match(await p.inputValue("#daily-said"), /Will 8 hrs, Jose 6 hrs.*Hung 400 SF of drywall on the east/s);
      assert.equal(await p.inputValue("#daily-ts-hours-0"), "8");
      assert.equal(await p.inputValue('input[aria-label^="Water closets"]'), "2");
      assert.equal(await p.inputValue('input[aria-label^="Drywall"]'), "400");
      assert.match(await p.innerText(".page-fixes"), /“Will B hrs” was taken as “Will 8 hrs”/);
      assert.match(await p.innerText("#daily-ts-hours-0-from, #daily-ts-pick-0-from"), /Check.*The page read “Will B hrs”/s);
      assert.equal(await p.locator(".from-check").count() > 3, true, "everything from the page says Check");
      await shot(p, "page-filled-ipad");
      // Corrected in the box and filled in again.
      await p.fill("#daily-said", (await p.inputValue("#daily-said")).replace("Will 8 hrs", "Will 7 hrs"));
      await p.click('[data-action="daily-words-fill"]');
      await p.waitForFunction(() => document.querySelector("#daily-ts-hours-0").value === "7");
      assert.ok(!/Will B hrs/.test(await p.innerText(".page-fixes")), "a figure corrected by hand is no longer listed");
      const before = await p.evaluate(async () => (await (await fetch("/api/state")).json()).files || []);
      assert.deepEqual(before, [], "nothing is filed before Save");
      await p.getByRole("button", { name: "Save job record" }).click();
      await p.locator(".saved-result", { hasText: "the photo of the page" }).waitFor();
      const job = await p.evaluate(async (jid) => (await (await fetch(`/api/jobs/${jid}`)).json()).job, id);
      const rec = job.records.find((r) => (r.file_ids || []).length);
      assert.equal(rec.label, "Diary page");
      assert.equal(rec.daily_record_id, job.records.find((r) => r.kind === "daily").daily_record_id);
      assert.equal(await p.locator(".day-page").count(), 0);
      await p.context().close();
    });

    await step("Read a photo of the page on a phone: busy, cancelled, unreadable and after a reload, the form is always there to fill in", async () => {
      set("mode", "hang");
      const { p, id } = await company({ width: 375, height: 812 });
      await p.setInputFiles("#day-page-file", photo("Monday.png"));
      const line = p.locator(".day-page [role=status]");
      await line.getByText(/Reading the page|Waiting for the reader/).waitFor();
      await shot(p, "page-reading-phone");
      await p.fill("#daily-notes", "Typed meanwhile");
      await p.getByRole("button", { name: "Cancel Monday.png" }).click();
      await p.locator(".day-page").waitFor({ state: "detached" });
      assert.equal(await p.inputValue("#daily-notes"), "Typed meanwhile");
      set("mode", "fail");
      await p.setInputFiles("#day-page-file", photo("Tuesday.png"));
      await line.getByText("This page couldn't be read.").waitFor();
      await shot(p, "page-unread-phone");
      assert.equal(await p.inputValue("#daily-notes"), "Typed meanwhile");
      await p.getByRole("button", { name: "Remove Tuesday.png" }).click();
      set("mode", "");
      set("text", PAGE);
      await p.setInputFiles("#day-page-file", photo("Wednesday.png"));
      // What was typed by hand is asked about, not written over.
      const dialog = p.locator("dialog.confirm-dialog");
      await dialog.getByText("Replace with what the page says?").waitFor({ timeout: 45_000 });
      await dialog.getByRole("button", { name: "Keep what I typed" }).click();
      await p.locator(".words-result", { hasText: "from the page" }).waitFor();
      assert.equal(await p.inputValue("#daily-notes"), "Typed meanwhile");
      const wide = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(wide <= 0, `the page doesn't scroll sideways on a phone (${wide}px)`);
      await open(p, id);   // a reload: the form is as it was (typed.js), and the photo is still there, its words not to be added twice
      await p.locator("#typed-line-daily").waitFor();
      await line.getByText("Its words are in the box above.").waitFor();
      assert.equal(await p.inputValue("#daily-notes"), "Typed meanwhile");
      await p.selectOption(".day-page select", "delivery");
      await shot(p, "page-filled-phone");
      await p.getByRole("button", { name: "Save job record" }).click();
      await p.locator(".saved-result", { hasText: "the photo of the page" }).waitFor();
      const recs = await p.evaluate(async (jid) => (await (await fetch(`/api/jobs/${jid}`)).json()).job.records, id);
      assert.deepEqual(recs.filter((r) => (r.file_ids || []).length).map((r) => [r.kind, r.ticket_type]), [["ticket", "delivery"]]);
      await p.context().close();
    });

    await step("Read a photo of the page: two photos, the job switched, the page left and come back to, and each photo is filed once, on the job saved", async () => {
      set("mode", "");
      set("text", PAGE);
      const { p, id } = await company({ width: 1024, height: 900 });
      const other = await p.evaluate(async () => (await (await fetch("/api/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Birch porch", address: "4 Birch St", customer: "Birch Owner",
        client_type: "owner", approver: "Lou Vance", phone: "(404) 555-0100", ap_email: "lou@example.com", contract_cents: 500000 }) })).json()).jobs.find((j) => j.name === "Birch porch").id);
      await open(p, id);
      await p.setInputFiles("#day-page-file", photo("One.png"));
      await p.locator(".words-result", { hasText: "from the page" }).waitFor();
      set("text", PAGE.replace("Tuesday log", "Second sheet").replace("Set 2 toilets", "Set 1 toilet"));
      await p.setInputFiles("#day-page-file", photo("Two.png"));
      await p.waitForFunction(() => document.querySelector("#daily-ts-hours-0").value === "16", null, { timeout: 45_000 });
      assert.match(await p.innerText("#daily-ts-pick-0-from"), /Check.*Added to the hours said before/s);
      // Left for another page of the app and come back: the photos and their words are still there.
      await p.evaluate(() => history.pushState(null, "", "/jobs"));
      await p.evaluate(() => dispatchEvent(new PopStateEvent("popstate")));
      await p.waitForFunction(() => !document.querySelector("#daily-said"));
      await p.evaluate(() => history.back());
      await p.locator("#daily-said").waitFor();
      assert.equal(await p.getByRole("button", { name: "Fill in from this page" }).count(), 0, "the form came back with their words in it");
      assert.equal(await p.inputValue("#daily-ts-hours-0"), "16");
      assert.equal(await p.locator(".day-page").count(), 2);
      await p.selectOption("#daily-job", other);
      await p.waitForFunction((want) => document.querySelector("#daily-job").value === want, other);
      await p.fill("#daily-notes", "Porch steps");
      await p.getByRole("button", { name: "Save job record" }).click();
      await p.locator(".saved-result", { hasText: "the photo of the page" }).waitFor();
      const filed = await p.evaluate(async (ids) => Promise.all(ids.map(async (j) => (await (await fetch(`/api/jobs/${j}`)).json()).job.records.filter((r) => (r.file_ids || []).length).map((r) => r.file_ids.length))), [id, other]);
      assert.deepEqual(filed, [[], [1, 1]], "both on the job saved, once each");
      assert.equal(await p.locator(".day-page").count(), 0);
      await p.context().close();
    });

    await step("New job record with a photo waiting: Edit on another record leaves it with its own, and a job finished meanwhile isn't swapped for the other one", async () => {
      set("text", PAGE);
      const { p, id } = await company({ width: 1024, height: 900 });
      const call = (path, body) => p.evaluate(async ([a, b]) => { const r = await fetch(a, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }); return { status: r.status, data: await r.json() }; }, [path, body]);
      const waiting = async (fid) => p.evaluate(async (f) => (await fetch(`/api/day-pages/${f}`)).status, fid);
      const other = (await call("/api/jobs", { name: "Birch porch", address: "4 Birch St", customer: "Birch Owner", client_type: "owner", approver: "Lou Vance", phone: "(404) 555-0100", ap_email: "lou@example.com", contract_cents: 500000 })).data.jobs.find((j) => j.name === "Birch porch").id;
      assert.equal((await call(`/api/jobs/${id}/daily-record`, { notes: "Framed" })).status, 200);
      await open(p, id);
      const sent = p.waitForResponse((r) => r.url().includes("day_page=1"));
      await p.setInputFiles("#day-page-file", photo("Keep.png"));
      const fid = (await (await sent).json()).day_page.id;
      await p.locator(".words-result", { hasText: "from the page" }).waitFor();
      const go = (path) => p.evaluate((to) => { history.pushState(null, "", to); dispatchEvent(new PopStateEvent("popstate")); }, path);
      await go(`/jobs/${id}`);
      const dialog = p.locator("dialog.confirm-dialog");
      await p.waitForLoadState("networkidle");
      await p.locator("details.job-records").waitFor();
      await p.evaluate(() => document.querySelectorAll("details.job-records, details.record-group").forEach((d) => { d.open = true; }));
      await p.locator('[data-action="daily-edit"]').first().click();
      await p.locator("#daily-notes").waitFor();
      assert.deepEqual([await dialog.count(), await p.locator(".day-page").count()], [0, 0], "nothing to ask: the photo isn't on this one");
      assert.equal(await waiting(fid), 200, "still there");
      // The job is finished from another tab while its record is being written.
      await go("/jobs/daily");
      await p.locator("#typed-line-daily").waitFor();
      assert.equal(await p.inputValue("#daily-ts-hours-0"), "8");
      const co = await p.evaluate(async () => (await (await fetch("/api/auth/me")).json()).user.company_id);
      execFileSync("python3", ["-c", "import sys, server\nwith server.company_lock(sys.argv[1]):\n    st = server.load_company(sys.argv[1])\n    next(j for j in st['jobs'] if j['id'] == sys.argv[2])['closed'] = True\n    server.save_company(sys.argv[1], st)", co, id],
        { cwd: ROOT, env: { ...process.env, DURACASH_DATA_DIR: join(folder, "data") } });
      await p.getByRole("button", { name: "Save job record" }).click();
      await p.getByText("Closed jobs are read-only").first().waitFor();
      assert.equal(await waiting(fid), 200, "refused, the photo waits");
      const all = await p.evaluate(async () => (await (await fetch("/api/state")).json()).daily_records);
      assert.deepEqual(all.map((r) => r.notes), ["Framed"]);
      // Whatever the page draws next, what was typed isn't moved to the only other open job.
      await p.evaluate(async () => { const m = await import("/js/app-core.js"); if (m.load) await m.load(); m.render(); });
      assert.equal(await p.inputValue("#daily-job"), "", `not ${other}`);
      assert.equal(await p.inputValue("#daily-ts-hours-0"), "8", "and it is still there");
      await p.context().close();
    });

    await step("A photo of the page stays with the record it was added to: another job's, a refusal, a reload, Start over, a save and signing out", async () => {
      set("mode", ""); set("text", PAGE);
      const { p, id } = await company({ width: 1024, height: 900 });
      const birch = await p.evaluate(async () => (await (await fetch("/api/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Birch porch", address: "4 Birch St", customer: "Birch Owner",
        client_type: "owner", approver: "Lou Vance", phone: "(404) 555-0100", ap_email: "lou@example.com", contract_cents: 500000 }) })).json()).jobs.find((j) => j.name === "Birch porch").id);
      await open(p, id);
      const on = (job) => p.evaluate(async (job) => { const m = await import("/js/app-core.js"); m.nav("job", job); (await import("/js/views/index.js")).actions["daily-for-job"]({}, job); m.render(); }, job);
      const pages = () => p.locator(".day-page").count();
      const files = async (job) => p.evaluate(async (j) => (await (await fetch(`/api/jobs/${j}`)).json()).job.records.filter((r) => (r.file_ids || []).length).length, job);
      const add = async (name) => { const up = p.waitForResponse((r) => r.url().includes("day_page=1")); await p.setInputFiles("#day-page-file", photo(name)); const f = (await (await up).json()).day_page.id; await p.locator(".day-page [role=status]", { hasText: "Its words are" }).waitFor({ timeout: 45_000 });
        const keep = p.locator("dialog.confirm-dialog").getByRole("button", { name: "Keep what I typed" });
        await keep.waitFor({ timeout: 1000 }).then(() => keep.click()).catch(() => {}); return f; };
      const save = p.getByRole("button", { name: "Save job record" });
      await add("Elm.png");
      await p.fill("#daily-notes", "Elm words");
      // Not saved, and another job's record opened: it isn't there, nor after a reload, and it isn't filed with it.
      await on(birch);
      assert.equal(await pages(), 0, "not on Birch");
      await p.fill("#daily-notes", "Birch words");
      await open(p, birch);
      assert.equal(await pages(), 0, "nor after a reload");
      await on(id);
      assert.equal(await p.inputValue("#daily-notes"), "Elm words");
      assert.equal(await pages(), 1, "back on Elm");

      // Saved, and Birch's opened and saved meanwhile: its Save goes, and says so. Then Elm's is refused.
      let go; const gate = new Promise((r) => { go = r; });
      await p.route(`**/api/jobs/${id}/daily-record`, async (route) => { await gate; await route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ error: "Not now." }) }); });
      await save.click();
      await on(birch);
      assert.equal(await p.inputValue("#daily-notes"), "Birch words");
      await save.click();
      await p.locator("#toast", { hasText: "Birch porch" }).waitFor();
      assert.equal((await p.evaluate(async () => (await (await fetch("/api/state")).json()).daily_records)).filter((r) => r.notes === "Birch words").length, 1, "the second record is saved while the first is on its way");
      await p.fill("#daily-notes", "Birch again");
      go();
      await p.locator("#toast", { hasText: "Not saved: your job record for Elm addition" }).waitFor();
      await p.unroute(`**/api/jobs/${id}/daily-record`);
      assert.equal(await pages(), 0, "the refused one's photo stays off this form");
      assert.equal(await p.inputValue("#daily-notes"), "Birch again");
      const mine = await add("Birch.png");
      assert.equal(await pages(), 1);

      // Elm's is there with its own, and saves with it; Birch's stays.
      await on(id);
      await p.locator(".day-page", { hasText: "Elm.png" }).waitFor();
      assert.equal(await pages(), 1);
      await save.click();
      await p.locator(".saved-result", { hasText: "the photo of the page" }).waitFor();
      assert.deepEqual([await files(id), await files(birch)], [1, 0]);
      await on(birch);
      await p.locator(".day-page", { hasText: "Birch.png" }).waitFor();

      // Start over takes only this record's.
      await on(id); const elm = await add("Elm two.png");
      const start = p.locator('[data-action="typed-over"]').first();
      await p.fill("#daily-notes", "Elm more");
      await on(birch); await on(id);   // picked up again: that is where Start over is
      await start.click();
      await p.locator("dialog.confirm-dialog .confirm-actions .btn:not(.secondary)").click();
      await p.waitForFunction(() => !document.querySelector(".day-page"));
      const there = (f) => p.evaluate(async (f) => (await fetch(`/api/day-pages/${f}`)).status, f);
      assert.deepEqual([await there(elm), await there(mine)], [404, 200]);
      await on(birch); assert.equal(await pages(), 1);

      // Signed out: the next one in the same browser is shown none.
      await p.locator("#logout").evaluate((b) => b.click());
      const yes = p.locator("dialog.confirm-dialog .confirm-actions .btn:not(.secondary)");
      await yes.waitFor({ timeout: 3000 }).then(() => yes.click()).catch(() => {});
      await p.waitForFunction(() => !document.querySelector("#daily-said"));
      assert.equal(await p.evaluate(() => Object.keys(localStorage).filter((k) => k.includes("day-pages")).map((k) => localStorage.getItem(k)).join("")), "");
      await p.context().close();
    });

    await step("Tell us about the day in the read-only demo and a read-only company: it fills in, and nothing can be saved", async () => {
      const { p, id } = await company({ width: 1024, height: 900 });
      const co = await p.evaluate(async () => (await (await fetch("/api/auth/me")).json()).user.company_id);
      execFileSync("python3", ["admin.py", "read-only", co, "payment", "is", "past", "due"], { cwd: ROOT, env: { ...process.env, DURACASH_DATA_DIR: join(folder, "data") } });
      const demo = await (await browser.newContext({ viewport: { width: 1024, height: 900 } })).newPage();
      demo.on("pageerror", (e) => errors.push(e.message));
      await demo.goto(url + "/");
      assert.equal(await demo.evaluate(async () => (await fetch("/api/auth/demo", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).status), 200);
      const first = await demo.evaluate(async () => (await (await fetch("/api/state")).json()).jobs.find((j) => !j.closed).id);
      for (const [page, job, photos] of [[p, id, 1], [demo, first, 0]]) {
        await open(page, job);
        assert.equal(await page.locator("#day-page-camera").count(), photos);
        const count = () => page.evaluate(async () => (await (await fetch("/api/state")).json()).daily_records?.length || 0);
        const before = await count();
        await page.fill("#daily-said", "Rained till ten. The owner asked us to move the vanity.");
        await page.click('[data-action="daily-words-fill"]');
        await page.locator(".words-result", { hasText: "Filled in" }).waitFor();
        await page.getByRole("button", { name: "Save job record" }).click();
        await page.locator("#toast", { hasText: "read-only" }).waitFor();
        assert.equal(await page.inputValue("#daily-weather"), "Rain", "what was filled in is still there");
        assert.equal(await count(), before);
      }
      await p.context().close();
      await demo.context().close();
    });
  } finally {
    if (server) {
      server.kill("SIGTERM");
      await new Promise(done => { const late = setTimeout(() => { server.kill("SIGKILL"); done(); }, 15_000); server.on("exit", () => { clearTimeout(late); done(); }); });
    }
    rmSync(folder, { recursive: true, force: true });
  }
}
