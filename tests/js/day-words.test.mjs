// Tell us about the day (static/js/daywords.js): a draft goes into the form's own boxes with the
// words it came from, what a person typed is asked about first, and the words are kept.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { installFakeDom } from "./fakedom.mjs";

installFakeDom();
globalThis.requestAnimationFrame ||= (fn) => fn();
const forms = await import("../../static/js/forms.js");
const page = await import("../../static/js/daywords.js");
const { daily, dropRow } = await import("../../static/js/views/daily.js");
const { saidHtml } = await import("../../static/js/views/job-record.js");

const users = [{ id: "u2", name: "Stephen Cartwright" }];
const sure = (from, more = {}) => ({ from, confidence: "sure", ...more });
const draft = (over = {}) => ({ said: "", day: null, weather: null, weather_note: null, photos: null, notes: sure("set two toilets", { value: "set two toilets" }),
  crew: [sure("Stephen 8", { name: "Stephen Cartwright", member_id: "u2", hours: "8" }), { name: "Jose", member_id: "", hours: "4", from: "jose 4", confidence: "check", why: "Not on your team" }],
  quantities: [sure("two toilets", { line_id: "wc", qty: "2", to_date: false })], materials: [], deliveries: [sure("got the vanity", { supplier: "", number: "", what: "the vanity" })],
  co_work: [], conversations: [], inspections: [], punch: [], jobs: [], other_job: false, ...over });

beforeEach(() => {
  forms.clearForm("daily");
  Object.assign(daily, { checked: new Set(), open: new Set(), rows: { co: 1, crew: 1 }, files: {}, uploaded: [], words: page.blankWords() });
});

test("a draft fills the form's boxes, and each says the words it came from", async () => {
  const done = await page.applyWords(draft(), { users });
  const d = forms.formDraft.daily;
  assert.deepEqual([d.ts_pick_0, d.ts_hours_0, d.ts_name_1, d.ts_hours_1], ["u2", "8", "Jose", "4"]);
  assert.deepEqual([d.qty_wc, d.notes, d.delivery_what_0], ["2", "set two toilets", "the vanity"]);
  assert.ok(daily.open.has("delivery"));
  assert.deepEqual(done, { filled: 5, check: 1 });
  assert.match(forms.markHtml("daily", "ts_name_1", "x"), /Check.*from: “jose 4” · Not on your team/);
  assert.equal(forms.markClass("daily", "ts_name_1"), " from-check");
  assert.equal(forms.markClass("daily", "qty_wc"), "");
});

test("what a person typed is asked about once: kept, replaced, or nothing changes at all", async () => {
  for (const [answer, notes, hours] of [["alt", "Mine", "6"], [true, "set two toilets", "8"], [false, "Mine", "6"]]) {
    forms.clearForm("daily");
    forms.formDraft.daily = { notes: "Mine", ts_pick_0: "u2", ts_hours_0: "6" };
    daily.rows.crew = 1;
    let asked = 0;
    const done = await page.applyWords(draft(), { users, ask: async (labels) => { asked++; assert.deepEqual(labels, ["Diary", "Stephen Cartwright's hours"]); return answer; } });
    const d = forms.formDraft.daily;
    assert.equal(asked, 1);
    assert.deepEqual([d.notes, d.ts_hours_0], [notes, hours]);
    assert.equal(d.qty_wc, answer === false ? undefined : "2");
    assert.equal(done === null, answer === false);
  }
});

test("the words read again take the place of the first ones; other words add to them", async () => {
  await page.applyWords(draft(), { users });
  await page.applyWords(draft({ crew: [sure("Stephen 7", { name: "Stephen Cartwright", member_id: "u2", hours: "7" })], deliveries: [] }), { users, again: true });
  let d = forms.formDraft.daily;
  assert.deepEqual([d.ts_hours_0, d.ts_name_1, d.delivery_what_0, daily.rows.crew], ["7", undefined, undefined, 1]);
  await page.applyWords(draft({ crew: [], deliveries: [], notes: sure("hung a door", { value: "hung a door" }), quantities: [sure("a toilet", { line_id: "wc", qty: "1", to_date: false })] }), { users });
  d = forms.formDraft.daily;
  assert.equal(d.notes, "set two toilets. hung a door");
  assert.equal(d.qty_wc, "3");
  assert.equal(d.ts_hours_0, "7");
});

test("sameWords: a correction or a longer telling, not a new one", () => {
  assert.ok(page.sameWords("set two toilets today", "set three toilets today"));
  assert.ok(page.sameWords("Ben 8 hours", "Ben 8 hours and it rained"));
  assert.ok(!page.sameWords("Ben 8 hours", "the owner called about the tile"));
});

test("a row taken off takes its mark along, and the next one's moves up", async () => {
  await page.applyWords(draft(), { users });
  dropRow("crew", 0);
  assert.equal(forms.formDraft.daily.ts_name_0, "Jose");
  assert.equal(forms.formMarks.daily.ts_name_0.from, "jose 4");
  assert.equal(forms.formMarks.daily.ts_name_1, undefined);
});

test("a figure that fits several lines waits for one, and the words kept are those read", async () => {
  await page.applyWords(draft({ quantities: [{ line_id: "", qty: "", said: "2", from: "2 sinks", confidence: "check", why: "More than one line fits",
    candidates: [{ line_id: "k", label: "Kitchen <sink>", qty: "2" }, { line_id: "b", label: "Bath sinks", qty: "2" }] }] }), { users });
  assert.equal(daily.words.picks.length, 1);
  assert.match(page.wordsPicksHtml(), /Kitchen &lt;sink&gt;/);
  await page.pickLine(0, "b");
  assert.equal(forms.formDraft.daily.qty_b, "2");
  assert.equal(daily.words.picks.length, 0);
  daily.words.said = ["2 sinks and a door"];
  assert.equal(await page.saidToSave({ said: "2 sinks and a door" }), "2 sinks and a door");
  assert.equal(await page.saidToSave({ said: "Owner called" }), "2 sinks and a door\n\nOwner called");
  daily.words.said = [];
  assert.equal(await page.saidToSave({ said: "never read", notes: "" }, "stop"), true, "words nobody read hold the save");
  assert.equal(saidHtml({}), "");
  assert.match(saidHtml({ said: "2 sinks" }), /What was said.*2 sinks/);
});

const TOILETS = (over = {}) => draft({ crew: [], deliveries: [], ...over });

test("other people's hours and other work are not the first words corrected", () => {
  assert.ok(!page.sameWords("Ben 8 hours set 2 toilets", "Jack 8 hours set 2 tubs"));
  assert.ok(page.sameWords("Ben 8 hours", "Ben 7 hours"));
  assert.ok(page.sameWords("Ben 8 hours set 2 toilets", "Ben 6 hours set 3 toilets and rained"));
});

test("what the person typed is theirs, though the words say the same: reading other words leaves it", async () => {
  forms.formDraft.daily = { weather: "Rain", ts_pick_0: "u2", ts_hours_0: "8" };
  await page.applyWords(draft({ weather: sure("rained", { value: "Rain" }), deliveries: [] }), { users });
  await page.applyWords(TOILETS(), { users, again: true });
  const d = forms.formDraft.daily;
  assert.deepEqual([d.weather, d.ts_pick_0, d.ts_hours_0], ["Rain", "u2", "8"]);
});

test("said in other words after the first: hours add up and a day or a % changed says so, all to check", async () => {
  const more = { day: sure("yesterday", { value: "2026-01-05" }), quantities: [sure("tile 40%", { line_id: "tile", qty: "40", to_date: true })] };
  await page.applyWords(draft({ ...more, deliveries: [] }), { users });
  await page.applyWords(TOILETS({ day: sure("Monday", { value: "2026-01-04" }), quantities: [sure("tile 60%", { line_id: "tile", qty: "60", to_date: true })],
    crew: [sure("Stephen 2 hours", { name: "Stephen Cartwright", member_id: "u2", hours: "2" })] }), { users });
  const d = forms.formDraft.daily, m = forms.formMarks.daily;
  assert.deepEqual([d.ts_hours_0, d.qty_tile, d.date], ["10", "60", "2026-01-04"]);
  for (const name of ["ts_pick_0", "ts_hours_0", "qty_tile", "date"]) assert.equal(m[name].check, true, name);
  assert.match(m.qty_tile.why, /40 was said before/);
});

test("a row the person corrected isn't made again by the same words", async () => {
  await page.applyWords(draft(), { users });
  forms.formDraft.daily.delivery_what_0 = "the vanity, white";
  await page.applyWords(draft(), { users, again: true });
  assert.deepEqual([forms.formDraft.daily.delivery_what_0, forms.formDraft.daily.delivery_what_1], ["the vanity, white", undefined]);
});

test("a doubt about a team member's hours marks the hours box", async () => {
  await page.applyWords(draft({ crew: [{ name: "Stephen Cartwright", member_id: "u2", hours: "8", from: "Stephen 8", confidence: "check", why: "\"but\" was said after it" }] }), { users });
  assert.equal(forms.markClass("daily", "ts_hours_0"), " from-check");
});

test("the form left and emptied keeps no marks, and the words before aren't kept with the next record", async () => {
  await page.applyWords(draft(), { users });
  forms.clearAllForms();
  assert.equal(forms.markHtml("daily", "notes", "x"), "");
  assert.deepEqual([forms.formMarks.daily, forms.formDraft.daily], [undefined, undefined]);
});
