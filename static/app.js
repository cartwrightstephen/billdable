// Duracash's browser app, loaded as an ES module (no bundler). It starts the page (boot), draws
// the shell (top bar, menu, tabs) and dispatches to the page's view, and routes every click on a
// [data-action] to ACTIONS. The views and their actions live in static/js/views/, one module per
// screen, merged in static/js/views/index.js; what they share is in static/js/app-core.js and
// static/js/state.js.
import { esc, unesc, escDeep, companyLine } from "./js/format.js";
import { waiverHint } from "./js/jobs.js";
import { DETAIL_PARENT, pathFor, routeFromPath } from "./js/routes.js";
import { readJson, setNetBanner, readTokenFromUrl } from "./js/net.js";
import { formDraft, watchForms } from "./js/forms.js";
import { pickPayApp } from "./js/payimport.js";
import { termText } from "./js/terms.js";
import { state, me, currentView, currentJobId, currentDetailId, setMe, clearSession, setAccount, setSignedOutNote, helperAdmin, setPending, drawerOpen, cameraAsk, setCameraAsk, setDrawerOpen, SessionEnded } from "./js/state.js";
import { nav, DEMO_COMPANY_ID, applyLocation, load, toast, hideHelpTip, jobDetails, missingJobs, jobDetailLoading, jobDetailFailed, loadJobDetail, emptyState, finishHtml, listPages, loadListPage, toggleForm, runAction, moreDetails, setPage, showAnchor, can } from "./js/app-core.js";
import { moneyStripHtml, loadFinancials } from "./js/views/financials.js";
import { views, actions as pageActions } from "./js/views/index.js";
import { metricsData, metricsPeriod, loadMetrics, setCalJobFilter, hasResults } from "./js/views/today.js";
import { syncNewJobCustomer, prefillApprover, prefillRetainage, hideSameCustomer } from "./js/views/jobs.js";
import { updateProgressPreview, prefillPaymentAmount } from "./js/views/job.js";
import { sovDraft, updateSovTotals, putPaste } from "./js/views/job-sov.js";
import { typedSoon } from "./js/typed.js";
import { showGoing } from "./js/saving.js";
import { qboStatus, loadQboStatus, paymentImport } from "./js/views/payments.js";
import { setOutboxJobFilter } from "./js/views/communications.js";
import { updateAcceptingImport } from "./js/views/promptpay.js";
import { loadReminders } from "./js/views/automations.js";
import { waiverTypeChanged } from "./js/views/closeout.js";
import { newInboxCount, loadImportSettings, guessPasteSource } from "./js/views/inbox.js";
import { loadHelperReview, loadAdminCompanies, companySwitch, setAuditJobFilter } from "./js/views/settings.js";
import { approverTick } from "./js/approvers.js";
import { handleTokenLink, tokenScreen, renderLanding, rememberSignIn, renderOutage, setDataNotice, setAuthMode, checkDemo, verifyBannerHtml, heldShareHtml } from "./js/views/auth.js";
import { setAiVisible, updateAiContext } from "./js/views/helper.js";
import { cancelConfirm, focusSignature, findBySignature } from "./js/dom.js";
import { daily } from "./js/views/daily.js";

// ---------- navigation: six destinations with tabs; every page has its own address ----------
// On a phone the menu shows five; Import/Export goes under More (styles.css). Round 1 (item 19)
// folded Automations into My account as Notifications, Results onto the Dashboard and Payments
// into a filter on Pay apps; their old addresses land there (routes.js PATH_ALIASES).
const SECTIONS = [
  { key: "today", label: "Dashboard", views: [["dashboard", "Overview"], ["calendar", "Calendar"]] },
  { key: "jobs", label: "Jobs", views: [["jobs", "Open jobs"], ["daily", "New job record"], ["history", "Job history"], ["playbook", "Client playbook"], ["compliance", "Compliance"]] },
  { key: "communications", label: "Communications", views: [["inbox", "Inbox"], ["outbox", "Outbox"]] },
  { key: "data", label: "Import/Export", more: true, views: [["import", "Import"], ["export", "Export"]] },
  { key: "money", label: "Money", views: [["payapps", "Pay apps"], ["cos", "Change orders"], ["collections", "Unpaid"], ["waivers", "Closeout"], ["financials", "Financials"]] },
  { key: "settings", label: "Settings", views: [["company", "Company"], ["team", "Team"], ["account", "My account"], ["billing", "Billing"], ["audit", "Activity log"]] },
];
// The Duracash team's own tab (HELPER_ADMIN_USER_IDS), shown only to them.
const ADMIN_TAB = ["helper-admin", "Helper answers"];

// One menu button, with its count: new Inbox items on Communications, emails that didn't go out on Dashboard.
function sectionButton(s, section, counts) {
  const on = s.key === section.key;
  const badge = (n, label) => n ? ` <span class="count" aria-label="${label}">${n}</span>` : "";
  return `<button class="${on ? "active" : ""}${s.more ? " nav-more-item" : ""}" data-action="section" data-section="${s.key}" ${on ? 'aria-current="page"' : ""}>${s.label}${s.key === "communications" ? badge(counts.inbox, `${counts.inbox} new`) : ""}${s.key === "today" ? badge(counts.failed, `${counts.failed} email${counts.failed === 1 ? "" : "s"} didn't go out`) : ""}</button>`;
}

function sectionOf(view) {
  const v = DETAIL_PARENT[view] || view;
  if (v === ADMIN_TAB[0]) return SECTIONS.find(s => s.key === "settings");
  return SECTIONS.find(s => s.views.some(([k]) => k === v)) || SECTIONS[0];
}
function tabLabel(view) {
  for (const s of SECTIONS) for (const [k, label] of s.views) if (k === view) return termText(label);
  return view === ADMIN_TAB[0] ? ADMIN_TAB[1] : "";
}
// What the menu calls a page, for the Back button (G3): the job's name, a pay app's number, a
// change order's, else the page's tab ("Dashboard" for the Overview).
function pageName(e) {
  if (!state || !e) return "";
  const j = e.jobId && state.jobs.find(x => x.id === e.jobId);
  if (e.view === "job") return j ? j.name : "Job";
  if (e.view === "payapp-new") return termText("Progress pay app");
  if (e.view === "payapp-detail") { const i = j && j.invoices.find(x => x.id === e.detailId); return i ? i.number : termText("Pay app"); }
  if (e.view === "packet-detail") return e.detailId === "closeout" ? "Closeout documents" : "Supporting documents";
  if (e.view === "co-detail") { const co = j && j.change_orders.find(x => x.id === e.detailId); return co ? `CO ${co.number}` : "Change order"; }
  if (e.view === "waiver-detail") return j ? `Closeout: ${j.name}` : "Closeout";   // as its heading and tab title
  if (e.view === "dashboard") return "Dashboard";
  return tabLabel(e.view) || sectionOf(e.view).label;
}

// The tab's title: the page's own name, not its section's (D9). Pages without a tab of their own
// take their heading, or the tab they are drawn on (Supporting documents on Pay apps, Retainage on Closeout).
const OWN_TITLE = { password: "Change password", "delete-company": "Delete the company" };
function pageTitle() {
  if (!state) return "Duracash";
  if (currentView === "helper-admin" && !helperAdmin) return "Page not found · Duracash";
  const j = currentJobId && state.jobs.find(x => x.id === currentJobId);
  const parent = DETAIL_PARENT[currentView];
  // Edit on a saved job record opens the same page under its own heading (Nov 27 hunt: the tab read New job record).
  if (currentView === "daily" && daily.editing) return "Edit job record · Duracash";
  const name = currentView === "job" && j ? unesc(j.name) : parent && j ? `${tabLabel(parent)}: ${unesc(j.name)}`
    : OWN_TITLE[currentView] || tabLabel(currentView) || (parent && tabLabel(parent)) || sectionOf(currentView).label;
  return `${name} · Duracash`;
}

async function boot(checkLink = true) {
  listenForActions();
  let linkMessage = null;
  if (checkLink) {
    const t = readTokenFromUrl();
    if (t) {
      linkMessage = await handleTokenLink(t);
      if (tokenScreen) return;   // reset or invite form is showing
    }
  }
  let res;
  try {
    res = await fetch("/api/auth/me");
  } catch (_) {
    setNetBanner(true);
    renderLanding();
    return;
  }
  if (res.ok) {
    const data = await readJson(res);
    const user = escDeep(data.user);
    // Someone else is signed in now (a link opened in this tab): nothing of the last one stays.
    if (me && user && (me.id !== user.id || me.company_id !== user.company_id)) clearSession();
    setMe(user);
    setAccount({
      helperAdmin: data.helper_admin === true,
      mailReady: data.mail_ready === true,
      readOnly: typeof data.read_only === "string" ? esc(data.read_only) : "",
      billingInfo: escDeep(data.billing || null),
      heldShare: Number(data.held_share) || 0,
      idleMinutes: Number(data.idle_minutes) || 60,
      codesByEmail: data.codes_by_email === true,
      readsPhotos: data.reads_photos === true,
    });
    // A visit to the sample company doesn't count as having an account on this device.
    if (data.user && data.user.company_id !== DEMO_COMPANY_ID) rememberSignIn();
    applyLocation();
    await load();
  } else if (res.status === 503) {
    // The company's data is missing on the server (R6-06): say so; never show sign-in as if signed out.
    renderOutage((await readJson(res)).error || "Your company's data isn't available right now.");
    return;
  } else {
    const out = await readJson(res);
    setDataNotice(out.data_notice === true);
    if (out.idle) setSignedOutNote(String(out.message || ""));
    if (location.pathname !== "/" && routeFromPath(location.pathname)) { setPending(location.pathname, location.search); setAuthMode("login"); }
    renderLanding();
    checkDemo();
  }
  setAiVisible(!!me);
  if (linkMessage) toast(linkMessage);
}

// The shell (top bar, menu, tabs) as last drawn. render() redraws only #view while the shell
// would come out the same, so a save or a filter doesn't rebuild the menu or move the focus.
let shellHtml = "";

// Folds (<details>) tapped and not yet told of: the browser fires "toggle" a moment after the tap. A redraw in between
// would draw the card shut again under the person, so it tells the listeners that keep it open first.
const tappedFolds = new Set();
function tellFolds() {
  for (const fold of [...tappedFolds]) { tappedFolds.delete(fold); if (fold.isConnected) fold.dispatchEvent(new Event("toggle")); }
}

function render() {
  if (!state) return;
  tellFolds();
  hideHelpTip();
  const cj = currentJobId && state.jobs.find(j => j.id === currentJobId);
  if (currentJobId && (!cj || cj.summary) && !jobDetails[currentJobId] && !missingJobs.has(currentJobId) && jobDetailFailed !== currentJobId && jobDetailLoading !== currentJobId) loadJobDetail(currentJobId);
  const app = document.getElementById("app");
  const company = state.company;
  const section = sectionOf(currentView);
  const tabView = DETAIL_PARENT[currentView] || currentView;
  const inboxCount = newInboxCount();
  const failedEmails = state.pending_email_failures || 0;
  // Helper answers is for the Duracash team. Billing shows everyone the trial and the
  // subscription; only an owner changes it (R6-10).
  // Financials is for those who may see the company's figures (an owner, or a profile given it).
  const tabs = (section.key === "settings" && helperAdmin ? [...section.views, ADMIN_TAB] : section.views).filter(([v]) => v !== "financials" || can("financials"));
  const shell = `
    <a class="skip-link" href="#main">Skip to content</a>
    <div class="shell ${drawerOpen ? "drawer-open" : ""}">
      <header class="topbar">
        <button class="menu-btn" id="menu-btn" data-action="menu" aria-label="Menu" aria-controls="rail" aria-expanded="${drawerOpen}">☰</button>
        <div class="brand">Duracash</div>
        <span class="topbar-section">${section.label}</span>
      </header>
      <aside class="rail" id="rail">
        <div class="brand">Duracash</div>
        <div class="company"><strong>${company.name}</strong>${companyLine(company) ? `<br>${companyLine(company)}` : ""}</div>
        <nav class="nav" aria-label="Main">
          ${SECTIONS.map(s => sectionButton(s, section, { inbox: inboxCount, failed: failedEmails })).join("")}
          <details class="nav-more"${section.more ? " open" : ""}><summary>More</summary>
            ${SECTIONS.filter(s => s.more).map(s => sectionButton(s, section, {})).join("")}
          </details>
        </nav>
        <div class="user-meta">
          ${me ? me.name : ""}<br>${me ? me.email : ""}
          <button class="reset-btn" id="logout" data-action="logout">Log out</button>
        </div>
      </aside>
      <div class="scrim" id="scrim" data-action="scrim" aria-hidden="true"></div>
      <main class="main" id="main" tabindex="-1">
        <div id="money-strip"></div>
        ${tabs.length > 1 ? `<nav class="tabs" aria-label="${section.label}">${tabs.map(([v, label]) => `<button class="tab ${v === tabView ? "active" : ""}" data-action="tab" data-tab="${v}" ${v === tabView ? 'aria-current="page"' : ""}>${termText(label)}</button>`).join("")}</nav>` : ""}
        <div id="view"></div>
      </main>
    </div>
  `;
  // A redraw while someone is in a box (a background load finishing, say) puts them back in it,
  // with the cursor where it was, instead of dropping the focus on the page.
  const was = document.activeElement;
  const keep = was && was.id && app.contains(was) ? { id: was.id, start: was.selectionStart, end: was.selectionEnd } : null;
  // A button without an id (a filter, Remove, a row's action) is found again by what it does, so
  // a keyboard user stays on it, or on the one that took its place, instead of the page's top.
  const keepSig = !keep && was && app.contains(was) ? focusSignature(was) : null;
  const whole = shell !== shellHtml || !document.getElementById("view");
  // Worked out before the shell is replaced: a view that reads its own boxes, to keep a pick or a tick
  // not saved yet, still finds them on the page.
  const viewHtml = withBanners(verifyBannerHtml() + heldShareHtml(), views[currentView] ? views[currentView]() : emptyState("Page not found", "There is nothing at this address.", `<button class="btn" data-action="nav" data-view="dashboard">Go to Dashboard</button>`));
  if (whole) {
    const tabsLeft = document.querySelector(".tabs")?.scrollLeft || 0;
    app.innerHTML = shell;
    shellHtml = shell;
    const tabRow = document.querySelector(".tabs");
    tabRow?.addEventListener("scroll", fadeTabs, { passive: true });
    showActiveTab(tabRow, tabsLeft);
  }
  syncDrawer();
  const strip = document.getElementById("money-strip");
  const stripHtml = moneyStripHtml();
  if (strip && strip.innerHTML !== stripHtml) strip.innerHTML = stripHtml;
  const view = document.getElementById("view");
  view.innerHTML = viewHtml;
  if (keep && !document.activeElement?.id) {
    const again = document.getElementById(keep.id);
    if (again && again !== document.activeElement) {
      again.focus({ preventScroll: true });
      try { if (typeof keep.start === "number") again.setSelectionRange(keep.start, keep.end); } catch (_) { /* not a text box */ }
    }
  } else if (keepSig && (!document.activeElement || document.activeElement === document.body)) {
    findBySignature(app, keepSig)?.focus({ preventScroll: true });
  }
  document.title = pageTitle();
  fadeTabs();
  finishHtml(whole ? app : view);
  if (cameraAsk && currentView === "inbox") {
    setCameraAsk(false);
    document.querySelector('.dropzone [data-capture="1"]')?.focus();
  }
  if (["inbox", "calendar", "outbox"].includes(currentView)) loadImportSettings();
  loadReminders();
  if (currentView === "dashboard" && hasResults(state) && can("financials") && (!metricsData || metricsData.period !== metricsPeriod)) loadMetrics();
  if (currentView === "company" && !qboStatus) loadQboStatus();
  if (currentView === "financials" && can("financials")) loadFinancials();
  if (sovDraft) { updateSovTotals(); putPaste(); }
  showGoing();   // a form still being saved can't be typed in
  typedSoon();   // words filled in, a row added: kept on the device as typing is
  if (currentView === "helper-admin" && helperAdmin) { loadHelperReview(); loadAdminCompanies(); }
  updateAiContext();
  showAnchor();
}

// The account's notes (email not confirmed, read-only, a share waiting) go just under the page's
// heading, so the page still opens with its own name (round 1, item 9).
function withBanners(banners, html) {
  const at = banners ? html.indexOf("</h1>") : -1;
  return at < 0 ? banners + html : html.slice(0, at + 5) + banners + html.slice(at + 5);
}

// On a phone the menu is a drawer: closed, nothing in it takes a Tab stop (round 1, item 11).
const phoneLayout = window.matchMedia("(max-width: 800px)");
function syncDrawer() {
  const rail = document.getElementById("rail");
  if (rail) rail.inert = !drawerOpen && phoneLayout.matches;
}
phoneLayout.addEventListener?.("change", syncDrawer);

// A new tab row starts where the last one was, and moves only if the active tab is out of view,
// so a redraw on the same tab doesn't jump.
function showActiveTab(row, left) {
  const tab = row?.querySelector(".tab.active");
  if (!tab) return;
  row.scrollLeft = left;
  const r = row.getBoundingClientRect(), t = tab.getBoundingClientRect();
  if (t.left < r.left || t.right > r.right - 48) row.scrollLeft += t.left - r.left - (r.width - t.width) / 2;
}

// The tab row scrolls sideways on a phone: it fades at the right edge until its last tab is in
// view, so more tabs are seen to be there (R6-03).
function fadeTabs() {
  const t = document.querySelector(".tabs");
  if (t) t.classList.toggle("more-right", t.scrollWidth - t.scrollLeft - t.clientWidth > 2);
}
window.addEventListener("resize", fadeTabs);

// What each data-action does: ACTIONS[name](el, el.dataset.id, event). One click listener on
// #app (listenForActions, set once in boot) finds the nearest [data-action] and runs its entry,
// so a redraw never wires buttons again. The shell's own are here; each page module in js/views/
// brings its own entries.
const DEV = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
const ACTIONS = {
  // the shell: menu, sections, tabs
  "section": (el) => nav(SECTIONS.find(s => s.key === el.dataset.section).views[0][0]),
  "tab": (el) => nav(el.dataset.tab),
  "menu": () => { setDrawerOpen(!drawerOpen); render(); if (drawerOpen) document.querySelector(".nav button")?.focus(); },
  "scrim": () => { setDrawerOpen(false); render(); },
  "nav": (el) => { nav(el.dataset.view, el.dataset.id || null, el.dataset.detail || null); },
  // The Back button when the page before is known (G3): the browser goes back, and popstate draws it.
  "back": () => history.back(),
  // The Back button opened from a link or a refresh: the page's fixed parent, in this page's place (D1).
  "up": (el) => { nav(el.dataset.view, el.dataset.id || null, null, { replace: true, fresh: true }); },
  "list-more": (el) => { const k = el.dataset.kind, pg = listPages[k]; if (pg && !pg.loading) loadListPage(k, pg.job, pg.entries.length, 50); },
  "list-retry": (el) => { const k = el.dataset.kind, pg = listPages[k]; if (pg && !pg.loading) { loadListPage(k, pg.job, 0, 50); render(); } },
  "copy": async (el) => {
    const text = document.getElementById(el.dataset.target)?.textContent || "";
    try { await navigator.clipboard.writeText(text); toast("Copied"); }
    catch (_) { toast("Copy blocked by the browser. Select the text and copy it."); }
  },
  "toggle-form": (el) => toggleForm(el.dataset.form),
  // Two choices as two buttons (forms.js field({buttons})): the hidden input takes the value, as a select would.
  "seg-pick": (el) => {
    const input = document.getElementById(el.dataset.for);
    if (!input) return;
    input.value = el.dataset.value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    el.parentElement.querySelectorAll('[data-action="seg-pick"]').forEach(b => { b.classList.toggle("secondary", b !== el); b.setAttribute("aria-pressed", String(b === el)); });
  },
  // each page's own, from its module in js/views/ (merged in views/index.js)
  ...pageActions,
};

let listening = false;

function listenForActions() {
  if (listening) return;
  listening = true;
  const app = document.getElementById("app");
  app.addEventListener("click", (e) => {
    const el = e.target.closest("[data-action]");
    if (!el || !app.contains(el)) return;
    // Ctrl-, Cmd- or Shift-click on a link opens its page in a new tab, as links do.
    if (el.tagName === "A" && (e.metaKey || e.ctrlKey || e.shiftKey)) return;
    e.preventDefault();
    const run = ACTIONS[el.dataset.action];
    if (!run) { if (DEV) console.warn(`No action named "${el.dataset.action}".`); return; }
    runAction(run, el, e);
  });
  app.addEventListener("input", (e) => {
    if (e.target.closest && e.target.closest('[data-form-key="progress"]')) updateProgressPreview();
    if (e.target.id === "nj-customer" || e.target.id === "nj-client") syncNewJobCustomer();
    if (e.target.id === "ap-name") hideSameCustomer("addpayer");
    if (e.target.id === "paste-text") guessPasteSource();
    if (e.target.id === "nj-retainage") (formDraft.newjob ||= {}).retainage_touched = true;
  });
  app.addEventListener("focusout", (e) => { if (e.target.id === "nj-customer") prefillApprover(); });
  app.addEventListener("change", (e) => {
    if (e.target.id === "paste-source") { e.target.dataset.touched = "1"; const hint = document.getElementById("paste-hint"); if (hint) hint.textContent = ""; }
    if (e.target.id === "nj-client-type" || e.target.id === "nj-customer" || e.target.id === "nj-client") prefillRetainage();
    if (e.target.id === "match-inv") prefillPaymentAmount(e.target.value);
    // The line under the waiver type follows the type picked (R6-10).
    if (e.target.id && e.target.id.startsWith("waiver-kind-")) {
      const hint = app.querySelector(`[data-waiver-hint="${e.target.id.slice("waiver-kind-".length)}"]`);
      if (hint) hint.textContent = waiverHint(e.target.value, hint.dataset.state || "");
      waiverTypeChanged(e.target.id.slice("waiver-kind-".length), e.target.value);
    }
    if (e.target.dataset && e.target.dataset.companySwitch) companySwitch(e.target);
    if (e.target.dataset && e.target.dataset.approver) approverTick(e.target);
    // The Payments import: a pay app picked for a row ticks it; a tick is remembered across redraws (R5-03).
    if (e.target.dataset && e.target.dataset.qboPick !== undefined && paymentImport) {
      const n = +e.target.dataset.qboPick;
      paymentImport.rows[n] = pickPayApp(paymentImport.rows[n], e.target.value);
      render();
    }
    if (e.target.dataset && e.target.dataset.qboRow !== undefined && paymentImport && paymentImport.rows[+e.target.dataset.qboRow]) {
      paymentImport.rows[+e.target.dataset.qboRow].ticked = e.target.checked;
      updateAcceptingImport(paymentImport.rows);   // in place: a redraw would lose the focus on the box
    }
  });
  // A details' toggle doesn't bubble; catch it on the way down.
  app.addEventListener("click", (e) => { const fold = e.target.closest && e.target.closest("summary")?.parentElement; if (fold && fold.tagName === "DETAILS") tappedFolds.add(fold); }, true);
  app.addEventListener("toggle", (e) => { tappedFolds.delete(e.target); }, true);
  app.addEventListener("toggle", (e) => { if (e.target.dataset && e.target.dataset.more) moreDetails[e.target.dataset.more] = e.target.open; }, true);
  // Filter dropdowns listen for "change" only. A click handler that re-renders
  // destroys the open dropdown, which is why mouse selection used to fail.
  app.addEventListener("change", (e) => {
    const s = e.target.closest("select[data-filter-for]");
    if (!s) return;
    if (s.dataset.filterFor === "outbox") setOutboxJobFilter(s.value);
    else if (s.dataset.filterFor === "audit") setAuditJobFilter(s.value);
    else if (s.dataset.filterFor === "calendar") setCalJobFilter(s.value);
    render();
  });
}
document.addEventListener("scroll", hideHelpTip, true);

// A reset, verify or invite link opened in a tab that already has Duracash loaded only changes
// the part after "#", which doesn't reload the page; handle it here too.
window.addEventListener("hashchange", async () => {
  const t = readTokenFromUrl();
  if (!t) return;
  const message = await handleTokenLink(t);
  if (tokenScreen) return;
  await boot(false);
  if (message) toast(message);
});

// Back and Forward move between pages; the address is the source of truth.
window.addEventListener("popstate", () => {
  if (!state || tokenScreen) return;
  // Back with a question open closes it, as Cancel does, and stays on its page.
  if (cancelConfirm()) { history.pushState(null, "", pathFor(currentView, currentJobId, currentDetailId)); return; }
  const r = routeFromPath(location.pathname);
  if (r) nav(r.view, r.jobId || null, r.detailId || null, { fromHistory: true });
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && drawerOpen) { setDrawerOpen(false); render(); document.getElementById("menu-btn")?.focus(); }
  // An open (i) explanation closes with Escape, back on its (i).
  if (e.key === "Escape") document.querySelectorAll(".info-pop[open]").forEach(d => { d.open = false; d.querySelector("summary")?.focus(); });
});
// ... and with a tap anywhere outside it, as a popover does.
document.addEventListener("click", (e) => {
  document.querySelectorAll(".info-pop[open]").forEach(d => { if (!d.contains(e.target)) d.open = false; });
});

// Installable on a phone (manifest + a service worker that caches nothing), so photos and
// PDFs can be shared straight to Duracash from the share menu.
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});

// The views reach render, the landing page and boot through app-core.js.
setPage({ render, renderLanding, boot, pageName });
// A change made outside a button (a list picked in a row) that was still on its way when the session ended: runAction's rule.
window.addEventListener("unhandledrejection", (e) => { if (e.reason instanceof SessionEnded) e.preventDefault(); });
window.nav = nav;
watchForms(document);
boot();
