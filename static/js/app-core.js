// What every view shares: talking to the server (post, load, the full job and the paged lists),
// going to a page (nav), redrawing (render, patch), toasts and refusals, and the (i) help.
import { unesc, escDeep, emailOutcome } from "./format.js";
import { mayTake } from "./jobs.js";
import { pathFor, routeFromPath, refusalLink, refusalLinkData, refusalToastAction } from "./routes.js";
import { resetTrail, stepTrail, previousPage } from "./trail.js";
import { FIELD_HELP, NAV_HELP, helpFor } from "./help.js";
import { readJson, postJson, setNetBanner, noAnswer, dayHeader, UNSURE, ALREADY } from "./net.js";
import { forgetFiledPicks } from "./inbox.js";
import { sendOf, askNumber, answers, numberOf, stillGoing, STILL } from "./sends.js";
import { labelTables } from "./dom.js";
import { refuseForm, clearForm, clearAllForms, askZipState, keepFiles, fillingOf } from "./forms.js";
import { setBillingStyle, termText } from "./terms.js";
import { DEMO_COMPANY_ID, state, me, currentView, currentJobId, currentDetailId, formOpen, setData, clearSession, onSessionEnd, setLocation, closeForms, pendingPath, pendingSearch, setPending, setCameraAsk, setTeamData, setDrawerOpen, setQueueExpanded, idleMinutes, setSignedOutNote, session, sameSession, SessionEnded } from "./state.js";
import { closeTyped, setArriving } from "./typed.js";
import { whileSaving } from "./saving.js";
import { nameOf } from "./savenames.js";
import { startIdleWatch, stopIdleWatch, idleWatching } from "./idle.js";
import { applyAppearance } from "./theme.js";

// The shell's render and boot live in app.js and the landing page in views/auth.js; app.js hands
// them over at start (setPage). A view can't import app.js: index.html loads it as /app.js?v=...,
// so an import would load a second copy of the page. pageName({view, jobId, detailId}) is what
// the menu calls a page, for the Back button.
const page = { render() {}, renderLanding() {}, boot() {}, pageName() { return ""; } };
export function setPage(fns) { Object.assign(page, fns); }
export function render() { page.render(); }
export function renderLanding() { page.renderLanding(); }
export function boot(checkLink) { return page.boot(checkLink); }

let actionEl = null;      // the button whose action is running: a refusal is shown under it
export function setActionEl(el) { actionEl = el; }
export const tapped = () => actionEl;

// Run a tapped button's action: ACTIONS[name](el, el.dataset.id, event). While it is still
// waiting on the server, another tap on the same button (same action and data) does nothing, so
// a double tap on Record doesn't record the payment twice. One that finishes at once isn't held.
// The same button on another filling of its form (the next job's) is another save, and goes.
// Signed out meanwhile, it ends without a word (state.js SessionEnded).
const runningActions = new Set();
onSessionEnd(() => { runningActions.clear(); hideToast(); });
const quietly = (err) => { if (!(err instanceof SessionEnded)) throw err; };
export function runAction(run, el, e) {
  const card = el.closest && el.closest("[data-form-key]");
  const key = JSON.stringify([fillingOf(card && card.dataset ? card.dataset.formKey : ""), ...Object.entries(el.dataset || {}).sort()]);
  if (runningActions.has(key)) return undefined;
  setActionEl(el);
  const out = run(el, el.dataset.id, e);
  if (!out || typeof out.then !== "function") return out;
  runningActions.add(key);
  return Promise.resolve(out).catch(quietly).finally(() => runningActions.delete(key));
}
let lastToastAt = 0;
// /api/state carries open jobs in full and recently closed jobs as summaries (P2-6). A job opened
// from history is fetched whole and kept here until the next change; long lists are paged.
export let jobDetails = {};          // job id -> the full job from /api/jobs/<id>
export let jobDetailLoading = null;  // the id being fetched
export const missingJobs = new Set();  // ids the server said aren't there (404): "Job not found"
// The id whose fetch failed (offline, a server error): not "not found", just not loaded. It is
// asked for again on the next visit to it (nav) or the next state from the server.
export let jobDetailFailed = null;
export function clearJobDetails() { jobDetails = {}; }
export let listPages = {};           // outbox | audit | history | inbox | sentpayapps -> {job, entries, total, loading, stale}
const LIST_URLS = { outbox: "/api/outbox?", audit: "/api/audit?", history: "/api/jobs?status=closed&", timeline: "/api/timeline?",
  inbox: "/api/inbox?", sentpayapps: "/api/payapps/sent?" };
const LIST_VIEWS = { timeline: "job", sentpayapps: "export" };   // the view that shows a list, where it isn't the list's own name
// Lists whose filter is a whole query string (several filters and a sort), not one job id.
const LIST_QUERY = new Set(["inbox", "audit"]);
let toastTimer = null;
export { DEMO_COMPANY_ID };

let helpTip = null;
function showHelpTip(icon) {
  if (!helpTip) {
    helpTip = document.createElement("div");
    helpTip.id = "help-tip";
    helpTip.className = "help-tip";
    helpTip.setAttribute("role", "tooltip");
    document.body.appendChild(helpTip);
  }
  helpTip.textContent = icon.dataset.help;
  helpTip.style.display = "block";
  const r = icon.getBoundingClientRect();
  const w = helpTip.offsetWidth, h = helpTip.offsetHeight;
  let left = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), window.innerWidth - w - 8);
  let top = r.bottom + 8;
  if (top + h > window.innerHeight - 8) top = r.top - h - 8;
  helpTip.style.left = left + "px";
  helpTip.style.top = Math.max(8, top) + "px";
  icon.setAttribute("aria-describedby", "help-tip");
}
export function hideHelpTip() { if (helpTip) helpTip.style.display = "none"; }

function addInfoIcon(labelEl, text, hostEl) {
  if (!text || labelEl.querySelector(".info")) return;
  const icon = document.createElement("span");
  icon.className = "info";
  icon.textContent = "i";
  // Out of the Tab order (round 1, item 11): the field it is beside carries its words (a11yPass).
  icon.tabIndex = -1;
  icon.setAttribute("role", "button");
  const named = (labelEl.textContent || "").replace(/\s*\*\s*$/, "").trim();
  icon.setAttribute("aria-label", named ? `What is ${named}?` : "What is this?");
  icon.dataset.help = text;
  icon.addEventListener("mouseenter", () => showHelpTip(icon));
  icon.addEventListener("mouseleave", hideHelpTip);
  icon.addEventListener("focus", () => showHelpTip(icon));
  icon.addEventListener("blur", hideHelpTip);
  icon.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); showHelpTip(icon); });
  icon.addEventListener("keydown", (e) => { if (e.key === "Escape") { hideHelpTip(); icon.blur(); } });
  labelEl.appendChild(icon);
  (hostEl || labelEl).classList.add("has-info");
}

// The (i) beside each label, found by the label's data-help key (a field()), else its text.
// A touch screen shows no icons (styles.css); the page instead ends with one "What do these
// mean?" list of the help on it (R3-10): one per page, never one per card (Round 1 acceptance,
// item 23). A part of the page drawn again keeps the page's list.
function decorateHelp(root) {
  const list = [];  // [[term, help], ...]
  root.querySelectorAll(".money-row .label, .metric .k, th, label").forEach(el => {
    if (el.closest(".auth-card")) return;
    const host = el.closest(".money-row, .metric, th, .form-grid > div") || el;
    const text = termText((el.dataset.help && FIELD_HELP[el.dataset.help]) || helpFor(el.textContent));
    addInfoIcon(el, text, host);
    if (!text || !el.closest(".card, .table-wrap, .metrics")) return;
    const term = el.textContent.replace(/[↑↓*]/g, "").trim();
    if (term && !list.some(([t]) => t === term)) list.push([term, text]);
  });
  if (list.length && !root.querySelector(".help-list") && !(root.isConnected && document.querySelector(".help-list"))) {
    const box = document.createElement("details");
    box.className = "help-list";
    const summary = document.createElement("summary");
    summary.textContent = "What do these mean?";
    const dl = document.createElement("dl");
    for (const [term, text] of list) {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = term;
      dd.textContent = text;
      dl.append(dt, dd);
    }
    box.append(summary, dl);
    // In the page, under its last card: a whole redraw's root is #app, where the list landed
    // after the shell, against the screen's left edge, and stayed for the next page (Nov 27 hunt).
    (root.querySelector && root.querySelector("#view") || root).append(box);
  }
  root.querySelectorAll(".nav button[data-section]").forEach(b => addInfoIcon(b, termText(NAV_HELP[b.dataset.section]), b));
}

// action: { label, run } adds a button to the toast, like Undo after Dismiss (R5-05); the toast
// then stays up long enough to reach it.
export function toast(msg, action = null) {
  let el = document.getElementById("toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "toast";
    el.className = "toast";
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    document.body.appendChild(el);
  }
  el.textContent = msg;
  if (action) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "toast-action";
    btn.textContent = action.label;
    btn.addEventListener("click", () => { hideToast(); action.run(); });
    el.append(" ", btn);
  }
  el.style.display = "block";
  lastToastAt = Date.now();
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, action ? 8000 : Math.min(9000, Math.max(2200, String(msg).length * 50)));
}
function hideToast() { const el = document.getElementById("toast"); if (el) el.style.display = "none"; }

// An old address that now opens part of a page (routes.js PATH_ALIASES "view#anchor"): once that
// part is drawn, a fold opens, a filter button is pressed, and it is scrolled into view.
let pendingAnchor = null;
export function showAnchor() {
  if (!pendingAnchor) return;
  const el = document.getElementById(pendingAnchor) || document.querySelector(`[data-anchor="${CSS.escape(pendingAnchor)}"]`);
  if (!el) return;   // not drawn yet: the next render tries again
  pendingAnchor = null;
  if (el.tagName === "BUTTON") { el.click(); return; }
  if (el.tagName === "DETAILS") { el.open = true; if (el.dataset.more) moreDetails[el.dataset.more] = true; }
  el.scrollIntoView({ block: "start" });
}

// Called once signed in: open the page in the address bar (or the one asked for while signed out).
// The home-screen shortcuts (manifest.webmanifest, R6-04) add ?camera=1 to the Inbox and ?new=1
// to Jobs. A page can't open the camera by itself, so Take a photo is put under the thumb.
export function applyLocation() {
  const r = routeFromPath(pendingPath || location.pathname) || { view: "dashboard" };
  const ask = new URLSearchParams(pendingSearch ?? location.search);
  setPending(null, null);
  if (r.view === "jobs" && ask.get("new") === "1") formOpen.newjob = true;
  if (r.view === "inbox" && ask.get("camera") === "1") setCameraAsk(true);
  setLocation(r.view, r.jobId, r.detailId);
  setArriving(true);
  pendingAnchor = r.anchor || null;
  resetTrail(currentView, currentJobId, currentDetailId);   // arrived from outside the app
  history.replaceState(null, "", pathFor(currentView, currentJobId, currentDetailId));
}

export { dayHeader };

export async function load() {
  const number = askNumber();
  let res;
  try {
    res = await fetch("/api/state", { headers: dayHeader() });
  } catch (_) {
    setNetBanner(true);
    return;
  }
  if (res.status === 401) {
    signedOut(await readJson(res));
    return;
  }
  if (!res.ok) {
    setNetBanner(true);
    return;
  }
  setNetBanner(false);
  const data = answers(await readJson(res), number);
  if (outOfDate(data)) return;   // a change saved since brought newer state
  setState(data);
  // Signed in: the idle count starts (G2), and the person's own theme applies (G9).
  if (me && !idleWatching()) startIdleWatch(idleMinutes);
  // The sample company is one account for every visitor: its look stays in each browser.
  if (me && me.company_id !== DEMO_COMPANY_ID) applyAppearance(me.appearance);
  render();
}

// The server answered 401: the session ended (signed out elsewhere, or idle, G2). Sign in shows why.
function signedOut(data) {
  if (data && data.idle) setSignedOutNote(String(data.error || data.message || ""));
  clearSession();
  renderLanding();
}
onSessionEnd(stopIdleWatch);

function withPayer(j) {
  if (!j.payer) j.payer = (state.payers || []).find(p => p.id === j.payer_id) || { name: "—" };
  return j;
}

let stateVersion = 0;  // counts state replacements, so a job detail that was loading can tell it is stale

// The number of the request whose answer the page shows (sends.js): an answer to one sent before it
// may be older than what is on the page (item 9), so it is never put over it.
let shownNumber = 0;
function outOfDate(data) { return numberOf(data) < shownNumber; }

// The company's state, from a change's answer. One that comes late, after a newer one, isn't used:
// the state is asked for again, as the late change may or may not be in what is shown.
export function setState(data) {
  if (outOfDate(data)) { load(); return; }
  shownNumber = numberOf(data);
  stateVersion++;
  setData(escDeep(data));
  setBillingStyle(state.company && state.company.billing_style);
  forgetFiledPicks(state.inbox);
  state.jobs.forEach(withPayer);
  Object.values(jobDetails).forEach(placeJob);
  Object.values(listPages).forEach(p => { p.stale = true; p.failed = false; });
  jobDetailFailed = null;   // the server answered: a job that didn't load is asked for again
}

// Signed out: the jobs fetched whole, the paged lists and what was typed belong to that company.
// stateVersion moves on, so a job still loading for it is dropped when it arrives.
onSessionEnd(() => {
  resetTrail(null);
  stateVersion++;
  shownNumber = askNumber();   // an answer still on its way is the last session's
  jobDetails = {};
  jobDetailLoading = null;
  jobDetailFailed = null;
  missingJobs.clear();
  listPages = {};
  actionEl = null;
  clearAllForms();
  for (const k of Object.keys(moreDetails)) delete moreDetails[k];
  pendingAnchor = null;
});

function placeJob(full) {
  const i = state.jobs.findIndex(j => j.id === full.id);
  if (i >= 0) state.jobs[i] = full; else state.jobs.push(full);
}

export async function loadJobDetail(id) {
  jobDetailLoading = id;
  if (jobDetailFailed === id) jobDetailFailed = null;
  const version = stateVersion;
  try {
    const res = await fetch(`/api/jobs/${encodeURIComponent(id)}`);
    // A change saved while this was loading brought newer state: this answer is older, so drop it.
    if (version !== stateVersion) { jobDetailLoading = null; if (currentJobId === id) render(); return; }
    if (res.ok) { const full = withPayer(escDeep((await readJson(res)).job)); jobDetails[id] = full; placeJob(full); }
    else if (res.status === 404) missingJobs.add(id);
    else jobDetailFailed = id;
  } catch (_) { setNetBanner(true); jobDetailFailed = id; }
  jobDetailLoading = null;
  if (currentJobId === id) render();
}

// A paged list for a view; fetched on first use, refreshed in place after changes. One that didn't
// load says so (listWaiting) and is asked for again by Try again, on the next visit (nav) or after
// the next change, not on every redraw.
export function listPage(kind, job = "all") {
  const p = listPages[kind];
  if (p && p.job === job) {
    if (p.stale && !p.loading && !p.failed) loadListPage(kind, job, 0, Math.max(50, p.entries.length));
    return p.entries.length || !(p.loading || p.failed) ? p : null;
  }
  listPages[kind] = { job, entries: [], total: 0, loading: true };
  loadListPage(kind, job, 0, 50);
  return null;
}

export async function loadListPage(kind, job, offset, limit) {
  const p = listPages[kind];
  p.loading = true;
  p.failed = false;
  const version = stateVersion;
  const redraw = () => { if (listPages[kind] === p && currentView === (LIST_VIEWS[kind] || kind)) render(); };
  try {
    const filter = LIST_QUERY.has(kind) ? (job ? "&" + job : "") : job !== "all" ? "&job=" + encodeURIComponent(unesc(job)) : "";
    const res = await fetch(`${LIST_URLS[kind]}offset=${offset}&limit=${limit}${filter}`);
    if (!res.ok) { p.loading = false; p.failed = true; redraw(); return; }
    const data = escDeep(await readJson(res));
    if (listPages[kind] !== p) return;
    const rows = (data.entries || data.jobs || []).map(r => (kind === "history" ? withPayer(r) : r));
    Object.assign(p, { entries: offset ? p.entries.concat(rows) : rows, total: data.total, loading: false,
      stale: version !== stateVersion });   // a change saved while this loaded may not be in it
  } catch (_) { setNetBanner(true); p.loading = false; p.failed = true; redraw(); return; }
  redraw();
}

// What a list's page shows before there is anything to list: it is loading, or it couldn't.
export const TRY_AGAIN = (attrs) => `<p class="notice load-failed" role="status">Couldn't load this. <button class="btn small secondary" ${attrs}>Try again</button></p>`;
export function listWaiting(kind) {
  return listPages[kind] && listPages[kind].failed ? TRY_AGAIN(`data-action="list-retry" data-kind="${kind}"`) : `<p class="sub">Loading…</p>`;
}
const failedListsAgain = () => Object.values(listPages).forEach(p => { p.failed = false; if (!p.entries.length) p.stale = true; });

// Every change goes through here, and what may follow its answer is settled here, not by the caller (the third Dec 24
// review: each worked out for itself whether the page was still the one that was saved, and most got it wrong).
// The tap notes the session and the filling of the form (forms.js fillingOf; with no form, the visit of the page). By the
// time of the answer the person may be on another page, on the same form for another job, or signed out:
//   still there:  the form is cleared (opts.formKey) and closed (opts.close: its formOpen key), then opts.then(data) runs, the one
//                 place for a caller to clear, close or go anywhere, and opts.said is said (words, or data => words), else "Saved".
//   gone on:      it is said by name ("Progress saved for Cedar Den.", savenames.js; opts.what: another name for it), nothing else.
//   signed out:   nothing at all: this throws SessionEnded, and runAction ends there.
// The form can't be typed in meanwhile (saving.js), and the server's field errors show under its inputs.
// A refusal (409) changes nothing, so the page is not redrawn: its reasons show in a card under the button that was tapped
// (opts.anchor, else the one being handled), not in a toast. opts.ownRefusal: the caller tells it, where the answer's mine is true.
// check_only: only asks. When they have gone on it answers not ok, so what was to be asked isn't; opts.looks: nothing is said of that.
// opts.gone(data): what is said when they have gone on, where only the answer tells. opts.quiet: no "Saved". opts.mark, opts.mine, opts.ended: a save that saving.js holds already (job record, new job, schedule).
// Each save goes with a one-time id (sends.js), the same one until it is known to have saved: when no
// answer comes the page says so, and saving again doesn't record it twice.
export async function post(path, body = {}, opts = {}) {
  const at = session, key = opts.formKey, words = JSON.stringify({ ...body, password: undefined });
  const anchor = opts.anchor || actionEl;
  if (!body.check_only && stillGoing(path, words)) { toast(STILL); return undefined; }
  const visit = fillingOf();
  const r = key && !opts.mine ? await whileSaving(key, (save) => postOne(path, body, { ...opts, mark: save.mark, mine: save.mine }, anchor, words), null, anchor)
    : await postOne(path, body, { mine: () => fillingOf() === visit, ...opts }, anchor, words);
  if (!opts.ended) sameSession(at);
  return r;
}

export const LEFT = "You went to another page before it was confirmed.";
async function postOne(path, body, opts, anchor, words) {
  const at = session, visit = fillingOf(), key = opts.formKey, mark = opts.mark || null;
  const ended = () => session !== at || !!(opts.ended && opts.ended());
  const named = nameOf(path, body), what = opts.what || named.what, verb = opts.what ? "saved" : named.verb;
  const no = (why) => notSaved(what, why, verb);
  const emailsBefore = state ? state.email_log_total || 0 : 0;
  jobDetails = {};
  // A question asked before the real save (check_only) saves nothing, so it takes no id.
  const send = body.check_only ? { headers: {}, over() {}, known() {}, first() {}, done() {}, saved() {} }
    : sendOf(path, key ? { form: key, mark, body: words } : { what: anchor && anchor.dataset ? { ...anchor.dataset } : { ...body, password: undefined }, body: words });
  const number = askNumber();
  const lost = (mine) => {
    if (!body.check_only) { unsure(mine ? "" : what); return; }
    if (mine || !opts.looks) toast(no(["Can't reach Duracash. Check your connection, then try again."]));
    load();
  };
  let res;
  try {
    res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...dayHeader(), ...send.headers },
      body: JSON.stringify(body),
    });
  } catch (_) {
    send.over();
    if (ended()) return;
    setNetBanner(true);
    lost(opts.mine());
    return;
  }
  const data = answers(await readJson(res), number);
  send.over();
  if (ended()) { if (res.ok && !noAnswer(res, data)) send.saved(); return; }
  const mine = opts.mine();   // asked before the answer changes what is kept
  if (noAnswer(res, data)) { lost(mine); return; }
  setNetBanner(false);
  // Only a 409 comes from trying the save itself: a try before it, under the same id, isn't in either.
  if (res.status < 500 && !res.ok && !data.first_saved && !data.still_saving) send.known(res.status === 409);
  if (res.status === 401) {
    signedOut(data);
    return;
  }
  if (body.check_only && !mine && res.ok) {
    if (!opts.looks) toast(no([LEFT]));
    return { ok: false, status: 0, data: {}, mine };
  }
  if (res.status === 409 && data.first_saved) {   // changed after a save with no answer, which did save
    send.first();
    await load();   // the first version shows before they decide about this one
    if (ended()) return;
  }
  if (res.status === 409) {
    const fields = data.fields && typeof data.fields === "object" ? data.fields : null;
    if (!mine && opts.looks) { /* only a look, and they have gone on */ }
    else if (!mine && (data.first_saved || data.still_saving)) toast(about(what, data.error));
    else if (!mine) toast(no([data.error || "It was refused.", ...Object.values(fields || {}), ...(Array.isArray(data.blockers) ? data.blockers : [])]));
    else if (key && fields && Object.keys(fields).length) refuseForm(key, fields);
    else if (!opts.ownRefusal) showRefusal(anchor, data);
    return { ok: false, status: 409, data, mine };
  }
  if (!res.ok) {
    toast((mine ? "" : no([]) + " ") + (data.error || "Request failed") + (data.request_id ? ` Reference: ${data.request_id}.` : ""));
  } else {
    send.saved();
    if (data.repeated) toast(mine ? ALREADY : about(what, ALREADY));
    else if (!mine) { if (opts.gone || !opts.what) toast(opts.gone ? opts.gone(data) : named.done); else if (!opts.quiet) toast(`Saved: ${what}.`); }
    else if (opts.said) toast(typeof opts.said === "function" ? opts.said(data) : opts.said);
    else if (!opts.quiet) toast("Saved");
    if (key && mine) clearForm(key);
    if (opts.close && mine) formOpen[opts.close] = false;
  }
  const filling = fillingOf(key);
  const then = () => { if (res.ok && mine && opts.then && fillingOf() === visit && fillingOf(key) === filling) opts.then(data); };
  // A change answers with the company's updated state (the same shape as /api/state): use it
  // rather than asking again. Anything else (an error) reloads, so the page shows what is true.
  if (res.ok && data && Array.isArray(data.jobs) && !outOfDate(data)) { setState(data); then(); render(); }
  else {
    await load();
    if (ended()) return;
    if (res.ok && opts.then) { then(); render(); }
  }
  const added = state ? (state.email_log_total || 0) - emailsBefore : 0;
  if (res.ok && added > 0) toast([mine || opts.what ? "" : named.done, emailOutcome(state.email_log.slice(-added))].filter(Boolean).join(" "));
  return { ok: res.ok, status: res.status, data, mine };
}
// The same for a form saved with postJson, which answers with something other than the company's state (the team page): the
// form can't be typed in meanwhile and is cleared once saved, a refusal shows in it, and one that was left is told by name. {ok, status, data, mine}.
export async function saveForm(key, path, body) {
  const { what, verb, done } = nameOf(path, body);
  const r = await whileSaving(key, async (save) => { const got = await postJson(path, body, { form: key }); return { ...got, mine: save.mine() }; }, null, actionEl);
  if (!r.status) toast(r.data.error === STILL ? STILL : r.mine ? UNSURE : about(what, UNSURE));
  else if (!r.mine) toast(r.ok ? done : notSaved(what, [r.data.error || ""], verb));
  else if (r.ok) clearForm(key);
  else refuseForm(key, r.data.fields || { _form: r.data.error || "Not saved." });
  return r;
}

// A save that didn't go in, of something that isn't on the page any more.
export function notSaved(what, why, verb = "saved") {
  return [`Not ${verb}${what ? `: ${what}` : ""}.`, ...new Set(why.map(w => String(w).trim()).filter(Boolean))].join(" ");
}

export const about = (what, text) => (what ? `${what[0].toUpperCase()}${what.slice(1)}: ${/^[A-Z][a-z' ]/.test(text) ? text[0].toLowerCase() : text[0]}${text.slice(1)}` : text);

// No answer to a save: it may be in, so the page says that and reads what is true.
function unsure(what = "") {
  toast(about(what, UNSURE));
  load();
}

// A refusal the caller held back (opts.ownRefusal) and now shows, as post() would have.
export function showRefused(data, anchor = actionEl) { showRefusal(anchor, data || {}); }

// A button drawn again since it was tapped: the one with the same data (data-seen aside, which each save moves on), else
// the one for the same record and job. Never another job's, or another row's of the same job.
export function sameButton(was, now) {
  const alike = (b, keys) => keys.every(k => (b.dataset[k] || "") === (was.dataset[k] || ""));
  return now.find(b => alike(b, Object.keys(was.dataset).filter(k => k !== "seen"))) || now.find(b => alike(b, ["id", "job", "key", "waiver", "record"])) || null;
}

// Why an action was refused, in a card right under the button that was tapped (or the row or
// bar it sits in), scrolled into view, with a link to the page that fixes it when the server
// names one. Without a button on the page it falls back to a toast.
function showRefusal(anchor, data) {
  document.querySelectorAll(".action-error").forEach(c => c.remove());
  const message = String(data.error || "That wasn't done.");
  const lines = (Array.isArray(data.blockers) ? data.blockers : []).map(String).filter(b => b && b !== message);
  const link = refusalLink(data.action);
  if (anchor && !anchor.isConnected && anchor.dataset && anchor.dataset.action) {
    anchor = sameButton(anchor, [...document.querySelectorAll(`[data-action="${CSS.escape(anchor.dataset.action)}"]`)]);
  }
  if (!anchor || !anchor.isConnected) {
    toast([message, ...lines].join(" "), refusalToastAction(link, nav));
    return;
  }
  const card = document.createElement("div");
  card.className = "form-error action-error";
  card.setAttribute("role", "alert");
  const head = document.createElement("strong");
  head.textContent = message;
  card.append(head);
  if (lines.length) {
    const ul = document.createElement("ul");
    lines.forEach(l => { const li = document.createElement("li"); li.textContent = l; ul.append(li); });
    card.append(ul);
  }
  if (link) {
    const a = document.createElement("a");
    a.className = "btn small secondary action-error-link";
    a.href = link.href;
    Object.assign(a.dataset, refusalLinkData(link));
    a.textContent = link.label;
    card.append(a);
  }
  const host = anchor.closest(".action-item, .task-card, .main-actions, .more-actions, .form-inline, .form-row, .list-item") || anchor;
  host.insertAdjacentElement("afterend", card);
  card.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

// opts.fromHistory: Back/Forward already changed the address; opts.replace: don't add a history entry;
// opts.fresh: the trail starts again here (Back to a fixed parent, D1).
export function nav(view, jobId = null, detailId = null, opts = {}) {
  if (view === "team") setTeamData(null);  // fresh team list each time the page opens
  jobDetailFailed = null;   // a job or a list that didn't load is asked for again
  failedListsAgain();
  const moved = view !== currentView || jobId !== currentJobId || detailId !== currentDetailId;
  setLocation(view, jobId, detailId);
  if (opts.fresh) resetTrail(view, jobId, detailId);
  else stepTrail(view, jobId, detailId, opts.fromHistory ? "history" : opts.replace ? "replace" : "push");
  closeTyped();   // before the forms are emptied: what was typed is kept on the device
  closeForms();
  clearAllForms();
  setDrawerOpen(false);
  setQueueExpanded(false);
  if (!opts.fromHistory) {
    const url = pathFor(view, jobId, detailId);
    if (url !== location.pathname) history[opts.replace ? "replaceState" : "pushState"](null, "", url);
  }
  // A toast from the action that led here stays; an older one would cover the new page.
  if (Date.now() - lastToastAt > 1500) hideToast();
  render();
  if (moved) {
    window.scrollTo(0, 0);
    document.getElementById("main")?.focus({ preventScroll: true });
    // Retainage is the second half of the Closeout tab: open it there.
    if (view === "retainage") document.getElementById("closeout-retainage")?.scrollIntoView({ block: "start" });
  }
}

export function toggleForm(key) {
  formOpen[key] = !formOpen[key];
  if (!formOpen[key]) {   // Cancel drops what was typed
    clearForm(key);
    if (key === "progress") clearForm("sovprogress");   // the line-by-line form opens from the same button
  }
  render();
}

// Back (G3): to the page the person came from in the app, named as the menu names it, through
// the browser's own history; opened from a link or after a refresh, to the page's fixed parent
// (view, label, jobId). That one ("up") takes this page's place in history and starts the trail
// again there, so the parent's own Back goes to its parent, not back here in a loop (D1).
export function backButton(view, label, jobId = null) {
  const prev = previousPage();
  const name = prev && page.pageName(prev);
  if (name) return `<div class="top"><button class="back" data-action="back">← ${name}</button></div>`;
  return `<div class="top"><button class="back" data-action="up" data-view="${view}"${jobId ? ` data-id="${jobId}"` : ""}>← ${label}</button></div>`;
}

// Every field gets an accessible name: its <label> when there is one, else its placeholder.
let fieldSeq = 0;
function a11yPass(root) {
  root.querySelectorAll("label:not([for])").forEach(l => {
    if (l.querySelector("input, select, textarea")) return;
    const next = l.nextElementSibling;
    const field = next && next.matches("input, select, textarea") ? next
      : (l.parentElement && l.parentElement.matches(".form-grid > div, .field") ? l.parentElement.querySelector("input, select, textarea") : null);
    if (!field) return;
    if (!field.id) field.id = `fld-${++fieldSeq}`;
    l.htmlFor = field.id;
  });
  // A label's (i) help is its field's description, since the icon takes no Tab stop.
  root.querySelectorAll("label[for] .info").forEach(icon => {
    const f = document.getElementById(icon.closest("label").htmlFor);
    if (f && !f.hasAttribute("aria-description")) f.setAttribute("aria-description", icon.dataset.help);
  });
  root.querySelectorAll("input:not([type=hidden]):not([type=checkbox]), select, textarea").forEach(f => {
    if (f.getAttribute("aria-label") || (f.id && root.querySelector(`label[for="${CSS.escape(f.id)}"]`))) return;
    const name = f.getAttribute("placeholder") || f.closest(".money-row")?.querySelector(".label")?.textContent;
    if (name) f.setAttribute("aria-label", name.trim());
  });
}

// An empty list: its title and, when there is one, the button to fill it (G6: no sentence about
// the app). body is only for a not-found page's reason.
export function emptyState(title, body = "", action = "") {
  return `<div class="empty-state"><strong>${title}</strong>${body ? `<p>${body}</p>` : ""}${action}</div>`;
}

// What the signed-in person may do (S6): the permissions of their profile, from /api/auth/me.
// An older page without them (a session from before profiles) falls back to the role.
export function perms() {
  return { owner: !me || me.role === "owner", list: me && Array.isArray(me.perms) ? me.perms : undefined };
}

// Whether the signed-in person holds a permission (S6), for pages that hide what they can't do.
export function can(perm) {
  if (!me) return false;
  return Array.isArray(me.perms) ? me.perms.includes(perm) : me.role === "owner";
}

export function may(action) { return mayTake(action, perms()); }

// Payroll, time sheets, lien waivers and contracts (H2): the server marks those files sensitive in
// state.files and refuses them to anyone without "See payroll and sensitive documents", so for
// them the page shows the name without a link.
export function mayOpenFile(id) {
  if (can("sensitive_docs")) return true;
  const f = ((state && state.files) || []).find(x => x.id === id);
  return !(f && f.sensitive);
}
// The text of a record or an Inbox item the server left out for the same reason (its `hidden`).
export const HIDDEN_TEXT_WORDS = 'The text is hidden. Reading it needs the permission "See payroll and sensitive documents".';
export const LOCKED_FILE_WORDS = "Your permissions don't include See payroll and sensitive documents.";
export function lockedFile(text) {
  return `<span class="locked-file" title="${LOCKED_FILE_WORDS}">${text} <span class="sub">(private)</span></span>`;
}
// A link to a stored file, or its name only when this person may not open it. `cls` is a class
// for the link; `inner` defaults to the text.
export function fileLink(id, text, cls = "", inner = text) {
  return mayOpenFile(id) ? `<a${cls ? ` class="${cls}"` : ""} href="/api/files/${id}" target="_blank" rel="noopener">${inner}</a>` : lockedFile(text);
}

// Redraw one part of the page (a card, a list) in place, without redrawing the view around it.
export function patch(selector, html) {
  const el = document.querySelector(selector);
  if (!el) return null;
  el.innerHTML = html;
  finishHtml(el);
  return el;
}

// What every freshly drawn piece of the page gets: phone-friendly tables, (i) help, field names.
export function finishHtml(root) {
  labelTables(root);
  decorateHelp(root);
  a11yPass(root);
  keepFiles(root);
  askZipStates(root);
}

// Every form with an address asks, as soon as it is drawn, whether its ZIP fits its state: a
// saved company address, a job filled in from a contract or a page drawn again with what was
// typed (Nov 26 walkthrough: verify ZIP codes everywhere an address is entered). Typing asks
// too (forms.js watchForms).
function askZipStates(root) {
  const forms = [...root.querySelectorAll("[data-form-key]")];
  if (root.matches && root.matches("[data-form-key]")) forms.push(root);
  for (const form of forms) if (form.querySelector('[data-rule="zip"]')) askZipState(form);
}
export const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

// A folded section (data-more) stays as the person left it across re-renders.
export const moreDetails = {};
