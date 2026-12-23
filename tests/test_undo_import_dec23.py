"""Undo import, Dec 23: refused when a line's field total was changed by hand since (nothing would give
back the figure from before), and an open draft that bills what comes off is drafted again by the
same path as a correction by hand. And the day-first choice for a file's dates."""

import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve_help
import domain
import field_import as fi
import sov
from test_field_import import TODAY, Company, UndoTests, sheet
from test_hunt_sheets_dec23 import STYLES, book

HEAD = "Date,Project,Employee,Hours,Cost Code,Quantity,Unit\n"
FILE = HEAD + "11/30/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea\n12/01/2026,Oak Street Kitchen,Maria Reyes,8,1,20,ea\n"


class Undoing(Company):
    def by_hand(self, qty, n=0):
        domain.add_daily_record(self.state, self.job["id"], "By hand", "Ann", details={"sections": {"quantities": [{"line_id": self.line(n)["id"], "qty": qty}]}})
        return self.state["daily_records"][-1]["id"]

    def correct(self, qty, n=0):
        domain.correct_field_total(self.state, self.job["id"], self.line(n)["id"], qty, "Counted again", "Ann")

    def progress(self, **done):
        """The progress form, sent with nothing typed but `done` ({"1": "50"} by item)."""
        ids = {line["item"]: line["id"] for line in sov.lines(self.job)}
        domain.record_sov_progress(self.state, self.job["id"], {ids[k[1:]]: v for k, v in done.items()}, actor="Ann")

    def draft(self):
        return next((i for i in self.job["invoices"] if i["status"] in domain.DRAFT_STATUSES), None)

    def undo(self, entry):
        return fi.undo(self.state, entry["id"], "Ann")

    def refused(self, act, *words):
        before = json.dumps(self.state, sort_keys=True)
        with self.assertRaises(domain.GateError) as c:
            act()
        said = " ".join([str(c.exception), *c.exception.blockers])
        for w in words:
            self.assertIn(w, said)
        self.assertEqual(json.dumps(self.state, sort_keys=True), before, "nothing changed")


class CorrectedSince(Undoing):
    def test_a_total_corrected_after_the_import_refuses_and_says_what_to_do(self):
        self.by_hand("10")
        entry, _ = self.bring(sheet(FILE))
        self.assertEqual(sov.field_total(self.line()), 60_000)
        for qty in ("20", "55", "70"):   # below what the import added, above it, and more than there was
            self.correct(qty)
            self.refused(lambda: self.undo(entry), "Oak Street Kitchen, 1. Rough-in wiring", f"now {qty} ea", "Set it back to 60 ea with Correct field total")
        self.correct("60")
        self.undo(entry)
        self.assertEqual(sov.field_total(self.line()), 10_000)

    def test_a_correction_before_the_import_and_records_after_it_dont_stop_it(self):
        self.by_hand("10")
        self.correct("4")
        entry, _ = self.bring(sheet(FILE))
        later = self.by_hand("7")
        self.undo(entry)
        self.assertEqual(sov.field_total(self.line()), 11_000)
        domain.delete_job_record(self.state, self.job["id"], later, "Ann")
        self.assertEqual(sov.field_total(self.line()), 4_000)

    def test_another_lines_correction_doesnt_stop_it(self):
        entry, _ = self.bring(sheet(FILE))
        self.by_hand("25", 1)
        self.correct("0.4", 1)
        self.undo(entry)
        self.assertEqual(sov.field_total(self.line()), 0)

    def test_an_import_from_before_this_was_kept_refuses_only_below_what_it_added(self):
        entry, _ = self.bring(sheet(FILE))
        for rec in self.state["daily_records"]:
            rec.pop("field_base")
        self.correct("20")
        self.refused(lambda: self.undo(entry), "1. Rough-in wiring", "now 20 ea", "50 ea")
        self.correct("50")
        self.undo(entry)
        self.assertEqual(sov.field_total(self.line()), 0)

    def test_delete_of_a_job_record_keeps_the_same_rule(self):
        self.by_hand("10")
        rec = self.by_hand("30")
        self.correct("20")
        delete = lambda: domain.delete_job_record(self.state, self.job["id"], rec, "Ann")
        self.refused(delete, "1. Rough-in wiring", "Set it back to 40 ea")
        self.correct("40")
        delete()
        self.assertEqual(sov.field_total(self.line()), 10_000)


class DraftsFollow(Undoing):
    def test_a_draft_at_the_imports_quantities_is_drafted_again_and_unsigned(self):
        self.by_hand("10")
        self.progress()
        self.assertEqual(self.draft()["sov_sheet"][0]["qty_milli_to_date"], 10_000)
        entry, _ = self.bring(sheet(FILE))
        self.progress()
        old = self.draft()
        self.state["jobs"][0]["packet"] = []
        for item in old["packet"]:
            item["present"] = True
        old["notes_kept"] = None
        old["progress_notes"], old["extra_record_ids"], old["qbo"] = "Two rooms", [], {"id": "77"}
        approve_help.sign_all(self.state, self.job["id"])
        out = self.undo(entry)
        new = self.draft()
        self.assertEqual((new["number"], new["replaces"], new["sov_sheet"][0]["qty_milli_to_date"], new["progress_notes"], new["qbo"]),
                         (old["number"], old["id"], 10_000, "Two rooms", {"id": "77"}))
        self.assertNotIn("approvals", new)
        self.assertFalse([k for k in new if "approv" in k and new[k]])
        self.assertEqual(old["status"], "void")
        self.assertEqual(out["drafts"], [f"{new['number']} went from {domain.money(old['amount_cents'])} to {domain.money(new['amount_cents'])}."])
        self.assertEqual(self.line()["done_milli"], 10_000)

    def test_the_same_draft_as_a_correction_by_hand_makes(self):
        """Retainage override, amounts changed by hand, stored materials, attachments: as Correct field total leaves them."""
        self.by_hand("10")
        entry, _ = self.bring(sheet(FILE))
        self.by_hand("25", 1)
        self.progress()
        ids = [line["id"] for line in sov.lines(self.job)]
        domain.record_sov_progress(self.state, self.job["id"], {}, actor="Ann", stored={ids[0]: "300"})
        domain.set_payapp_amounts(self.state, self.job["id"], {ids[1]: "111"}, "Ann")
        draft = self.draft()
        draft["retainage_pct_override"] = 5
        draft["excluded_file_ids"] = ["file-x"]
        other = copy.deepcopy(self.state)
        self.undo(entry)
        mine, self.state, self.job = self.draft(), other, other["jobs"][0]
        self.correct("10")
        theirs = self.draft()
        skip = ("created_at", "packet")
        self.assertEqual({k: v for k, v in mine.items() if k not in skip}, {k: v for k, v in theirs.items() if k not in skip})
        self.assertEqual((mine["retainage_pct_override"], mine["sov_overrides"]), (5, {ids[1]: 11_100}))
        self.assertEqual([i["label"] for i in mine["packet"]], [i["label"] for i in theirs["packet"]])

    def test_a_draft_that_doesnt_bill_them_is_left_as_it_is(self):
        self.by_hand("10")
        self.progress()
        old = copy.deepcopy(self.draft())
        entry, _ = self.bring(sheet(FILE))
        self.assertEqual(self.undo(entry)["drafts"], [])
        self.assertEqual((self.draft()["id"], self.draft()["amount_cents"]), (old["id"], old["amount_cents"]))

    def test_nothing_left_to_bill_takes_the_draft_off(self):
        entry, _ = self.bring(sheet(FILE))
        self.progress()
        number = self.draft()["number"]
        self.assertEqual(self.undo(entry)["drafts"], [f"{number} came off: nothing is left to bill."])
        self.assertIsNone(self.draft())
        line = self.line()
        self.assertEqual((line["done_milli"], "field_milli" in line), (0, False), "the schedule is as before the import")

    def test_a_quantity_typed_on_the_draft_stays_and_is_said(self):
        entry, _ = self.bring(sheet(FILE))
        self.progress(_1="80")
        old = copy.deepcopy(self.draft())
        out = self.undo(entry)
        self.assertEqual(out["drafts"], [f"{old['number']} wasn't changed: 80 ea of 1. Rough-in wiring was typed on it by hand. Check it, and enter the right quantity on it if it counted this import."])
        self.assertEqual(self.draft(), old)

    def test_a_draft_with_the_client_is_left_and_said(self):
        entry, _ = self.bring(sheet(FILE))
        self.progress()
        self.draft()["pencil_status"] = "sent"
        old = copy.deepcopy(self.draft())
        self.assertEqual(self.undo(entry)["drafts"], [f"{old['number']} wasn't changed: it is with the client for review and still bills what this import added. Record their answer or delete the draft, then correct it."])
        self.assertEqual(self.draft(), old)

    def test_amounts_changed_by_hand_that_a_redraft_would_lose_leave_it_alone(self):
        self.by_hand("25", 1)
        entry, _ = self.bring(sheet(FILE))
        self.progress()
        domain.set_payapp_amounts(self.state, self.job["id"], {self.line(1)["id"]: "0"}, "Ann")
        old = copy.deepcopy(self.draft())
        out = self.undo(entry)
        self.assertIn(f"{old['number']} wasn't changed: drafting it again would lose the amounts changed on it by hand", out["drafts"][0])
        self.assertEqual(self.draft(), old)

    def test_an_amount_changed_by_hand_on_the_line_itself_stays_and_is_said(self):
        self.by_hand("10")
        entry, _ = self.bring(sheet(FILE))
        self.progress()
        domain.set_payapp_amounts(self.state, self.job["id"], {self.line()["id"]: "2000"}, "Ann")
        out = self.undo(entry)
        self.assertIn("The $2,000.00 changed by hand on 1. Rough-in wiring stays: check it.", out["drafts"][0])
        self.assertEqual(self.draft()["sov_overrides"], {self.line()["id"]: 200_000})

    def test_a_pay_app_back_for_revision_keeps_what_went(self):
        self.by_hand("10")
        entry, _ = self.bring(sheet(FILE))
        self.progress()
        self.draft()["revisions"], self.draft()["revised_at"] = [{"n": 1}], "2026-12-23T00:00:00+00:00"
        self.undo(entry)
        self.assertEqual((self.draft()["revisions"], self.draft()["revised_at"]), ([{"n": 1}], "2026-12-23T00:00:00+00:00"))

    def test_with_a_pay_app_sent_before_only_the_import_comes_off(self):
        self.by_hand("10")
        self.progress()
        UndoTests.send_draft(self)
        self.job["invoices"][-1]["created_at"] = self.job["invoices"][-1]["sent_at"] = "2026-11-20T00:00:00+00:00"
        self.job["invoices"][-1]["period_to"] = "2026-11-20"
        entry, _ = self.bring(sheet(FILE))
        self.by_hand("5")
        self.progress()
        self.assertEqual(self.draft()["sov_sheet"][0]["qty_milli_this"], 55_000)
        self.undo(entry)
        self.assertEqual(self.draft()["sov_sheet"][0]["qty_milli_this"], 5_000)

    def test_history_says_what_became_of_the_draft(self):
        entry, _ = self.bring(sheet(FILE))
        self.progress()
        out = self.undo(entry)
        self.assertEqual(fi.history(self.state)[0]["drafts"], out["drafts"])


class DayFirst(Company):
    ROWS = "30/11/2026,Oak Street Kitchen,Al,8\n03/11/2026,Oak Street Kitchen,Al,8\n2026-11-05,Oak Street Kitchen,Al,8\n"
    MAP = {"date": 0, "job": 1, "person": 2, "hours": 3}

    def days(self, rows, **mapping):
        return self.look(sheet("Date,Project,Employee,Hours\n" + rows), {"mapping": {**self.MAP, **mapping}})

    def test_the_choice_reads_them_and_the_other_way_is_offered(self):
        p = self.days(self.ROWS)
        self.assertEqual((p["dates"]["day_first"], p["dates"]["offer"], [r["day"] for r in p["records"]]), (False, True, ["2026-11-05"]))
        self.assertIn("30/11/2026", p["dates"]["message"])
        p = self.days(self.ROWS, day_first=True)
        self.assertEqual((p["dates"], [r["day"] for r in p["records"]], p["left_out"]), ({"day_first": True, "written": True, "offer": False, "message": ""}, ["2026-11-03", "2026-11-05", "2026-11-30"], []))

    def test_month_first_is_the_default_and_says_nothing_when_nothing_shows_otherwise(self):
        p = self.days("03/11/2026,Oak Street Kitchen,Al,8\n")
        self.assertEqual((p["records"][0]["day"], p["dates"]), ("2026-03-11", {"day_first": False, "written": True, "offer": False, "message": ""}))
        self.assertFalse(self.days("2026-11-05,Oak Street Kitchen,Al,8\n")["dates"]["written"], "no choice to make")

    def test_day_first_chosen_for_a_month_first_file(self):
        p = self.days("11/30/2026,Oak Street Kitchen,Al,8\n11/03/2026,Oak Street Kitchen,Al,8\n", day_first=True)
        self.assertEqual((p["records"], p["dates"]["offer"], len(p["left_out"])), ([], True, 2), "11/03 isn't guessed either")
        self.assertIn("11/30/2026", p["dates"]["message"])

    def test_a_file_that_mixes_them_offers_the_other_way(self):
        rows = "30/11/2026,Oak Street Kitchen,Al,8\n11/30/2026,Oak Street Kitchen,Al,8\n"
        for first in (False, True):
            p = self.days(rows, day_first=first)
            self.assertEqual((len(p["records"]), len(p["left_out"]), p["dates"]["offer"]), (1, 1, True))

    def test_it_is_remembered_with_the_columns(self):
        s = sheet("Date,Project,Employee,Hours\n" + self.ROWS)
        self.assertFalse(fi.suggest(self.state, s)["mapping"]["day_first"])
        self.bring(s, {"mapping": {**self.MAP, "day_first": True}})
        self.assertTrue(fi.suggest(self.state, s)["mapping"]["day_first"])
        self.assertEqual(self.look(sheet("Date,Project,Employee,Hours\n04/11/2026,Oak Street Kitchen,Al,8\n"))["records"][0]["day"], "2026-11-04")

    def test_excels_own_dates_are_read_the_same_either_way(self):
        s = fi.read_file(".xlsx", book([("A", "", [["Date", "Project", "Employee", "Hours"], [(46329, 1), "Oak Street Kitchen", "Al", 8], [(46329.5, 4), "Oak Street Kitchen", "Bo", 8]])], STYLES))
        for first in (False, True):
            p = self.look(s, {"mapping": {**self.MAP, "day_first": first}})
            self.assertEqual(([r["day"] for r in p["records"]], p["dates"]["written"]), (["2026-11-03"], False))


if __name__ == "__main__":
    unittest.main()
