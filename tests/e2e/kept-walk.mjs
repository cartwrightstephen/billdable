// A person on a slow connection, in random order, against the real server: types job records for two jobs (in two tabs),
// a new job and a schedule of values, adds photos, saves, and goes on to something else while the answer (or a photo) is still on its
// way. Some answers are lost and some are refusals. After every move each word typed must be on the server once, for its
// own job, or still on the device or the page. At the end everything left is saved, and each word is there exactly once.
// About a minute: node tests/e2e/kept-walk.mjs <seed> with DURACASH_URL_UNDER_TEST set, on a server with nothing real on it.
import { chromium } from "playwright";
const BASE = process.env.DURACASH_URL_UNDER_TEST || "http://127.0.0.1:9490", MS = +(process.env.WALK_MS || 45000);
let seed = +(process.argv[2] || 1);
const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648, pick = (a) => a[Math.floor(rnd() * a.length)], wait = (ms) => new Promise(r => setTimeout(r, ms));
const browser = await chromium.launch(), ctx = await browser.newContext({ viewport: { width: 1200, height: 900 }, serviceWorkers: "block" });
const p = await ctx.newPage(), errors = [], log = [], said = [], photos = [];
let n = 0, bad = 0, held = 0;
const api = (path, body) => p.evaluate(async ([path, body]) => { const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); return [r.status, await r.json()]; }, [path, body]);
const ok = async (...a) => { const [s, got] = await api(...a); if (s !== 200) throw new Error(`${a[0]} ${s} ${JSON.stringify(got).slice(0, 300)}`); return got; };
const settled = (t) => t.waitForLoadState("networkidle");
await p.goto(BASE + "/");
await ok("/api/auth/signup", { accept_terms: true, email: `walk-${seed}-${Date.now()}@example.com`, password: "smoke test password", name: "Maria Reyes", company_name: "Walk Build" });
const jobs = [];
for (const name of ["Oak Kitchen", "Birch Porch"]) {
  const st = await ok("/api/jobs", { phone: "(404) 555-0100", approver_confirmed: true, approver: "Lee", name, street: "12 Oak St", city: "Decatur", state: "GA", zip: "30030", customer: "Lee Homes", role: "Owner", ap_email: "pay@lee.example", contract_cents: 600000, retainage_pct: 0, ...(jobs.length ? {} : { new_customer: true }) });
  jobs.push(st.jobs.find(j => j.name === name).id);
}
for (const id of jobs) await ok(`/api/jobs/${id}/sov`, { lines: [{ item: "1", description: "Wire", unit: "LS", quantity: "1", rate: "6000" }], op_pct: "0" });
const two = await ctx.newPage(), tabs = [p, two];
for (const t of tabs) { t.on("pageerror", (e) => errors.push(e.message)); await t.goto(BASE + "/jobs"); await settled(t); }

// Every save and photo: slow, and now and then its answer is lost, before or after it got there, or it is a refusal.
let end = false;
await ctx.route((u) => /\/daily-record$|\/sov$|^\/api\/jobs$|^\/api\/import\/file$/.test(u.pathname), async (r) => {
  if (r.request().method() !== "POST") return r.continue();
  const how = end ? "" : pick(["", "", "", "", "after", "before", "no"]), first = end ? 0 : rnd() * 700, then = end ? 0 : rnd() * 1800;
  held++;
  log.push(`{${r.request().url().split("/").pop().slice(0, 12)} ${how || "ok"} ${Math.round(first)}+${Math.round(then)}}`);
  try {
    await wait(first);
    if (how === "before") return await r.abort();
    if (how === "no") return await r.fulfill({ status: 409, contentType: "application/json", body: '{"error":"Not now."}' });
    const got = await r.fetch();
    await wait(then);
    if (how === "after") return await r.abort();
    await r.fulfill({ response: got });
  } catch (_) { /* the page was reloaded meanwhile */ } finally { held--; }
});

const onServer = async () => {
  const st = await ok("/api/state"), out = (st.daily_records || []).map(r => [jobs.indexOf(r.job_id), r.notes]);
  st.jobs.filter(j => !jobs.includes(j.id)).forEach(j => out.push(["new", j.name]));
  for (const [i, id] of jobs.entries()) for (const l of (await ok(`/api/jobs/${id}`)).job.sov.lines) out.push([`s${i}`, l.description]);
  return out;
};
const onDevice = () => p.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith("duracash-typed:")).map(k => localStorage.getItem(k)).join("\n"));
const onPage = async () => (await Promise.all(tabs.map(t => t.evaluate(() => [...document.querySelectorAll("input, textarea")].map(x => x.value).join("\n"))))).join("\n");
const check = async (last) => {
  // The device first: what is saved and cleared while this looks is on the server by then.
  const here = (await onPage()) + (await onDevice()), there = await onServer();
  for (const w of [...said]) {
    const hits = there.filter(([, text]) => text.includes(w.word)), wrong = hits.some(([at]) => at !== w.at);
    if (hits.length === 1 && !wrong) continue;
    if (!hits.length && !last && here.includes(w.word)) continue;
    bad++;
    console.log(wrong ? "WRONG JOB" : hits.length ? "TWICE" : "GONE", w.word, w.at, "after", log.slice(Math.max(0, w.log - 4)).join(" | "));
    said.splice(said.indexOf(w), 1);
  }
};
const word = (at) => { const word = `w${++n}x`; said.push({ word, at, log: log.length }); log.push(word); return word; };
const fits = { timeout: 2500 };
const add = async (box, at) => { const old = await box.inputValue(fits), w = `w${n + 1}x`; await box.fill(`${old} ${w}`.trim(), fits); word(at); };
// "It may be in already. Save this as well?": not without looking, which the end of the walk does.
const dialogs = async (t) => { const d = t.locator("dialog.confirm-dialog"); if (await d.count()) { log.push("asked"); await d.getByRole("button", { name: /in already/.test(await d.innerText()) ? "Cancel" : pick(["Cancel", /^(?!Cancel)/]) }).first().click(fits); } };
const idle = async (t, sel) => !(await t.locator(sel).evaluate(el => el.inert));
const formOf = async (t) => t.evaluate(() => (document.querySelector("#daily-notes") ? "daily" : document.querySelector("#sov-paste") ? "sov" : document.querySelector("#nj-name") ? "newjob" : ""));
const jobTyped = async (t) => t.inputValue("#daily-job").then(id => jobs.indexOf(id));

const moves = {
  tab: (t) => t.locator('.tabs [data-tab="jobs"]').click(fits),
  home: (t) => t.goto(BASE + "/jobs").then(() => settled(t)),
  reload: (t) => t.reload().then(() => settled(t)),
  record: async (t) => { await moves.tab(t); await t.locator(`[data-action="daily-for-job"][data-id="${pick(jobs)}"]`).first().click(fits); },
  open: async (t) => { const b = t.locator('[data-action="typed-open"]'), c = await b.count(); if (c) await b.nth(Math.floor(rnd() * c)).click(fits); },
  newjob: async (t) => { if (t !== p) return; await moves.tab(t); const b = t.locator('[data-action="typed-open"][data-form="newjob"], [data-action="toggle-form"][data-form="newjob"]').first(); if ((await b.innerText(fits)) !== "Cancel") await b.click(fits); },
  sov: async (t) => { if (t !== p) return; await moves.tab(t); await t.locator(`[data-action="open-job"][data-id="${pick(jobs)}"]`).first().click(fits); const b = t.locator('#sov-card [data-action="sov-start"], [data-action="typed-open"][data-form="sov"]').first(); if (await b.count()) await b.click(fits); },
  type: async (t) => {
    const form = await formOf(t);
    if (form !== "daily" && t !== p) return;   // one place on the device each: typed in both tabs, the last one stays (and the other is told)
    if (form === "daily" && await idle(t, '[data-form-key="daily"]')) await add(t.locator("#daily-notes"), await jobTyped(t));
    if (form === "sov" && await idle(t, "#sov-card")) await add(t.locator('[data-sov-row="0"][data-sov-field="description"]'), `s${jobs.indexOf(await t.locator('[data-action="sov-save"]').getAttribute("data-id"))}`);
    if (form === "newjob" && await idle(t, '[data-form-key="newjob"]')) {
      if (!(await t.inputValue("#nj-zip"))) {
        for (const [id, v] of [["street", "1 Elm St"], ["city", "Decatur"], ["zip", "30030"], ["amount", "4800"]]) await t.fill(`#nj-${id}`, v, fits);
        await t.selectOption("#nj-state", "GA", fits); await t.locator('[data-action="nj-client-mode"][data-mode="existing"]').click(fits); await t.selectOption("#nj-client", "Lee Homes", fits);
      }
      await add(t.locator("#nj-name"), "new");
    }
    await wait(rnd() < 0.5 ? 20 : 750);
  },
  photo: async (t) => {
    if ((await formOf(t)) !== "daily" || !(await t.inputValue("#daily-notes")) || !(await idle(t, '[data-form-key="daily"]'))) return;
    if (!(await t.locator("#daily-photos_0-files").count())) await t.locator('[data-action="daily-chip"][data-kind="photos"]').click(fits);
    const name = `f${photos.length + 1}x.jpg`; photos.push({ name, at: await jobTyped(t) });
    await t.setInputFiles("#daily-photos_0-files", { name, mimeType: "image/jpeg", buffer: Buffer.from(name) }, fits);
  },
  save: async (t) => { const b = t.locator('[data-action="daily-save"], [data-action="sov-save"], [data-action="create-job"]').first(); if (!(await b.count())) return; await takeLoose(t); await b.click(fits); await wait(rnd() * 400); await dialogs(t); },
};
// The schedule changed under what was typed (a save whose answer was lost): the words are over the editor, to be copied back in.
const takeLoose = async (t) => {
  const loose = t.locator("#typed-loose-sov");
  if ((await formOf(t)) !== "sov" || !(await loose.count()) || !(await idle(t, "#sov-card"))) return;
  const box = t.locator('[data-sov-row="0"][data-sov-field="description"]'), old = await box.inputValue(fits);
  const more = [...new Set((await loose.innerText()).match(/w\d+x/g) || [])].filter(w => !old.includes(w));
  if (more.length) { await box.fill([old, ...more].join(" "), fits); await wait(700); }
};
const t0 = Date.now();
while (Date.now() - t0 < MS) {
  const i = rnd() < 0.7 ? 0 : 1, t = tabs[i], form = await formOf(t);
  const move = pick(form ? ["type", "type", "type", "type", "save", "save", "save", "photo", "tab", "record", "record", "newjob", "sov", "open", "reload"] : ["record", "record", "newjob", "sov", "open", "home"]);
  log.push(`${i}:${form}:${move}`);
  try { await moves[move](t); await dialogs(t); } catch (e) { log.push(`ERR ${e.message.split("\n")[0].slice(0, 90)}`); }
  await check();
}
// Everything lands; what is left is opened and saved, looked at first where it says so.
end = true;
while (held) await wait(100);
await wait(500);
await two.close(); tabs.pop();
for (let left = 40; left && (await onDevice()); left--) {
  await p.goto(BASE + (left % 2 ? "/jobs" : "/jobs/daily")); await settled(p);
  const entry = await p.evaluate(() => { const k = Object.keys(localStorage).find(k => k.startsWith("duracash-typed:")); return JSON.parse(localStorage.getItem(k)); });
  if (process.env.WALK_SAY) console.log("END", JSON.stringify(entry.data).slice(0, 700), JSON.stringify(await onServer()));
  if (entry.form === "sov") { await p.goto(`${BASE}/jobs/${entry.slot}`); await settled(p); }
  const open = p.locator(`[data-action="typed-open"][data-form="${entry.form}"]`).first();
  if (await open.count()) await open.click(fits);
  const b = p.locator({ daily: '[data-action="daily-save"]', sov: '[data-action="sov-save"]', newjob: '[data-action="create-job"]' }[entry.form]).first();
  if (!(await b.count())) continue;
  // Known to be in already: the person looks, and clears it; saved again it would be a second one.
  const line = p.locator(`#typed-at-${entry.form}`), known = /was saved/.test(await line.innerText()) ;
  if (known) { const there = await onServer(); const box = entry.form === "daily" ? await p.inputValue("#daily-notes") : entry.form === "newjob" ? await p.inputValue("#nj-name") : ""; if (box) { const fresh = box.split(" ").filter(w => !there.some(([, text]) => text.includes(w))); await p.fill(entry.form === "daily" ? "#daily-notes" : "#nj-name", fresh.join(" ")); if (!fresh.length) { await wait(800); continue; } } }
  if (process.env.WALK_SAY) console.log("SAVES", entry.form, (await p.locator(".typed-line").allInnerTexts()).join(" / "));
  await takeLoose(p);
  await b.click(fits); await wait(300);
  const d = p.locator("dialog.confirm-dialog"); if (await d.count()) await d.getByRole("button", { name: /^(?!Cancel)/ }).first().click(fits);
  await wait(500);
}
await check(true);
for (const [i, id] of jobs.entries()) {
  const got = await ok(`/api/jobs/${id}`), recs = got.job.records.filter(r => r.kind === "photo");
  const names = recs.flatMap(r => (r.file_ids || []).map(x => ((got.files || []).find(f => f.id === x) || {}).name));
  for (const f of photos) { const times = names.filter(x => x === f.name).length; if (times > 1 || (times && f.at !== i)) { bad++; console.log("PHOTO TWICE OR ON THE WRONG JOB", f.name, names); } }
  log.push(`photos on ${i}: ${recs.length}, ${recs.filter(r => r.daily_record_id).length} on a record`);
}
if (await onDevice()) console.log("LEFT", await onDevice());
const errs = log.filter(x => x.startsWith("ERR"));
console.log(`seed ${process.argv[2] || 1}: ${log.length} moves, ${n} words, ${photos.length} photos, ${bad} bad, left on the device: ${(await onDevice()).length}, moves that didn't fit: ${errs.length}, page errors: ${errors.length}`, errors, [...new Set(errs)].slice(0, 6), log.slice(-2));
await browser.close();
process.exit(bad || errors.length ? 1 : 0);
