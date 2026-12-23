"""Daily logs and time sheets from another field app (field_import.py): what each app's columns are
read as, the job records a file makes, duplicates, picks, the schedule of values, undo and who may.
The files in testdata/field-apps are modelled on the apps' published columns, not real exports."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve_help  # noqa: E402
import domain
import field_import as fi
import importer
import sov
from test_accounts import ServerCase
from test_import_export import sov_job
from test_import_http import xlsx_bytes
from test_money import clear_packet, new_job, new_state

SAMPLES = ROOT / "testdata" / "field-apps"
TODAY = "2026-12-22"
USERS = [{"id": "u-maria", "name": "Maria Reyes", "email": "maria@example.com"}, {"id": "u-ann", "name": "Ann Owner", "email": "ann@example.com"}]


def sheet(text):
    return fi.read(text)


def sample(name):
    return fi.read(fi.text_of(".csv", (SAMPLES / name).read_bytes()))


class Company(unittest.TestCase):
    def setUp(self):
        self.state = new_state()
        self.job = self.named(sov_job(self.state), "Oak Street Kitchen", "12 Oak St, Decatur, GA")
        self.club = self.named(new_job(self.state), "Mill Creek Clubhouse", "400 Mill Creek Rd, Marietta, GA")

    @staticmethod
    def named(job, name, address):
        job["name"], job["address"] = name, address
        return job

    def begin(self, name="export.csv"):
        entry, _ = fi.begin(self.state, {"id": "file-" + name, "name": name, "ext": ".csv"}, "u-ann", "Ann")
        return entry

    def look(self, s, body=None, entry=None):
        return fi.preview(self.state, entry or {"id": "fim-x", "name": "export.csv"}, s, body or {}, USERS, TODAY)

    def bring(self, s, body=None):
        entry = self.begin()
        body = dict(body or {})
        body["basis"] = self.look(s, body, entry)["basis"]
        return entry, fi.apply(self.state, entry["id"], s, body, USERS, "u-ann", "Ann", TODAY)

    def line(self, n=0):
        return sov.lines(self.job)[n]


class CellTests(unittest.TestCase):
    def test_days(self):
        for raw, want in (("11/30/2026", "2026-11-30"), ("2026-11-30T07:00:00Z", "2026-11-30"), ("1/2/26 7:00 AM", "2026-01-02"), ("Mon, Nov 30, 2026", "2026-11-30"),
                          ("30 Nov 2026", "2026-11-30"), ("46356", "2026-11-30"), ("13/40/2026", ""), ("Monday", ""), ("", ""), ("2/30/2026", "")):
            self.assertEqual(fi.day_of(raw), want, raw)

    def test_hours(self):
        for raw, want in (("8", 8000), ("7.75", 7750), ("7:45", 7750), ("7h 45m", 7750), ("8 hrs", 8000), ("0", 0), ("eight", None), ("NaN", None), ("1e999", None), ("-2", -2000)):
            self.assertEqual(fi.hours_of(raw), want, raw)
        self.assertEqual(fi.hours_of("435", True), 7250)

    def test_names(self):
        self.assertEqual(fi.names_of("Reyes, Maria"), ["Maria Reyes"])
        self.assertEqual(fi.names_of("101 - Reyes, Maria"), ["Maria Reyes"])
        self.assertEqual(fi.names_of("Acme Electric, Inc."), ["Acme Electric, Inc."])
        self.assertEqual(fi.names_of("Maria Reyes, Ben Okafor", True), ["Maria Reyes", "Ben Okafor"])
        self.assertEqual(fi.names_of(" "), [])


class ReadTests(unittest.TestCase):
    def test_title_lines_above_the_names_and_other_delimiters(self):
        s = sheet("Weekly report\nExported by Al\n\nDate;Employee;Hours\n11/30/2026;Al;8\n")
        self.assertEqual((s["columns"], s["rows"]), (["Date", "Employee", "Hours"], [(5, ["11/30/2026", "Al", "8"])]))

    def test_a_quote_left_open_loses_no_rows(self):
        body = "Date,Employee,Hours,Notes\n" + '11/30/2026,Al,8,"6 ft\n' + "".join(f"11/30/2026,P{n},8,\n" for n in range(200))
        self.assertEqual(len(sheet(body)["rows"]), 201)
        self.assertEqual(sheet('Date,Employee,Hours,Notes\n11/30/2026,Al,8,"two\nlines"\n')["rows"][0][1][3], "two\nlines")

    def test_limits_are_said(self):
        s = sheet("Date,Employee,Hours\n" + "11/30/2026,Al,8\n" * (fi.MAX_ROWS + 5))
        self.assertEqual((len(s["rows"]), s["more"]), (fi.MAX_ROWS, True))
        self.assertFalse(sheet("Date,Employee,Hours\n" + "11/30/2026,Al,8\n" * fi.MAX_ROWS)["more"])
        rows = [["Date", "Employee", "Hours"]] + [[46356, "Al", 8]] * (fi.MAX_ROWS + 5)
        self.assertTrue(sheet(fi.text_of(".xlsx", xlsx_bytes(rows)))["more"])

    def test_encodings_and_files_that_arent_sheets(self):
        text = "Date,Employee,Hours\n11/30/2026,José Núñez,8\n"
        for data in (text.encode("utf-8-sig"), text.encode("utf-16"), text.encode("cp1252")):
            self.assertEqual(sheet(fi.text_of(".csv", data))["rows"][0][1][1], "José Núñez")
        for ext, data in ((".pdf", b"%PDF"), (".xlsx", b"PK nope"), (".csv", b"a\x00b")):
            with self.assertRaises(domain.GateError):
                fi.text_of(ext, data)
        for text in ("", "\n\n", "Date,Employee,Hours\n"):
            with self.assertRaises(domain.GateError):
                sheet(text)

    def test_a_crafted_file_is_read_in_bounded_time(self):
        import time
        start = time.monotonic()
        state = new_state()
        new_job(state)
        s = sheet("Date,Employee,Hours,Project\n" + "".join(f"11/30/2026,Al,8,{'1' * 5000}{n}\n" for n in range(150)))
        fi.preview(state, {"id": "x", "name": "x"}, s, {"mapping": {"date": 0, "person": 1, "hours": 2, "job": 3}}, [], TODAY)
        sheet('"a\n' * 20_000)
        self.assertLess(time.monotonic() - start, 6)


class PresetTests(Company):
    def test_each_sample_is_told_apart(self):
        for name, app in (("raken-time-cards", "raken"), ("clockshark-csv-export", "clockshark"), ("heavyjob-employee-detail", "heavyjob_hours"),
                          ("heavyjob-cost-code-detail", "heavyjob_quantities"), ("jobber-visits", "jobber_visits"), ("other-app-daily-log", "")):
            guess = fi.suggest(self.state, sample(name + ".csv"))
            self.assertEqual((guess["app"], guess["sure"]), (app, bool(app)), name)

    def test_raken(self):
        p = self.look(sample("raken-time-cards.csv"))
        self.assertEqual([(r["job"], r["day"]) for r in p["records"]], [("Oak Street Kitchen", "2026-11-30"), ("Mill Creek Clubhouse", "2026-12-01")])
        first = p["records"][0]
        self.assertEqual([(c["name"], c["hours"], c["member"]) for c in first["crew"]], [("Maria Reyes", "9.5", True), ("Ben Okafor", "8", False)],
                         "a person's rows on one job and day are one row, regular and overtime together")
        self.assertIn("Hours by cost code: 26-100 Rough-in wiring 16 h; 26-200 Panel and feeders 1.5 h", first["body"]["notes"])
        self.assertIn("Maria Reyes: Waited on the drywall crew until 9", first["body"]["notes"])

    def test_clockshark_minutes_and_time_off(self):
        p = self.look(sample("clockshark-csv-export.csv"))
        self.assertEqual([(c["name"], c["hours"]) for c in p["records"][0]["crew"]], [("Maria Reyes", "8"), ("Ben Okafor", "7.25")])
        self.assertEqual([(r["n"], r["why"]) for r in p["left_out"]], [(4, "It is time off, not work on a job.")])

    def test_heavyjob_hours_and_quantities(self):
        p = self.look(sample("heavyjob-employee-detail.csv"))
        self.assertEqual([(c["name"], c["hours"]) for c in p["records"][0]["crew"]], [("Maria Reyes", "9.5"), ("Ben Okafor", "8")], "All Hours, not regular plus all")
        self.assertEqual(p["left_out"][0]["why"], "It looks like a total.")
        s = sample("heavyjob-cost-code-detail.csv")
        p = self.look(s)
        self.assertEqual((p["waiting_rows"], p["can_import"], p["records"]), (3, 0, []), "a job code Duracash doesn't know waits for a pick")
        p = self.look(s, {"jobs": {p["jobs"][0]["key"]: self.job["id"]}})
        self.assertEqual([[q["add"] for q in r["quantities"]] for r in p["records"]], [["40 ea"], ["25 ea"]])
        self.assertIn("Quantities not on the schedule of values: 1 LS 26-900 Site clean-up", p["records"][0]["body"]["notes"])
        self.assertIn("stays in the diary entry", p["records"][0]["warnings"][0])

    def test_jobber_visit_for_two_people_is_not_split(self):
        p = self.look(sample("jobber-visits.csv"))
        by_job = {r["job"]: r for r in p["records"]}
        self.assertEqual([(c["name"], c["hours"]) for c in by_job["Oak Street Kitchen"]["crew"]], [("Maria Reyes", "7.75")])
        shared = by_job["Mill Creek Clubhouse"]
        self.assertEqual(shared["crew"], [])
        self.assertIn("Maria Reyes and Ben Okafor: 3 h together", shared["body"]["notes"])
        self.assertIn("for Maria Reyes and Ben Okafor together", shared["warnings"][0])

    def test_a_preset_missing_a_column_it_needs_asks(self):
        guess = fi.suggest(self.state, sheet("Date,Cost Code,Regular Hours,All Hours\n11/30/2026,1,8,8\n"))
        self.assertEqual((guess["app"], guess["sure"]), ("heavyjob_hours", False))


class MappingTests(Company):
    MAP = {"date": 0, "job": 1, "person": 2, "hours": 3, "description": 4, "quantity": 5, "unit": 6, "weather": 7, "deliveries": 8}

    def test_any_other_file_by_its_columns(self):
        p = self.look(sample("other-app-daily-log.csv"), {"mapping": self.MAP})
        rec = p["records"][0]
        self.assertEqual([(q["line"], q["add"]) for q in rec["quantities"]], [("1. Rough-in wiring", "30 ea")])
        self.assertEqual((rec["body"]["weather"], rec["body"]["weather_note"], rec["body"]["deliveries"]), ("Cloudy", "Overcast, 48F", "3 boxes of MC cable"))
        self.assertEqual([(j["text"], j["rows"], bool(j["job_id"])) for j in p["jobs"]], [("The Annex", 1, False), ("Oak Street Kitchen", 2, True)])
        self.assertEqual([(r["n"], r["why"]) for r in p["left_out"]], [(5, '"not a day" isn\'t a date.')])

    def test_a_mapping_needs_a_day_and_something_said(self):
        s = sample("other-app-daily-log.csv")
        for mapping, field in (({}, "date"), ({"date": 0}, "hours"), ({"date": 0, "hours": 3}, "person"), ({"date": 0, "notes": 99}, "notes"), ({"date": True}, "date"), ({"date": "x"}, "date")):
            with self.assertRaises(domain.GateError) as c:
                fi.clean_mapping(mapping, s)
            self.assertIn(field, c.exception.fields, mapping)

    def test_the_columns_and_picks_are_kept_for_the_next_file(self):
        s = sample("other-app-daily-log.csv")
        first = self.look(s, {"mapping": self.MAP})
        annex = next(j["key"] for j in first["jobs"] if j["text"] == "The Annex")
        self.bring(s, {"mapping": self.MAP, "jobs": {annex: self.club["id"]}})
        guess = fi.suggest(self.state, s)
        self.assertTrue(guess["sure"] and guess["saved"])
        p = self.look(s)
        self.assertEqual({j["text"]: (j["job_id"], j["how"]) for j in p["jobs"]}["The Annex"], (self.club["id"], "As last time"))

    def test_hours_from_start_and_end_past_midnight_less_the_break(self):
        s = sheet("Date,Employee,In,Out,Lunch\n11/30/2026,Al,10:00 PM,6:30 AM,30\n11/30/2026,Bo,7:00,late,0\n")
        p = self.look(s, {"mapping": {"date": 0, "person": 1, "start": 2, "end": 3, "break": 4}})
        self.assertEqual(p["left_out"][0]["why"], "Its hours couldn't be read.")
        self.assertEqual(p["jobs"][0]["how"], "The file names no job.")
        p = self.look(s, {"mapping": {"date": 0, "person": 1, "start": 2, "end": 3, "break": 4}, "jobs": {p["jobs"][0]["key"]: self.job["id"]}})
        self.assertEqual(p["records"][0]["crew"][0]["hours"], "8")

    def test_a_count_of_workers_goes_in_the_diary(self):   # Procore's Manpower fields
        s = sheet("Date,Project,Company,Workers,Hours,Total Hours,Cost Code,Comments\n11/30/2026,Oak Street Kitchen,Acme Drywall,4,8,32,09-200,Hung the hall\n")
        guess = fi.suggest(self.state, s)
        p = self.look(s, {"mapping": guess["mapping"]})
        rec = p["records"][0]
        self.assertEqual(rec["crew"], [])
        self.assertEqual(rec["body"]["crew_count"], 4)
        self.assertIn("Acme Drywall: 4 workers, 8 h each (32 h), 09-200", rec["body"]["notes"])


class JobMatchTests(Company):
    def match(self, *args):
        return fi.match_job(self.state, *args)

    def test_number_name_address_and_client_colon_job(self):
        self.job["contract_number"] = "2601"
        for args in (("", "2601", ""), ("", self.job["code"], ""), ("OAK STREET KITCHEN", "", ""), ("Lee Homes : Oak Street Kitchen", "", ""),
                     ("77 - Oak Street Kitchen", "", ""), ("", "", "12 Oak St"), ("", "", "12 Oak Street, Decatur")):
            self.assertEqual(self.match(*args)[0], self.job["id"], args)

    def test_never_a_guess_between_two_or_a_finished_job(self):
        self.named(new_job(self.state), "Oak Street Kitchen", "9 Elm St")
        self.assertEqual(self.match("Oak Street Kitchen", "", ""), ("", "More than one job fits."))
        self.club["closed"] = True
        self.assertIn("is finished", self.match("Mill Creek Clubhouse", "", "")[1])
        self.assertEqual(self.match("Elsewhere", "", "")[0], "")


class ImportTests(Company):
    HOURS = "Date,Project,Employee,Hours,Cost Code,Quantity,Unit,Notes\n11/30/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea,Pulled wire\n"

    def test_records_are_saved_as_the_form_saves_them_and_marked(self):
        s = sheet(self.HOURS + "11/30/2026,Oak Street Kitchen,Jose Lopez,4,,,,\n")
        entry, done = self.bring(s)
        self.assertEqual(done["records"], 1)
        daily = self.state["daily_records"][-1]
        self.assertEqual((daily["day"], daily["crew_count"], daily["crew_names"], daily["imported"]["file"]), ("2026-11-30", 2, ["Maria Reyes", "Jose Lopez"], "export.csv"))
        self.assertEqual(sov.field_total(self.line()), 30_000)
        self.assertEqual(self.job["invoices"], [], "no draft is made")
        rows = [r for r in self.job["records"] if r.get("daily_record_id") == daily["id"]]
        self.assertEqual(sorted(r["kind"] for r in rows), ["daily", "ticket"])
        self.assertTrue(all(r["source"] == "Imported from export.csv" for r in rows))
        ticket = next(r for r in rows if r["kind"] == "ticket")
        self.assertEqual(ticket["crew"], [{"name": "Maria Reyes", "hours_milli": 8000, "member_id": "u-maria"}, {"name": "Jose Lopez", "hours_milli": 4000}])
        self.assertEqual(entry["status"], "done")
        with self.assertRaisesRegex(domain.GateError, "already imported"):
            fi.apply(self.state, entry["id"], s, {}, USERS, "u-ann", "Ann", TODAY)

    def test_the_same_file_again_adds_nothing_unless_asked(self):
        s = sheet(self.HOURS)
        self.bring(s)
        p = self.look(s)
        rec = p["records"][0]
        self.assertTrue(rec["nothing_new"] and rec["crew"][0]["duplicate"] and rec["quantities"][0]["duplicate"])
        self.assertEqual((rec["duplicates"], p["can_import"]), (3, 0))
        with self.assertRaisesRegex(domain.GateError, "nothing to import"):
            self.bring(s)
        self.bring(s, {"again": [rec["key"]]})
        self.assertEqual(sov.field_total(self.line()), 60_000)

    def test_hours_typed_by_hand_are_duplicates_and_other_hours_are_flagged(self):
        domain.save_job_record(self.state, self.job["id"], "Rough-in", "Ann", {"date": "2026-11-30", "today": TODAY, "entries": [
            {"section": "time_sheets", "row": 0, "crew": [{"name": "maria  reyes", "hours": "8"}, {"name": "Ben Okafor", "hours": "6"}]}]})
        p = self.look(sheet(self.HOURS + "11/30/2026,Oak Street Kitchen,Ben Okafor,8,,,,\n"))
        rec = p["records"][0]
        self.assertEqual([c["duplicate"] for c in rec["crew"]], [True, False])
        self.assertIn("Ben Okafor already has 6 h recorded on this day; this adds 8 h.", rec["warnings"])
        self.assertEqual([c["name"] for c in rec["body"]["entries"][0]["crew"]], ["Ben Okafor"])

    def test_over_the_schedule_is_warned_across_days_and_what_fits_is_added(self):
        text = "Date,Project,Cost Code,Quantity,Unit\n11/30/2026,Oak Street Kitchen,1,390,ea\n12/01/2026,Oak Street Kitchen,1,20,ea\n"
        s = sheet(text)
        p = self.look(s)
        self.assertEqual(p["records"][0]["warnings"], [])
        self.assertIn("20 ea is more than the 10 ea left on 1. Rough-in wiring.", p["records"][1]["warnings"][0])
        self.assertEqual(self.look(s, {"off": [p["records"][0]["key"]]})["records"][1]["warnings"], [], "a day left out takes no room")
        self.bring(s)
        self.assertEqual(sov.field_total(self.line()), 400_000)
        self.assertIn("quantities_not_applied", self.state["daily_records"][-1])

    def test_a_lump_sum_needs_a_percent(self):
        head = "Date,Project,Description,Quantity,Unit\n"
        p = self.look(sheet(head + "11/30/2026,Oak Street Kitchen,Panel and feeders,3,\n"))
        self.assertIn("lump sum", p["records"][0]["warnings"][0])
        self.bring(sheet(head + "11/30/2026,Oak Street Kitchen,Panel and feeders,25%,\n"))
        self.assertEqual(sov.field_total(self.line(1)), 250)

    def test_a_quantity_repeated_on_each_persons_row_counts_once(self):
        s = sheet(self.HOURS + "11/30/2026,Oak Street Kitchen,Ben Okafor,8,1,30,ea,\n11/30/2026,Oak Street Kitchen,Al Day,8,1,12,ea,\n")
        rec = self.look(s)["records"][0]
        self.assertEqual(rec["quantities"][0]["add"], "42 ea")
        self.assertEqual(sum("counted once" in w for w in rec["warnings"]), 1)

    def test_every_row_has_a_job_or_is_left_out_and_a_changed_preview_is_refused(self):
        s = sheet(self.HOURS + "11/30/2026,The Annex,Al,8,,,,\n12/30/2026,Oak Street Kitchen,Al,8,,,,\n")
        with self.assertRaisesRegex(domain.GateError, "Pick a job for every row"):
            self.bring(s)
        p = self.look(s)
        self.assertEqual(p["left_out"][0]["why"], "Its date is in the future.")
        entry = self.begin()
        body = {"jobs": {p["jobs"][0]["key"]: "skip"}}
        body["basis"] = self.look(s, body, entry)["basis"]
        domain.add_daily_record(self.state, self.job["id"], "By hand", "Ann", details={"sections": {"quantities": [{"line_id": self.line()["id"], "qty": "390"}]}})
        before = json.dumps(self.state, sort_keys=True)
        with self.assertRaises(domain.GateError) as c:
            fi.apply(self.state, entry["id"], s, body, USERS, "u-ann", "Ann", TODAY)
        self.assertTrue(c.exception.extra["stale_preview"])
        self.assertEqual(json.dumps(self.state, sort_keys=True), before)

    def test_a_job_of_no_schedule_keeps_quantities_in_words(self):
        with mock.patch.object(sov, "has_sov", lambda job: False):
            rec = self.look(sheet(self.HOURS))["records"][0]
        self.assertEqual(rec["quantities"], [])
        self.assertIn("30 ea 1", rec["body"]["notes"])

    def test_more_than_fifty_people_make_two_sheets(self):
        s = sheet("Date,Project,Employee,Hours\n" + "".join(f"11/30/2026,Oak Street Kitchen,Worker {chr(65 + n // 26)}{chr(65 + n % 26)},8\n" for n in range(60)))
        self.bring(s)
        sheets = [r["crew"] for r in self.job["records"] if r.get("crew")]
        self.assertEqual([len(c) for c in sheets], [50, 10])
        self.assertEqual(self.state["daily_records"][-1]["crew_count"], 60)


class UndoTests(Company):
    def test_undo_takes_the_records_and_quantities_off(self):
        entry, _ = self.bring(sheet(ImportTests.HOURS))
        fi.undo(self.state, entry["id"], "Ann")
        self.assertEqual((sov.field_total(self.line()), self.state["daily_records"], self.job["records"]), (0, [], []))
        self.assertEqual(fi.history(self.state)[0]["status"], "undone")
        with self.assertRaisesRegex(domain.GateError, "already undone"):
            fi.undo(self.state, entry["id"], "Ann")
        self.assertEqual(self.look(sheet(ImportTests.HOURS))["records"][0]["duplicates"], 0)

    def send(self):
        domain.record_sov_progress(self.state, self.job["id"], {line["id"]: sov.fmt_qty(sov.field_total(line)) for line in sov.lines(self.job)})
        self.send_draft()

    def send_draft(self):
        clear_packet(self.state, self.job)
        approve_help.approve_and_send(self.state, self.job["id"])

    def test_refused_once_a_pay_app_that_may_bill_it_has_gone_and_nothing_changes(self):
        entry, _ = self.bring(sheet(ImportTests.HOURS + "12/01/2026,Mill Creek Clubhouse,Maria Reyes,8,,,,\n"))
        self.send()
        before = json.dumps(self.state["daily_records"])
        with self.assertRaises(domain.GateError) as c:
            fi.undo(self.state, entry["id"], "Ann")
        self.assertIn("which has gone to the client", c.exception.blockers[0])
        self.assertEqual(json.dumps(self.state["daily_records"]), before)

    def test_a_pay_app_sent_before_the_import_doesnt_block_it(self):
        domain.add_daily_record(self.state, self.job["id"], "By hand", "Ann", details={"sections": {"quantities": [{"line_id": self.line()["id"], "qty": "50"}]}})
        self.send()
        inv = self.job["invoices"][-1]
        inv["created_at"] = inv["sent_at"] = "2026-12-05T12:00:00+00:00"   # after the day worked, before the import
        with mock.patch.object(domain, "utcnow", lambda: "2026-12-22T12:00:00+00:00"):
            s = sheet(ImportTests.HOURS)   # it ran past this day, so the record is ticked by hand
            entry, _ = self.bring(s, {"on": [self.look(s)["records"][0]["key"]]})
        fi.undo(self.state, entry["id"], "Ann")
        self.assertEqual(sov.field_total(self.line()), 50_000)

    def test_records_deleted_by_hand_since_are_passed_over_and_a_finished_job_refuses(self):
        entry, _ = self.bring(sheet(ImportTests.HOURS))
        domain.delete_job_record(self.state, self.job["id"], self.state["daily_records"][-1]["id"], "Ann")
        self.assertEqual(fi.undo(self.state, entry["id"], "Ann")["records"], 0)
        entry, _ = self.bring(sheet(ImportTests.HOURS))
        self.job["closed"] = True
        with self.assertRaises(domain.GateError):
            fi.undo(self.state, entry["id"], "Ann")


class HttpTests(ServerCase):
    def company(self, addr):
        cookie, data = self.signup(addr, "Field Co")
        res, st = self.request("POST", "/api/jobs", {"name": "Oak Street Kitchen", "customer": "Lee Homes", "address": "12 Oak St", "role": "GC", "ap_email": "ap@lee.example",
                                                     "contract_cents": 3_450_000, "retainage_pct": 10, "approver_confirmed": True, "approver": "Lee", "phone": "(404) 555-0100"}, cookie=cookie)
        self.assertEqual(res.status, 200, st)
        return cookie, data["user"], st["jobs"][0]["id"]

    def join(self, owner, addr):
        _, out = self.request("POST", "/api/team/invite", {"email": addr, "profile_id": "member"}, cookie=owner)
        res, joined = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": out["invite_path"].split("#invite=")[1],
                                                                       "name": "Max", "password": "member password 1"})
        self.assertEqual(res.status, 200, joined)
        return res.getheader("Set-Cookie").split(";")[0]

    def upload(self, cookie, data, name="time.csv"):
        return self.request("POST", "/api/import/field/file", raw=data, cookie=cookie, headers={"Content-Type": "text/csv", "X-Filename": quote(name)})

    def files(self, user):
        folder = importer.UPLOADS / user["company_id"]
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    CSV = b"Date,Employee,Hours,Project\n11/30/2026,Pat Pine,8,Oak Street Kitchen\n"

    def test_upload_preview_import_undo(self):
        cookie, user, job = self.company("fi-a@example.com")
        res, up = self.upload(cookie, self.CSV)
        self.assertEqual(res.status, 200, up)
        look = up["field_import"]
        self.assertEqual((look["name"], look["rows"], look["sample"][0][1]), ("time.csv", 1, "Pat Pine"))
        ask = {"id": look["id"], "mapping": look["mapping"], "today": TODAY}
        res, p = self.request("POST", "/api/import/field/preview", ask, cookie=cookie)
        self.assertEqual((res.status, p["can_import"], p["records"][0]["crew"][0]["member"]), (200, 1, True), p)
        self.assertNotIn("body", p["records"][0])
        res, odd = self.request("POST", "/api/import/field/preview", {**ask, "jobs": {p["jobs"][0]["key"]: ["x"]}, "off": 3, "again": {}}, cookie=cookie)
        self.assertEqual((res.status, odd["waiting_rows"]), (200, 1), "a pick that isn't a job waits")
        res, odd = self.request("POST", "/api/import/field/preview", raw=json.dumps({**ask, "mapping": {"date": float("inf")}}).encode(), cookie=cookie)
        self.assertIn(res.status, (400, 409))
        res, st = self.request("POST", "/api/import/field/apply", {**ask, "basis": "old"}, cookie=cookie)
        self.assertEqual((res.status, st.get("stale_preview")), (409, True))
        res, st = self.request("POST", "/api/import/field/apply", {**ask, "basis": p["basis"]}, cookie=cookie)
        self.assertEqual((res.status, st["field_import"]["records"]), (200, 1), st)
        self.assertNotIn("field_imports", st)
        member = self.join(cookie, "fi-a-max@example.com")
        res, listed = self.request("GET", "/api/import/field", cookie=member)
        res, out = self.request("GET", f"/api/files/{listed['imports'][0]['file_id']}", cookie=member)
        self.assertEqual(res.status, 403, "a time sheet file is payroll's kind: not every member opens it")
        res, out = self.request("POST", "/api/import/field/undo", {"id": look["id"]}, cookie=member)
        self.assertEqual(res.status, 403, "deleting job records takes manage_jobs")
        res, st = self.request("POST", "/api/import/field/undo", {"id": look["id"]}, cookie=cookie)
        self.assertEqual((res.status, st["field_import"]["records"]), (200, 1), st)

    def test_a_member_may_import_as_they_may_save_a_job_record_and_only_their_own_file(self):
        owner, user, job = self.company("fi-b@example.com")
        member = self.join(owner, "fi-b-max@example.com")
        res, up = self.upload(owner, self.CSV)
        mine = up["field_import"]["id"]
        for path in ("preview", "apply", "cancel"):
            res, out = self.request("POST", f"/api/import/field/{path}", {"id": mine}, cookie=member)
            self.assertEqual(res.status, 409, (path, out))
        res, up = self.upload(member, self.CSV)
        ask = {"id": up["field_import"]["id"], "today": TODAY}
        res, p = self.request("POST", "/api/import/field/preview", ask, cookie=member)
        res, st = self.request("POST", "/api/import/field/apply", {**ask, "basis": p["basis"]}, cookie=member)
        self.assertEqual(res.status, 200, st)

    def test_one_waiting_file_a_person_and_cancel_deletes_it(self):
        cookie, user, _ = self.company("fi-c@example.com")
        self.upload(cookie, self.CSV)
        first = self.files(user)
        res, up = self.upload(cookie, self.CSV)
        self.assertEqual(len(self.files(user)), 1)
        self.assertNotEqual(self.files(user), first)
        res, _ = self.request("POST", "/api/import/field/cancel", {"id": up["field_import"]["id"]}, cookie=cookie)
        self.assertEqual((res.status, self.files(user)), (200, []))

    def test_two_people_importing_the_same_file_at_once_record_it_once(self):
        import threading
        owner, user, job = self.company("fi-e@example.com")
        member = self.join(owner, "fi-e-max@example.com")
        asks = []
        for cookie in (owner, member):
            _, up = self.upload(cookie, self.CSV)
            ask = {"id": up["field_import"]["id"], "today": TODAY}
            _, p = self.request("POST", "/api/import/field/preview", ask, cookie=cookie)
            asks.append((cookie, {**ask, "basis": p["basis"]}))
        got = []
        threads = [threading.Thread(target=lambda c=c, a=a: got.append(self.request("POST", "/api/import/field/apply", a, cookie=c)[0].status)) for c, a in asks]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(got), [200, 409])
        _, st = self.request("GET", f"/api/jobs/{job}", cookie=owner)
        self.assertEqual(json.dumps(st).count('"kind": "daily"'), 1)

    def test_limits(self):
        cookie, user, _ = self.company("fi-d@example.com")
        res, out = self.upload(cookie, b"x" * (fi.MAX_FILE_BYTES + 1))
        self.assertEqual(res.status, 413)
        for data, name in ((b"%PDF-1.4", "a.pdf"), (b"", "a.csv"), (b"one\n", "a.csv")):
            res, out = self.upload(cookie, data, name)
            self.assertEqual(res.status, 409, (name, out))
        with mock.patch.object(importer, "CAP_FOR", lambda company_id: 10):
            res, out = self.upload(cookie, self.CSV)
        self.assertEqual(res.status, 409)
        self.assertIn("storage is full", out["error"])
        self.assertEqual(self.files(user), [], "nothing refused is kept")
        with mock.patch.dict("os.environ", {"DURACASH_UPLOADS_PER_HOUR_USER": "1"}):
            res, out = self.upload(cookie, self.CSV)
            self.assertEqual(res.status, 429)


if __name__ == "__main__":
    unittest.main()
