// Every form that saves, one table (the third Dec 24 review of kept typing): its answer slow, refused or lost, and the
// person staying, tapping twice, typing on, going to the same form again, leaving and coming back, or signing out for
// someone else. What they meant is recorded that many times, nothing typed goes without a word, nothing is said to the
// next person, and nobody is moved off their page. steps/97-saves-*.mjs each run some of the forms, about a minute each.
import assert from "node:assert/strict";

const PW = "smoke test password";
const NAMES = ["Oak Kitchen", "Birch Porch", "Cedar Den", "Dune Loft"];   // the last one holds retainage
const ONCE = ["sign", "send", "pullback", "revise", "nowaiver", "waiverreplaced", "waiverreturned", "affidavit", "affidavitundo", "lienrow", "bond", "dbecheck", "dbeundo"];   // done once: there is no second one to type
const today = () => new Date().toLocaleDateString("en-CA");

export async function savesSteps({ browser, BASE, step: plain, errors }, names) {
  // A step that fails lets go of the answers it was holding.
  const holds = new Set();
  const step = (name, fn) => plain(name, async () => {
    let late;
    try { await Promise.race([fn(), new Promise((_, no) => { late = setTimeout(() => no(new Error("stuck for 40 s")), 40_000); })]); }
    finally { clearTimeout(late); for (const off of holds) off().catch(() => {}); holds.clear(); }
  });
  const tag = `${names[0]}-${Date.now()}`, email = `saves-${tag}@example.com`, other = `other-${tag}@example.com`;
  let ctx, p, table;
  const api = (path, body, on = p) => on.evaluate(async ([path, body]) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return [r.status, await r.json()];
  }, [path, body]);
  const ok = async (...a) => { const [status, got] = await api(...a); assert.equal(status, 200, `${a[0]} ${JSON.stringify(got).slice(0, 300)}`); return got; };
  const job = async (id) => (await ok(`/api/jobs/${id}`)).job;
  const company = async () => JSON.stringify((await ok("/api/state")).company);
  const compliance = async () => JSON.stringify(await ok("/api/compliance"));
  const go = (...a) => p.evaluate(async (a) => { (await import("/js/app-core.js")).nav(...a); }, a);
  const reload = () => p.evaluate(async () => { await (await import("/js/app-core.js")).load(); });
  const openForm = (key) => () => p.evaluate(async (key) => { (await import("/js/state.js")).formOpen[key] = true; (await import("/js/app-core.js")).render(); }, key);

  await step(`${names.join(", ")}: a company to save in`, async () => {
  ctx = await browser.newContext({ viewport: { width: 1200, height: 900 }, serviceWorkers: "block" });
  p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(4000);
  await p.goto(BASE + "/");
  const c2 = await browser.newContext(), q = await c2.newPage();
  await q.goto(BASE + "/");
  await ok("/api/auth/signup", { accept_terms: true, email: other, password: PW, name: "Zed Other", company_name: "Other Co" }, q);
  await c2.close();
  await ok("/api/auth/signup", { accept_terms: true, email, password: PW, name: "Maria Reyes", company_name: "Saves Build" });
  const ids = {};
  for (const [n, name] of NAMES.entries()) {
    const st = await ok("/api/jobs", { phone: "(404) 555-0100", approver_confirmed: true, approver: "Lee", name, street: "12 Oak St", city: "Decatur", state: "GA", zip: "30030",
      customer: "Lee Homes", role: "Owner", ap_email: "pay@lee.example", contract_cents: 600000, retainage_pct: n === 3 ? 10 : 0, ...(n ? {} : { new_customer: true }) });
    ids[name] = st.jobs.find(j => j.name === name).id;
  }
  const oak = ids["Oak Kitchen"], birch = ids["Birch Porch"], cedar = ids["Cedar Den"], dune = ids["Dune Loft"];
  // A pay app on the job as far as it is asked for: drafted, signed, or sent.
  let pct = 20;
  const open = (j) => j.invoices.find(i => ["draft", "awaiting_approval"].includes(i.status));
  const payapp = async (id, far) => {
    let j = await job(id);
    if (far !== "sent") for (const i of j.invoices.filter(i => ["submitted", "sent"].includes(i.status))) j = (await api(`/api/jobs/${id}/void-sent/${i.id}`, { reason: "Again" }), await job(id));
    else if (j.invoices.some(i => ["sent", "submitted", "partial"].includes(i.status))) return j;
    if (!open(j) || (far === "draft" && !((open(j).approval || {}).waiting || []).length)) await ok(`/api/jobs/${id}/sov-progress`, { done: { [j.sov.lines[0].id]: `0.${++pct}` }, stored: {}, notes: "x", period_to: "" });
    j = await job(id);
    if (!open(j)) { await ok(`/api/jobs/${id}/draft`, {}); j = await job(id); }
    for (const i of open(j).packet || []) await api(`/api/jobs/${id}/resolve/${i.id}`, { reason: "In hand" });
    j = await job(id);
    if (far === "draft") return j;
    const stamp = (open(j).approval || {}).stamp;
    if (((open(j).approval || {}).waiting || []).length) await ok(`/api/jobs/${id}/payapp-approve`, { invoice_id: open(j).id, stamp, signature: "Maria Reyes", title: "" });
    j = await job(id);
    if (far === "signed") return j;
    await ok(`/api/jobs/${id}/send`, { reviewed: (open(j).email_preview || {}).stamp || "", today: today() });
    return job(id);
  };
  const last = (j) => j.invoices[j.invoices.length - 1];
  const firstLine = async (id) => (await job(id)).sov.lines[0].id;
  const has = async (path, text) => +JSON.stringify(await ok(path)).includes(text);
  const times = async (path, text) => JSON.stringify(await ok(path)).split(text).length - 1;

  // at: the page. key: the form's own. fill(n): its boxes, a number for the n-th choice of a list. save: its button. path: where it
  // goes. count(n): how often it is recorded. many: the same twice is two. where: what the words for it must name. ready(): makes it so
  // that it can be done, before each try, for one that is done once. elsewhere: the same form for another job. apart: its button isn't in its card.
  const pay = (id) => ({ key: "match", at: ["job", id], open: openForm("match"), fill: (n) => ({ amount_cents: `${100 + n}`, reference: `CHK ${7000 + n}` }), save: '[data-action="match"]', path: "/match-payment", many: true,
    count: async (n) => (await job(id)).payments.filter(x => x.amount_cents === (100 + n) * 100).length });
  const progress = (id) => ({ key: "sovprogress", at: ["payapp-new", id], fill: (n) => ({ [`done_${lines[id]}`]: `${10 + n}`, notes: `Prog${n}.` }), save: '[data-action="sov-progress"]', path: "/sov-progress",
    count: async (n) => +JSON.stringify(await job(id)).includes(`Prog${n}.`), moves: true });
  const lines = {};
  for (const id of [oak, birch, cedar]) lines[id] = await firstLine(id);
  const payer = (await ok("/api/state")).payers[0].id;
  const co = (id) => ({ key: "newco", at: ["job", id], open: () => p.locator('[data-action="new-co"]').first().click(), fill: (n) => ({ title: `Extra ${n}.`, reason: 1, amount_cents: `${n + 1}0` }), save: '[data-action="add-co-here"]', path: "/add-co", many: true,
    count: async (n) => (await job(id)).change_orders.filter(x => x.title === `Extra ${n}.`).length });
  const reason = (what, id, far, spec) => ({ at: ["payapp-detail", id], fill: (n) => ({ reason: `Why ${n}.` }), where: "Birch Porch", once: true, save: `[data-action="${what}"]`, ...spec,
    ready: async function () { const j = await payapp(id, far); const inv = last(j); this.at = ["payapp-detail", id, inv.id]; this.key = `${spec.form}-${inv.id}`; this.open = openForm(this.key); } });
  // Georgia's forms: a lien waiver signed, taken back or replaced, its affidavit, the lien dates, the bond checklist, a DBE certification.
  function georgia() {
    const jobLiens = async (id) => (await ok("/api/compliance")).jobs.find(x => x.job_id === id);
    const liens = (id, body) => ok(`/api/compliance/liens/${id}`, body);
    const slug = (s) => s.replace(/[^\w-]/g, "-"), date = (n) => `2026-10-1${n}`;
    const waivers = async (id, inv) => (await job(id)).invoices.find(i => i.id === inv).waiver_list || [];
    const say = (id, which, body) => ok(`/api/jobs/${id}/waiver-signed/${which}`, body);
    // The one out for a pay app that went, answered here when nobody has.
    const live = async (id) => {
      const inv = last(await payapp(id, "sent")).id, out = async () => (await waivers(id, inv)).filter(w => w.live).pop();
      if (!(await out())) { const had = (await waivers(id, inv)).pop(); await say(id, inv, had ? { waiver_id: had.id, waiver_settled: "" } : { waiver_answer: "yes", waiver_kind: "interim", waiver_dated_on: "2026-10-01" }); }
      return { inv, id: (await out()).id };
    };
    const one = (kind, id, spec) => ({ where: "Birch Porch", once: true, path: "/waiver-signed/", ...spec,
      ready: async function () { const w = await live(id); this.inv = w.inv; this.waiver = w.id; this.at = ["payapp-detail", id, w.inv]; this.key = `waiver-${kind}-${w.inv}-${w.id}`; this.open = openForm(this.key); } });
    const said = (id) => ({ fill: (n) => ({ waiver_answer: 1, waiver_dated_on: date(n) }), save: '[data-action="waiver-said-save"]', path: "/waiver-signed/",
      set: async function () { const w = await live(id); this.inv = w.inv; this.at = ["payapp-detail", id, w.inv]; this.key = `waiver-said-${w.inv}-${w.id}`; this.open = openForm(this.key); },
      count: async function (n) { return +(await waivers(id, this.inv)).some(w => w.dated_on === date(n)); } });
    const saidOak = said(oak), saidBirch = said(birch);
    // A typed waiver on a job, and its row; ready() puts it back to how the button needs it.
    const typed = async (id) => { if (!(await jobLiens(id)).waiver_clocks.some(c => c.ref === "typed:t1")) await liens(id, { waiver_signed_on: "2026-10-01", waiver_was: "" }); };
    const row = (key) => `row-lien-done-${oak}-${key}`, affRow = row(`affidavit_nonpayment-${slug("typed:t1")}`);
    const rowDone = async (key) => { const r = (await jobLiens(oak)).deadlines.find(r => r.key === key && (key !== "affidavit_nonpayment" || r.waiver === "typed:t1")); return r && r.status === "done" ? r.done_on : ""; };
    const lienRow = (key, formKey, spec) => ({ key: formKey, at: ["compliance"], where: "Oak Kitchen", once: true, path: "/api/compliance/liens", fill: (n) => ({ done_on: date(n) }),
      save: '[data-action="compliance-lien-done"]', count: async (n) => +((await rowDone(key)) === date(n)), ...spec });
    const affidavit = (change) => liens(oak, { row: true, affidavit: { waiver: "typed:t1", ...change } });
    const said3 = `waiver-said-retainage-${dune}-q1`;
    let doc = "";
    return {
      waiversaid: { ...saidOak, where: "Oak Kitchen", elsewhere: saidBirch, before: async function () { await saidOak.set.call(this); await saidBirch.set(); } },
      waiverretainage: { ...said(dune), key: said3, at: ["packet-detail", dune, "closeout"], open: openForm(said3), where: "Dune Loft",
        before: async () => { await payapp(dune, "sent"); if (!((await job(dune)).retainage_waiver_list || []).length) await say(dune, "retainage", { waiver_answer: "yes", waiver_kind: "final", waiver_dated_on: "2026-10-01" }); },
        count: async (n) => +(await job(dune)).retainage_waiver_list.some(w => w.dated_on === date(n)) },
      waiverreplaced: one("replace", birch, { fill: (n) => ({ waiver_dated_on: `2026-11-0${n + 1}` }), save: '[data-action="waiver-replaced-save"]',
        count: async function (n) { const all = await waivers(birch, this.inv), w = all.find(x => x.id === this.waiver); return +(!!w.ended && w.ended.what === "replaced" && all.some(x => x.live && x.dated_on === `2026-11-0${n + 1}`)); } }),
      waiverreturned: one("ended", birch, { fill: () => ({}), save: '[data-what="returned"]',
        count: async function () { return +((await waivers(birch, this.inv)).find(x => x.id === this.waiver).ended?.what === "returned"); } }),
      lienwaiver: { key: `lien-${cedar}`, at: ["compliance"], fill: (n) => ({ waiver_signed_on: date(n) }), save: '[data-action="compliance-lien-save"]', path: "/api/compliance/liens", where: "Cedar Den",
        count: async (n) => (await jobLiens(cedar)).waiver_clocks.filter(c => c.ref.startsWith("typed:") && c.sent_on === date(n)).length },
      affidavit: lienRow("affidavit_nonpayment", affRow, { ready: async () => { await typed(oak); await affidavit({ undo: true }); } }),
      affidavitundo: lienRow("affidavit_nonpayment", affRow, { fill: () => ({}), save: '[data-action="compliance-lien-undo"]', count: async () => +!(await rowDone("affidavit_nonpayment")),
        ready: async () => { await typed(oak); await affidavit({ filed_on: "2026-11-02" }); } }),
      lienrow: lienRow("lien_claim", row("lien_claim"), { ready: () => liens(oak, { row: true, mark: { key: "lien_claim", undo: true } }) }),
      bond: { key: `bond-${birch}`, at: ["compliance"], where: "Birch Porch", once: true, path: "/api/compliance/liens", fill: () => ({}), save: '[data-key="copy"]',
        ready: async () => { await liens(birch, { owner: "public" }); await liens(birch, { row: true, bond_step: { key: "copy", on: false } }); }, count: async () => +(await jobLiens(birch)).bond.find(b => b.key === "copy").done },
      dbecheck: { at: ["compliance"], once: true, path: "/api/compliance/docs", fill: (n) => ({ checked_on: date(n) }), save: '[data-action="compliance-doc-checked"]',
        ready: async function () { doc = (await ok("/api/compliance/docs", { type: "dbe", issuer: `Certifier ${Date.now()}`, expires_on: "2027-06-30" })).doc_id; this.key = `cdoc-check-${doc}`; },
        count: async (n) => +((await ok("/api/compliance")).docs.find(d => d.id === doc).checked_on === date(n)) },
      dbeundo: { at: ["compliance"], once: true, path: "/api/compliance/docs", fill: () => ({}), save: '[data-action="compliance-doc-unchecked"]',
        ready: async function () { doc = (await ok("/api/compliance/docs", { type: "dbe", issuer: `Certifier ${Date.now()}`, expires_on: "2027-06-30" })).doc_id; await ok(`/api/compliance/docs/${doc}/checked`, { checked_on: date(1) }); this.key = `undo-cdoc-check-${doc}`; },
        count: async () => +!(await ok("/api/compliance")).docs.find(d => d.id === doc).checked_on },
    };
  }
  table = {
    payment: { ...pay(oak), where: "Oak Kitchen", elsewhere: pay(birch), before: async () => { await payapp(oak, "sent"); await payapp(birch, "sent"); } },
    retainagepaid: { key: "retpay", at: ["job", dune], open: openForm("retpay"), fill: (n) => ({ amount_cents: `${1 + n}.25`, reference: `RET ${8100 + n}` }), save: '[data-action="retainage-paid"]', path: "/retainage-paid", many: true, where: "Dune Loft",
      before: () => payapp(dune, "sent"), count: async (n) => ((await job(dune)).retainage_payments || []).filter(x => x.amount_cents === (1 + n) * 100 + 25).length },
    progress: { ...progress(cedar), where: "Cedar Den", elsewhere: progress(birch) },
    changeorder: { ...co(oak), where: "Oak Kitchen", elsewhere: co(birch) },
    editjob: { key: "editjob", at: ["job", oak], open: openForm("editjob"), fill: (n) => ({ contract_number: `CN-${n}.` }), save: '[data-action="save-job"]', path: "/edit", where: "Oak Kitchen", count: async (n) => +((await job(oak)).contract_number === `CN-${n}.`) },
    task: { key: "task", at: ["dashboard"], open: openForm("task"), fill: (n) => ({ title: `Task ${n}.` }), save: '[data-action="task-add"]', path: "/api/tasks", many: true, count: async (n) => ((await ok("/api/state")).tasks || []).filter(t => t.title === `Task ${n}.`).length },
    company: { key: "company", at: ["company"], fill: (n) => ({ license: `LIC${n}.` }), save: '[data-action="save-company"]', apart: true, path: "/api/company", count: async (n) => +(await company()).includes(`LIC${n}.`) },
    client: { key: `payer-${payer}`, at: ["playbook"], fill: (n) => ({ rejects_when: `Late ${n}.` }), save: '[data-action="save-playbook"]', path: "/update", where: "Lee Homes", count: (n) => has("/api/state", `Late ${n}.`) },
    addclient: { key: "addpayer", at: ["playbook"], open: openForm("addpayer"), fill: (n) => ({ name: `Firm ${"ABCDEFGHIJ"[n]}${"QRSTUVWXYZ"[n]} Builders`, client_type: 1, approver: "Ann Poe", ap_email: `ap${n}@firm.example`, phone: `(404) 555-01${10 + n}` }), save: '[data-action="add-payer"]', path: "/api/payers",
      count: async (n) => (await ok("/api/state")).payers.filter(x => x.ap_email === `ap${n}@firm.example`).length },
    document: { key: "cdoc-new", at: ["compliance"], fill: (n) => ({ holder: `Holder${n}`, issuer: "I", number: `N${n}.`, expires_on: "2027-05-05" }), save: '[data-action="compliance-add-doc"]', path: "/api/compliance/docs", many: true, count: async (n) => (await compliance()).split(`"N${n}."`).length - 1 },
    requirement: { key: "creq-new", at: ["compliance"], fill: (n) => ({ payer_id: 1, type: 1, note: `Req ${n}.` }), save: '[data-action="compliance-add-req"]', path: "/api/compliance/requirements", many: true, count: async (n) => (await compliance()).split(`"Req ${n}."`).length - 1 },
    reminders: { key: "csettings", at: ["compliance"], fill: (n) => ({ remind_days: `${40 + n}` }), save: '[data-action="compliance-settings"]', path: "/api/compliance/settings", count: async (n) => +(await compliance()).includes(`[${40 + n}]`) },
    lien: { key: `lien-${oak}`, at: ["compliance"], fill: (n) => ({ first_furnished_on: `2026-10-1${n}` }), save: '[data-action="compliance-lien-save"]', path: "/api/compliance/liens", where: "Oak Kitchen", count: async (n) => +(await compliance()).includes(`2026-10-1${n}`) },
    promptpay: { key: "promptpay", at: ["job", oak], fill: (n) => ({ property: 1, rate: `${n + 1}` }), save: '[data-action="prompt-pay-save"]', path: "/prompt-pay", where: "Oak Kitchen", count: async (n) => +JSON.stringify(await job(oak)).includes(`"rate_bp":${(n + 1) * 100},`) },
    lineretainage: { key: "lineret", at: ["job", cedar], fill: (n) => ({ [`pct_${lines[cedar]}`]: `${n + 1}` }), save: '[data-action="line-retainage"]', path: "/line-retainage", where: "Cedar Den", count: async (n) => +((await job(cedar)).sov.lines[0].retainage_pct === n + 1) },
    invite: { key: "invite", at: ["team"], fill: (n) => ({ email: `new${n}-${tag}@example.com`.toLowerCase() }), save: '[data-action="team-invite"]', path: "/api/team/invite", count: (n) => times("/api/team", `"new${n}-${tag}@example.com"`.toLowerCase()) },
    sign: { where: "Birch Porch", once: true, save: '[data-action="payapp-approve"]', path: "/payapp-approve", fill: () => ({ signature: "Maria Reyes" }),
      ready: async function () { const inv = open(await payapp(birch, "draft")); this.at = ["payapp-detail", birch, inv.id]; this.key = `approve-${inv.id}`; },
      count: async () => +!((open(await job(birch)) || {}).approval?.waiting || ["x"]).length },
    send: { where: "Birch Porch", once: true, save: '.send-check [data-action="send"]', path: "/send", fill: () => ({}), words: false,
      ready: async function () { const inv = open(await payapp(birch, "signed")); this.at = ["payapp-detail", birch, inv.id]; this.key = ""; sentBefore = await mails("Pay application"); },
      count: async () => (await mails("Pay application")) - sentBefore },
    pullback: reason("void-sent", birch, "sent", { form: "voidsent", path: "/void-sent/", count: async (n) => (await times(`/api/jobs/${birch}`, `Why ${n}.`)) && 1 }),
    revise: reason("revise", birch, "sent", { form: "revise", path: "/revise/", count: async (n) => (await times(`/api/jobs/${birch}`, `Why ${n}.`)) && 1 }),
    nowaiver: { where: "Oak Kitchen", once: true, save: '[data-action="waiver-not-needed"]', path: "/waiver-not-needed", fill: (n) => ({ reason: `Handed over ${n}.` }),
      ready: async function () { const inv = last(await payapp(oak, "sent")); this.at = ["waiver-detail", oak];   // each part payment owes one
        await ok(`/api/jobs/${oak}/match-payment`, { amount_cents: 1000 + ++pct, reference: `PART ${pct}`, invoice_id: inv.id }); this.key = `wnn-${inv.id}`; },
      count: async (n) => (await times(`/api/jobs/${oak}`, `Handed over ${n}.`)) && 1 },
    ...georgia(),
  };
  await p.goto(BASE + "/dashboard");
  await p.locator("#logout").waitFor({ state: "attached" });
  await p.waitForLoadState("networkidle");
  });
  let sentBefore = 0;
  const mails = async (words) => ((await ok("/api/outbox?offset=0&limit=200")).entries || []).filter(e => String(e.subject).includes(words)).length;

  const card = (f) => (f.key ? p.locator(`[data-form-key="${f.key}"]`).first() : p.locator("#view"));
  const folds = () => p.evaluate(() => document.querySelectorAll("#view details").forEach(d => { d.open = true; }));
  const visit = async (f) => { await go(...f.at); await folds(); if (f.key && !(await card(f).locator("[data-field]").count()) && f.open) { await f.open(); await folds(); }
    await p.waitForTimeout(60); await folds(); };   // a fold's own first answer redraws it
  const fill = async (f, n) => {
    await visit(f);
    for (const [name, v] of Object.entries(f.fill(n))) {
      const box = card(f).locator(`[data-field="${name}"]`).first();
      if (typeof v === "number") await box.selectOption({ index: v }); else await box.fill(v);
    }
  };
  const button = (f) => (f.key && !f.apart ? card(f).locator(f.save).first() : p.locator(f.save).first());
  const asks = () => p.locator("dialog.confirm-dialog");
  // The tap, twice as a thumb does, and yes to what it asks first.
  const tap = async (f, twice = false) => {
    await button(f).evaluate((el, twice) => { el.click(); if (twice) el.click(); }, twice);
    if (["send", "void-sent", "revise"].some(a => f.save.includes(`"${a}"`))) await asks().locator(".confirm-actions .btn:not(.secondary)").click();
  };
  const boxes = (f) => card(f).evaluate(c => [...c.querySelectorAll("[data-field]")].map(x => x.value).join("|")).catch(() => "");
  const typed = (f, n) => Object.values(f.fill(n)).filter(v => typeof v === "string");
  // What the page said, from here on: every toast, question and refusal.
  const listen = () => p.evaluate(() => {
    window.__said = [];
    window.__watch?.disconnect();
    const now = () => { for (const el of document.querySelectorAll("#toast, dialog.confirm-dialog, .action-error, #net-banner")) { const t = el.innerText.trim(); if (t && getComputedStyle(el).display !== "none" && window.__said.at(-1) !== t) window.__said.push(t); } };
    const old = document.getElementById("toast"); if (old) old.textContent = "";
    window.__watch = new MutationObserver(now);
    window.__watch.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["style"] });
  });
  const said = () => p.evaluate(() => window.__said.join(" / "));
  // The next save to this address: held (its answer waits for free()), refused, or lost after the server has it.
  const next = async (f, how) => {
    let free = () => {}, came;
    const gate = new Promise(r => { free = r; }), here = new Promise(r => { came = r; });
    const match = (u) => u.pathname.startsWith("/api/") && (f.path.startsWith("/api/") ? u.pathname === f.path || u.pathname.startsWith(`${f.path}/`) : u.pathname.includes(f.path));
    let seen = 0;
    await p.route(match, async (r) => {
      let body = {}; try { body = r.request().postDataJSON() || {}; } catch (_) { /* a file */ }
      if (r.request().method() !== "POST" || body.check_only || seen++) return r.fallback();
      const got = how === "refused" ? null : await r.fetch();
      came();
      if (how !== "lost") await gate;
      if (how === "lost") return r.abort();
      return r.fulfill(how === "refused" ? { status: 409, contentType: "application/json", body: '{"error":"Not now, thanks."}' } : { response: got }).catch(() => {});
    });
    const off = async () => { free(); await p.unroute(match); };
    holds.add(off);
    return { here, free: async () => { free(); await p.waitForTimeout(350); }, off };
  };
  const signOut = async (idle = false) => {
    // Idle: the page's own watch, with a very short hour.
    await p.evaluate(async (idle) => {
      if (!idle) { document.getElementById("logout").click(); return; }
      (await import("/js/idle.js")).startIdleWatch(0.0005);
      setTimeout(() => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Shift", bubbles: true })), 80);
    }, idle);
    if (!idle && await asks().waitFor({ timeout: 250 }).then(() => true, () => false)) await asks().locator(".confirm-actions .btn:not(.secondary)").click();
    await p.locator('input[name="password"]').first().waitFor();
  };
  const signIn = async (who) => {
    await p.locator('input[name="email"]').first().fill(who);
    await p.locator('input[name="password"]').first().fill(PW);
    await p.keyboard.press("Enter");
    await p.locator("#logout").waitFor({ state: "attached" });
    await p.waitForTimeout(400);   // its first answers; not "networkidle", as an answer is held
  };

  const money = ["payment", "retainagepaid"];   // asked about when one like it is recorded already
  let n = 0;
  for (const name of names) {
    const once = ONCE.includes(name);
    let f;
    const start = async () => { n = (n + 1) % 10; if (f.ready) { await f.ready(); await reload(); } };
    const meant = async (n, times, why) => { for (let i = 0; i < 20 && (await f.count(n)) !== times; i++) await p.waitForTimeout(100); assert.equal(await f.count(n), times, why || "times recorded"); };

    await step(`${name}: tapped twice while the answer is slow, and typed in: recorded once, and nothing typed is lost`, async () => {
      f = table[name]; n = 0;
      if (!JSON.stringify((await api("/api/auth/me"))[1]).includes(email)) { if (await p.locator("#logout").count()) await signOut(); await signIn(email); }   // the step before stopped half way
      if (f.before) { await f.before(); await reload(); }
      await start(); await fill(f, n); await listen();
      const h = await next(f, "held");
      await tap(f, true); await h.here;
      const more = f.key && f.words !== false && !(await card(f).evaluate(c => c.inert));
      if (more) await card(f).locator("input:not([type=checkbox]):not([type=hidden]):not([type=date]):not([type=file]), textarea").last().evaluate(el => { el.value += " and more"; el.dispatchEvent(new Event("input", { bubbles: true })); });
      await button(f).evaluate(el => el.click()).catch(() => {});
      await h.free(); await h.off();
      await meant(n, 1);
      if (more) assert.match(await boxes(f), /and more/, "typed while it saved, and gone");
      assert.doesNotMatch(await said(), /Not saved|couldn't confirm/i);
    });

    await step(`${name}: left before the answer: the next one typed stays, saves, and nobody is moved`, async () => {
      await start(); await fill(f, n); await listen();
      const first = n, h = await next(f, "held");
      await tap(f); await h.here;
      if (f.once) await go("history");
      else { n = (n + 1) % 10; await go("history"); await fill(f.elsewhere || f, n); }
      const at = p.url();
      await h.free(); await h.off();
      assert.equal(p.url(), at, "moved to another page");
      assert.match(await said(), new RegExp(f.where || "saved|sent|added", "i"), "the first is named");
      await meant(first, 1);
      if (!f.once) {
        for (const v of typed(f.elsewhere || f, n)) assert.ok((await boxes(f.elsewhere || f)).includes(v), `${v} was typed, and is gone`);
        await tap(f.elsewhere || f);
        for (let i = 0; i < 30 && !(await (f.elsewhere || f).count(n)); i++) await p.waitForTimeout(100);
        assert.equal(await (f.elsewhere || f).count(n), 1, "the second was tapped, and isn't saved");
      }
    });

    if (!once) await step(`${name}: the same again while the first is on its way says so, and doesn't record it twice`, async () => {
      await start(); await fill(f, n); await listen();
      const h = await next(f, "held");
      await tap(f); await h.here;
      await go("history"); await fill(f, n);
      await tap(f); await p.waitForTimeout(250);
      assert.match(await said(), /The last one is still saving\. Save again in a moment\./);
      await h.free(); await h.off();
      await meant(n, 1);
    });

    await step(`${name}: refused after leaving: that it isn't saved is said, with its name, and not under another button`, async () => {
      await start(); await fill(f, n); await listen();
      const h = await next(f, "refused");
      await tap(f); await h.here; await go("history");
      await h.free(); await h.off();
      const words = await said();
      assert.match(words, /Not [\w ]+: .*Not now, thanks\./); if (f.where) assert.ok(words.includes(f.where), words);
      assert.equal(await p.locator(".action-error").count(), 0);
    });

    await step(`${name}: no answer, left, and entered again: recorded once, and a second one on purpose still can be`, async () => {
      await start(); await fill(f, n); await listen();
      const h = await next(f, "lost");
      await tap(f); await h.here; await p.waitForTimeout(250); await h.off();
      assert.match(await said(), /couldn't confirm/i);
      if (f.once) { await go("history"); await meant(n, 1); return; }
      await go("history"); await fill(f, n); await listen();
      await tap(f); await p.waitForTimeout(400);
      await meant(n, 1);
      if (!f.many) return;
      assert.match(await said(), /already saved/i);
      assert.doesNotMatch(await said(), /added\./i);
      await fill(f, n); await tap(f);
      if (money.includes(name)) await asks().locator(".confirm-actions .btn:not(.secondary)").click();
      await meant(n, 2, "the same again, on purpose");
    });

    await step(`${name}: signed out before the answer: the next person is told nothing and moved nowhere`, async () => {
      await start(); await fill(f, n);
      const h = await next(f, "held"), first = n;
      await tap(f); await h.here;
      await signOut(name.length % 2 === 0); await signIn(other); await listen();
      const at = p.url(), page = await p.locator("#view").innerText();
      await h.free(); await h.off();
      assert.equal(await said(), "");
      assert.equal(p.url(), at);
      assert.equal(await p.locator("#view").innerText(), page);
      await signOut(); await signIn(email);
      await meant(first, 1);
    });

    if (money.includes(name)) await step(`${name}: whether it is another payment is asked only of the one who tapped, still on that form`, async () => {
      n = 9;
      await fill(f, n); await tap(f); await meant(n, 1);
      // Cancel: that it isn't recorded is said, by name.
      await fill(f, n); await listen(); await tap(f);
      await asks().getByText(f.where).waitFor();
      await asks().getByRole("button", { name: "Cancel" }).click();
      await p.waitForTimeout(100);
      assert.match(await said(), new RegExp(`Not recorded: your .*payment for ${f.where}\\.`));
      for (const v of typed(f, n)) assert.ok((await boxes(f)).includes(v), `${v} is still there to correct`);
      // The question comes after they went on: not asked, and said not to be recorded.
      await listen();
      let h = await next(f, "held");
      await tap(f); await h.here; await go("history"); await h.free(); await h.off();
      assert.match(await said(), new RegExp(`Not saved: your .*payment for ${f.where}\\. .*already recorded`));
      assert.equal(await asks().count(), 0);
      // It comes after they signed out; and they sign out for being idle while it is open.
      await fill(f, n);
      h = await next(f, "held");
      await tap(f); await h.here; await signOut(true); await signIn(other); await listen();
      await h.free(); await h.off();
      assert.equal(await said(), "");
      await signOut(); await signIn(email);
      await fill(f, n); await tap(f); await asks().waitFor();
      await signOut(true); await signIn(other); await listen(); await p.waitForTimeout(300);
      assert.deepEqual([await said(), await asks().count()], ["", 0]);
      await signOut(); await signIn(email);
      await meant(n, 1);
    });
  }
  if (ctx) await ctx.close();
}
