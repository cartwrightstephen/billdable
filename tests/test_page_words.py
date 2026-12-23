"""The words of a photographed diary page, tidied for the reader of the day (domain/page_words.py):
lines run on, words cut by a hyphen joined, a figure changed only where it can be nothing else and
always said, and everything in the draft marked Check once a figure was hard to read."""

import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from domain.page_words import mark, tidy
from domain.record_words import MAX_WORDS_TEXT, read_day

CONTEXT = {"today": "2026-12-22", "me": "u1", "members": [{"id": "u1", "name": "Stephen Cartwright"}, {"id": "u2", "name": "Ben Sawyer"}],
           "jobs": [{"id": "j", "name": "Elm addition", "address": "9 Elm St", "code": "", "client": ""}], "job_id": "j", "change_orders": [], "clients": [],
           "lines": [{"id": "wc", "description": "Water closets", "unit": "EA", "lump_sum": False, "qty_milli": 30000, "done_milli": 0, "left_milli": 30000},
                     {"id": "dw", "description": "Drywall hang and finish", "unit": "SF", "lump_sum": False, "qty_milli": 2000000, "done_milli": 0, "left_milli": 2000000},
                     {"id": "bt", "description": "Bathroom tile", "unit": "LS", "lump_sum": True, "qty_milli": 1000, "done_milli": 0, "left_milli": 1000}]}

# A typed daily log, photographed: a ruled margin, hyphens at line ends, and the usual O for 0 and B for 8.
TYPED = """DAILY LOG — Elm addition
________________________
Date: Tuesday, December 22, 2026

Stephen B hrs, Ben 6 hrs. Rain until 1O:3O so we worked in-
side. Hung 4OO 5F of drywall on the east wall and in the hall-
way. Set 2 toilets. Bathroom tile is about 6O% done.
| Inspector passed the rough-
in this afternoon. The owner asked us to move the vanity.
|"""
# Block capitals, one thing to a line, on ruled paper.
PRINTED = """| 12/22/26
~ STEPHEN 8 HRS
BEN 6 HRS
RAINED TILL 10
HUNG 400 SF DRYWALL
SET 2O TOILETS
__"""
CURSIVE = "oe ~ wt Ve hun\nAo fn dtl vy ~ 7 au\nlle re Lown wih Ju\n(n eet or mm gh ty"


def fill(page):
    got = tidy(page)
    return got, mark(read_day(got["text"], CONTEXT), got["text"], got["fixes"])


def rows(draft):
    return [r for v in draft.values() for r in (v if isinstance(v, list) else [v]) if isinstance(r, dict) and "confidence" in r]


class Pages(unittest.TestCase):
    def test_a_typed_page_fills_in_the_day_and_says_every_repair(self):
        got, draft = fill(TYPED)
        self.assertIn("so we worked inside. Hung 400 SF of drywall on the east wall and in the hallway. Set 2 toilets.", got["text"])
        self.assertIn("passed the rough-in this afternoon", got["text"], "a hyphen that belongs to the word stays")
        self.assertNotRegex(got["text"], r"[|_]")
        self.assertEqual({(f["was"], f["now"]) for f in got["fixes"]}, {("Stephen B hrs", "Stephen 8 hrs"), ("until 1O:3O so", "until 10:30 so"),
                                                                         ("Hung 4OO 5F", "Hung 400 SF"), ("about 6O%", "about 60%")})
        self.assertEqual({r["name"]: r["hours"] for r in draft["crew"]}, {"Stephen Cartwright": "8", "Ben Sawyer": "6"})
        self.assertEqual({q["line_id"]: q["qty"] for q in draft["quantities"]}, {"dw": "400", "wc": "2", "bt": "60"})
        self.assertEqual((draft["day"]["value"], draft["weather"]["value"]), ("2026-12-22", "Rain"))
        self.assertEqual((got["cut"], got["poor"]), (False, False))

    def test_once_a_figure_was_repaired_everything_says_check(self):
        _, draft = fill(TYPED)
        self.assertTrue(rows(draft))
        self.assertEqual({r["confidence"] for r in rows(draft)}, {"check"})
        whys = {r["name"]: r["why"] for r in draft["crew"]}
        self.assertEqual(whys["Stephen Cartwright"], "The page read “Stephen B hrs”")
        self.assertEqual(whys["Ben Sawyer"], "A figure on this page was hard to read")

    def test_a_hand_printed_page_is_read_line_by_line(self):
        got, draft = fill(PRINTED)
        self.assertEqual(got["text"].splitlines()[:3], ["12/22/26", "STEPHEN 8 HRS", "BEN 6 HRS"])
        self.assertEqual([(r["name"], r["hours"]) for r in draft["crew"]], [("Stephen Cartwright", "8"), ("Ben Sawyer", "6")])
        self.assertEqual({q["line_id"]: q["qty"] for q in draft["quantities"]}, {"dw": "400", "wc": "20"})
        self.assertEqual(got["fixes"], [{"was": "SET 2O TOILETS", "now": "SET 20 TOILETS"}])

    def test_a_clean_page_changes_nothing_and_adds_no_check(self):
        page = "Stephen 8 hrs, Ben 6.5 hrs\nSet 2 toilets. Ticket B104 from ABC. Crew B hours were short. Room 1B sheets are up."
        got = tidy(page)
        self.assertEqual((got["text"], got["fixes"]), (page, []))
        draft = read_day(page, CONTEXT)
        self.assertEqual(mark(draft, page, got["fixes"]), read_day(page, CONTEXT))

    def test_joined_up_handwriting_is_called_poor_and_a_blank_page_is_empty(self):
        self.assertTrue(tidy(CURSIVE)["poor"])
        self.assertFalse(tidy("Ben 8 hrs")["poor"])
        for blank in ("", " \n\n", "| ~\n__\n.", None):
            self.assertEqual(tidy(blank)["text"], "", repr(blank))

    def test_more_than_the_box_takes_is_cut_and_said(self):
        got = tidy("Set 2 toilets today. " * 400)
        self.assertTrue(got["cut"])
        self.assertLessEqual(len(got["text"]), MAX_WORDS_TEXT)


class Figures(unittest.TestCase):
    def test_what_can_only_be_one_figure_is_put_right(self):
        for was, now in (("Ben B hrs", "Ben 8 hrs"), ("Ben l0 hrs", "Ben 10 hrs"), ("Ben 1O hrs", "Ben 10 hrs"), ("12O LF base", "120 LF base"), ("120 lF base", "120 LF base"),
                         ("5O sheets", "50 sheets"), ("tile 6O °/o", "tile 60 %"), ("BEN 8 HR5", "BEN 8 HRS"), ("Ben 8 brs", "Ben 8 hrs"), ("Ben 8 . 5 hrs", "Ben 8.5 hrs")):
            got = tidy(was)
            self.assertEqual(got["text"], now)
            self.assertEqual(len(got["fixes"]), 1, was)
            self.assertNotEqual(got["fixes"][0]["was"], got["fixes"][0]["now"])

    def test_what_could_be_two_is_left_as_read_and_said(self):
        for page in ("Ben S hrs", "Ben S.5 hrs", "2S sheets", "Ben 85 hrs", "Ben 8,5 hrs", "Ben 8. 5 hrs", "got 1l outlets", "1042|30 sheets"):
            got = tidy(page)
            self.assertEqual(got["text"], page)
            self.assertEqual([f["was"] == f["now"] for f in got["fixes"]], [True], page)
            _, draft = fill(page)
            self.assertLessEqual({r["confidence"] for r in rows(draft)}, {"check"}, page)

    def test_names_and_words_are_not_figures(self):
        for page in ("Crew B hrs 12", "Phase S hrs", "Unit 1B sheets", "so SF looked right", "I hr", "H2O test", "2x4 studs", "ticket #S204", "if it rains", "120 if needed"):
            got = tidy(page)
            self.assertEqual((got["text"], got["fixes"]), (page, []), page)

    def test_every_figure_changed_is_in_the_list(self):
        # Whatever digits the text gained must be in a repair the page shows.
        for page in (TYPED, PRINTED, "Ben B hrs l0 hrs 4OO SF 3O% 7:3O 2O DOORS"):
            got = tidy(page)
            shown = " ".join(f["now"] for f in got["fixes"])
            for figure in set(re.findall(r"\d+", got["text"])) - set(re.findall(r"\d+", page)):
                self.assertIn(figure, shown)

    def test_a_repair_typed_over_no_longer_counts(self):
        fixes = [{"was": "Ben B hrs", "now": "Ben 8 hrs"}]
        sure = lambda text: {r["confidence"] for r in mark(read_day(text, CONTEXT), text, fixes)["crew"]}
        self.assertEqual(sure("Ben 8 hrs"), {"check"})
        self.assertEqual(sure("Ben 8   hrs"), {"check"}, "however it is spaced")
        self.assertEqual(sure("Ben 6 hrs"), {"sure"})
        for junk in (None, "x", [1], [{"was": 1, "now": 2}], [{"now": "Ben 8 hrs"}], [{"was": "", "now": ""}]):
            self.assertEqual({r["confidence"] for r in mark(read_day("Ben 8 hrs", CONTEXT), "Ben 8 hrs", junk)["crew"]}, {"sure"})


class Hostile(unittest.TestCase):
    def test_a_page_of_junk_takes_no_time(self):
        for page in ("O" * 40000, "1O" * 20000, "1O." * 13000, "B " * 20000, "8 . " * 10000, "a-\n" * 13000, "| " * 20000, "1O:" * 13000, "\n" * 40000, "x" * 400000):
            began = time.monotonic()
            tidy(page)
            self.assertLess(time.monotonic() - began, 2, page[:6])


class OffAPhotoTests(unittest.TestCase):
    def test_every_value_off_a_photo_is_to_be_checked_repaired_or_not(self):
        said = "Ben 8 hrs. Set 2 toilets. Rained till ten."
        draft = mark(read_day(said, CONTEXT), said, [], page=True)
        found = [r for part in draft.values() for r in (part if isinstance(part, list) else [part]) if isinstance(r, dict) and "confidence" in r]
        self.assertGreaterEqual(len(found), 3)
        self.assertEqual({r["confidence"] for r in found}, {"check"})
        self.assertTrue(all(r["why"] for r in found))
        self.assertIn("against your page", draft["crew"][0]["why"])
        two = mark(read_day("Set 2 sinks", CONTEXT), "Set 2 sinks", [], page=True)
        for c in [c for q in two["quantities"] for c in q.get("candidates") or []]:
            self.assertIn("against your page", c["why"])


if __name__ == "__main__":
    unittest.main()
