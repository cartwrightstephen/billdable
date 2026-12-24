"""The Dec 23 hunt on job records, second round: an Edit that changes no figure leaves the record and the
draft alone, a figure is refused or said and never quietly wrong, and a pay app the client holds
keeps its number and is never emptied behind their back."""

import copy
import datetime
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve_help
import domain
import field_import as fi
import sov
from domain.daily import _beside_records
from test_field_import import TODAY, sheet
from test_money import clear_packet
from test_record_draft_dec23 import RecordCase

HEAD = "Date,Project,Employee,Hours,Cost Code,Quantity,Unit,Notes\n"
PERCENT = HEAD + "12/01/2026,Oak Street Kitchen,Maria Reyes,8,2,25%,,\n"


class Case(RecordCase):
    def last(self):
        return self.state["daily_records"][-1]["id"]

    def to_date(self, pct, n=1):
        """New job record's form on a lump sum: % done to date."""
        domain.save_job_record(self.state, self.job["id"], "By hand", "Ann",
                               {"today": TODAY, "sections": {"quantities": [{"line_id": self.line(n)["id"], "qty": pct, "to_date": True}]}}, {}, gate_over=True)
        return self.last()

    def form(self, rid, notes, **typed):
        """What the Edit form sends back (static/js/views/daily.js editPrefill and dailyBody): each
        quantity as its box showed it, a lump sum as % done to date, unless typed over (by item)."""
        rows = []
        for q in self.dr(rid)["sections"].get("quantities", []):
            line = next(l for l in sov.lines(self.job) if l["id"] == q["line_id"])
            lump = line["unit"].upper() == "LS" and line["qty_milli"] == 1000
            shown = "%g" % ((q.get("to_date_milli", q["qty_milli"]) / 10) if lump else q["qty_milli"] / 1000)
            rows.append({"line_id": line["id"], "qty": typed.get("_" + line["item"], shown), **({"to_date": True} if lump else {})})
        report = {}
        sheets = [r for r in self.job["records"] if r.get("daily_record_id") == rid and r.get("ticket_type") == "time_sheet"]
        entries = [{"section": "time_sheets", "row": 0, "record_id": r["id"],
                    "crew": [{"name": p["name"], "hours": str(p["hours_milli"] / 1000)} for p in r.get("crew", [])]} for r in sheets[-1:]]
        domain.update_job_record(self.state, self.job["id"], rid, notes, "Ann", {"today": TODAY, **({"sections": {"quantities": rows}} if rows else {}), "entries": entries}, report)
        return report.get("draft_change", "")

    def send(self):
        clear_packet(self.state, self.job)
        approve_help.approve_and_send(self.state, self.job["id"])

    def revise(self):
        sent, report = [i for i in self.job["invoices"] if i["status"] == "sent"][-1], {}
        domain.revise_sent_pay_app(self.state, self.job["id"], sent["id"], "Wrong quantity", "Ann", report=report)
        return report.get("draft_change", "")

    def clock(self):
        """Each thing done five hours after the last, so what was saved before a pay app went is told from after."""
        t = [datetime.datetime(2026, 12, 1, 12, 0, 0)]

        def now():
            t[0] += datetime.timedelta(hours=5)
            return t[0].strftime("%Y-%m-%dT%H:%M:%S+00:00")
        return mock.patch.object(domain, "utcnow", now)

    def all_from_records(self):
        """Every line's field total is what the job's records added, with nothing beside them."""
        self.assertEqual(set(_beside_records(self.state, self.job, {l["id"] for l in sov.lines(self.job)}).values()), {0})


class WordsOnly(Case):
    def test_an_imported_percent_keeps_its_quantity_and_the_draft(self):
        self.bring(sheet(PERCENT))
        rid = self.last()
        self.assertEqual(self.dr(rid)["sections"]["quantities"], [{"line_id": self.line(1)["id"], "qty_milli": 250}], "a step, with no % to date")
        self.progress()
        before = copy.deepcopy((self.draft(), self.job["sov"], self.dr(rid)["sections"], self.dr(rid)["quantities_added"]))
        self.assertEqual(self.form(rid, "Imported. A typo in the words fixed"), "")
        self.assertEqual((self.draft(), self.job["sov"], self.dr(rid)["sections"], self.dr(rid)["quantities_added"]), before)
        self.assertEqual(self.dr(rid)["notes"], "Imported. A typo in the words fixed")

    def test_under_a_later_percent_to_date_it_isnt_refused(self):
        self.bring(sheet(PERCENT))
        rid = self.last()
        self.to_date("60")
        self.assertEqual(self.form(rid, "Typo fixed"), "")
        self.assertEqual((sov.field_total(self.line(1)), self.dr(rid)["quantities_added"][0]["qty_milli"]), (600, 250))

    def test_the_time_it_was_saved_stays_unless_the_day_changes(self):
        rid = self.by_hand("30")
        self.dr(rid)["at"] = f"{self.dr(rid)['day']}T21:15:00+00:00"
        at = self.dr(rid)["at"]
        self.edit(rid, {"0": "30"}, notes="The words changed")
        self.assertEqual(self.dr(rid)["at"], at)

    def test_the_imported_percent_can_still_be_changed_either_way(self):
        for typed, total in (("40", 400), ("10", 100)):
            self.setUp()
            self.bring(sheet(PERCENT))
            rid = self.last()
            self.form(rid, "Counted again", _2=typed)
            self.assertEqual((sov.field_total(self.line(1)), self.dr(rid)["quantities_added"][0]["qty_milli"]), (total, total))
            self.all_from_records()


class CorrectedByHand(Case):
    def test_a_quantity_changed_after_a_correction_is_refused_as_delete_is(self):
        rid = self.by_hand("30")
        self.correct("5")
        self.refused(lambda: self.edit(rid, {"0": "29"}), "can't be changed yet, and nothing was changed", "its field total was changed by hand since, and is now 5 ea",
                     "Set it back to 30 ea with Correct field total")
        self.refused(lambda: self.edit(rid), "Set it back to 30 ea")   # the quantity taken off the record
        self.correct("30")
        self.edit(rid, {"0": "29"})
        self.assertEqual(sov.field_total(self.line()), 29_000)

    def test_the_words_and_another_line_can_still_be_changed(self):
        rid = self.by_hand("30")
        self.correct("5")
        self.edit(rid, {"0": "30"}, notes="The words changed")
        self.assertEqual((sov.field_total(self.line()), self.dr(rid)["notes"]), (5_000, "The words changed"))
        self.edit(rid, {"0": "30", "1": "25"})
        self.assertEqual((sov.field_total(self.line()), sov.field_total(self.line(1))), (5_000, 250), "the corrected line is left as corrected")
        self.refused(lambda: self.delete(rid), "Set it back to 30 ea")   # the correction is still known


class PercentToDate(Case):
    def test_deleting_an_earlier_record_leaves_the_line_where_the_later_one_says(self):
        first, second = self.to_date("25"), self.to_date("60")
        self.progress()
        draft = copy.deepcopy(self.draft())
        self.assertEqual(self.delete(first), "")
        self.assertEqual((sov.field_total(self.line(1)), self.line(1)["done_milli"], self.draft()), (600, 600, draft))
        self.assertEqual(self.dr(second)["sections"]["quantities"], [{"line_id": self.line(1)["id"], "qty_milli": 600, "to_date_milli": 600}])
        shown = next(r for r in self.job["records"] if r.get("daily_record_id") == second)
        self.assertIn("Panel and feeders 60% done to date (+60%)", shown["label"])
        self.assertIn("60% done to date (+60%)", shown["note"])
        self.all_from_records()
        self.assertIn("came off", self.delete(second))
        self.assertEqual(sov.field_total(self.line(1)), 0)

    def test_the_latest_record_takes_its_own_step_off(self):
        self.to_date("25")
        self.delete(self.to_date("60"))
        self.assertEqual(sov.field_total(self.line(1)), 250)

    def test_an_imported_step_under_it_and_an_edit_of_the_earlier_record(self):
        self.bring(sheet(PERCENT))
        step = self.last()
        self.to_date("60")
        self.delete(step)
        self.assertEqual(sov.field_total(self.line(1)), 600)
        self.all_from_records()
        self.setUp()
        first, second = self.to_date("25"), self.to_date("60")
        self.form(first, "It was 70", _2="70")
        self.assertEqual((sov.field_total(self.line(1)), self.dr(first)["sections"]["quantities"][0], self.dr(second)["sections"]["quantities"][0]["qty_milli"]),
                         (700, {"line_id": self.line(1)["id"], "qty_milli": 100, "to_date_milli": 700}, 600))
        self.all_from_records()


    def test_undo_import_under_a_later_percent_and_the_later_record_then_edited(self):
        entry, _ = self.bring(sheet(PERCENT))
        later = self.to_date("60")
        self.undo(entry)
        self.assertEqual((sov.field_total(self.line(1)), self.dr(later)["sections"]["quantities"][0]["qty_milli"], self.dr(later)["quantities_added"][0]["qty_milli"]), (600, 600, 600))
        self.all_from_records()
        self.form(later, "Counted again", _2="40")
        self.assertEqual((sov.field_total(self.line(1)), self.dr(later)["sections"]["quantities"][0]), (400, {"line_id": self.line(1)["id"], "qty_milli": 400, "to_date_milli": 400}))
        self.all_from_records()

    def test_a_step_partly_under_a_percent_comes_off_down_to_it(self):
        first = self.to_date("80")
        entry, _ = self.bring(sheet(PERCENT))   # 25% on 80%: 20 fits
        step = self.last()
        self.form(first, "It was 30", _2="30")   # the 20 imported and 10 more
        self.form(step, "Saved again")   # the other 5 fits now
        self.assertEqual(sov.field_total(self.line(1)), 350)
        self.undo(entry)
        self.assertEqual((sov.field_total(self.line(1)), self.dr(first)["sections"]["quantities"][0]), (300, {"line_id": self.line(1)["id"], "qty_milli": 300, "to_date_milli": 300}))
        self.all_from_records()

    def test_a_percent_corrected_by_hand_since_holds_nothing_up(self):
        self.to_date("60")
        self.correct("50", 1)
        entry, _ = self.bring(sheet(PERCENT))
        self.assertEqual(sov.field_total(self.line(1)), 750)
        self.undo(entry)
        self.assertEqual(sov.field_total(self.line(1)), 500, "the correction stands, not the 60 from before it")

    def test_a_step_added_by_an_edit_after_the_percent_comes_off_whole(self):
        with self.clock():
            domain.save_job_record(self.state, self.job["id"], "Rain, no work", "Ann", {"today": TODAY}, {}, gate_over=True)
            plain = self.last()
            self.to_date("60")
            self.edit(plain, {"1": "10"})   # % done today: a step on top of the 60
            self.assertEqual(sov.field_total(self.line(1)), 700)
            self.delete(plain)
            self.assertEqual(sov.field_total(self.line(1)), 600)
            self.all_from_records()


class BackForRevision(Case):
    def revised(self):
        rid = self.by_hand("30")
        self.progress()
        self.send()
        self.revise()
        self.assertEqual([(i["number"], i["status"], len(i["revisions"])) for i in self.job["invoices"]], [("PA-PINE-01", "awaiting_approval", 1)])
        return rid

    def test_the_only_record_it_bills_cant_be_deleted_or_emptied(self):
        with self.clock():
            rid = self.revised()
            words = ("PA-PINE-01 went to the client and is back as a draft to revise", "would leave nothing on it to bill", "Delete draft")
            self.refused(lambda: self.delete(rid), "Deleting this job record", *words)
            self.refused(lambda: self.edit(rid), "Changing these quantities", *words)
            self.refused(lambda: self.correct("0"), "This correction", *words)
            self.assertEqual(self.edit(rid, {"0": "20"}), f"PA-PINE-01 went from $1,397.25 to {domain.money(self.draft()['amount_cents'])}.")
            self.assertEqual((self.draft()["number"], len(self.draft()["revisions"])), ("PA-PINE-01", 1), "less to bill keeps its number and what went")

    def test_an_import_it_bills_cant_be_undone(self):
        with self.clock():
            entry, _ = self.bring(sheet(HEAD + "12/01/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea,\n"))
            self.progress()
            self.send()
            self.revise()
            self.refused(lambda: self.undo(entry), "Undoing this import", "would leave nothing on it to bill")

    def test_its_number_goes_to_no_other_pay_app(self):
        with self.clock():
            self.revised()
            draft = self.draft()
            draft.update(status="void", replaced=True)   # as a redraft with nothing left to bill left it, before this was refused
            self.assertEqual(domain._next_number(self.job), "PA-PINE-02")
            self.by_hand("12")
            self.progress()
            self.assertEqual(self.draft()["number"], "PA-PINE-02")
            self.assertEqual(domain._next_number(self.job, draft), "PA-PINE-03", "only while it makes way for the draft in its place")


class OverTheSchedule(Case):
    def test_saved_again_once_there_is_room_it_is_all_counted(self):
        first = self.by_hand("300")
        domain.save_job_record(self.state, self.job["id"], "More", "Ann", {"today": TODAY, "over_ok": True, "sections": {"quantities": [{"line_id": self.line()["id"], "qty": "200"}]}}, {}, gate_over=True)
        rid = self.last()
        self.assertEqual((self.dr(rid)["quantities_added"][0]["qty_milli"], sov.field_total(self.line())), (100_000, 400_000))
        self.assertIn("100 ea is over the schedule and wasn't added", self.dr(rid)["quantities_not_applied"])
        self.delete(first)
        self.assertEqual(sov.field_total(self.line()), 100_000)
        self.edit(rid, {"0": "200"}, notes="More")
        self.assertEqual((self.dr(rid)["quantities_added"][0]["qty_milli"], sov.field_total(self.line()), self.dr(rid).get("quantities_not_applied")), (200_000, 200_000, None))
        self.assertNotIn("Not added", next(r for r in self.job["records"] if r.get("daily_record_id") == rid)["note"])
        self.all_from_records()

    def test_still_over_it_isnt_asked_again_and_nothing_moves(self):
        self.by_hand("300")
        domain.save_job_record(self.state, self.job["id"], "More", "Ann", {"today": TODAY, "over_ok": True, "sections": {"quantities": [{"line_id": self.line()["id"], "qty": "200"}]}}, {}, gate_over=True)
        rid = self.last()
        note = self.dr(rid)["quantities_not_applied"]
        self.edit(rid, {"0": "200"}, notes="The words changed")
        self.assertEqual((self.dr(rid)["quantities_added"][0]["qty_milli"], sov.field_total(self.line()), self.dr(rid)["quantities_not_applied"]), (100_000, 400_000, note))

    def test_once_a_pay_app_went_only_the_words_change(self):
        with self.clock():
            first = self.by_hand("300")
            domain.save_job_record(self.state, self.job["id"], "More", "Ann", {"today": TODAY, "over_ok": True, "sections": {"quantities": [{"line_id": self.line()["id"], "qty": "200"}]}}, {}, gate_over=True)
            rid = self.last()
            self.progress()
            self.send()
            before = copy.deepcopy((self.job["sov"], self.dr(rid)["quantities_added"], self.dr(rid)["quantities_not_applied"]))
            self.edit(rid, {"0": "200"}, notes="The words changed")
            self.assertEqual((self.job["sov"], self.dr(rid)["quantities_added"], self.dr(rid)["quantities_not_applied"]), before)
            self.assertTrue(first)


    def over(self, qty="200", n=0, **more):
        rows = [{"line_id": self.line(n)["id"], "qty": qty}] + [{"line_id": self.line(int(k[1:]))["id"], "qty": v} for k, v in more.items()]
        domain.save_job_record(self.state, self.job["id"], "More", "Ann", {"today": TODAY, "over_ok": True, "sections": {"quantities": rows}}, {}, gate_over=True)
        return self.last()

    def test_changing_another_line_keeps_what_the_note_says_of_this_one(self):
        self.by_hand("300")
        rid = self.over(_1="10")
        self.edit(rid, {"0": "200", "1": "20"})
        self.assertIn("100 ea is over the schedule and wasn't added", self.dr(rid)["quantities_not_applied"])
        self.assertEqual((sov.field_total(self.line()), sov.field_total(self.line(1))), (400_000, 200))
        self.all_from_records()

    def test_one_none_of_which_fitted_is_tried_again_but_not_past_a_correction(self):
        first = self.by_hand("400")
        rid = self.over("50")
        self.assertEqual(self.dr(rid)["quantities_added"], [])
        self.correct("350")   # counted by hand, this record's work and all
        self.edit(rid, {"0": "50"}, notes="The words changed")
        self.assertEqual((sov.field_total(self.line()), self.dr(rid)["quantities_added"]), (350_000, []))
        self.correct("400")
        self.edit(first, {"0": "300"})
        self.edit(rid, {"0": "50"}, notes="The words changed")
        self.assertEqual((sov.field_total(self.line()), self.dr(rid).get("quantities_not_applied")), (350_000, None))
        self.all_from_records()

    def test_a_correction_on_a_line_left_alone_doesnt_hold_up_another(self):
        self.by_hand("300")
        rid = self.over(_1="10")
        self.correct("350")
        self.edit(rid, {"0": "200", "1": "20"})
        self.assertEqual((sov.field_total(self.line()), sov.field_total(self.line(1))), (350_000, 200))

    def test_a_percent_to_date_never_lowers_a_line_that_is_past_it(self):
        self.to_date("20")
        domain.mark_done(self.state, self.job["id"], "Ann")
        rid = self.to_date("60")
        domain.undo_mark_done(self.state, self.job["id"], "Ann")
        later = self.to_date("80")
        self.form(rid, "The words changed")
        self.assertEqual((sov.field_total(self.line(1)), self.dr(rid)["quantities_added"]), (800, []))
        self.assertTrue(self.dr(rid)["quantities_not_applied"])
        self.delete(later)
        self.form(rid, "The words changed again")
        self.assertEqual((sov.field_total(self.line(1)), self.dr(rid)["quantities_added"][0]["qty_milli"], self.dr(rid).get("quantities_not_applied")), (600, 400, None))
        self.all_from_records()


class AddedByAnEdit(Case):
    def test_quantities_an_edit_added_after_a_pay_app_went_can_be_corrected_and_deleted(self):
        with self.clock():
            domain.save_job_record(self.state, self.job["id"], "Rain, no work", "Ann", {"today": TODAY}, {}, gate_over=True)
            plain = self.last()
            billed = self.by_hand("10")
            self.progress()
            self.send()
            self.edit(plain, {"0": "300"}, notes="Pulled wire after all")   # 30 was meant
            self.assertEqual(sov.field_total(self.line()), 310_000)
            self.edit(plain, {"0": "30"}, notes="Pulled wire after all")
            self.assertEqual(sov.field_total(self.line()), 40_000)
            self.refused(lambda: self.edit(billed, {"0": "9"}), "may be billed on PA-PINE-01")
            self.delete(plain)
            self.assertEqual(sov.field_total(self.line()), 10_000)

    def test_a_pay_app_sent_after_the_edit_still_holds_them(self):
        with self.clock():
            domain.save_job_record(self.state, self.job["id"], "Rain, no work", "Ann", {"today": TODAY}, {}, gate_over=True)
            plain = self.last()
            self.edit(plain, {"0": "30"})
            self.progress()
            self.send()
            self.refused(lambda: self.edit(plain, {"0": "20"}), "may be billed on PA-PINE-01")
            self.refused(lambda: self.delete(plain), "may be billed on PA-PINE-01")


class TwoTimeSheets(Case):
    def test_an_edit_keeps_the_time_sheet_the_form_doesnt_hold(self):
        self.bring(sheet(HEAD + "".join(f"12/01/2026,Oak Street Kitchen,Person {i},8,,,,\n" for i in range(60))))
        rid = self.last()
        sheets = lambda: [(r["label"], r["hours_milli"]) for r in self.job["records"] if r.get("ticket_type") == "time_sheet"]
        self.assertEqual(sheets(), [("Time sheet: 50 crew, 400 h", 400_000), ("Time sheet: 10 crew, 80 h", 80_000)])
        self.form(rid, "A typo in the words fixed")
        self.assertEqual(sheets(), [("Time sheet: 50 crew, 400 h", 400_000), ("Time sheet: 10 crew, 80 h", 80_000)])
        self.assertEqual(self.dr(rid)["crew_count"], 60)
        self.assertNotIn("taking off", self.state["audit"][-1]["detail"])

    def test_the_one_the_form_holds_emptied_is_the_one_that_goes(self):
        self.bring(sheet(HEAD + "".join(f"12/01/2026,Oak Street Kitchen,Person {i},8,,,,\n" for i in range(60))))
        rid = self.last()
        domain.update_job_record(self.state, self.job["id"], rid, "No hours for the last ten", "Ann", {"today": TODAY, "entries": []})
        self.assertEqual([r["label"] for r in self.job["records"] if r.get("ticket_type") == "time_sheet"], ["Time sheet: 50 crew, 400 h"])
        self.assertEqual(self.dr(rid)["crew_count"], 50)


class LongNotes(Case):
    def test_a_day_with_more_notes_than_an_entry_takes_isnt_saved_again(self):
        s = sheet(HEAD + f"12/01/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea,{'word ' * 2000}\n"
                  + f"12/01/2026,Oak Street Kitchen,Sam Cole,8,,,,{'more ' * 300}\n")
        self.bring(s)
        self.assertTrue(self.state["daily_records"][-1]["notes"].endswith("(cut here: the rest is in the file)"))
        again = self.look(s)["records"][0]
        self.assertEqual((again["nothing_new"], again["body"]), (True, {}))
        with self.assertRaisesRegex(domain.GateError, "nothing to import"):
            self.bring(s)
        self.assertEqual(len(self.state["daily_records"]), 1)

    def test_a_note_the_file_adds_later_is_still_new(self):
        self.bring(sheet(HEAD + f"12/01/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea,{'word ' * 2000}\n"))
        more = self.look(sheet(HEAD + f"12/01/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea,{'word ' * 2000}\n"
                               + "12/01/2026,Oak Street Kitchen,Maria Reyes,,,,,Inspector came at noon\n"))["records"][0]
        self.assertIn("Inspector came at noon", more["body"]["notes"])


class TheDayItIsFor(Case):
    def test_the_audit_of_a_deletion_names_the_records_own_day(self):
        domain.save_job_record(self.state, self.job["id"], "Evening entry", "Ann", {"today": "2026-12-22"}, {}, gate_over=True)
        rec = self.state["daily_records"][-1]
        rec.update(day="2026-12-22", at="2026-12-23T02:10:00+00:00")   # 9:10 pm US Eastern on Dec 22
        domain.delete_job_record(self.state, self.job["id"], rec["id"], "Ann")
        self.assertEqual(self.state["audit"][-1]["detail"], "Ann deleted the job record of 2026-12-22.")


class SavedOnce(Case):
    def body(self, qty="30"):
        return {"today": TODAY, "sections": {"quantities": [{"line_id": self.line()["id"], "qty": qty}]}}

    def save(self, notes="Pulled wire", qty="30", actor="Ann", **also):
        """Whether it was refused as saved already."""
        try:
            domain.save_job_record(self.state, self.job["id"], notes, actor, {**self.body(qty), **also}, {}, gate_over=True, once=True)
        except domain.GateError as e:
            self.assertTrue(e.extra["saved_before"])
            self.assertIn("already saved a few minutes ago, so it wasn't saved again", str(e))
            self.assertIn("choose Add another", e.fields["notes"])
            return True
        return False

    def test_the_same_form_sent_again_is_the_same_save(self):
        self.assertFalse(self.save())
        before = json.dumps(self.state, sort_keys=True)
        self.assertTrue(self.save(), "the answer to the first was lost, and Save was pressed again")
        self.assertEqual(json.dumps(self.state, sort_keys=True), before)
        self.assertEqual(sov.field_total(self.line()), 30_000)

    def test_a_second_one_just_like_it_is_saved_when_said(self):
        self.save()
        self.assertFalse(self.save(again=True))
        self.assertEqual((len(self.state["daily_records"]), sov.field_total(self.line())), (2, 60_000))
        self.assertTrue(self.save(), "and that save sent again isn't a third")

    def test_someone_elses_save_between_doesnt_hide_it(self):
        self.save()
        self.assertFalse(self.save(notes="Bo's own", actor="Bo"))
        self.assertTrue(self.save())
        self.assertEqual(len(self.state["daily_records"]), 2)

    def test_anything_different_is_a_new_record(self):
        self.save()
        self.assertFalse(self.save(notes="Pulled more wire"))
        self.assertFalse(self.save(qty="31"))
        self.assertFalse(self.save(qty="31", actor="Bo"))
        self.assertEqual(len(self.state["daily_records"]), 4)

    def test_later_or_after_it_was_deleted_or_edited_it_is_saved(self):
        self.save()
        self.job["record_saved"]["Ann"]["at"] = "2026-12-01T00:00:00+00:00"
        self.assertFalse(self.save())
        self.delete(self.last())
        self.assertFalse(self.save())
        self.edit(self.last(), {"0": "30"}, notes="Changed")
        self.assertFalse(self.save())
        self.assertEqual(len(self.state["daily_records"]), 3)

    def test_an_import_and_a_script_save_what_they_are_given(self):
        for _ in range(2):
            domain.save_job_record(self.state, self.job["id"], "Pulled wire", "Ann", self.body(), {}, gate_over=True)
        self.assertEqual(len(self.state["daily_records"]), 2)


class WorkMarkedDone(Case):
    def test_a_quantity_cant_be_changed_while_every_line_counts_as_done(self):
        rid = self.by_hand("30")
        self.by_hand("10")
        domain.mark_done(self.state, self.job["id"], "Ann")
        self.refused(lambda: self.edit(rid, {"0": "20"}), "The work is marked done", "Press Undo done first")
        self.edit(rid, {"0": "30"}, notes="The words changed")
        domain.undo_mark_done(self.state, self.job["id"], "Ann")
        self.assertEqual(sov.field_total(self.line()), 40_000)
        self.edit(rid, {"0": "20"})
        self.assertEqual(sov.field_total(self.line()), 30_000)


class RevisedAfterACorrection(Case):
    def sent(self, qty="30"):
        self.by_hand(qty)
        self.progress()
        self.send()

    def test_a_total_corrected_below_what_it_billed_is_what_it_bills_once_revised(self):
        with self.clock():
            self.by_hand("10", 1)
            self.sent()
            domain.correct_field_total(self.state, self.job["id"], self.line()["id"], "5", "Counted again", "Ann", below_billed=True)
            said = self.revise()
            draft = self.draft()
            self.assertRegex(said, r"^PA-PINE-01 went from \$[\d,.]+ to \$[\d,.]+: it bills the field totals corrected since it was sent\.$")
            self.assertEqual((draft["number"], len(draft["revisions"]), draft["sov_sheet"][0]["qty_milli_to_date"], self.line()["done_milli"]), ("PA-PINE-01", 1, 5_000, 5_000))
            self.assertIn("replaced at the field totals corrected since it went", " ".join(a["detail"] for a in self.state["audit"][-4:]))

    def test_with_nothing_else_to_bill_it_stays_as_it_went_and_says_so(self):
        with self.clock():
            self.sent()
            domain.correct_field_total(self.state, self.job["id"], self.line()["id"], "0", "None of it was done", "Ann", below_billed=True)
            said = self.revise()
            self.assertEqual(said, self.state["audit"][-1]["detail"])
            draft = self.draft()
            self.assertEqual((draft["number"], draft["sov_sheet"][0]["qty_milli_to_date"]), ("PA-PINE-01", 30_000))
            self.assertEqual(self.state["audit"][-1]["detail"], "PA-PINE-01 still bills 30 ea of 1. Rough-in wiring, where the field total is now 0 ea. "
                             "Lowering it would leave nothing to bill, so it is as it went. Enter the right quantities on it, or use Delete draft to withdraw it.")

    def test_more_recorded_since_waits_for_progress_pay_app(self):
        with self.clock():
            self.sent()
            self.by_hand("20")
            self.correct("45")
            self.assertEqual(self.line()["done_milli"], 45_000)
            self.revise()
            draft = self.draft()
            self.assertEqual((draft["sov_sheet"][0]["qty_milli_to_date"], self.line()["done_milli"], sov.field_total(self.line())), (30_000, 30_000, 45_000))
            self.assertEqual(sov.this_period(self.job, skip=draft)["total_cents"], draft["gross_cents"], "the draft and the lines say the same")
            self.progress()
            self.assertEqual(self.draft()["sov_sheet"][0]["qty_milli_to_date"], 45_000)


if __name__ == "__main__":
    unittest.main()
