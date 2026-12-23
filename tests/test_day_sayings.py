"""Tell us about the day, against how foremen really talk (tests/day_sayings.py): a figure may be
missing, or filled in and marked Check, but never wrong and unmarked. `python3 tests/test_day_sayings.py report`
prints what comes back wrong and unmarked, set by set."""

import json
import random
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import day_sayings
from domain import page_words
from domain.record_words import read_day

SETS = [name for name in ("SAYINGS", "MORE", "THIRD", "FOURTH", "LAST", "SIXTH") if hasattr(day_sayings, name)]


def figures(saying):
    """(unmarked, marked): what came back, as (part, who or which line, figure)."""
    draft = read_day(saying["text"], day_sayings.context(saying["job"]))
    lump = {l["id"] for l in day_sayings.LINES[saying["job"]] if l["lump_sum"]}
    found = [(r, ("crew", r["member_id"] or r["name"], r["hours"])) for r in draft["crew"]]
    found += [(r, ("qty", r["line_id"], r["qty"] + ("%" if r["line_id"] in lump else ""))) for r in draft["quantities"]]
    found += [(draft[k], (k, "", draft[k]["value"])) for k in ("day", "weather") if draft[k]]
    return [f for r, f in found if r["confidence"] == "sure"], [f for r, f in found if r["confidence"] != "sure"]


def meant(saying):
    return {("crew", *x) for x in saying["crew"]} | {("qty", *x) for x in saying["qty"]} | {("day", "", saying["day"] or day_sayings.TODAY)} | {("weather", "", w) for w in saying["wx"]}


def wrong(saying):
    return [f for f in figures(saying)[0] if f not in meant(saying)]


class SayingsTests(unittest.TestCase):
    def test_no_figure_is_wrong_and_unmarked(self):
        for name in SETS:
            for saying in getattr(day_sayings, name):
                if saying["text"] in day_sayings.KNOWN:
                    continue
                with self.subTest(set=name, said=saying["text"]):
                    self.assertEqual(wrong(saying), [])

    def test_plain_figures_are_still_filled_in_unmarked(self):
        """Marking everything Check would pass the test above and help nobody."""
        right = sum(len([f for f in figures(s)[0] if f in meant(s) and f[0] in ("crew", "qty")]) for name in SETS for s in getattr(day_sayings, name))
        self.assertGreaterEqual(right, 140)


class ReadingTests(unittest.TestCase):
    """What each of these must hold, wrongly read before Dec 23."""

    def read(self, text, job="plumbing"):
        return read_day(text, day_sayings.context(job))

    def crew(self, text):
        return [(r["member_id"] or r["name"], r["hours"], r["confidence"]) for r in self.read(text)["crew"]]

    def qty(self, text, job="plumbing"):
        return [(r["line_id"], r["qty"], r["confidence"]) for r in self.read(text, job)["quantities"]]

    def test_the_same_hours(self):
        self.assertEqual(self.crew("ben 8 hours jack same"), [("Ben", "8", "sure"), ("Jack", "8", "sure")])
        self.assertEqual(self.crew("ben 8hrs jack 8hrs same for me")[-1], ("me", "8", "sure"))
        self.assertEqual(self.crew("Ben 8 Luis 6 Jack same")[-1], ("Jack", "6", "sure"), "the ones just before")

    def test_hours_in_turn(self):
        self.assertEqual(self.crew("me and Ben 8 and 6"), [("me", "8", "check"), ("Ben", "6", "check")])
        self.assertEqual(self.crew("Ben, Jack and Luis 8, 7 and 6 hours respectively"), [("Ben", "8", "check"), ("Jack", "7", "check"), ("Luis", "6", "check")])
        self.assertEqual(self.crew("me and Ben 8 and 6 doors"), [])

    def test_a_relative_is_an_outside_worker(self):
        self.assertEqual(self.crew("Stephen and his brother worked 8 hours"), [("Stephen", "8", "sure"), ("Brother", "8", "check")])

    def test_a_correction_takes_the_place_of_the_figure_and_is_checked(self):
        for said, who, hours in (("Ben 8 hours, sorry, 7 hours", "Ben", "7"), ("stephen 8 hours actually make that 6", "Stephen", "6"), ("Ben 8 no 9 hours", "Ben", "9")):
            self.assertEqual(self.crew(said), [(who, hours, "check")], said)
        self.assertEqual(self.qty("set 4 toilets, no wait, 6"), [("wc", "6", "check")])
        self.assertEqual(self.qty("set 2 toilets. Scratch that, 3."), [("wc", "3", "check")])
        draft = self.read("ran 80 feet of copper I mean 90 feet of copper")
        self.assertEqual((draft["quantities"][0]["qty"], draft["quantities"][0]["from"]), ("90", "ran 80 feet of copper I mean 90 feet of copper"))
        self.assertIn("80", draft["quantities"][0]["why"])

    def test_two_percentages_of_one_thing(self):
        self.assertEqual(self.qty("drywall 60% hung and 30% taped", "finish"), [("hang", "2400", "check"), ("tape", "1200", "check")])

    def test_a_thing_named_after_a_counted_one_is_not_counted_with_it(self):
        self.assertEqual(self.qty("installed 2 water closets kitchen sink and bathroom tile"), [("wc", "2", "sure")])

    def test_bought_or_moved_is_not_put_in(self):
        for said in ("owner paid for 2 sinks", "ordered 4 toilets from Ferguson", "billed for 2 tubs", "returned 2 sinks to Ferguson", "quoted the owner 3 more hose bibbs", "carried 3 tubs upstairs", "2 toilets short"):
            draft = self.read(said)
            self.assertEqual(draft["quantities"], [], said)
            self.assertIn(said, draft["notes"]["value"])

    def test_the_doubt_follows_a_figure_to_the_line_picked_for_it(self):
        q = self.read("installed 2 sinks, one is cracked")["quantities"][0]
        self.assertEqual(q["line_id"], "")
        self.assertTrue(all("cracked" in c["why"] for c in q["candidates"]))
        marked = page_words.mark(self.read("installed 2 sinks"), "installed 2 sinks", [{"was": "installed Z sinks", "now": "installed 2 sinks"}])
        self.assertTrue(all("page read" in c["why"] for c in marked["quantities"][0]["candidates"]))

    def test_weather(self):
        w = lambda text: (lambda x: x and (x["value"], x["confidence"]))(self.read(text)["weather"])
        self.assertEqual(w("the wind knocked down the fence"), ("Wind", "check"))
        self.assertEqual(w("rained all morning"), ("Rain", "sure"))
        for said in ("supposed to rain tomorrow", "forecast says snow Thursday", "rain date is Friday", "snow blower was in the way", "Sunny Hill Supply dropped off rebar", "ordered 18 yards poured 16"):
            self.assertIsNone(w(said), said)

    def test_two_days_and_two_jobs_leave_nothing_unmarked(self):
        for said in ("yesterday we set 3 toilets, today we set 2", "Ben 8 hours Monday and 6 hours today", "At Oak Street set 2 toilets. At Ponce bath set 3 toilets"):
            draft = self.read(said)
            self.assertEqual({r["confidence"] for r in draft["crew"] + draft["quantities"] + [draft["day"] or {"confidence": "check"}]}, {"check"}, said)

    def test_a_time_is_not_hours(self):
        for said in ("call Ben at 8", "Ben started at 7", "Ben 2 hours late", "Ben 8 hours PTO", "Ben 7-8 hours"):
            self.assertEqual(self.crew(said), [], said)

    def test_accents_and_fractions(self):
        self.assertEqual(self.crew("José 8 hours, luis pena 6½ hrs, JOSE\u0301 RAMIREZ 1 hour")[1], ("Luis", "6.5", "sure"))
        self.assertEqual(self.crew("Ben 8¾ hours"), [("Ben", "8.75", "sure")])
        self.assertEqual(self.crew("Ben 8 hours 30 minutes"), [("Ben", "8.5", "sure")])
        self.assertEqual(self.crew("Ben eight and a quarter hours"), [("Ben", "8.25", "sure")])
        self.assertEqual([r["name"] for r in self.read("Íñigo Muñoz 4 hours")["crew"]], ["Íñigo Muñoz"])

    def test_a_plan_is_no_record(self):
        for said in ("Tomorrow: Ben 8 hours, set 3 toilets", "Plan for Wednesday - set 3 toilets, Ben 8 hours", "To do: set 3 toilets", "Tomorrow:\nset 3 toilets\nBen 8 hours"):
            draft = self.read(said)
            self.assertEqual((draft["crew"], draft["quantities"]), ([], []), said)
            self.assertIn("set 3 toilets", draft["notes"]["value"])
        draft = self.read("Tomorrow: set 3 toilets\n\nBen 8 hours")
        self.assertEqual([r["hours"] for r in draft["crew"]], ["8"], "a blank line ends the plan")

    def test_what_the_next_sentence_takes_back(self):
        self.assertEqual({c for _, _, c in self.crew("Ben and Jack 8 hours, Jack left early")}, {"check"})
        self.assertEqual(self.crew("Ben worked 8 hours. He left 2 hours early."), [("Ben", "8", "check")])
        for said in ("Set 3 toilets. Two leak.", "Set 3 toilets. Pulled one back out.", "Set 3 toilets. Not connected yet."):
            self.assertEqual(self.qty(said), [("wc", "3", "check")], said)
        self.assertEqual([c for _, _, c in self.qty("hung 60 + 40 feet of duct", "hvac")], ["check"])

    def test_about_is_to_be_checked(self):
        for said in ("installed about 8 toilets", "installed around 4 toilets", "installed roughly 4 toilets", "installed like 4 toilets", "installed approx. 4 toilets", "installed 4 toilets roughly"):
            self.assertEqual([c for _, _, c in self.qty(said)], ["check"], said)
        self.assertEqual(self.qty("framing is about 60 percent done", "finish"), [("frame", "60", "check")])
        self.assertEqual(self.crew("Ben about 8 hours"), [("Ben", "8", "check")])
        self.assertEqual(self.crew("about 8 hours for Ben"), [("Ben", "8", "check")])
        self.assertEqual(self.qty("around 10 set 2 toilets"), [("wc", "2", "sure")], "a time, and an exact number")

    def test_what_the_client_says_next_of_the_work(self):
        for said in ("installed 8 switches, client wants dimmers instead", "installed 8 switches. Dana wants them out"):
            self.assertEqual(self.qty(said, "electrical"), [("switch", "8", "check")], said)
        self.assertEqual(self.qty("installed 8 switches, client wants the panel moved", "electrical"), [("switch", "8", "sure")])

    def test_done_today_and_more_tomorrow(self):
        self.assertEqual(self.qty("set 2 toilets today, 3 more tomorrow"), [("wc", "2", "sure")])
        self.assertIn("3 more tomorrow", self.read("set 2 toilets today, 3 more tomorrow")["notes"]["value"])
        self.assertEqual(self.qty("waiting on 2 toilets, 3 more tomorrow"), [])
        self.assertEqual([c for _, _, c in self.qty("set 2 toilets, 1 not connected")], ["check"])

    def test_the_work_between_a_name_and_the_hours(self):
        self.assertEqual(self.crew("Maria painted 4 hours"), [("Maria", "4", "sure")])
        self.assertIn("Maria painted", self.read("Maria painted 4 hours. Set 2 toilets")["notes"]["value"])
        self.assertEqual([c for _, _, c in self.crew("Maria painted 4 hours then framed 4 hours")], ["check"])
        for said in ("Maria painted 4 doors", "Maria started 2 hours ago", "Maria finished 2 hours early"):
            self.assertEqual(self.crew(said), [], said)

    def test_a_change_order_by_its_number_in_words(self):
        co = lambda said: [(r["co_id"], r["hours"], r["confidence"]) for r in self.read(said)["co_work"]]
        self.assertEqual(co("Ben 3 hours on change order two"), [("co2", "3", "sure")])
        self.assertEqual(co("Ben 3 hours on CO one"), [("co1", "3", "sure")])
        self.assertEqual(co("Ben 3 hours on change order five")[0][::2], ("", "check"))
        self.assertEqual(co("worked on the change order two hours")[0][::2], ("", "check"), "two is the hours")

    def test_change_order_hours_are_as_sure_as_the_crew_s(self):
        co = self.read("Ben 8 hours but only 6 on change order 2")["co_work"][0]
        self.assertEqual((co["co_id"], co["confidence"]), ("co2", "check"))

    def test_the_verb_picks_the_line_and_part_of_the_work_is_checked(self):
        self.assertEqual(self.qty("hung 600 sf drywall and taped 400 sf drywall", "finish"), [("hang", "600", "sure"), ("tape", "400", "check")])
        self.assertEqual(self.qty("demoed 300 sf of drywall and hung 100 sf of drywall", "finish"), [("hang", "100", "sure")])
        self.assertEqual(self.qty("painted 6 doors", "finish"), [("door", "6", "check")])
        self.assertEqual(self.qty("framing 30% left", "finish"), [("frame", "70", "check")])


class OddTextTests(unittest.TestCase):
    def test_no_text_makes_it_fail(self):
        for text in ("hung 400 ft² of drywall", "on the ² we set it", "①", "٣ toilets", "½", "Ben ½", "\u0301", "no wait", "2 no wait", "no wait 2", "8 no 8", "Ⅷ hours"):
            read_day(text, day_sayings.context("finish"))
        self.assertEqual(read_day("hung 400 ft² of drywall", day_sayings.context("finish"))["quantities"][0]["qty"], "400")

    def test_random_text(self):
        chance = random.Random(20261223)
        words = " ".join(s["text"] for name in SETS for s in getattr(day_sayings, name)).split() + list("²³½¼①٣五🙂<>&\"'’.,:;/-#$%()\n\t\u200b\u0301\u202e\x00") + ["<script>alert(1)</script>", "1/0", "0/0", "9" * 13, "no wait", "sorry", "same"]
        for _ in range(1500):
            text = "".join(chance.choice(words) + chance.choice([" ", "", " ", " "]) for _ in range(chance.randint(1, 40)))
            draft = read_day(text, day_sayings.context(chance.choice(list(day_sayings.LINES))))
            json.dumps(draft)
            page = page_words.tidy(text)
            page_words.mark(read_day(page["text"], {}), page["text"], page["fixes"])
            for part in draft.values():
                for row in part if isinstance(part, list) else [part]:
                    if isinstance(row, dict) and "confidence" in row:
                        self.assertTrue(row["confidence"] == "sure" or row.get("why"), text)
                        self.assertFalse({"span", "at"} & set(row), text)

    def test_the_longest_text_is_read_quickly(self):
        for piece in ("4OO 5F ", "one ", "Jose Ramirez ", "Abcd Efgh, ", "tile is 50% ", "ben 8 ", "no wait 6 ", "jack same ", "2 toilets one ", "no ", "é", "a-", "½"):
            text = (piece * 5000)[:5000]
            began = time.monotonic()
            read_day(text, day_sayings.context("plumbing"))
            page_words.tidy(text * 8)
            self.assertLess(time.monotonic() - began, 8, piece)


if __name__ == "__main__":
    if sys.argv[1:] == ["report"]:
        for name in SETS:
            sayings = getattr(day_sayings, name)
            bad = [(s["text"], wrong(s)) for s in sayings if wrong(s)]
            sure = sum(len(figures(s)[0]) for s in sayings)
            print(f"{name}: {len(sayings)} sentences, {len(bad)} with a figure wrong and unmarked; {sum(len(w) for _, w in bad)} of {sure} unmarked figures wrong")
            for text, found in bad:
                print("   ", text, found)
    else:
        unittest.main()
