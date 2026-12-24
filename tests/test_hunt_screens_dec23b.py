"""The Dec 23 screen hunt, item 2 (once.py): a save sent again under its one-time id, because the
answer to the first was lost, is answered with what is true now and recorded once. Whatever the
storage, after a restart, for one person only, and never for a save that was refused."""

import json
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auth
import domain
import importer
import once
import server
from test_accounts import ServerCase


class SentAgain(ServerCase):
    n = 0

    def setUp(self):
        super().setUp()
        SentAgain.n += 1
        self.owner, data = self.signup(f"once{self.n}@example.com", "Once Co")
        self.company = data["user"]["company_id"]
        self.user = data["user"]["id"]
        res, st = self.request("POST", "/api/jobs", {"name": "Oak Street Kitchen", "customer": "Lee Homes", "address": "12 Oak St", "role": "GC", "ap_email": "ap@lee.example",
                                                     "contract_cents": 3_450_000, "retainage_pct": 10, "approver_confirmed": True, "approver": "Lee", "phone": "(404) 555-0100"}, cookie=self.owner)
        self.assertEqual(res.status, 200, st)
        self.job = st["jobs"][0]["id"]

    def join(self, address, profile="member"):
        _, out = self.request("POST", "/api/team/invite", {"email": address, "profile_id": profile}, cookie=self.owner)
        res, joined = self.request("POST", "/api/auth/accept-invite", {"accept_terms": True, "token": out["invite_path"].split("#invite=")[1], "name": "Max", "password": "member password 1"})
        self.assertEqual(res.status, 200, joined)
        return res.getheader("Set-Cookie").split(";")[0]

    def save(self, path, body, rid, cookie=None, headers=None):
        res, got = self.request("POST", path, body, cookie=cookie or self.owner, headers={once.HEADER: rid, **(headers or {})})
        return res.status, got

    def upload(self, path, rid, data=b"Oak Street Kitchen, extra work", name="note.txt", cookie=None):
        res, got = self.request("POST", path, raw=data, cookie=cookie or self.owner, headers={once.HEADER: rid, "X-Filename": quote(name), "Content-Type": "application/octet-stream"})
        return res.status, got

    def state(self):
        with server.company_lock(self.company):
            return server.load_company(self.company)

    def edit(self, fn):
        with server.company_lock(self.company):
            st = server.load_company(self.company)
            fn(st)
            server.save_company(self.company, st)

    def tasks(self):
        return [t["title"] for t in self.state().get("tasks", [])]

    TASK = {"title": "Order the panel"}


class Repeats(SentAgain):
    def test_a_repeat_is_answered_and_not_done_again(self):
        status, first = self.save("/api/tasks", self.TASK, "request-0001")
        self.assertEqual(status, 200, first)
        self.assertNotIn("repeated", first)
        audit = len(self.state()["audit"])
        status, again = self.save("/api/tasks", self.TASK, "request-0001")
        self.assertEqual((status, again.get("repeated")), (200, True), again)
        self.assertEqual([j["id"] for j in again["jobs"]], [self.job], "the state, as the first was answered")
        self.assertEqual((self.tasks(), len(self.state()["audit"])), (["Order the panel"], audit))

    def test_the_same_thing_made_on_purpose_is_saved(self):
        for rid in ("request-0001", "request-0002"):
            self.save("/api/tasks", self.TASK, rid)
        self.request("POST", "/api/tasks", self.TASK, cookie=self.owner)   # and with no id, as before
        self.assertEqual(len(self.tasks()), 3)

    def test_a_payment_with_no_reference_is_recorded_once(self):
        _, st = self.request("POST", f"/api/jobs/{self.job}/sov-progress", {"done": {self.state()["jobs"][0]["sov"]["lines"][0]["id"]: "0.5"}}, cookie=self.owner)
        self.edit(lambda s: s["jobs"][0]["invoices"][0].update(status="sent"))
        path = f"/api/jobs/{self.job}/match-payment"
        for expected in (None, True):
            status, got = self.save(path, {"amount_cents": 100_000, "reference": ""}, "payment-0001")
            self.assertEqual((status, got.get("repeated")), (200, expected), got)
        self.assertEqual([p["amount_cents"] for p in self.state()["jobs"][0]["payments"]], [100_000])

    def test_a_second_equal_payment_is_asked_about_then_recorded_once(self):
        self.request("POST", f"/api/jobs/{self.job}/sov-progress", {"done": {self.state()["jobs"][0]["sov"]["lines"][0]["id"]: "0.5"}}, cookie=self.owner)
        self.edit(lambda s: s["jobs"][0]["invoices"][0].update(status="sent"))
        path, body = f"/api/jobs/{self.job}/match-payment", {"amount_cents": 100_000, "reference": ""}
        self.save(path, body, "payment-0001")
        count = lambda: len(self.state()["jobs"][0]["payments"])
        status, got = self.save(path, body, "payment-0002")
        self.assertEqual((status, got.get("same_payment"), got.get("repeated"), count()), (409, True, None, 1), got)
        self.assertIn("is already recorded on", got["error"])
        status, got = self.save(path, {**body, "separate": True}, "payment-0002")   # It's another payment
        self.assertEqual((status, got.get("repeated"), count()), (200, None, 2), "a second check for the same amount")
        # The answer to that one was lost: Record again, with the question answered or not, is that save.
        for again in (body, {**body, "separate": True}):
            status, got = self.save(path, again, "payment-0002")
            self.assertEqual((status, got.get("repeated"), got.get("same_payment"), count()), (200, True, None, 2), got)

    def test_a_job_record_is_saved_once(self):
        for _ in range(2):
            status, got = self.save(f"/api/jobs/{self.job}/daily-record", {"notes": "Poured the slab"}, "record-0001")
            self.assertEqual(status, 200, got)
        self.assertEqual(len(self.state()["daily_records"]), 1)

    def test_a_changed_form_is_told_the_first_version_was_saved(self):
        self.save("/api/tasks", self.TASK, "request-0001")
        status, got = self.save("/api/tasks", {"title": "Order the panel and breakers"}, "request-0001")
        self.assertEqual((status, got.get("first_saved"), got["error"]), (409, True, once.FIRST_SAVED))
        status, got = self.save(f"/api/jobs/{self.job}/daily-record", {"notes": "x"}, "request-0001")
        self.assertEqual((status, got.get("first_saved")), (409, True), "the id of another kind of save")
        self.assertEqual(self.tasks(), ["Order the panel"])

    def test_a_refused_save_is_not_kept(self):
        status, _ = self.save("/api/tasks", {"title": ""}, "request-0001")
        self.assertEqual(status, 409)
        status, got = self.save("/api/tasks", self.TASK, "request-0001")
        self.assertEqual((status, got.get("repeated"), self.tasks()), (200, None, ["Order the panel"]))

    def test_it_holds_after_a_restart(self):
        self.save("/api/tasks", self.TASK, "request-0001")
        with mock.patch.object(server, "RUNNING", once.Running()):   # nothing of it is only in memory
            self.assertIn("request-0001", json.dumps(self.state()[once.KEY]))
            self.assertTrue(self.save("/api/tasks", self.TASK, "request-0001")[1].get("repeated"))

    def test_two_at_once_are_one(self):
        entered, go, answers = threading.Event(), threading.Event(), []
        real = domain.add_task

        def slow(*args, **kw):
            entered.set()
            go.wait(10)
            return real(*args, **kw)

        with mock.patch.object(domain, "add_task", slow):
            workers = [threading.Thread(target=lambda: answers.append(self.save("/api/tasks", self.TASK, "request-0001"))) for _ in range(2)]
            workers[0].start()
            self.assertTrue(entered.wait(10))
            workers[1].start()
            go.set()
            for w in workers:
                w.join(20)
        self.assertEqual(sorted((status, bool(got.get("repeated"))) for status, got in answers), [(200, False), (200, True)])
        self.assertEqual(len(self.tasks()), 1)

    def test_one_still_running_after_the_wait_is_said(self):
        with mock.patch.object(once, "WAIT_SECONDS", 0.05), server.RUNNING.one((self.company, self.user, "request-0001")):
            status, got = self.save("/api/tasks", self.TASK, "request-0001")
            self.assertEqual((status, got["error"]), (409, once.STILL_SAVING))
            status, got = self.upload("/api/import/file", "request-0001")
            self.assertEqual(status, 409)
        self.assertEqual(self.save("/api/tasks", self.TASK, "request-0001")[0], 200)


class Uploads(SentAgain):
    def files(self):
        folder = importer.UPLOADS / self.company
        return len(list(folder.iterdir())) if folder.exists() else 0

    def test_an_inbox_file_and_a_job_file_are_kept_once_with_their_answer(self):
        for path in ("/api/import/file", f"/api/import/file?job={self.job}&file=1&for_job_record=1"):
            before = self.files()
            _, first = self.upload(path, f"file-000{len(path)}")
            status, again = self.upload(path, f"file-000{len(path)}")
            self.assertEqual((status, again.get("repeated"), self.files()), (200, True, before + 1), again)
            self.assertEqual(again.get("uploaded_record_ids"), first.get("uploaded_record_ids"))
        self.assertTrue(first["uploaded_record_ids"], "the job record's form needs to know its file")
        self.assertEqual(len(self.state()["inbox"]), 2)

    def test_a_refused_upload_goes_through_when_sent_again(self):
        self.assertEqual(self.upload("/api/import/file", "file-0001", name="run.exe")[0], 409)
        self.assertEqual(self.upload("/api/import/file", "file-0001")[1].get("repeated"), None)

    def test_a_compliance_document_and_its_file(self):
        body = {"type": "w9", "expires": ""}
        _, first = self.save("/api/compliance/docs", body, "doc-00001")
        status, again = self.save("/api/compliance/docs", body, "doc-00001")
        self.assertEqual((status, again.get("repeated"), again.get("doc_id")), (200, True, first.get("doc_id")), again)
        self.assertEqual(len(again["compliance"]["docs"]), len(first["compliance"]["docs"]))
        path = f"/api/compliance/docs/{first['doc_id']}/file"
        self.upload(path, "doc-00002")
        status, again = self.upload(path, "doc-00002")
        self.assertEqual((status, again.get("repeated"), self.files()), (200, True, 1))
        self.assertIn("docs", again["compliance"])


class OnePersonsOwn(SentAgain):
    def test_another_persons_same_id_is_their_own_save(self):
        max_ = self.join(f"once-max{self.n}@example.com")
        self.save("/api/tasks", self.TASK, "request-0001")
        status, got = self.save("/api/tasks", self.TASK, "request-0001", cookie=max_)
        self.assertEqual((status, got.get("repeated"), len(self.tasks())), (200, None, 2))
        with server.RUNNING.one((self.company, self.user, "request-0009")):
            self.assertEqual(self.save("/api/tasks", self.TASK, "request-0009", cookie=max_)[0], 200, "nor held up by it")

    def test_many_saves_by_one_do_not_push_out_anothers(self):
        max_ = self.join(f"once-max{self.n}@example.com")
        self.save("/api/tasks", self.TASK, "request-0001")
        uid = next(u["id"] for u in auth.team(self.company)["users"] if u["id"] != self.user)
        self.edit(lambda s: [once.keep(s, uid, f"many-{n:05}", "x") for n in range(100)])
        self.assertTrue(self.save("/api/tasks", self.TASK, "request-0001")[1].get("repeated"))
        self.assertEqual(self.save("/api/tasks", self.TASK, "request-0002", cookie=max_)[0], 200)

    def test_the_ids_are_never_sent_or_exported(self):
        _, got = self.save("/api/tasks", self.TASK, "request-0001")
        self.assertNotIn(once.KEY, got)
        self.assertNotIn(once.KEY, self.request("GET", "/api/state", cookie=self.owner)[1])
        self.assertNotIn(once.KEY, domain.without_link_secrets(self.state()))

    def test_the_checks_come_first(self):
        """The origin, the session and the permission are checked for a repeat as for any save."""
        body = {"type": "w9", "expires": ""}
        max_ = self.join(f"once-max{self.n}@example.com", "owner")
        self.assertEqual(self.save("/api/compliance/docs", body, "doc-00001", cookie=max_)[0], 200)
        self.assertEqual(self.save("/api/compliance/docs", body, "doc-00001", cookie=max_, headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.save("/api/compliance/docs", body, "doc-00001", cookie="duracash_session=no")[0], 401)
        uid = next(u["id"] for u in auth.team(self.company)["users"] if u["id"] != self.user)
        res, got = self.request("POST", f"/api/team/{uid}/role", {"profile_id": "member"}, cookie=self.owner)
        self.assertEqual(res.status, 200, got)
        self.assertEqual(self.save("/api/compliance/docs", body, "doc-00001", cookie=max_)[0], 403)


class Bounds(unittest.TestCase):
    def test_bounded_in_number_size_and_time(self):
        st = {}
        for n in range(once.KEEP + 20):
            once.keep(st, "u1", f"id-{n:06}", "s", {"message": "x" * 100})
        mine = st[once.KEY]["u1"]
        self.assertEqual((len(mine), mine[-1]["id"], sum("reply" in e for e in mine)), (once.KEEP, f"id-{once.KEEP + 19:06}", once.REPLIES))
        once.keep(st, "u1", "id-large", "s", {"rows": "x" * once.REPLY_CHARS})
        self.assertEqual({k for k in once.find(st, "u1", "id-large")}, {"id", "sum", "at", "reply_left_out"})
        old = (datetime.now(timezone.utc) - timedelta(hours=once.KEEP_HOURS + 1)).isoformat(timespec="seconds")
        for e in st[once.KEY]["u1"]:
            e["at"] = old
        self.assertIsNone(once.find(st, "u1", "id-large"))
        once.keep(st, "u2", "id-000001", "s")
        self.assertEqual(list(st[once.KEY]), ["u2"])

    def test_only_an_id_of_ours_is_read(self):
        for given, want in (("abcd-1234", "abcd-1234"), ("short", ""), ("x" * 65, ""), ("a b c d e f g", ""), (None, "")):
            self.assertEqual(once.request_id({once.HEADER: given} if given else {}), want)


if __name__ == "__main__":
    unittest.main()
