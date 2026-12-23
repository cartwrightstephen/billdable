"""Delete and Edit on one job record bring an open draft that bills its quantities in line, by Undo
import's own path (domain.draft_follows_records); a record or a change no draft bills touches none."""

import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve_help
import domain
import sov
from test_field_import import TODAY
from test_undo_import_dec23 import Undoing


class RecordCase(Undoing):
    def dr(self, rid):
        return next(d for d in self.state["daily_records"] if d["id"] == rid)

    def delete(self, rid):
        report = {}
        domain.delete_record(self.state, self.job["id"], next(r["id"] for r in self.job["records"] if r["kind"] == "daily" and r["daily_record_id"] == rid), "Ann", report)
        return report.get("draft_change", "")

    def edit(self, rid, rows=None, notes="By hand"):
        report = {}
        rows = [(self.line(int(k)), v) for k, v in (rows or {}).items()]
        body = {"today": TODAY, **({"sections": {"quantities": [{"line_id": line["id"], "qty": v} for line, v in rows]}} if rows else {})}
        domain.update_job_record(self.state, self.job["id"], rid, notes, "Ann", body, report)
        return report.get("draft_change", "")

    def ready(self):
        """The open draft with nothing missing and signed."""
        for item in self.draft()["packet"]:
            item.update(present=True, override={"by": "Ann", "at": "2026-12-01", "reason": "test"})
        domain._refresh_draft_gate(self.job, self.state)
        approve_help.sign_all(self.state, self.job["id"])

    def bills(self, rid):
        """The draft the page names before Delete, and on the Edit form."""
        return next(d for d in domain.light_snapshot(self.state)["daily_records"] if d["id"] == rid).get("draft_bills", "")


class DeleteFollows(RecordCase):
    def test_the_draft_is_drafted_again_unsigned_and_said(self):
        self.by_hand("10")
        rid = self.by_hand("30")
        self.progress()
        self.ready()
        old = self.draft()
        self.assertTrue(old.get("approvals"))
        self.assertEqual(self.bills(rid), old["number"])
        said = self.delete(rid)
        new = self.draft()
        self.assertEqual(said, f"{new['number']} went from {domain.money(old['amount_cents'])} to {domain.money(new['amount_cents'])}.")
        self.assertEqual((new["number"], new["sov_sheet"][0]["qty_milli_to_date"], old["status"], new.get("approvals")), (old["number"], 10_000, "void", None))

    def test_nothing_left_takes_it_off(self):
        rid = self.by_hand("30")
        self.progress()
        number = self.draft()["number"]
        self.assertEqual(self.delete(rid), f"{number} came off: nothing is left to bill.")
        self.assertIsNone(self.draft())

    def test_left_alone_with_the_reason(self):
        for how, words in (("client", "it is with the client for review and still bills what this job record added"),
                           ("typed", "80 ea of 1. Rough-in wiring was typed on it by hand. Check it, and enter the right quantity on it if it counted this job record")):
            self.setUp()
            rid = self.by_hand("30")
            self.progress(**({"_1": "80"} if how == "typed" else {}))
            if how == "client":
                self.draft()["pencil_status"] = "sent"
            old = copy.deepcopy(self.draft())
            self.assertEqual(self.bills(rid), "", "it won't be updated, so the page doesn't say so")
            self.assertIn(f"{old['number']} wasn't changed: {words}", self.delete(rid))
            self.assertEqual(self.draft(), old)

    def test_amounts_a_redraft_would_lose(self):
        self.by_hand("25", 1)
        rid = self.by_hand("30")
        self.progress()
        domain.set_payapp_amounts(self.state, self.job["id"], {self.line(1)["id"]: "0"}, "Ann")
        old = copy.deepcopy(self.draft())
        self.assertEqual(self.bills(rid), "")
        self.assertIn("would lose the amounts changed on it by hand, and it still bills what this job record added", self.delete(rid))
        self.assertEqual(self.draft(), old)

    def test_a_draft_that_doesnt_bill_it_keeps_its_signatures(self):
        self.by_hand("10")
        self.progress()
        self.ready()
        later = self.by_hand("30")   # recorded after the draft
        plain = domain.add_daily_record(self.state, self.job["id"], "Rain all day", "Ann")
        plain = self.state["daily_records"][-1]["id"]
        old = copy.deepcopy(self.draft())
        for rid in (later, plain):
            self.assertEqual((self.bills(rid), self.delete(rid)), ("", ""))
            self.assertEqual(self.draft(), old)
        self.assertTrue(old["approvals"])

    def test_no_draft_and_a_finished_job_say_nothing(self):
        rid = self.by_hand("30")
        self.assertEqual((self.bills(rid), self.delete(rid)), ("", ""))


class EditFollows(RecordCase):
    def test_a_lower_quantity_updates_the_draft(self):
        self.by_hand("10")
        rid = self.by_hand("30")
        self.progress()
        self.ready()
        old = self.draft()
        said = self.edit(rid, {"0": "25"})
        new = self.draft()
        self.assertEqual(said, f"{old['number']} went from {domain.money(old['amount_cents'])} to {domain.money(new['amount_cents'])}.")
        self.assertEqual((new["sov_sheet"][0]["qty_milli_to_date"], new.get("approvals"), sov.field_total(self.line())), (35_000, None, 35_000))

    def test_a_quantity_removed_or_moved_to_another_line(self):
        for rows, first in ((None, 10_000), ({"1": "25"}, 10_000)):
            self.setUp()
            self.by_hand("10")
            rid = self.by_hand("30")
            self.progress()
            self.assertIn("went from", self.edit(rid, rows))
            sheet = {e["line_id"]: e["qty_milli_to_date"] for e in self.draft()["sov_sheet"]}
            self.assertEqual(sheet[self.line()["id"]], first)
            self.assertEqual(sheet.get(self.line(1)["id"], 0), 0, "the line added isn't pushed into the draft")
            self.assertEqual(sov.field_total(self.line(1)), 250 if rows else 0, "it waits on the schedule")

    def test_more_work_is_left_for_progress_pay_app_as_a_new_record_is(self):
        rid = self.by_hand("30")
        self.progress()
        self.ready()
        old = copy.deepcopy(self.draft())
        self.by_hand("5")   # what a new job record does while a draft is open
        self.assertEqual((self.draft(), sov.field_total(self.line())), (old, 35_000))
        self.assertEqual(self.edit(rid, {"0": "40", "1": "25"}), "")
        self.assertEqual((self.draft(), sov.field_total(self.line())), (old, 45_000))
        self.assertTrue(old["approvals"])
        self.progress()
        self.assertEqual(self.draft()["sov_sheet"][0]["qty_milli_to_date"], 45_000)

    def test_raised_past_a_quantity_typed_on_the_draft_says_nothing(self):
        rid = self.by_hand("30")
        self.progress(_1="80")
        old = copy.deepcopy(self.draft())
        self.assertEqual(self.edit(rid, {"0": "40"}), "")
        self.assertEqual(self.draft(), old)
        self.assertIn("80 ea of 1. Rough-in wiring was typed on it by hand", self.edit(rid, {"0": "20"}))
        self.assertEqual(self.draft(), old)

    def test_words_alone_leave_the_draft_and_its_signatures(self):
        rid = self.by_hand("30")
        self.progress()
        self.ready()
        old = copy.deepcopy(self.draft())
        self.assertEqual(self.edit(rid, {"0": "30"}, notes="Pulled wire upstairs"), "")
        self.assertEqual(self.draft(), old)
        self.assertTrue(old["approvals"])

    def test_with_the_client_it_is_left_and_said(self):
        rid = self.by_hand("30")
        self.progress()
        self.draft()["pencil_status"] = "sent"
        old = copy.deepcopy(self.draft())
        self.assertIn("it is with the client for review and still bills the quantity this job record had", self.edit(rid, {"0": "20"}))
        self.assertEqual(self.draft(), old)


class Looking(RecordCase):
    def test_naming_the_draft_changes_nothing(self):
        self.by_hand("25", 1)
        rid = self.by_hand("30")
        self.progress()
        domain.set_payapp_amounts(self.state, self.job["id"], {self.line(1)["id"]: "100"}, "Ann")
        before = json.dumps(self.state, sort_keys=True)
        self.assertEqual(self.bills(rid), self.draft()["number"])
        self.assertEqual(json.dumps(self.state, sort_keys=True), before)


if __name__ == "__main__":
    unittest.main()
