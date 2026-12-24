// Browser smoke test (P1-10): drives the demo account the way a person would.
// Runs in GitHub Actions (.github/workflows/e2e.yml) against a fresh server whose demo company is
// the Hartline Remodeling data the steps are written against (DURACASH_DEMO_SEED=hartline):
//   DURACASH_DEMO_SEED=hartline DURACASH_DATA_DIR=$(mktemp -d) PORT=8765 python3 server.py
//   DURACASH_URL_UNDER_TEST=http://127.0.0.1:8765 node tests/e2e/smoke.mjs
// The live demo (Redbud Electric, demo_seed.py) is looked at by 86-demo.mjs on a second server
// started without DURACASH_DEMO_SEED, named by DURACASH_DEMO_URL_UNDER_TEST. DURACASH_STEPS=86
// runs only the step files whose names start with one of the prefixes given (comma-separated).
// Needs Playwright: npm install --no-save playwright@1.47.2 && npx playwright install --with-deps chromium
//
// This file is the runner: it signs in, then runs every tests/e2e/steps/*.mjs in name order, one
// file per work stream (10-core, 20-foundation, 30-comms-data...). Each file exports a default
// async function that gets the shared context below. A stream adds its steps to its own file and
// leaves this one alone; a step that changes the demo's data should use its own signedInPage().
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";

const BASE = process.env.DURACASH_URL_UNDER_TEST || "http://127.0.0.1:8765";
const results = [];
async function step(name, fn) {
  try { await fn(); results.push(["ok", name]); console.log(`ok    ${name}`); }
  catch (err) { results.push(["FAIL", name]); console.log(`FAIL  ${name}\n      ${String(err.message || err).replace(/\s+/g, " ").slice(0, 1200)}`); }
}

const browser = await chromium.launch();
const errors = [];

// Playwright 1.47 (GitHub's runner) looks again from inside the page with eval, which the app's
// content policy refuses: a waitForFunction not true at the first look failed there and nowhere
// else. So every page looks again from here instead, on each new context the steps make.
async function waitUntil(p, fn, arg, { timeout = 30_000 } = {}) {
  const end = Date.now() + timeout;
  for (;;) {
    try {
      const got = await p.evaluateHandle(fn, arg);
      if (await got.evaluate((v) => !!v)) return got;   // as Playwright's does: some steps read it
      await got.dispose();
    } catch (err) {
      // The page was going somewhere else: look again on the new one.
      if (!/context was destroyed|navigat|Cannot find context|JSHandle is disposed/i.test(String(err.message))) throw err;
    }
    if (Date.now() > end) throw new Error(`waitForFunction: not true after ${timeout} ms: ${String(fn).slice(0, 300)}`);
    await new Promise((done) => setTimeout(done, 50));
  }
}
// The page redraws as its first answers come in (the team list, reminders), and the runner's older
// Chromium can pick on the select a redraw is replacing: the pick is lost, there and nowhere else
// (steps 65, 82, 91 and 95 each met it). So the first pick after a page is opened waits for the page
// to settle, and is made again if it didn't stick.
// Both ways a step picks: p.selectOption(selector, ...) and p.locator(selector).selectOption(...).
const fresh = new WeakSet();   // pages opened and not picked on yet
async function pickSettled(p, box, pick) {
  if (!fresh.has(p)) return pick();
  fresh.delete(p);
  await p.waitForLoadState("networkidle", { timeout: 5000 }).catch(() => {});   // a step may be holding an answer back
  let picked = await pick();
  for (let i = 0; i < 5; i += 1) {
    await p.waitForTimeout(100);
    if (await box().count() !== 1 || picked.includes(await box().inputValue())) break;
    picked = await pick();
  }
  return picked;
}
let locatorsToo = false;
function pickOnceSettled(p) {
  const goto = p.goto.bind(p), pick = p.selectOption.bind(p);
  p.goto = async (...args) => { const r = await goto(...args); fresh.add(p); return r; };
  p.selectOption = (selector, ...args) => pickSettled(p, () => p.locator(selector), () => pick(selector, ...args));
  if (locatorsToo) return;
  locatorsToo = true;
  const Locator = Object.getPrototypeOf(p.locator("select")), pickOn = Locator.selectOption;
  Locator.selectOption = function (...args) { return pickSettled(this.page(), () => this, () => pickOn.apply(this, args)); };
}
const newContext = browser.newContext.bind(browser);
browser.newContext = async (...options) => {
  const context = await newContext(...options);
  context.on("page", (p) => { p.waitForFunction = (fn, arg, opts) => waitUntil(p, fn, arg, opts); pickOnceSettled(p); });
  return context;
};

async function signedInPage(viewport) {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(BASE + "/");
  const status = await page.evaluate(async () => (await fetch("/api/auth/login", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: "owner@redbudelectric.example", password: "demo" }),
  })).status);
  assert.equal(status, 200, "demo sign-in");
  return page;
}

const page = await signedInPage({ width: 1280, height: 900 });

// The in-page confirmation (askConfirm) that sends, marks done and finishes now ask first (R3-03).
const confirmDialog = (p) => p.locator("dialog.confirm-dialog");
async function confirmIfAsked(p) {
  if (await confirmDialog(p).count()) {
    await confirmDialog(p).locator(".confirm-actions .btn:not(.secondary)").click();
    await confirmDialog(p).waitFor({ state: "detached" });
  }
}

// No pay app goes unapproved, and approving is signing (Stephen, 18 Nov 2026): with nobody named,
// the owner signs on Review & send before Approve & send. signIfAsked signs on the page when the
// form is there; signFirst does the same through the API for steps that send that way.
async function signIfAsked(p, name = "Smoke Signer") {
  const form = p.locator(".send-check .approve-sign");
  if (!(await form.count())) return;
  await form.locator('input[name="signature"]').fill(name);
  await form.locator('[data-action="payapp-approve"]').click();
  await form.waitFor({ state: "detached" });
}
const signFirst = (p, jobId, name = "Smoke Signer") => p.evaluate(async ([id, signer]) => {
  const job = (await (await fetch(`/api/jobs/${id}`)).json()).job;
  const d = job.invoices.find((i) => ["draft", "awaiting_approval"].includes(i.status));
  if (!d || !d.approval || !(d.approval.waiting || []).length) return 0;
  const r = await fetch(`/api/jobs/${id}/payapp-approve`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ invoice_id: d.id, stamp: d.approval.stamp, signature: signer }) });
  return r.status;
}, [jobId, name]);

const ctx = { browser, page, BASE, step, signedInPage, confirmDialog, confirmIfAsked, errors, signIfAsked, signFirst };
const stepsDir = new URL("./steps/", import.meta.url);
const only = (process.env.DURACASH_STEPS || "").split(",").map(s => s.trim()).filter(Boolean);
for (const f of readdirSync(stepsDir).filter(f => f.endsWith(".mjs") && (!only.length || only.some(o => f.startsWith(o)))).sort()) {
  const mod = await import(new URL(f, stepsDir));
  await mod.default(ctx);
}
await step("no JavaScript errors on any page", async () => {
  assert.deepEqual(errors, []);
});

await browser.close();
const failed = results.filter(([r]) => r === "FAIL").length;
console.log(`\n${results.length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
