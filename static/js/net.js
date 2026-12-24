// Talking to the server: JSON replies, the offline banner, and links that carry a token.
import { sendOf, fileKey, askNumber, answers, stillGoing, STILL } from "./sends.js";
import { session, sameSession, SessionEnded } from "./state.js";

// The answer never came: it may have saved all the same. Saving again is safe (sends.js).
export const UNSURE = "Couldn't confirm that it saved. Check your connection, then save again. It won't be recorded twice.";
// The same save under the same id: it was in already.
export const ALREADY = "This was already saved. It wasn't recorded twice.";
// No answer from Duracash itself: a gateway's error page while the server was busy or restarting.
export const noAnswer = (res, data) => res.status >= 502 && !data.error;

export function setNetBanner(on) {
  let el = document.getElementById("net-banner");
  if (!el && on) {
    el = document.createElement("div");
    el.id = "net-banner";
    el.className = "net-banner";
    el.textContent = "Can't reach Duracash. Your last change may not be saved. Check your connection and try again.";
    document.body.prepend(el);
  }
  if (el) el.style.display = on ? "block" : "none";
}

// The day it is here (Nov 27): the To Do rows and the job dates the server answers with follow
// this person's day, not UTC's, which a US evening is already past.
export function dayHeader() {
  const d = new Date();
  return { "X-Duracash-Today": `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}` };
}

export async function readJson(res) {
  try { return await res.json(); } catch (_) { return {}; }
}

export function readTokenFromUrl() {
  const m = /^#(reset|verify|invite)=([A-Za-z0-9_-]{20,200})$/.exec(location.hash || "");
  if (!m) return null;
  history.replaceState(null, "", location.pathname);  // keep the token out of the address bar and history
  return { kind: m[1], token: m[2] };
}

// What is asked for in the middle of an action (what the final pay app would bill): {ok, status, data}, status 0 with no
// answer. Signed out meanwhile, the action ends there (state.js SessionEnded), here and in the two below.
export async function getJson(path) {
  const at = session;
  let res = null, data = {};
  try { res = await fetch(path, { headers: dayHeader() }); data = await readJson(res); } catch (_) { /* no answer */ }
  sameSession(at);
  return { ok: !!res && res.ok, status: res ? res.status : 0, data };
}

// opts.form: the form it comes from (sends.js): saved again after no answer, it is recorded once.
export async function postJson(path, body, { form = "" } = {}) {
  const json = JSON.stringify(body || {}), at = session;
  // Signing in, passwords and codes: nothing of them is kept, not even to tell a repeat by.
  const words = JSON.stringify({ ...body, password: undefined }), secret = path.startsWith("/api/auth/") || path.startsWith("/api/account/");
  if (!secret && stillGoing(path, words)) return { ok: false, status: 0, data: { error: STILL } };
  const send = secret ? null : sendOf(path, { form, what: form ? "" : words, body: words });
  const number = askNumber();
  try {
    const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", ...dayHeader(), ...(send ? send.headers : {}) }, body: json });
    const data = answers(await readJson(res), number);
    if (send && res.ok) send.saved();
    else if (send && data.first_saved) send.first();
    else if (send && res.status < 500 && !data.still_saving) send.known(res.status === 409);
    sameSession(at);
    return { ok: res.ok, status: res.status, data, res };
  } catch (err) {
    if (err instanceof SessionEnded) throw err;
    sameSession(at);
    setNetBanner(true);
    return { ok: false, status: 0, data: { error: "Can't reach Duracash." } };
  } finally { if (send) send.over(); }
}

// Runs fn on each item with at most `limit` running at once (R6-04: a phone's five photos go up
// two or three at a time, not one by one). onDone(done, total) is told after each one finishes.
// Resolves with fn's results in the items' order.
export async function inBatches(items, limit, fn, onDone = () => {}) {
  const out = new Array(items.length);
  let next = 0, done = 0;
  async function worker() {
    while (next < items.length) {
      const i = next++;
      out[i] = await fn(items[i], i);
      onDone(++done, items.length);
    }
  }
  await Promise.all(Array.from({ length: Math.max(1, Math.min(limit, items.length)) }, worker));
  return out;
}

// A file (or text, sent as a .txt) as the raw body, its name in X-Filename, as the job record's
// uploads and the contract reader take it. {ok, status, data}, like postJson; unsure: no answer came,
// so it may be there. opts.form as postJson; opts.mark as sendOf; opts.signal stops it. A caller that has
// a mark or a signal looks for itself whether the session ended.
export async function sendFile(path, body, name, type = "", { form = "", mark = null, signal } = {}) {
  const send = typeof body === "string" ? null : sendOf(path, { form, mark, what: fileKey(body) }), at = mark || signal ? null : session;
  const number = askNumber();
  try {
    const res = await fetch(path, {
      method: "POST", signal,
      headers: { "Content-Type": type || (body && body.type) || "application/octet-stream", "X-Filename": encodeURIComponent(name || "file"), ...dayHeader(), ...(send ? send.headers : {}) },
      body,
    });
    const data = answers(await readJson(res), number);
    // A file added to the Inbox or a job takes no other's place: one whose answer was lost, added again after it, is still that one.
    if (send && res.ok && !path.startsWith("/api/import/file")) send.saved();
    else if (send && (res.ok || data.first_saved)) send.done();
    else if (send && res.status < 500 && !data.still_saving) send.known(res.status === 409);
    if (at !== null) sameSession(at);
    setNetBanner(false);
    return { ok: res.ok, status: res.status, data, res, unsure: noAnswer(res, data) };
  } catch (err) {
    if (err instanceof SessionEnded) throw err;
    if (at !== null) sameSession(at);
    if (!(signal && signal.aborted)) setNetBanner(true);
    return { ok: false, status: 0, data: { error: "Can't reach Duracash." }, unsure: true };
  } finally { if (send) send.over(); }
}
