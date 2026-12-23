"""Dec 23 hunt (access): payroll, time sheets, waivers and contracts stay closed to someone without
"See payroll and sensitive documents" by every road: the job list, the Inbox, both exports, filing
and un-filing in the Inbox, an edit of the kind, and a New job record that names another's upload.
And QuickBooks payments take the permission that records them."""

import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auth
import qbo
import server
from domain import profiles
from test_accounts import ServerCase, PASSWORD

JOB = {"name": "Oak St", "customer": "Bell Builders", "contract_cents": 5000000, "address": "1 Oak St, Atlanta, GA 30303", "approver": "Kim",
       "ap_email": "ap@client.example", "phone": "(404) 555-0100", "role": "Owner", "client_type": "gc"}
PAYROLL = b"Employee,Rate,SSN\nBen Ortiz,41.50,SECRETWAGES-123-45-6789\n"


class Base(ServerCase):
    def setUp(self):
        super().setUp()
        self.owner, data = self.signup(f"own{id(self)}@pine.example")
        self.company = data["user"]["company_id"]
        addr = f"fay{id(self)}@pine.example"
        auth.create_user(addr, PASSWORD, "Fay Field", self.company, role="member")
        self.fay = "duracash_session=" + auth.create_session(auth.user_by_email(addr))
        self.perms([])
        res, out = self.request("POST", "/api/jobs", JOB, cookie=self.owner)
        self.assertEqual(res.status, 200, out)
        self.job = out["jobs"][-1]["id"]

    def perms(self, perms):
        with server.company_lock(self.company):
            st = server.load_company(self.company)
            st["company"].setdefault("profiles", profiles.default_profiles())
            for p in st["company"]["profiles"]:
                if p.get("id") == "member":
                    p["perms"] = list(perms)
            server.save_company(self.company, st)

    def state(self):
        with server.company_lock(self.company):
            return server.load_company(self.company)

    def upload(self, name, raw, query, cookie=None):
        res, out = self.request("POST", f"/api/import/file?job={self.job}&file=1{query}", raw=raw, cookie=cookie or self.owner,
                                headers={"X-Filename": name, "Content-Type": "text/csv" if name.endswith(".csv") else "application/pdf"})
        self.assertEqual(res.status, 200, out)
        return out

    def record(self, rec_id):
        return next((r for r in self.state()["jobs"][0]["records"] if r["id"] == rec_id), None)

    def shown(self, path, word, cookie=None):
        res, out = self.request("GET", path, cookie=cookie or self.fay)
        self.assertEqual(res.status, 200, out)
        return word in (out.decode("utf-8", "replace") if isinstance(out, bytes) else json.dumps(out))

    def closed(self, file_id):
        self.assertEqual(self.request("GET", f"/api/files/{file_id}", cookie=self.fay)[0].status, 403)


class TextStaysHidden(Base):
    def test_the_job_list_hides_payroll_text_as_the_job_page_does(self):
        self.upload("certified-payroll.csv", PAYROLL, "&kind=payroll")
        for path in ("/api/state", f"/api/jobs/{self.job}", "/api/jobs", "/api/jobs?status=open&q=Oak", "/api/inbox"):
            self.assertFalse(self.shown(path, "SECRETWAGES"), path)
        self.assertTrue(self.shown("/api/jobs", "SECRETWAGES", self.owner), "an owner still reads it")

    def test_a_time_sheets_text_is_hidden_in_the_inbox_too(self):
        self.upload("timesheet.csv", b"Employee,Hours,Rate\nBen Ortiz,8,SECRET-41.50\n", "&kind=ticket")
        st = self.state()
        rec = st["jobs"][0]["records"][-1]
        self.assertIn(rec["file_ids"][0], profiles.sensitive_file_ids(st), "filed as a time sheet")
        for path in ("/api/state", "/api/inbox", "/api/jobs", f"/api/jobs/{self.job}"):
            self.assertFalse(self.shown(path, "SECRET-41.50"), path)

    def test_a_kind_changed_to_a_note_keeps_the_text_hidden_while_the_file_is_closed(self):
        rec = self.upload("certified-payroll.csv", PAYROLL, "&kind=payroll")["uploaded_record_ids"][0]
        file_id = self.record(rec)["file_ids"][0]
        self.request("POST", f"/api/jobs/{self.job}/edit-record/{rec}", {"label": "certified-payroll.csv", "kind": "note"}, cookie=self.fay)
        self.closed(file_id)
        for path in ("/api/state", f"/api/jobs/{self.job}", "/api/jobs"):
            self.assertFalse(self.shown(path, "SECRETWAGES"), path)

    def test_both_exports_leave_the_text_out_for_someone_who_cant_open_the_files(self):
        self.perms(["data"])
        self.upload("certified-payroll.csv", PAYROLL, "&kind=payroll")
        self.assertFalse(self.shown("/api/export", "SECRETWAGES"))
        res, raw = self.request("GET", "/api/export/with-files.zip", cookie=self.fay)
        self.assertEqual(res.status, 200)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for name in z.namelist():
                self.assertNotIn(b"SECRETWAGES", z.read(name), name)
        self.assertTrue(self.shown("/api/export", "SECRETWAGES", self.owner), "an owner's export is whole")


class FilingCantOpenAFile(Base):
    def test_undoing_the_inbox_item_behind_a_saved_time_sheet_is_refused(self):
        raw = b"%PDF-1.4 SECRETHOURS Ben Ortiz 8h @ 41.50"
        rec = self.upload("scan0042.pdf", raw, "&for_job_record=1")["uploaded_record_ids"][0]
        res, out = self.request("POST", f"/api/jobs/{self.job}/daily-record",
                                {"notes": "Framing", "entries": [{"section": "time_sheets", "row": 0, "attachments": [rec], "title": "Week 47"}]}, cookie=self.owner)
        self.assertEqual(res.status, 200, out)
        st = self.state()
        file_id, item = self.record(rec)["file_ids"][0], st["inbox"][-1]
        self.closed(file_id)
        res, out = self.request("POST", f"/api/inbox/{item['id']}/undo", {}, cookie=self.fay)
        self.assertEqual(res.status, 409, out)
        self.assertIn("See payroll and sensitive documents", out["error"])
        self.assertIsNotNone(self.record(rec), "the time sheet is still on the job")
        self.closed(file_id)
        # Someone who may open it undoes it as before.
        res, out = self.request("POST", f"/api/inbox/{item['id']}/undo", {}, cookie=self.owner)
        self.assertEqual(res.status, 200, out)

    def test_payroll_cant_be_undone_and_filed_again_as_a_note(self):
        res, out = self.request("POST", "/api/import/file", raw=PAYROLL, cookie=self.owner, headers={"X-Filename": "week47.csv", "Content-Type": "text/csv"})
        self.assertEqual(res.status, 200, out)
        item = self.state()["inbox"][-1]
        res, out = self.request("POST", f"/api/inbox/{item['id']}/file", {"job_id": self.job, "kind": "payroll"}, cookie=self.owner)
        self.assertEqual(res.status, 200, out)
        file_id = item["file_ids"][0]
        self.closed(file_id)
        self.request("POST", f"/api/inbox/{item['id']}/undo", {}, cookie=self.fay)
        self.request("POST", f"/api/inbox/{item['id']}/file", {"job_id": self.job, "kind": "note"}, cookie=self.fay)
        self.closed(file_id)
        for path in ("/api/state", "/api/inbox", "/api/jobs"):
            self.assertFalse(self.shown(path, "SECRETWAGES"), path)

    def test_a_new_job_record_cant_open_anothers_waiting_payroll_by_taking_their_name(self):
        rec = self.upload("certified-payroll.csv", PAYROLL, "&kind=payroll&for_job_record=1")["uploaded_record_ids"][0]
        file_id = self.record(rec)["file_ids"][0]
        self.request("POST", "/api/auth/name", {"name": "Pat Pine"}, cookie=self.fay)
        self.request("POST", f"/api/jobs/{self.job}/daily-record", {"entries": [{"section": "photos", "row": 0, "attachments": [rec]}]}, cookie=self.fay)
        self.closed(file_id)
        for path in (f"/api/jobs/{self.job}", "/api/jobs", "/api/state"):
            self.assertFalse(self.shown(path, "SECRETWAGES"), path)


class QuickBooksPaymentsTakeAPermission(Base):
    def test_reading_quickbooks_payments_takes_record_payments(self):
        seen = []
        real, qbo.read_payments = qbo.read_payments, lambda company_id, state, days: seen.append(days) or {"rows": [], "warnings": []}
        try:
            res, out = self.request("POST", "/api/qbo/payments", {"days": 730}, cookie=self.fay)
            self.assertEqual(res.status, 403, out)
            self.assertEqual(seen, [], "QuickBooks was not asked")
            self.perms(["record_payments"])
            res, out = self.request("POST", "/api/qbo/payments", {"days": 30}, cookie=self.fay)
            self.assertEqual(res.status, 200, out)
            self.assertEqual(seen, [30])
        finally:
            qbo.read_payments = real


if __name__ == "__main__":
    unittest.main()
