"""The Dec 24 review of the Dec 23 hunt, screens and saves: no sum of a password is kept, a save sent
again names the job it made and sends an email that failed, a compliance answer keeps the person's
own day, payroll stays payroll when a pick is lost, one time sheet with two photos is one crew, and
Closeout knows the waiver on file for each type."""

import hashlib
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auth
import domain
import once
from domain import profiles
from test_accounts import PASSWORD
from test_hunt_screens_dec23b import SentAgain
from test_packet import new_job, new_state
from test_waivers import sent_pay_app
from waiver_help import signed_waiver

RID = "request-0001"


class SavesSentAgain(SentAgain):
    def test_a_reset_keeps_nothing_of_the_password(self):
        body = {"confirm": "Once Co", "password": PASSWORD}
        status, got = self.save("/api/reset", body, RID)
        self.assertEqual((status, got.get("jobs")), (200, []), got)
        kept = json.dumps(self.state())
        self.assertIn(RID, kept)
        self.assertNotIn(hashlib.sha256(json.dumps(["/api/reset", body], sort_keys=True).encode()).hexdigest()[:32], kept)
        self.assertEqual(once.digest("/api/reset", body), once.digest("/api/reset", {**body, "password": "another"}), "it is no part of the sum")

    def test_a_repeated_new_job_is_told_which_job_it_made(self):
        body = {"name": "Elm addition", "customer": "Lee Homes", "contract_cents": 100_000, "address": "1 Elm St"}
        status, first = self.save("/api/jobs", body, RID)
        self.assertEqual(status, 200, first)
        made = next(j["id"] for j in first["jobs"] if j["name"] == "Elm addition")
        self.assertEqual(first["job_id"], made)
        status, again = self.save("/api/jobs", body, RID)
        self.assertEqual((status, again.get("repeated"), again.get("job_id")), (200, True, made))
        status, changed = self.save("/api/jobs", {**body, "contract_cents": 200_000}, RID)
        self.assertEqual((status, changed.get("first_saved"), changed.get("job_id")), (409, True, made))
        status, other = self.save("/api/tasks", self.TASK, RID)
        self.assertEqual((status, "job_id" in other), (409, False), "another kind of save isn't told of it")

    def failed_email(self):
        """An email on the Outbox, with the mail server refusing from here on (self.good: its port)."""
        self.edit(lambda st: st["email_log"].append({"id": "eml-abc", "job_id": self.job, "kind": "note", "to": "a@b.example", "cc": [], "subject": "s", "body": "b",
                                                     "status": "sent", "at": "2026-12-24T00:00:00+00:00"}))
        self.mail_on()
        auth.verify_email(auth.verify_email_token(self.user))
        self.good, os.environ["SMTP_PORT"] = os.environ["SMTP_PORT"], "9"

    def status_of(self, pick):
        return [e["status"].split(":")[0] for e in self.state()["email_log"] if pick(e)]

    def test_a_retry_whose_delivery_failed_is_sent_by_the_next_tap(self):
        self.failed_email()
        self.edit(lambda st: st["email_log"][-1].update(status="failed: x"))
        mine = lambda e: e["id"] == "eml-abc"
        self.assertEqual(self.save("/api/outbox/eml-abc/retry", {}, RID)[0], 200)
        self.assertEqual((self.status_of(mine), len(self.sink.messages)), (["failed"], 0))
        os.environ["SMTP_PORT"] = self.good
        status, got = self.save("/api/outbox/eml-abc/retry", {}, RID)
        self.assertEqual((status, got.get("repeated"), self.status_of(mine), len(self.sink.messages)), (200, None, ["sent"], 1), got.get("error"))
        status, got = self.save("/api/outbox/eml-abc/retry", {}, RID)
        self.assertEqual((status, got.get("repeated"), len(self.sink.messages)), (200, True, 1), "sent now: a repeat")
        self.assertEqual([e["id"] for e in self.state()[once.KEY][self.user]].count(RID), 1)

    def test_a_resend_whose_delivery_failed_sends_the_row_it_made(self):
        self.failed_email()
        path, body = "/api/outbox/eml-abc/resend", {"email": "a@b.example"}
        self.assertEqual(self.save(path, body, RID)[0], 200)
        copies = lambda e: e.get("resend_of") == "eml-abc"
        self.assertEqual(self.status_of(copies), ["failed"])
        os.environ["SMTP_PORT"] = self.good
        for repeated in (None, True):
            status, got = self.save(path, body, RID)
            self.assertEqual((status, got.get("repeated"), self.status_of(copies), len(self.sink.messages)), (200, repeated, ["sent"], 1), got.get("error"))

    def test_a_repeated_compliance_save_keeps_the_persons_own_day(self):
        day = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
        said = []
        for _ in range(2):
            status, got = self.save("/api/compliance/docs", {"type": "coi", "label": "COI", "expires_on": day}, RID, headers={"X-Duracash-Today": day})
            self.assertEqual(status, 200, got)
            said.append([(d["status"], d["days_left"]) for d in got["compliance"]["docs"]])
        self.assertEqual(said, [[("expiring", 0)]] * 2)


class InboxKind(SentAgain):
    TEXT = "Oak Street Kitchen week: Ben 40h SECRETPAY 41.50"

    def setUp(self):
        super().setUp()
        self.member = self.join(f"max{self.n}@example.com")
        self.edit(lambda st: st["company"].update(profiles=[{**p, "perms": []} if p["id"] == "member" else p for p in st["company"].get("profiles") or profiles.default_profiles()]))
        self.assertEqual(self.request("POST", "/api/import/text", {"text": self.TEXT, "source": "paste"}, cookie=self.owner)[0].status, 200)
        self.item = self.state()["inbox"][-1]["id"]

    def act(self, verb, body=None):
        res, got = self.request("POST", f"/api/inbox/{self.item}/{verb}", body or {}, cookie=self.owner)
        self.assertEqual(res.status, 200, got)

    def seen(self):
        return "SECRETPAY" in json.dumps(self.request("GET", "/api/state", cookie=self.member)[1])

    def test_payroll_undone_and_filed_with_no_kind_is_payroll_again(self):
        self.act("file", {"job_id": self.job, "kind": "payroll"})
        self.act("undo")
        self.act("file", {"job_id": self.job, "kind": ""})
        self.assertEqual((self.state()["inbox"][-1]["filed_kind"], self.seen()), ("payroll", False))

    def test_the_kind_picked_on_a_jobs_done_message_is_the_one_it_is_filed_as(self):
        self.edit(lambda st: st["inbox"][-1].update(says_done_job_id=self.job))
        self.act("mark-done", {"kind": "payroll"})
        self.assertEqual((self.state()["inbox"][-1]["filed_kind"], self.seen()), ("payroll", False))


class OneSheetManyPhotos(SentAgain):
    CREW = [{"name": "Bob", "hours": "8"}, {"name": "Ann", "hours": "8"}]
    ROB = [{"name": "Rob", "hours": "7"}]

    def photo(self, n):
        status, got = self.upload(f"/api/import/file?job={self.job}&file=1&for_job_record=1", f"upload-00{n}", b"%PDF-1.4 x" + bytes([64 + n]), f"I{n}.pdf")
        self.assertEqual(status, 200, got)
        return got["uploaded_record_ids"][0]

    def day(self, *rows):
        """A day saved with these time sheet rows; then the ids of its sheets."""
        res, got = self.request("POST", f"/api/jobs/{self.job}/daily-record", {"notes": "Framing", "entries": [{"section": "time_sheets", "row": n, **r} for n, r in enumerate(rows)]}, cookie=self.owner)
        self.assertEqual(res.status, 200, got)
        self.daily = self.state()["daily_records"][-1]["id"]
        return [r["id"] for r in self.sheets()]

    def edit_day(self, *entries):
        res, got = self.request("POST", f"/api/jobs/{self.job}/daily-record-edit/{self.daily}", {"notes": "Framing", "entries": [{"section": "time_sheets", "row": 0, **e} for e in entries]}, cookie=self.owner)
        self.assertEqual(res.status, 200, got)

    def sheets(self, on_day=True):
        return [r for r in self.state()["jobs"][0]["records"] if r.get("ticket_type") == "time_sheet" and (not on_day or r.get("daily_record_id") == self.daily)]

    def crew(self):
        d = self.state()["daily_records"][-1]
        return d.get("crew_count"), d.get("crew_names") or []

    def names(self, **kw):
        return [[p["name"] for p in r.get("crew") or []] for r in self.sheets(**kw)]

    def test_an_edit_changes_every_photo_of_the_sheet(self):
        ids = self.day({"attachments": [self.photo(1), self.photo(2)], "crew": self.CREW})
        self.edit_day({"record_id": ids[-1], "crew": self.ROB})
        self.assertEqual((self.crew(), self.names()), ((1, ["Rob"]), [["Rob"], ["Rob"]]))
        self.assertEqual([(r["label"], r["note"]) for r in self.sheets()], [(f"Time sheet: 1 crew, 7 h ({n} of 2)", "Rob 7 h") for n in (1, 2)])
        self.assertTrue(all(r["file_ids"] for r in self.sheets()))

    def test_a_photo_added_to_a_typed_sheet_is_the_same_sheet(self):
        ids = self.day({"crew": self.CREW})
        self.edit_day({"record_id": ids[0], "crew": self.CREW, "attachments": [self.photo(1)]})
        last = self.sheets()[-1]["id"]
        self.edit_day({"record_id": last, "crew": self.ROB})
        self.assertEqual((self.crew(), self.names()), ((1, ["Rob"]), [["Rob"], ["Rob"]]))
        # Everyone taken off: the photo stays, the typed copy was only its crew.
        self.edit_day({"record_id": last})
        self.assertEqual((self.crew()[1], [(r["id"], r["label"], r.get("crew")) for r in self.sheets(on_day=False)]), ([], [(last, "Time sheet", None)]))

    def test_the_sheet_taken_off_takes_its_crew_and_leaves_its_photos(self):
        self.day({"attachments": [self.photo(1), self.photo(2)], "crew": self.CREW})
        self.edit_day()
        self.assertEqual((self.crew()[1], self.names()), ([], []))
        left = self.sheets(on_day=False)
        self.assertEqual([(r["label"], r["note"], "crew" in r, len(r["file_ids"])) for r in left], [("Time sheet", "", False, 1)] * 2)

    def test_a_sheet_with_another_crew_stays(self):
        ids = self.day({"crew": self.CREW}, {"crew": [{"name": "Cy", "hours": "8"}]})
        self.edit_day({"record_id": ids[-1], "crew": self.ROB})
        self.assertEqual((sorted(self.crew()[1]), self.names()), (["Ann", "Bob", "Rob"], [["Bob", "Ann"], ["Rob"]]))


class WaiverForEachType(unittest.TestCase):
    def test_closeout_is_told_which_waiver_goes_for_each_type(self):
        state = new_state()
        job = new_job(state)
        inv = sent_pay_app(state, job)
        domain.match_payment(state, job["id"], inv["amount_cents"], "R1", invoice_id=inv["id"])
        rec = signed_waiver(state, job["id"], "conditional_progress", "Signed copy")
        domain.set_waiver_type(state, job["id"], rec["id"], "conditional_progress", "Sam", for_id=inv["id"])
        stage = domain.waiver_stages(state, job, inv)["unconditional"]
        self.assertEqual((stage["status"], stage["by_kind"]), ("Needed", {"conditional_progress": {"record_id": rec["id"], "label": "Signed copy", "which": False}}))


if __name__ == "__main__":
    unittest.main()
