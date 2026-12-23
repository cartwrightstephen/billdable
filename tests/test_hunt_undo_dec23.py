"""The Dec 23 hunt, taking a job record's quantities off again: Undo import and Delete leave the schedule
of values exactly as it was, and never take off what a sent pay app may have billed."""

import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import domain
import field_import as fi
import sov
from test_field_import import TODAY, Company, UndoTests, sheet


class ExactlyBack(Company):
    FILE = "Date,Project,Employee,Hours,Cost Code,Quantity,Unit,Notes\n" \
           "11/30/2026,Oak Street Kitchen,Maria Reyes,8,1,30,ea,\n12/01/2026,Oak Street Kitchen,Maria Reyes,8,1,12.5,ea,\n12/01/2026,Oak Street Kitchen,Maria Reyes,1,Panel and feeders,25,%,\n"

    def test_the_schedule_is_exactly_as_before(self):
        for start in ("blank", "typed", "recorded"):
            self.setUp()
            if start == "typed":   # on the pay app's own form: no field total of its own
                domain.record_sov_progress(self.state, self.job["id"], {self.line()["id"]: "100"})
            if start == "recorded":
                domain.add_daily_record(self.state, self.job["id"], "By hand", "Ann", details={"sections": {"quantities": [{"line_id": self.line()["id"], "qty": "390"}]}})
            before = copy.deepcopy((self.job["sov"], self.job.get("completed_value_cents"), self.job["records"], self.job.get("daily_records") or []))
            entry, _ = self.bring(sheet(self.FILE))
            self.assertNotEqual(self.job["sov"], before[0])
            fi.undo(self.state, entry["id"], "Ann")
            self.assertEqual((self.job["sov"], self.job.get("completed_value_cents"), self.job["records"], self.job["daily_records"]), before, start)

    def test_undo_after_an_edit_or_a_deletion(self):
        entry, _ = self.bring(sheet(self.FILE))
        first, second = [d["id"] for d in self.state["daily_records"]]
        domain.update_job_record(self.state, self.job["id"], first, "Edited", "Ann", {"today": TODAY, "sections": {"quantities": [{"line_id": self.line()["id"], "qty": "45"}]}})
        self.assertEqual(sov.field_total(self.line()), 57_500)
        domain.delete_job_record(self.state, self.job["id"], second, "Ann")
        self.assertEqual(fi.undo(self.state, entry["id"], "Ann")["records"], 1)
        self.assertEqual([sov.field_total(line) for line in sov.lines(self.job)], [0] * len(sov.lines(self.job)))


class BilledSinceTests(Company):
    def test_a_draft_made_before_the_record_and_sent_after_it_may_bill_it(self):
        line = self.line()["id"]
        times = iter(f"2026-12-{day:02d}T12:00:00+00:00" for day in range(1, 29))
        clock = {"now": next(times)}
        with mock.patch.object(domain, "utcnow", lambda: clock["now"]):
            domain.record_sov_progress(self.state, self.job["id"], {line: "10"})
            clock["now"] = next(times)
            domain.save_job_record(self.state, self.job["id"], "Wire", "Ann", {"today": "2026-12-02", "date": "2026-12-02", "sections": {"quantities": [{"line_id": line, "qty": "30"}]}})
            rec = self.state["daily_records"][-1]
            clock["now"] = next(times)
            domain.record_sov_progress(self.state, self.job["id"], {line: "40"})
            UndoTests.send_draft(self)
        inv = self.job["invoices"][-1]
        inv["created_at"], inv["sent_at"] = "2026-12-01T12:00:00+00:00", "2026-12-03T12:00:00+00:00"
        with self.assertRaisesRegex(domain.GateError, "may be billed"):
            domain.delete_job_record(self.state, self.job["id"], rec["id"], "Ann")


if __name__ == "__main__":
    unittest.main()
