"""Typed work kept on the device, the server's half (Dec 24 review): the one-time id of a job record or a
new job is known for as long as the device keeps what was typed, whatever else is saved meanwhile, and the
same record sent again after midnight is a repeat."""

import json
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import once
import server
from test_hunt_screens_dec23b import SentAgain

RID = "request-kept-01"


class KeptTyping(SentAgain):
    def age(self, **by):
        def back(st):
            for e in st[once.KEY][self.user]:
                e["at"] = (datetime.fromisoformat(e["at"]) - timedelta(**by)).isoformat(timespec="seconds")
        self.edit(back)

    def records(self):
        return [d["notes"] for d in self.state()["daily_records"]]

    def test_a_job_record_sent_again_the_next_day_is_a_repeat(self):
        path, today = f"/api/jobs/{self.job}/daily-record", datetime.now(timezone.utc).date()
        body = {"notes": "Pulled wire", "date": today.isoformat()}
        self.assertEqual(self.save(path, {**body, "today": today.isoformat()}, RID)[0], 200)
        self.age(days=13)
        for n in range(once.KEEP + 5):   # other saves meanwhile don't push it out
            self.edit(lambda st: once.keep(st, self.user, f"other-{n:05}", "s"))
        status, got = self.save(path, {**body, "today": (today + timedelta(days=1)).isoformat()}, RID)
        self.assertEqual((status, got.get("repeated"), self.records()), (200, True, ["Pulled wire"]))
        status, got = self.save(path, {**body, "notes": "Pulled wire, two rolls"}, RID)
        self.assertEqual((status, got.get("first_saved"), self.records()), (409, True, ["Pulled wire"]))
        self.assertEqual(self.save(path, {**body, "date": (today - timedelta(days=1)).isoformat()}, RID)[0], 409, "the record's own day is part of it")
        self.age(days=3)
        self.edit(lambda st: once.keep(st, self.user, "other-last", "s"))
        self.assertIsNone(once.find(self.state(), self.user, RID))

    def test_a_new_job_is_known_as_long_and_other_saves_a_day(self):
        body = {"name": "Elm addition", "customer": "Lee Homes", "contract_cents": 100_000, "address": "1 Elm St"}
        self.assertEqual(self.save("/api/jobs", body, RID)[0], 200)
        self.assertEqual(self.save("/api/tasks", self.TASK, "request-task-01")[0], 200)
        self.age(days=2)
        state = self.state()
        self.assertTrue(once.find(state, self.user, RID))
        self.assertIsNone(once.find(state, self.user, "request-task-01"))

    def test_many_kept_ids_are_small_and_a_save_is_no_slower_for_them(self):
        body = {"name": "Elm addition", "customer": "Lee Homes", "contract_cents": 100_000, "address": "1 Elm St"}
        made = self.save("/api/jobs", body, RID)[1]["job_id"]
        state = self.state()
        for n in range(once.KEEP_TYPED - 1):
            once.keep(state, self.user, f"{n:032}", "s" * 32, {"note": "x" * 7000}, typed=True)
        mine = state[once.KEY][self.user]
        self.assertEqual((len(mine), sum("note" in (e.get("reply") or {}) for e in mine)), (once.KEEP_TYPED, once.REPLIES))
        self.assertEqual(once.find(state, self.user, RID)["reply"], {"job_id": made}, "which job it made is all that stays")
        self.assertLess(max(len(json.dumps(e)) for e in mine[:-once.REPLIES]), 220)
        began = time.perf_counter()
        for n in range(20):
            once.keep(state, self.user, f"after-{n:06}", "s" * 32)
        self.assertLess((time.perf_counter() - began) / 20, 0.02, "a save looks through them in a few thousandths of a second")

    def test_still_working_on_the_first_try_says_it_is_not_a_refusal(self):
        wait, once.WAIT_SECONDS = once.WAIT_SECONDS, 0.05
        try:
            with server.RUNNING.one((self.company, self.user, RID)):
                status, got = self.save(f"/api/jobs/{self.job}/daily-record", {"notes": "Pulled wire"}, RID)
        finally:
            once.WAIT_SECONDS = wait
        self.assertEqual((status, got.get("still_saving"), self.state().get("daily_records", [])), (409, True, []))


del SentAgain   # its own tests run where they are

if __name__ == "__main__":
    unittest.main()
