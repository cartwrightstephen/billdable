"""The Dec 23 hunt in the field-app import (field_import.py): a figure read wrong or counted twice
with nothing said, a row put on the wrong job, and Undo giving back less or more than was added."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import domain
import field_import as fi
import sov
from domain import profiles
from test_field_import import TODAY, Company, UndoTests, sheet
from test_hunt_sheets_dec23 import STYLES, book

OAK = "Oak Street Kitchen"
HEAD = "Date,Project,Employee,Hours,Cost Code,Quantity,Unit,Notes\n"


class Hunt(Company):
    def rows(self, *rows, head=HEAD, body=None):
        return self.look(sheet(head + "".join(r + "\n" for r in rows)), body)

    def one(self, *rows, **kw):
        p = self.rows(*rows, **kw)
        self.assertEqual(len(p["records"]), 1, p["left_out"])
        return p["records"][0]


class NumberTests(Hunt):
    def test_a_decimal_comma_is_never_read_as_thousands(self):
        for raw in ("7,5", "0,5", "1,50", "1,2345", "12,34,5"):
            self.assertIsNone(fi.hours_of(raw), raw)
        self.assertEqual(fi.hours_of("1,440", True), 24_000)
        p = self.rows('11/30/2026,Oak Street Kitchen,Al,"1,5",,,,')
        self.assertEqual((p["records"], p["left_out"][0]["why"]), ([], 'Its hours, "1,5", have a comma in them. Write them like 7.5.'))
        rec = self.one('11/30/2026,Oak Street Kitchen,Al,8,1,"30,5",ea,')
        self.assertEqual(rec["quantities"], [], "30,5 is not 305")
        self.assertIn("30,5 ea", rec["body"]["notes"])
        self.assertEqual(self.one('11/30/2026,Oak Street Kitchen,Al,8,1,"1,030",ea,')["quantities"][0]["add"], "1,030 ea")
        # The same file's 1,250 could be either: not read.
        rec = self.one('11/30/2026,Oak Street Kitchen,Al,8,1,"30,5",ea,', '11/30/2026,Oak Street Kitchen,Al,8,1,"1,250",ea,x')
        self.assertEqual(rec["quantities"], [])

    def test_minutes_written_as_minutes_are_not_hours(self):
        for raw, minutes, want in (("45 min", False, 750), ("8 mins", False, 133), ("30m", False, 500), ("8 hrs", True, 8000), ("8h", True, 8000), ("480", True, 8000)):
            self.assertEqual(fi.hours_of(raw, minutes), want, raw)

    def test_a_unit_that_starts_with_a_number_is_not_joined_to_the_quantity(self):
        rec = self.one("11/30/2026,Oak Street Kitchen,Al,8,1,3,100 ea,")
        self.assertEqual(rec["quantities"], [], "3 of 100 ea is not 3,100 ea")
        self.assertIn("3 x 100 ea 1", rec["body"]["notes"])

    def test_what_fits_no_one_line_or_is_a_lump_sum_stays_in_words(self):
        for row in (",Al,8,wire,30,ea,", ",Al,8,1,30,LF,", ",Al,8,Panel and feeders,1,ea,"):
            rec = self.one("11/30/2026,Oak Street Kitchen" + row)
            self.assertEqual((rec["quantities"], len(rec["warnings"])), ([], 1), row)

    def test_a_first_name_two_people_share_is_nobody_on_the_team(self):
        users = [{"id": "u1", "name": "Maria Reyes"}, {"id": "u2", "name": "Maria Lopez"}, {"id": "u3", "name": "Al Day"}, {"id": "u4", "name": "Al Day"}]
        self.assertEqual([fi._person(users, name, "")["member_id"] for name in ("Maria", "Al Day", "MARIA  lópez")], ["", "", "u2"])

    def test_a_quantity_in_words_is_kept(self):
        self.assertIn("a dozen 1", self.one("11/30/2026,Oak Street Kitchen,Al,8,1,a dozen,,")["body"]["notes"])
        self.assertNotIn("Quantities not", self.one("11/30/2026,Oak Street Kitchen,Al,8,1,0.00,ea,")["body"]["notes"])

    def test_a_dash_in_a_number_column_is_nothing(self):
        head = "Date,Project,Employee,Regular Hours,OT Hours,2nd OT Hours\n"
        p = self.look(sheet(head + "11/30/2026,Oak Street Kitchen,Al,8,-,n/a\n"), {"mapping": {"date": 0, "job": 1, "person": 2, "hours": 3, "ot_hours": 4, "dt_hours": 5}})
        self.assertEqual(p["records"][0]["crew"][0]["hours"], "8")

    def test_a_negative_part_isnt_taken_off_quietly(self):
        head = "Date,Project,Employee,Regular Hours,OT Hours\n"
        p = self.look(sheet(head + "11/30/2026,Oak Street Kitchen,Al,8,-2\n11/30/2026,Oak Street Kitchen,Bo,-8,\n"), {"mapping": {"date": 0, "job": 1, "person": 2, "hours": 3, "ot_hours": 4}})
        self.assertEqual((p["records"], {r["why"] for r in p["left_out"]}), ([], {"Its hours are less than zero. Take a correction off by hand, on the job record it corrects."}))

    def test_a_very_long_day_is_said(self):
        head = "Date,Project,Employee,In,Out\n"
        p = self.look(sheet(head + "11/30/2026,Oak Street Kitchen,Al,7:00,3:30\n"), {"mapping": {"date": 0, "job": 1, "person": 2, "start": 3, "end": 4}})
        self.assertIn("Al has 20.5 h on one day.", p["records"][0]["warnings"], "a clock with no AM or PM")

    def test_the_total_column_is_not_added_to_overtime_and_no_column_twice(self):
        s = sheet("Date,Employee,Regular Hours,OT Hours,Total Hours\n11/30/2026,Al,8,2,10\n")
        for mapping in ({"date": 0, "person": 1, "hours": 4, "ot_hours": 3}, {"date": 0, "person": 1, "hours": 2, "ot_hours": 2}, {"date": 0, "person": 1, "hours": 2, "ot_hours": 3, "dt_hours": 3}):
            with self.assertRaises(domain.GateError) as c:
                fi.clean_mapping(mapping, s)
            self.assertTrue({"ot_hours", "dt_hours"} & set(c.exception.fields), mapping)
        fi.clean_mapping({"date": 0, "person": 1, "hours": 2, "ot_hours": 3}, s)


class RowTests(Hunt):
    def test_a_subtotal_in_the_middle_of_the_file_is_left_out(self):
        good = "11/30/2026,Oak Street Kitchen,Al,8,1,30,ea,"
        for total in ("11/30/2026,Oak Street Kitchen,Al,8,Total,30,ea,", "11/30/2026,Oak Street Kitchen,Al Total,8,1,30,ea,", "11/30/2026 Total,Oak Street Kitchen,,,1,30,ea,",
                      "11/30/2026,Oak Street Kitchen,Al,8,1 Subtotal,30,ea,", "11/30/2026,Oak Street Kitchen Total,Al,8,1,30,ea,"):
            p = self.rows(good, total)
            self.assertEqual([r["why"] for r in p["left_out"]], ["It looks like a total."], total)
            self.assertEqual((p["records"][0]["crew"][0]["hours"], p["records"][0]["quantities"][0]["add"]), ("8", "30 ea"))

    def test_a_name_that_starts_like_a_total_is_a_name(self):
        rec = self.one("11/30/2026,Oak Street Kitchen,Overhead Door Co,8,Profit Center 1,,,", "11/30/2026,Oak Street Kitchen,Total Comfort Heating,6,Total station layout,,,")
        self.assertEqual([c["name"] for c in rec["crew"]], ["Overhead Door Co", "Total Comfort Heating"])

    def test_the_same_row_twice_is_said(self):
        row = "11/30/2026,Oak Street Kitchen,Al,8,1,30,ea,"
        rec = self.one(row, row)
        self.assertIn("Rows 2 and 3 say exactly the same, and each is counted. If one is a copy, take it out of the file.", rec["warnings"])

    def test_a_row_wider_than_the_names_is_said(self):
        rec = self.one("11/30/2026,Oak Street Kitchen,Al,8,1,1,200,ea,Pulled wire")   # an unquoted 1,200
        self.assertTrue(any("Row 2 has more cells than there are column names" in w for w in rec["warnings"]), rec["warnings"])
        self.assertEqual(rec["quantities"], [])

    def test_a_quote_left_open_doesnt_swallow_the_row_after(self):
        s = sheet('Date,Employee,Hours,Notes\n11/30/2026,Al,8,"6 ft\n11/30/2026,Bo,7,"7 ft\n11/30/2026,Cy,6,\n')
        self.assertEqual([r[1][1:3] for r in s["rows"]], [["Al", "8"], ["Bo", "7"], ["Cy", "6"]])
        s = sheet('Date,Employee,Hours,Notes\n11/30/2026,Al,8,"pipe 6"" long, two\nlines"\n11/30/2026,"Bo, Jr",7,6" pipe\n')
        self.assertEqual([r[1] for r in s["rows"]], [["11/30/2026", "Al", "8", 'pipe 6" long, two\nlines'], ["11/30/2026", "Bo, Jr", "7", '6" pipe']])

    def test_commas_in_the_notes_dont_hide_a_semicolon_file(self):
        s = sheet("Date;Hours;Notes\n11/30/2026;7.5;a, b, c, d, e\n11/30/2026;8;f, g, h, i\n")
        self.assertEqual(s["columns"], ["Date", "Hours", "Notes"])

    def test_time_off_in_words_is_time_off(self):
        head = "Date,Project,Employee,Hours,Time off\n"
        p = self.look(sheet(head + "11/30/2026,Oak Street Kitchen,Al,8,Vacation\n11/30/2026,Oak Street Kitchen,Bo,8,No\n"), {"mapping": {"date": 0, "job": 1, "person": 2, "hours": 3, "time_off": 4}})
        self.assertEqual([c["name"] for c in p["records"][0]["crew"]], ["Bo"])


class DateTests(Hunt):
    def test_a_day_first_file_is_said_and_its_days_arent_guessed(self):
        p = self.rows("30/11/2026,Oak Street Kitchen,Al,8,,,,", "03/11/2026,Oak Street Kitchen,Al,8,,,,", "2026-11-05,Oak Street Kitchen,Al,8,,,,")
        self.assertEqual([r["day"] for r in p["records"]], ["2026-11-05"], "not March 11")
        self.assertEqual(len(p["left_out"]), 2)
        self.assertIn("30/11/2026", p["dates"]["message"])
        # A month-first file with one bad day is still month first.
        p = self.rows("30/11/2026,Oak Street Kitchen,Al,8,,,,", "11/03/2026,Oak Street Kitchen,Al,8,,,,", "11/30/2026,Oak Street Kitchen,Al,8,,,,")
        self.assertEqual(([r["day"] for r in p["records"]], p["warnings"]), (["2026-11-03", "2026-11-30"], []))

    def test_a_range_of_days_is_not_its_first_day(self):
        p = self.rows("11/23/2026 - 11/29/2026,Oak Street Kitchen,Al,20,,,,")
        self.assertEqual((p["records"], p["left_out"][0]["why"]), ([], "It names more than one day."))

    def test_a_day_before_the_job_started_is_said(self):
        self.job["started_on"] = "2026-11-15"
        rec = self.one("11/03/2026,Oak Street Kitchen,Al,8,,,,")
        self.assertIn("This day is before the job started, Nov 15, 2026.", rec["warnings"])
        self.assertEqual(self.one("11/15/2026,Oak Street Kitchen,Al,8,,,,")["warnings"], [])


class ExcelTests(Hunt):
    def test_a_hidden_sheet_isnt_read_and_the_sheets_not_read_are_named(self):
        rows = lambda who: [["Date", "Project", "Employee", "Hours"], [(46356, 1), OAK, who, 8]]
        data = book([("Old", "hidden", rows("Hidden Hal")), ("This week", "", rows("Al")), ("Last week", "", rows("Bo"))], STYLES)
        s = fi.read_file(".xlsx", data)
        self.assertEqual(s["rows"][0][1][2], "Al")
        p = self.look(s, {"mapping": {"date": 0, "job": 1, "person": 2, "hours": 3}})
        self.assertEqual(p["warnings"], ['Only the sheet "This week" was read, not "Last week". Save another sheet as its own file to import it.'])
        self.assertEqual(p["hidden_rows"], 0)

    def test_rows_a_filter_hides_are_counted(self):
        rows = [["Date", "Project", "Employee", "Hours"]] + [[(46356, 1), OAK, who, 8] for who in ("Al", "two\nlines", "Bo", "Cy")] + [["Total"]]
        s = fi.read_file(".xlsx", book([("A", "", rows)], STYLES, hidden={3, 4, 6}))
        m = {"mapping": {"date": 0, "job": 1, "person": 2, "hours": 3}}
        p = self.look(s, m)
        self.assertEqual((p["hidden_rows"], p["records"][0]["crew"][1]["name"]), (3, "two lines"))
        self.assertIn("3 rows of this file are hidden in Excel, as a filter does. 2 of them are included below.", p["warnings"])
        p = self.look(s, {**m, "off": [p["records"][0]["key"]]})
        self.assertIn("3 rows of this file are hidden in Excel, as a filter does. None of them are included below.", p["warnings"])

    def test_a_workbook_whose_parts_dont_name_each_other(self):
        rows = lambda who: [["Date", "Project", "Employee", "Hours"], [(46356, 1), OAK, who, 8]]
        # A workbook whose parts don't name each other is read as before.
        self.assertEqual(fi.read_file(".xlsx", book([("A", "", rows("Al"))], STYLES, rels=False))["rows"][0][1][2], "Al")


class MatchTests(Hunt):
    def test_a_job_number_isnt_read_with_the_next_cell_as_a_street(self):
        self.assertEqual(fi.match_job(self.state, "", "12", "Oak Lane, Macon")[0], "")

    def test_a_guessed_job_waits_for_a_pick_with_the_guess_offered(self):
        row = "11/30/2026,Oak Street Bath,Al,8,,,,"
        p = self.rows(row)
        job = p["jobs"][0]
        self.assertEqual((job["job_id"], job["guess"], job["how"]), ("", self.job["id"], f"Looks like {OAK}. Pick it if it is."))
        self.assertEqual((p["records"], p["waiting_rows"], p["can_import"]), ([], 1, 0))
        s = sheet(HEAD + row + "\n")
        self.bring(s, {"jobs": {job["key"]: self.job["id"]}})
        again = self.rows("12/01/2026,Oak Street Bath,Al,8,,,,")["jobs"][0]
        self.assertEqual((again["job_id"], again["how"], again["guess"]), (self.job["id"], "As last time", ""), "the company's own pick is automatic")

    def test_an_exact_address_is_automatic_however_the_street_is_written(self):
        for address, how in (("12 Oak St", "Same address"), ("12 Oak Street, Decatur", "Same address"), ("12 OAK ST., Decatur, GA", "Same address"),
                             ("12 Oak", fi.LIKELY), ("12 Oak St, Macon", fi.LIKELY), ("12 Oak Avenue, Decatur", fi.LIKELY)):
            self.assertEqual(fi.match_job(self.state, "", "", address), (self.job["id"], how), address)
        self.assertEqual(fi.match_job(self.state, "", "", "400")[0], "", "a number alone is no address")
        got, how = fi.match_job(self.state, "", "", "12 Oak Avenue, Macon")
        self.assertEqual((got, how), (self.job["id"], fi.LIKELY), "the same number on another street of that name")

    def test_the_number_of_a_finished_job_wins_over_a_name_like_another(self):
        self.club.update(closed=True, contract_number="2601", name="Oak Street Kitchen phase 1")
        self.assertEqual(fi.match_job(self.state, "Oak Street", "2601", ""), ("", "Oak Street Kitchen phase 1 is finished, so it takes no new job records."))
        self.assertEqual(fi.match_job(self.state, OAK, "2601", "")[0], "")


class UntickedTests(Hunt):
    ROW = "11/30/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea,"

    def test_a_day_with_another_figure_starts_unticked_and_can_be_ticked(self):
        self.bring(sheet(HEAD + self.ROW + "\n"))
        for changed in (self.ROW.replace(",30,", ",35,"), self.ROW.replace("Reyes,8", "Reyes,9")):
            s = sheet(HEAD + changed + "\n12/01/2026,Oak Street Kitchen,Maria Reyes,8,,,,\n")
            p = self.look(s)
            self.assertEqual([(r["on"], bool(r["held"])) for r in p["records"]], [(False, True), (True, False)], changed)
            self.assertEqual((p["can_import"], p["held"]), (1, 1))
            key = p["records"][0]["key"]
            self.assertEqual([r["on"] for r in self.look(s, {"on": [key]})["records"]], [True, True])
            self.assertEqual([r["on"] for r in self.look(s, {"on": [key], "off": [key]})["records"]], [False, True])
        before = sov.field_total(self.line())
        self.bring(s)
        self.assertEqual(sov.field_total(self.line()), before, "the unticked record wasn't imported")

    def test_the_same_figures_or_someone_else_that_day_stay_ticked(self):
        self.bring(sheet(HEAD + self.ROW + "\n"))
        self.assertEqual(self.one(self.ROW)["held"], "")
        rec = self.one("11/30/2026,Oak Street Kitchen,Bo Li,8,,,,")
        self.assertEqual((rec["on"], rec["held"]), (True, ""))

    def test_a_day_a_sent_pay_app_may_bill_starts_unticked(self):
        domain.record_sov_progress(self.state, self.job["id"], {self.line()["id"]: "100"})
        UndoTests.send_draft(self)
        self.job["invoices"][-1]["period_to"] = "2026-12-05"
        rec = self.one(self.ROW)
        self.assertEqual((rec["on"], rec["held"]), (False, "Not ticked: a pay app already sent may bill this day's work. Tick it to import it anyway."))
        self.assertTrue(self.one(self.ROW.replace("11/30", "12/06"))["on"])


class RepeatTests(Hunt):
    ROW = "11/30/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea,Pulled wire"

    def test_a_changed_quantity_for_a_day_already_recorded_is_said(self):
        self.bring(sheet(HEAD + self.ROW + "\n"))
        rec = self.one(self.ROW.replace(",30,", ",35,"))
        self.assertIn("1. Rough-in wiring already has 30 ea recorded on this day; this adds 35 ea.", rec["warnings"])

    def test_a_day_typed_in_parts_is_already_recorded(self):
        for hours, qty in (("5", "10"), ("3", "20")):
            domain.save_job_record(self.state, self.job["id"], "By hand", "Ann", {"date": "2026-11-30", "today": TODAY,
                "sections": {"quantities": [{"line_id": self.line()["id"], "qty": qty}]},
                "entries": [{"section": "time_sheets", "row": 0, "crew": [{"name": "Maria Reyes", "hours": hours}]}]})
        rec = self.one(self.ROW)
        self.assertTrue(rec["crew"][0]["duplicate"] and rec["quantities"][0]["duplicate"], rec)

    def test_the_same_file_put_on_another_job_is_said(self):
        s = sheet(HEAD + self.ROW + "\n")
        self.bring(s)
        p = self.look(s, {"jobs": {self.look(s)["jobs"][0]["key"]: self.club["id"]}})
        self.assertTrue(p["can_import"])
        self.assertIn("The same rows were imported", p["warnings"][0])

    def test_a_day_a_sent_pay_app_ran_past_is_said(self):
        domain.record_sov_progress(self.state, self.job["id"], {self.line()["id"]: "100"})
        UndoTests.send_draft(self)
        inv = self.job["invoices"][-1]
        inv["period_to"] = "2026-12-05"
        rec = self.one(self.ROW)
        self.assertTrue(any(w.startswith(f"{inv['number']} ran to Dec 5, 2026 and billed 1. Rough-in wiring.") for w in rec["warnings"]), rec["warnings"])
        after = self.one(self.ROW.replace("11/30/2026", "12/06/2026"))
        self.assertEqual(after["warnings"], [])
        other = self.one("11/30/2026,Oak Street Kitchen,Maria Reyes,8,,,,")
        self.assertEqual(other["warnings"], [], "hours aren't billed by the line")


class UndoHunt(Hunt):
    FILE = HEAD + "11/30/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea,\n12/01/2026,Oak Street Kitchen,Maria Reyes,8,1,12.5,ea,\n12/01/2026,Oak Street Kitchen,Maria Reyes,1,Panel and feeders,25,%,\n"

    def test_a_draft_that_still_bills_them_is_named(self):
        entry, _ = self.bring(sheet(self.FILE))
        domain.record_sov_progress(self.state, self.job["id"], {line["id"]: sov.fmt_qty(sov.field_total(line)) for line in sov.lines(self.job)[:1]})
        number = self.job["invoices"][-1]["number"]
        self.assertEqual(fi.undo(self.state, entry["id"], "Ann")["drafts"], [f"{number} came off: nothing is left to bill."])

    def test_a_wrong_pick_isnt_remembered_after_undo(self):
        s = sheet(HEAD + "11/30/2026,The Annex,Al,8,,,,\n")
        key = self.look(s)["jobs"][0]["key"]
        entry, _ = self.bring(s, {"jobs": {key: self.club["id"]}})
        self.assertEqual(self.look(s)["jobs"][0]["how"], "As last time")
        fi.undo(self.state, entry["id"], "Ann")
        self.assertEqual((self.look(s)["jobs"][0]["job_id"], fi.suggest(self.state, s)["sure"]), ("", False))

    def test_a_file_past_the_list_is_still_a_time_sheet(self):
        with mock.patch.object(fi, "MAX_HISTORY", 1):
            for day in ("11/29/2026", "11/30/2026"):
                fi.begin(self.state, {"id": "file-" + day, "name": "t.csv", "ext": ".csv"}, "u-ann", "Ann")
                s = sheet(f"Date,Project,Employee,Hours\n{day},Oak Street Kitchen,Al,8\n")
                entry = self.state["field_imports"][-1]
                body = {"basis": self.look(s, {}, entry)["basis"]}
                fi.apply(self.state, entry["id"], s, body, [], "u-ann", "Ann", TODAY)
        self.assertEqual(len(self.state["field_imports"]), 1)
        self.assertLessEqual({"file-11/29/2026", "file-11/30/2026"}, profiles.sensitive_file_ids(self.state))


if __name__ == "__main__":
    unittest.main()
