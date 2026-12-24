// Import/Export, Import: Daily logs and time sheets from another app (field_import.py). A CSV or
// Excel file goes up and waits on the server; for a file whose columns aren't known the person says
// which is which; the preview shows the job records it would make, asks a job for the rows that name
// none, and flags what is already recorded; Import saves them. Drawn on the Import page (data.js).
import { esc, escDeep, unesc, fmtDate, fmtDay } from "../format.js";
import { openJobs } from "../jobs.js";
import { askConfirm } from "../dom.js";
import { field, formValues, showFieldErrors, clearForm, formErrorLine } from "../forms.js";
import { postJson, sendFile, readJson } from "../net.js";
import { state, me, currentView, onSessionEnd } from "../state.js";
import { toast, render, setState, clearJobDetails, may, fileLink, showRefused } from "../app-core.js";
import { localDay } from "../tasks.js";

const MAX_FILE = 5 * 1024 * 1024;   // field_import.MAX_FILE_BYTES
const SKIP = "skip";

// The file being imported: { look: the upload's answer, step: "columns" | "preview", mapping, jobs, off,
// on, again, shown: the last preview } as the server sent them, escaped only when drawn.
let work = null;
let imports = null;      // the last imports (escaped), once asked for
let asking = false;
let busy = false;
let turn = 0;            // the newest preview asked for: an older answer arriving late is dropped
onSessionEnd(() => { work = null; imports = null; asking = false; busy = false; turn += 1; clearForm("fieldmap"); });

export async function loadFieldImports() {
  if (asking) return;
  asking = true;
  const asked = me;
  try {
    const res = await fetch("/api/import/field");
    const data = res.ok ? await readJson(res) : null;
    if (me !== asked) return;
    imports = data ? escDeep(data.imports || []) : [];
    if (currentView === "import" && imports.length) render();
  } catch (_) { /* the card works without its list */ }
  finally { if (me === asked) asking = false; }
}

// Where each app's export is, in the app's own words (docs/setup-integrations.md has the sources).
const HOW = [
  ["HeavyJob", "Reports: Employee Detail for hours, Cost Code Detail for quantities. Include the date, job and cost code, and save it as Excel or CSV."],
  ["Jobber", "Insights, Reports, then Timesheets or Visits. Export, and the file comes by email."],
  ["Raken", "Time, the download icon, then Time card by worker CSV."],
  ["ClockShark", "Reports, CSV Export, then Download CSV. Include the timesheet notes."],
  ["QuickBooks Time", "Reports, Manual Time Export, then Download Report."],
  ["Procore", "The project's Timesheets, Export CSV. For the daily log, open one log's report and choose CSV."],
  ["busybusy", "Reports, the time entries, then Export."],
  ["Any other app", "Any CSV or Excel file with a date on each row. You say which column is which."],
];

function startHtml() {
  const rows = imports || [];
  return `<p class="sub">Keep the app your crew uses. Bring in its export (CSV or Excel) and each job and day becomes a job record. You see them before anything is saved.</p>
    <div class="form-inline"><button class="btn" data-action="fi-choose">Choose the file</button></div>
    <details class="fi-how"><summary>How to get the file from your app</summary><dl>${HOW.map(([app, how]) => `<dt>${app}</dt><dd>${how}</dd>`).join("")}</dl></details>
    ${rows.length ? `<h3>Imported</h3>${rows.map(r => `<div class="list-item">${fileLink(r.file_id, r.name)}
        <span class="sub">${r.records} job record${r.records === 1 ? "" : "s"} · ${r.jobs.join(", ")} · ${fmtDate(r.at)} by ${r.by}</span>
        ${r.status === "undone" ? `<span class="pill">Undone</span>` : may("record-delete") ? `<button class="linkish tall" data-action="fi-undo" data-id="${r.id}" aria-label="Undo import: ${r.name}">Undo import</button>` : ""}
        ${(r.drafts || []).map(said => `<p class="sub">${said}</p>`).join("")}</div>`).join("")}` : ""}`;
}

// The mapping screen: a few rows of the file, then a box per kind of column.
const GROUPS = [
  ["Day and job", ["date", "job", "job_no", "address"]],
  ["Who and how long", ["person", "first_name", "last_name", "email", "hours", "ot_hours", "dt_hours", "start", "end", "break", "workers", "time_off"]],
  ["Work", ["item", "description", "quantity", "unit"]],
  ["Day's log", ["notes", "weather", "deliveries"]],
];
const DATE_ORDERS = [["month", "Month first, like 11/3/2026"], ["day", "Day first, like 3/11/2026"]];
function columnsHtml() {
  const { look, mapping } = work;
  const options = [["", "Not in this file"], ...look.columns.map((c, n) => [String(n), c || `Column ${n + 1}`])];
  const box = (name) => field({ form: "fieldmap", name, id: `fi-${name}`, label: look.fields[name], options, required: name === "date",
    value: mapping[name] === undefined ? "" : String(mapping[name]) });
  const order = field({ form: "fieldmap", name: "day_first", id: "fi-day-first", label: "Dates in this file", options: DATE_ORDERS, value: mapping.day_first ? "day" : "month" });
  return `<p><strong>${esc(look.name)}</strong> · ${look.rows} row${look.rows === 1 ? "" : "s"}</p>
    <p class="sub">Say which column is which. Duracash remembers it for the next file with the same columns.</p>
    <div class="table-wrap"><table class="fi-sample"><tr>${look.columns.map(c => `<th>${esc(c)}</th>`).join("")}</tr>
      ${look.sample.map(r => `<tr>${look.columns.map((_, n) => `<td>${esc(String(r[n] || "").slice(0, 80))}</td>`).join("")}</tr>`).join("")}</table></div>
    <div data-form-key="fieldmap">${formErrorLine("fieldmap")}
      ${GROUPS.map(([title, names]) => `<h3>${title}</h3><div class="form-grid">${names.map(name => box(name) + (name === "date" ? order : "")).join("")}${title.startsWith("Who")
    ? field({ form: "fieldmap", name: "minutes", id: "fi-minutes", label: "The hours column is in", options: [["hours", "Hours"], ["minutes", "Minutes"]], value: mapping.minutes ? "minutes" : "hours" }) : ""}</div>`).join("")}
    </div>
    <div class="form-inline"><button class="btn" data-action="fi-columns-done">Show the job records</button><button class="btn secondary" data-action="fi-cancel">Cancel</button></div>`;
}

function recordHtml(r, n) {
  const mark = (dup) => (dup ? ` <span class="pill amber">Already recorded</span>` : "");
  const crew = r.crew.map(p => `<li>${p.name}, ${p.hours} h${p.member ? "" : ` <span class="sub">(not on your team)</span>`}${mark(p.duplicate)}</li>`);
  const qty = r.quantities.map(q => `<li>${q.line}: +${q.add}${mark(q.duplicate)}</li>`);
  const lines = [...r.notes.map(t => `<li>${t}</li>`), r.weather ? `<li>Weather: ${r.weather}</li>` : "", r.deliveries ? `<li>Deliveries: ${r.deliveries}</li>` : ""];
  const id = `fi-on-${n}`;
  return `<div class="list-item fi-record">
    <label for="${id}"><input type="checkbox" id="${id}" data-fi-on="${n}"${r.on ? " checked" : ""}${r.nothing_new ? " disabled" : ""}> <strong>${r.job}</strong> · ${fmtDay(r.day)}</label>
    ${r.held && !r.on ? `<p class="sub">${r.held}</p>` : ""}
    ${r.nothing_new ? `<p class="sub">Everything here is already on a job record for this day.</p>` : ""}
    <ul>${[...crew, ...qty, ...lines].join("")}</ul>
    ${r.warnings.length ? `<div class="sov-warn">${r.warnings.map(w => `<div>${w}</div>`).join("")}</div>` : ""}
    ${r.duplicates ? `<label class="sub" for="fi-again-${n}"><input type="checkbox" id="fi-again-${n}" data-fi-again="${n}"${r.again ? " checked" : ""}> Import what is already recorded too (${r.duplicates})</label>` : ""}
  </div>`;
}

function previewHtml() {
  const p = escDeep(work.shown);
  const jobs = openJobs(state.jobs);
  const pick = (j, n) => `<tr${j.job_id ? "" : ` class="fi-pick"`}><td class="qty-text">${j.text || "No job on these rows"}</td><td class="num">${j.rows}</td>
      <td><select data-fi-job="${n}" id="fi-job-${n}" aria-label="Job for ${j.text || "rows that name no job"}">
        <option value="">Pick a job…</option>${[...jobs].sort((a, b) => (b.id === j.guess) - (a.id === j.guess)).map(x => `<option value="${x.id}"${x.id === j.job_id ? " selected" : ""}>${x.name}</option>`).join("")}
        <option value="${SKIP}"${j.job_id === SKIP ? " selected" : ""}>Leave these rows out</option></select></td><td class="qty-text">${j.how}</td></tr>`;
  const go = `Import ${p.can_import} job record${p.can_import === 1 ? "" : "s"}`;
  return `<p><strong>${p.name}</strong>${p.app_name ? ` · ${p.app_name}` : ""}${p.saved ? ` <span class="sub">Read with the columns you used ${fmtDate(p.saved)}.</span>` : ""}
      <button class="linkish tall" data-action="fi-columns">Change columns</button></p>
    ${p.dates?.written ? `<div class="form-inline"><label for="fi-dates">Dates in this file</label> <select id="fi-dates" data-fi-dates="1">${DATE_ORDERS.map(([v, words]) =>
    `<option value="${v}"${(v === "day") === p.dates.day_first ? " selected" : ""}>${words}</option>`).join("")}</select></div>` : ""}
    ${p.dates?.message ? `<div class="sov-warn"><div>${p.dates.message}</div>${p.dates.offer
    ? `<div><button class="btn small secondary" data-action="fi-dates">Read them ${p.dates.day_first ? "month" : "day"} first</button></div>` : ""}</div>` : ""}
    ${p.warnings.length ? `<div class="sov-warn">${p.warnings.map(w => `<div>${w}</div>`).join("")}</div>` : ""}
    ${p.jobs.length ? `<h3>Jobs in this file</h3>
    <div class="table-wrap"><table class="fi-jobs"><tr><th>In the file</th><th>Rows</th><th>Job</th><th>Why</th></tr>${p.jobs.map(pick).join("")}</table></div>` : ""}
    ${p.waiting_rows ? `<p class="form-error" role="status">${p.waiting_rows} row${p.waiting_rows === 1 ? " needs" : "s need"} a job. Pick one above, or leave the rows out.</p>` : ""}
    <h3>Job records it makes</h3>
    ${p.records.length ? p.records.map(recordHtml).join("") : `<p class="sub">None yet.</p>`}
    ${p.left_out_total ? `<details class="fi-left"><summary>${p.left_out_total} row${p.left_out_total === 1 ? "" : "s"} can't be read into a record</summary>
      ${p.left_out.map(r => `<div class="list-item">Row ${r.n}: ${r.why} <span class="sub">${r.what}</span></div>`).join("")}
      ${p.left_out_total > p.left_out.length ? `<p class="sub">And ${p.left_out_total - p.left_out.length} more.</p>` : ""}</details>` : ""}
    ${p.held ? `<p class="sub">${p.held} job record${p.held === 1 ? " isn't" : "s aren't"} ticked: look at ${p.held === 1 ? "it" : "them"} above.</p>` : ""}
    <div class="form-inline">${p.can_import ? `<button class="btn" data-action="fi-import">${go}</button>` : ""}<button class="btn secondary" data-action="fi-cancel">Cancel</button></div>`;
}

export function fieldImportHtml() {
  if (!imports && !asking) loadFieldImports();
  return `<div class="card" id="field-import">
      <h2 tabindex="-1">Daily logs and time sheets from another app</h2>
      ${!work ? startHtml() : work.step === "columns" ? columnsHtml() : previewHtml()}
    </div>`;
}

const today = () => localDay(new Date());
const choices = () => ({ id: work.look.id, mapping: work.mapping, jobs: work.jobs, off: [...work.off], on: [...work.on], again: [...work.again], today: today() });

async function askPreview() {
  const mine = ++turn, asked = work;
  const r = await postJson("/api/import/field/preview", choices());
  if (mine !== turn || work !== asked) return false;
  if (!r.ok) {
    if (r.data.fields && work.step === "columns") showFieldErrors("fieldmap", r.data.fields);
    else toast(r.data.error || "Couldn't read it.");
    if (work.step === "preview") render();   // the boxes go back to what the last preview says
    return false;
  }
  work.shown = r.data;
  work.step = "preview";
  render();
  return true;
}

export async function takeFieldFile(file) {
  if (busy) return;
  if (!/\.(csv|xlsx|txt)$/i.test(file.name)) { toast("Choose a CSV or Excel (.xlsx) file."); return; }
  if (file.size > MAX_FILE) { toast("That file is larger than 5 MB. Export a shorter range of dates."); return; }
  busy = true;
  const asked = me;
  const r = await sendFile("/api/import/field/file", file, file.name);
  busy = false;
  if (me !== asked) return;
  if (!r.ok) { toast(r.data.error || "Couldn't read it."); return; }
  const look = r.data.field_import;
  clearForm("fieldmap");
  work = { look, step: "columns", mapping: { ...look.mapping }, jobs: {}, off: new Set(), on: new Set(), again: new Set(), shown: null };
  if (!look.sure || !(await askPreview())) render();
  document.querySelector("#field-import h2")?.focus?.();
}

// The file's dates read in the other order: every record is of another day, so what was ticked starts over.
async function readDates(dayFirst) {
  const asked = work, was = { mapping: work.mapping, off: work.off, on: work.on, again: work.again };
  Object.assign(work, { mapping: { ...work.shown.mapping, day_first: dayFirst }, off: new Set(), on: new Set(), again: new Set() });
  const mine = turn + 1;
  if (!(await askPreview()) && work === asked && turn === mine) { Object.assign(work, was); render(); }
}

// A job picked, a record ticked or its recorded parts asked for again: the server works it out afresh.
document.addEventListener("change", (e) => {
  const d = e.target && e.target.dataset;
  if (!d || !work || !work.shown) return;
  if (d.fiDates !== undefined) return void readDates(e.target.value === "day");
  if (d.fiJob !== undefined) {
    work.jobs = { ...work.jobs, [work.shown.jobs[Number(d.fiJob)].key]: e.target.value };
  } else if (d.fiOn !== undefined || d.fiAgain !== undefined) {
    const key = work.shown.records[Number(d.fiOn ?? d.fiAgain)].key;
    const put = (set, add) => (add ? set.add(key) : set.delete(key));
    if (d.fiOn !== undefined) { put(work.off, !e.target.checked); put(work.on, e.target.checked); }   // on: one that starts unticked
    else put(work.again, e.target.checked);
  } else return;
  askPreview();
});

export const actions = {
  "fi-choose": () => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".csv,.xlsx,.txt";
    input.addEventListener("change", () => { if (input.files[0]) takeFieldFile(input.files[0]); });
    input.click();
  },
  "fi-columns": () => { clearForm("fieldmap"); work.mapping = { ...work.shown.mapping }; work.step = "columns"; render(); },
  "fi-dates": () => readDates(!work.shown.dates.day_first),
  "fi-columns-done": () => {
    const v = formValues("fieldmap");
    work.mapping = { ...Object.fromEntries(Object.entries(v).filter(([k, x]) => k !== "minutes" && k !== "day_first" && x !== "").map(([k, x]) => [k, Number(x)])), minutes: v.minutes === "minutes", day_first: v.day_first === "day" };
    return askPreview();
  },
  "fi-cancel": async () => {
    const id = work.look.id;
    work = null; turn += 1;
    clearForm("fieldmap");
    render();
    await postJson("/api/import/field/cancel", { id });   // the file goes too
  },
  "fi-import": async () => {
    if (busy || !work || !work.shown) return;
    busy = true;
    const r = await postJson("/api/import/field/apply", { ...choices(), basis: work.shown.basis });
    busy = false;
    if (!r.ok) {
      toast(r.data.error || "Nothing was imported.");
      if (r.data.stale_preview) await askPreview();
      return;
    }
    const done = r.data.field_import;
    work = null; turn += 1;
    clearForm("fieldmap");
    clearJobDetails();
    setState(r.data);
    toast(!done ? "This file was already imported. It wasn't imported twice." : `Imported ${done.records} job record${done.records === 1 ? "" : "s"} on ${done.jobs.join(", ")}.`);
    render();
    await loadFieldImports();
  },
  "fi-undo": async (el, id) => {
    const row = (imports || []).find(r => r.id === id);
    if (!row) return;
    if (!(await askConfirm(`Undo the import of ${unesc(row.name)}? The ${row.records} job record${row.records === 1 ? "" : "s"} it made, and the quantities they added, come off. An open draft pay app that bills them is drafted again without them. A file someone added to one stays on the job.`, "Undo import", true))) return;
    const r = await postJson("/api/import/field/undo", { id });
    if (!r.ok) { showRefused(r.data, el); return; }
    clearJobDetails();
    setState(r.data);
    toast(["The import is undone.", ...(r.data.field_import?.drafts || [])].join(" "));   // the list keeps what became of a draft
    render();
    await loadFieldImports();
  },
};
