// Browser steps for a client's schedule of values file (Dec 24): Choose the file reads a G703 and says
// what it read, a sheet with no known headings is asked about, two reads at once add their lines once,
// and the billed figures are carried to Earlier pay apps only when the person asks. A company of its
// own, so the demo's data stays as the other steps expect it. Run by tests/e2e/smoke.mjs.
import assert from "node:assert/strict";

const G703 = `CONTINUATION SHEET,,,,,,,,,
ITEM NO.,DESCRIPTION OF WORK,SCHEDULED VALUE,WORK COMPLETED,,MATERIALS PRESENTLY STORED,TOTAL COMPLETED AND STORED TO DATE,%,BALANCE TO FINISH,RETAINAGE
,,,FROM PREVIOUS APPLICATION,THIS PERIOD,,(D+E+F),(G / C),(C - G),
A,B,C,D,E,F,G,,H,I
1,Mobilization,"$30,000.00","9,000.00","6,000.00",-,"15,000.00",50%,"15,000.00","1,500.00"
2,Rough-in wiring,"60,000.00","12,000.00",-,-,"12,000.00",20%,"48,000.00","1,200.00"
3,Trim out,"10,000.00",-,-,-,-,0%,"10,000.00",-
,GRAND TOTAL,"$100,000.00","21,000.00","6,000.00",-,"27,000.00",27%,"73,000.00","2,700.00"
`;
const file = (name, text) => ({ name, mimeType: "text/csv", buffer: Buffer.from(text) });

export default async function ({ browser, BASE, step, errors }) {
  let p;
  const api = (path, body) => p.evaluate(async ([path, body]) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return [r.status, await r.json()];
  }, [path, body]);
  const job = async (id) => (await api(`/api/jobs/${id}`))[1].job;
  async function newJob(name) {
    if (!p) {
      const ctx = await browser.newContext({ viewport: { width: 1024, height: 768 }, serviceWorkers: "block" });
      p = await ctx.newPage();
      p.on("pageerror", (e) => errors.push(e.message));
      await p.goto(BASE + "/");
      await api("/api/auth/signup", { accept_terms: true, email: `schedule-files-${Date.now()}@example.com`, password: "smoke test password", name: "Sam Sheets", company_name: "Sheets Electric" });
    }
    const [status, st] = await api("/api/jobs", { phone: "(404) 555-0100", approver_confirmed: true, approver: "Gail GC", name, address: "8 Mid St", customer: `${name} GC`,
      role: "GC", client_type: "gc", new_customer: true, ap_email: "ap@gail.example", contract_cents: 10000000, retainage_pct: 10 });
    assert.equal(status, 200, JSON.stringify(st));
    const id = st.jobs.find(j => j.name === name).id;
    await p.goto(`${BASE}/jobs/${id}`);
    await p.locator('#sov-card [data-action="sov-start"]').first().click();
    return id;
  }
  async function choose(f) {
    const [chooser] = await Promise.all([p.waitForEvent("filechooser"), p.locator('[data-action="sov-choose-file"]').click()]);
    await chooser.setFiles(f);
  }

  await step("Schedule file: a client's G703 is read, checked against its total, saved, and its billed work carried only when asked (Dec 24)", async () => {
    const id = await newJob("Clinic wiring");
    await choose(file("G703 no 3.csv", G703));
    const said = p.locator("#sov-read-said");
    await said.waitFor();
    const words = await said.innerText();
    assert.match(words, /Read 3 lines, \$100,000\.00 from G703 no 3\.csv/);
    assert.match(words, /agrees with the sheet's total of \$100,000\.00/);
    assert.match(words, /Amount from SCHEDULED VALUE, column C\. Description from DESCRIPTION OF WORK, column B\./);
    assert.match(words, /Schedule total \$100,000\.00: matches the contract\./);
    assert.ok((await said.getByRole("button", { name: "Change what each column is" }).boundingBox()).height >= 40, "a button big enough to tap");
    assert.equal((await job(id)).sov_view.auto, true, "nothing is saved by a read");
    await p.locator('[data-action="sov-save"]').click();
    const offer = p.locator("#sov-offer");
    await offer.waitFor();
    let j = await job(id);
    assert.deepEqual(j.sov.lines.map(l => [l.description, l.qty_milli, l.rate_cents]), [["Mobilization", 1000, 3000000], ["Rough-in wiring", 1000, 6000000], ["Trim out", 1000, 1000000]]);
    assert.equal(j.invoices.length, 0, "the billed work is only offered");
    await offer.locator('[data-which="to_date"]').click();
    const card = p.locator("#earlier-card");
    await card.locator("#earlier-carried", { hasText: "$27,000.00 billed to date, $2,700.00 retainage held" }).waitFor();
    await card.locator("#ep-number").fill("3");
    await card.locator("#ep-period").fill(new Date(Date.now() - 40 * 86400000).toISOString().slice(0, 10));
    // A figure changed by hand no longer agrees with the sheet: refused, with the reason.
    const first = card.locator(`#ep-line-${j.sov.lines[0].id}`);
    assert.equal(await first.inputValue(), "15000.00");
    await first.fill("15000.01");
    await card.locator('[data-action="earlier-save"]').click();
    await card.getByText("The sheet says $27,000.00 billed to date, but these lines come to $27,000.01").first().waitFor();
    await first.fill("15000.00");
    await card.locator('[data-action="earlier-save"]').click();
    await card.locator(".earlier-row", { hasText: "PA-" }).waitFor();
    j = await job(id);
    const earlier = j.invoices.find(i => i.imported);
    assert.deepEqual([earlier.gross_cents, earlier.retainage_cents], [2700000, 270000]);
  });

  await step("Schedule file: two reads at once add their lines once, and rows with no headings are asked about", async () => {
    await newJob("Annex wiring");
    let held = 0;
    await p.route("**/api/sov/parse", async (route) => { held++; await new Promise(r => setTimeout(r, 400)); await route.continue(); });
    await p.locator("#sov-paste").fill("Item\tDescription of Work\tScheduled Value\n1\tMobilization\t30,000\n2\tTrim\t70,000");
    await p.locator('[data-action="sov-read"]').dblclick();
    await p.locator("#sov-read-said").waitFor();
    await p.waitForTimeout(600);
    assert.equal(held, 1);
    assert.equal(await p.locator(".sov-desc").count(), 2);
    await p.locator("#sov-paste").fill("1\tMobilization\t30,000\t9,000\t6,000");
    await p.locator('[data-action="sov-read"]').click();
    await p.locator("#sov-read-said", { hasText: "No lines were read" }).waitFor();
    for (const [n, what] of [[0, "item"], [1, "description"], [2, "amount"], [3, "previous"], [4, "this"]]) await p.locator(`#sov-col-${n}`).selectOption(what);
    await p.locator('[data-action="sov-columns-read"]').click();
    await p.locator("#sov-read-said", { hasText: "Read 1 line, $30,000.00" }).waitFor();
    assert.equal(await p.locator(".sov-desc").count(), 3);
    await p.unroute("**/api/sov/parse");
  });

  await step("Schedule file: the same file chosen again asks before it replaces its lines, and a bare price is said (Dec 24 review)", async () => {
    await newJob("Barn wiring");
    const doors = (total) => file("doors.csv", `Qty,Description,Price\n10,Doors,5000\n4,Windows,2000\n,TOTAL,${total}\n`);
    await choose(doors(7000));
    await p.locator("#sov-read-said", { hasText: "Read 2 lines, $7,000.00" }).waitFor();
    await p.locator("#sov-read-said", { hasText: "as each whole line's price" }).waitFor();
    await p.locator("#sov-read-diff", { hasText: "Schedule total $7,000.00: $93,000.00 less than the contract of $100,000.00." }).waitFor();
    await choose(doors(58000));
    const ask = p.locator("dialog.confirm-dialog", { hasText: "doors.csv was already read, and gave 2 lines" });
    await ask.waitFor();
    for (const b of await ask.locator("button").all()) assert.ok((await b.boundingBox()).height >= 40, "a button big enough to tap");
    await ask.getByRole("button", { name: "Replace the lines" }).click();
    await p.locator("#sov-read-said", { hasText: "Read 2 lines, $58,000.00" }).waitFor();
    assert.equal(await p.locator(".sov-desc").count(), 2);
  });

  await step("Schedule file: a PDF says what to do instead, and nothing is read", async () => {
    await newJob("Depot wiring");
    await choose({ name: "g703.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 not a sheet") });
    await p.locator("#sov-read-said .form-error", { hasText: "PDF" }).waitFor();
    assert.equal(await p.locator('.sov-desc').first().inputValue(), "");
  });
}
