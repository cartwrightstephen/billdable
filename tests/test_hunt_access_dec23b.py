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
import domain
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


class Fields(Base):
    """What the tests below share: Fay, a field worker with no permissions, beside the owner."""

    def post(self, path, body=None, cookie=None):
        res, out = self.request("POST", path, body or {}, cookie=cookie or self.fay)
        return res.status, out

    def act(self, action, body=None, cookie=None):
        return self.post(f"/api/jobs/{self.job}/{action}", body, cookie)

    def paste(self, text, cookie=None, **more):
        status, out = self.post("/api/import/text", {"text": text, "source": "paste", **more}, cookie or self.owner)
        self.assertEqual(status, 200, out)
        return self.state()["inbox"][-1]["id"]

    def item(self, item_id):
        return next(i for i in self.state()["inbox"] if i["id"] == item_id)

    def file(self, item_id, kind, cookie=None):
        return self.post(f"/api/inbox/{item_id}/file", {"job_id": self.job, "kind": kind}, cookie)

    def filed(self, text, kind):
        """Pasted by the owner and filed as kind by the owner: (item id, record id)."""
        item = self.paste(text)
        status, out = self.file(item, kind, self.owner)
        self.assertEqual(status, 200, out)
        return item, self.item(item)["record_ids"][0]

    def seen(self, rec_id, cookie=None):
        """The record as the job page sends it."""
        res, out = self.request("GET", f"/api/jobs/{self.job}", cookie=cookie or self.fay)
        self.assertEqual(res.status, 200, out)
        return next(r for r in out["job"]["records"] if r["id"] == rec_id)

    def pages(self):
        return ("/api/state", "/api/inbox", "/api/jobs", f"/api/jobs/{self.job}", f"/api/timeline?job={self.job}&limit=200")

    def nowhere(self, word):
        for path in self.pages():
            self.assertFalse(self.shown(path, word), path)

    def file_status(self, file_id):
        return self.request("GET", f"/api/files/{file_id}", cookie=self.fay)[0].status

    def new_record(self, entry, cookie=None, notes=""):
        status, out = self.act("daily-record", {"notes": notes, "entries": [{"row": 0, **entry}]}, cookie)
        self.assertEqual(status, 200, out)
        return self.state()["jobs"][0]["records"][-1]["id"]


class NotesAreKept(Fields):
    def delivery(self, notes=""):
        rec = self.upload("Purchase order 1042.pdf", b"%PDF-1.4 PO", "&kind=ticket&for_job_record=1", self.fay)["uploaded_record_ids"][0]
        status, out = self.act("daily-record", {"notes": notes, "entries": [
            {"section": "delivery", "row": 0, "supplier": "Ferguson", "number": "1042", "what": "40 boxes of tile", "attachments": [rec]}]})
        self.assertEqual(status, 200, out)
        return rec

    def test_an_ordinary_note_is_read_and_edited_though_its_files_name_says_purchase_order(self):
        rec = self.delivery()
        self.closed(self.record(rec)["file_ids"][0])
        self.assertEqual(self.seen(rec)["note"], "40 boxes of tile")
        self.assertNotIn("hidden", self.seen(rec))
        status, out = self.act(f"record-update/{rec}", {"entries": [
            {"section": "delivery", "row": 0, "record_id": rec, "supplier": "Ferguson", "number": "1042", "what": "38 boxes of tile"}]})
        self.assertEqual(status, 200, out)
        self.assertEqual(self.record(rec)["note"], "38 boxes of tile")

    def test_no_edit_saves_over_a_note_the_editor_cant_see(self):
        rec = self.upload("certified-payroll.csv", PAYROLL, "&kind=payroll")["uploaded_record_ids"][0]
        was = self.record(rec)["note"]
        self.assertIn("SECRETWAGES", was)
        self.assertTrue(self.seen(rec)["hidden"])
        for action, body in ((f"edit-record/{rec}", {"label": "week 47", "kind": "payroll", "note": ""}),
                             (f"edit-record/{rec}", {"label": "week 47", "kind": "payroll", "note": "x"}),
                             (f"record-update/{rec}", {"entries": [{"section": "other", "row": 0, "record_id": rec, "kind": "payroll", "label": "week 47b"}]})):
            status, out = self.act(action, body)
            self.assertEqual(status, 200, out)
            self.assertEqual(self.record(rec)["note"], was, action)
        self.assertEqual(self.record(rec)["label"], "week 47b", "the rest of the edit is saved")
        self.nowhere("SECRETWAGES")
        status, out = self.act(f"edit-record/{rec}", {"label": "week 47", "kind": "payroll", "note": "corrected"}, self.owner)
        self.assertEqual((status, self.record(rec)["note"]), (200, "corrected"), "someone who may read it may change it")

    def test_an_edit_of_the_diary_keeps_the_hidden_rows_of_it(self):
        status, out = self.act("daily-record", {"notes": "Framing", "entries": [
            {"section": "other", "row": 0, "kind": "payroll", "label": "wk 47", "note": "SECRETWAGES Ben 41.50"},
            {"section": "conversation", "row": 0, "text": "Owner asked for a niche"}]}, self.owner)
        self.assertEqual(status, 200, out)
        st = self.state()
        daily, rows = st["daily_records"][-1]["id"], {r["kind"]: r["id"] for r in st["jobs"][0]["records"]}
        body = {"notes": "Framing done", "entries": [{"section": "other", "row": 0, "record_id": rows["payroll"], "kind": "payroll", "label": "wk 47"},
                                                     {"section": "conversation", "row": 0, "record_id": rows["conversation"], "text": "Owner asked for a niche"}]}
        status, out = self.act(f"daily-record-edit/{daily}", body)
        self.assertEqual(status, 200, out)
        self.assertEqual(self.record(rows["payroll"])["note"], "SECRETWAGES Ben 41.50")
        # Left out altogether, it stays on the job records; an ordinary row goes, as before.
        status, out = self.act(f"daily-record-edit/{daily}", {"notes": "Framing done", "entries": []})
        self.assertEqual(status, 200, out)
        self.assertEqual(self.record(rows["payroll"])["note"], "SECRETWAGES Ben 41.50")
        self.assertIsNone(self.record(rows["conversation"]))

    def test_a_hidden_conversation_is_saved_without_its_text(self):
        _, rec = self.filed("Payroll call\nBen SECRETWAGES 41.50", "payroll")
        status, out = self.act(f"edit-record/{rec}", {"label": "Call", "kind": "conversation"}, self.owner)
        self.assertEqual(status, 200, out)
        self.assertTrue(self.seen(rec)["hidden"], "its Inbox item was filed as payroll")
        status, out = self.act(f"record-update/{rec}", {"entries": [{"section": "conversation", "row": 0, "record_id": rec}]})
        self.assertEqual(status, 200, out)
        self.assertIn("SECRETWAGES", self.record(rec)["note"])

    def test_taking_a_name_doesnt_let_anyone_write_over_anothers_waiting_upload(self):
        rec = self.upload("certified-payroll.csv", PAYROLL, "&kind=payroll&for_job_record=1")["uploaded_record_ids"][0]
        self.request("POST", "/api/auth/name", {"name": "Pat Pine"}, cookie=self.fay)
        self.act("daily-record", {"entries": [{"section": "other", "row": 0, "kind": "payroll", "label": "x", "note": "mine", "attachments": [rec]}]})
        self.assertIn("SECRETWAGES", self.record(rec)["note"])


class HistoryDoesntQuoteIt(Fields):
    def changed(self):
        rec = self.upload("certified-payroll.csv", PAYROLL, "&kind=payroll")["uploaded_record_ids"][0]
        status, out = self.act(f"edit-record/{rec}", {"label": "week 47", "kind": "payroll", "note": "fixed SECRETNEW"}, self.owner)
        self.assertEqual(status, 200, out)
        return rec

    def exports(self, cookie):
        res, raw = self.request("GET", "/api/export/with-files.zip", cookie=cookie)
        self.assertEqual(res.status, 200)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            whole = b"".join(z.read(n) for n in z.namelist() if n.endswith(".json"))
        return whole.decode()

    def test_a_changed_payroll_note_is_hidden_wherever_history_is_read(self):
        self.changed()
        self.perms(["data"])
        for word in ("SECRETWAGES", "SECRETNEW"):
            for path in (f"/api/timeline?job={self.job}&limit=200", "/api/audit?limit=200", "/api/export"):
                self.assertFalse(self.shown(path, word), path)
                self.assertTrue(self.shown(path, word, self.owner), path)
            self.assertNotIn(word, self.exports(self.fay))
            self.assertIn(word, self.exports(self.owner))
        self.assertTrue(self.shown(f"/api/timeline?job={self.job}&limit=200", "changed the note on 'week 47'"))
        self.assertTrue(domain.check_audit(self.state())["ok"])
        self.assertTrue(any("SECRETWAGES" in a["detail"] for a in self.state()["audit"]), "the trail itself keeps it")

    def test_rows_saved_before_they_named_their_record_are_covered(self):
        self.changed()
        with server.company_lock(self.company):
            st = server.load_company(self.company)
            for a in st["audit"]:
                a.pop("record_id", None), a.pop("private", None)
            st["jobs"][0]["records"] = []
            server.save_company(self.company, st)
        self.assertFalse(self.shown(f"/api/timeline?job={self.job}&limit=200", "SECRETWAGES"))
        self.assertTrue(domain.check_audit(self.state())["ok"], "the chain holds without the marks")

    def test_it_stays_hidden_once_the_record_is_gone_and_an_ordinary_one_is_quoted(self):
        rec = self.new_record({"section": "other", "kind": "payroll", "label": "wk 48", "note": "SECRETWAGES 41.50"}, self.owner)
        self.act(f"edit-record/{rec}", {"label": "wk 48", "kind": "payroll", "note": "y"}, self.owner)
        status, out = self.act(f"record-delete/{rec}", {}, self.owner)
        self.assertEqual(status, 200, out)
        note = self.new_record({"section": "other", "kind": "note", "label": "Gate", "note": "Code 1234"})
        status, out = self.act(f"edit-record/{note}", {"label": "Gate", "kind": "note", "note": "Code 5678"})
        self.assertEqual(status, 200, out)
        path = f"/api/timeline?job={self.job}&limit=200"
        self.assertFalse(self.shown(path, "SECRETWAGES"))
        self.assertTrue(self.shown(path, "from 'Code 1234' to 'Code 5678'"))


class TextWithNoFile(Fields):
    def test_text_filed_as_payroll_or_a_time_sheet_cant_be_reopened(self):
        for n, kind in enumerate(("payroll", "contract", "ticket:time_sheet")):
            secret = f"SECRETWAGES{n}"
            item, rec = self.filed(f"Week 47 hours\nBen Ortiz 41.50 {secret}", kind)
            self.nowhere(secret)
            self.act(f"edit-record/{rec}", {"label": "w", "kind": "note"})
            self.post(f"/api/inbox/{item}/undo")
            self.file(item, "note")
            self.nowhere(secret)
            # The owner may.
            self.post(f"/api/inbox/{item}/undo", {}, self.owner)
            self.file(item, "note", self.owner)
            self.assertTrue(self.shown("/api/inbox", secret), kind)

    def test_a_typed_payroll_record_is_changed_back_by_whoever_made_it_and_nobody_else(self):
        theirs = self.new_record({"section": "other", "kind": "payroll", "label": "wk 48", "note": "SECRETWAGES 41.50"}, self.owner)
        status, out = self.act(f"edit-record/{theirs}", {"label": "wk 48", "kind": "note"})
        self.assertEqual(status, 409, out)
        self.nowhere("SECRETWAGES")
        own = self.new_record({"section": "other", "kind": "payroll", "label": "not payroll", "note": "Gate code 1234"})
        self.request("POST", "/api/auth/name", {"name": "Fay Newname"}, cookie=self.fay)
        status, out = self.act(f"edit-record/{own}", {"label": "Gate", "kind": "note"})
        self.assertEqual(status, 200, out)
        self.assertEqual(self.seen(own)["note"], "Gate code 1234")

    def test_what_somebody_else_wrote_on_it_since_isnt_theirs_to_open(self):
        own = self.new_record({"section": "other", "kind": "payroll", "label": "wk 49", "note": "to fill in"})
        self.act(f"edit-record/{own}", {"label": "wk 49", "kind": "payroll", "note": "SECRETWAGES 41.50"}, self.owner)
        status, out = self.act(f"edit-record/{own}", {"label": "wk 49", "kind": "note"})
        self.assertEqual(status, 409, out)

    def test_filing_an_item_whose_text_is_hidden_doesnt_open_it(self):
        for kind in ("note", "conversation", "daily"):
            item = self.paste("Certified payroll SECRETLINE\nBen SECRETWAGES 41.50")
            status, out = self.file(item, kind)
            self.assertEqual(status, 409 if kind == "daily" else 200, out)
            self.nowhere("SECRETWAGES")
            self.nowhere("SECRETLINE")


class MarkDone(Fields):
    def test_marking_done_files_it_as_the_payroll_it_was(self):
        self.perms(["manage_jobs"])
        with server.company_lock(self.company):
            st = server.load_company(self.company)
            meta = server.importer.save_file(st, self.company, "scan1.pdf", b"%PDF-1.4 SECRETHOURS", "Pat")
            item = server.importer.add_item(st, "email", text="Job's done on Oak St. Ben SECRETWAGES.", subject="Oak St done", file_ids=[meta["id"]])
            server.save_company(self.company, st)
        self.assertTrue(item.get("says_done_job_id"))
        self.assertEqual(self.file(item["id"], "payroll", self.owner)[0], 200)
        self.assertEqual(self.post(f"/api/inbox/{item['id']}/undo")[0], 200)
        status, out = self.post(f"/api/inbox/{item['id']}/mark-done")
        self.assertEqual(status, 200, out)
        self.assertEqual(self.state()["jobs"][0]["work_status"], "complete")
        self.assertEqual(self.item(item["id"])["filed_kind"], "payroll")
        self.closed(meta["id"])
        self.nowhere("SECRETWAGES")


class OwnMistakes(Fields):
    def sheet(self, cookie):
        res, out = self.request("POST", "/api/import/file", raw=b"%PDF-1.4 ticket", cookie=cookie, headers={"X-Filename": "ticket 88.pdf", "Content-Type": "application/pdf"})
        self.assertEqual(res.status, 200, out)
        item = self.state()["inbox"][-1]
        status, out = self.file(item["id"], "ticket:time_sheet", cookie)
        self.assertEqual(status, 200, out)
        self.closed(item["file_ids"][0])
        return item["id"], item["file_ids"][0]

    def test_a_field_worker_undoes_and_files_again_their_own_time_sheet(self):
        item, file_id = self.sheet(self.fay)
        status, out = self.post(f"/api/inbox/{item}/undo")
        self.assertEqual(status, 200, out)
        self.closed(file_id)
        status, out = self.file(item, "ticket:delivery")
        self.assertEqual(status, 200, out)
        self.assertEqual(self.file_status(file_id), 200)

    def test_or_changes_its_kind_on_the_job(self):
        item, file_id = self.sheet(self.fay)
        rec = self.item(item)["record_ids"][0]
        status, out = self.act(f"record-update/{rec}", {"entries": [{"section": "delivery", "row": 0, "record_id": rec, "supplier": "ABC", "what": "Tile"}]})
        self.assertEqual(status, 200, out)
        self.assertEqual((self.file_status(file_id), self.seen(rec)["note"]), (200, "Tile"))

    def test_somebody_elses_time_sheet_stays(self):
        item, file_id = self.sheet(self.owner)
        status, out = self.post(f"/api/inbox/{item}/undo")
        self.assertEqual(status, 409, out)
        self.assertEqual(self.item(item)["status"], "filed")
        self.assertEqual(self.post(f"/api/inbox/{item}/undo", {}, self.owner)[0], 200)
        self.closed(file_id)
        self.assertEqual(self.file(item, "ticket:delivery")[0], 409)
        # Filing it as a time sheet again doesn't make it theirs.
        self.assertEqual(self.file(item, "ticket:time_sheet")[0], 200)
        self.post(f"/api/inbox/{item}/undo")
        self.file(item, "ticket:delivery")
        self.closed(file_id)


class DeletedJob(Fields):
    def test_a_deleted_jobs_time_sheet_stays_closed(self):
        rec = self.upload("scan0042.pdf", b"%PDF-1.4 SECRETHOURS", "&for_job_record=1")["uploaded_record_ids"][0]
        self.act("daily-record", {"notes": "F", "entries": [{"section": "time_sheets", "row": 0, "attachments": [rec], "title": "W"}]}, self.owner)
        photo = self.upload("wall.pdf", b"%PDF-1.4 wall", "&kind=note")["uploaded_record_ids"][0]
        file_id, open_id = self.record(rec)["file_ids"][0], self.record(photo)["file_ids"][0]
        self.perms(["void"])
        status, out = self.act("delete")
        self.assertEqual(status, 200, out)
        self.closed(file_id)
        self.assertEqual(self.file_status(open_id), 200)


class FirstLines(Fields):
    TEXT = "Certified payroll Ben Ortiz SECRETLINE\nmore"

    def test_a_pasted_payrolls_first_line_is_nowhere(self):
        item = self.paste(self.TEXT, job_id=self.job)
        self.nowhere("SECRETLINE")
        self.assertTrue(self.shown("/api/inbox", "Certified payroll"))
        self.assertEqual(self.file(item, "payroll", self.owner)[0], 200)
        self.nowhere("SECRETLINE")
        self.assertEqual(self.state()["jobs"][0]["records"][-1]["label"], "Certified payroll")

    def test_one_saved_with_its_first_line_as_its_title_is_covered(self):
        item, rec = self.filed(self.TEXT, "payroll")
        line = self.TEXT.split("\n")[0]
        with server.company_lock(self.company):
            st = server.load_company(self.company)
            st["jobs"][0]["records"][-1]["label"] = line
            domain.audit(st, self.job, "import_filed", f"Pat Pine filed certified payroll '{line}' (Pasted) to the job's records.", "Pat Pine")
            server.save_company(self.company, st)
        self.nowhere("SECRETLINE")
        self.assertEqual(self.seen(rec)["label"], "Certified payroll")
        # The title they were shown, sent back by Edit, isn't saved over the stored one.
        status, out = self.act(f"record-update/{rec}", {"entries": [{"section": "other", "row": 0, "record_id": rec, "kind": "payroll", "label": "Certified payroll"}]})
        self.assertEqual(status, 200, out)
        self.assertEqual(self.record(rec)["label"], line)
        self.perms(["data"])
        self.assertFalse(self.shown("/api/export", "SECRETLINE"))


class OrdinaryRecords(Fields):
    def test_a_typed_time_sheets_note_is_shown_with_its_crew_and_follows_an_edit(self):
        rec = self.new_record({"section": "time_sheets", "crew": [{"name": "Zeb Zed", "hours": "9.5"}]}, self.owner)
        self.assertEqual((self.seen(rec)["note"], self.seen(rec)["crew"][0]["name"]), ("Zeb Zed 9.5 h", "Zeb Zed"))
        status, out = self.act(f"record-update/{rec}", {"entries": [{"section": "time_sheets", "row": 0, "record_id": rec, "crew": [{"name": "Zeb Zed", "hours": "8"}]}]})
        self.assertEqual(status, 200, out)
        self.assertEqual(self.record(rec)["note"], "Zeb Zed 8 h")

    def test_a_scanned_time_sheets_crew_words_follow_its_crew_though_they_are_hidden(self):
        up = self.upload("scan0050.pdf", b"%PDF-1.4 H", "&kind=ticket&for_job_record=1", self.fay)["uploaded_record_ids"][0]
        self.new_record({"section": "time_sheets", "crew": [{"name": "Zeb Zed", "hours": "9.5"}], "attachments": [up]})
        self.assertTrue(self.seen(up)["hidden"])
        status, out = self.act(f"record-update/{up}", {"entries": [{"section": "time_sheets", "row": 0, "record_id": up, "crew": [{"name": "Zeb Zed", "hours": "8"}]}]})
        self.assertEqual(status, 200, out)
        self.assertEqual(self.record(up)["note"], "Zeb Zed 8 h")

    def test_a_field_worker_with_no_permissions_saves_edits_files_and_undoes(self):
        for entry, change, note in (
                ({"section": "delivery", "supplier": "ABC", "what": "Tile"}, {"supplier": "ABC", "what": "Grout"}, "Grout"),
                ({"section": "inspections", "who": "City", "outcome": "Passed"}, {"who": "City", "outcome": "Failed"}, "Failed"),
                ({"section": "conversation", "text": "Move the vanity"}, {"text": "Leave the vanity"}, "Leave the vanity"),
                ({"section": "other", "kind": "note", "label": "Gate", "note": "1234"}, {"kind": "note", "label": "Gate", "note": ""}, "")):
            rec = self.new_record(entry)
            status, out = self.act(f"record-update/{rec}", {"entries": [{"section": entry["section"], "row": 0, "record_id": rec, **change}]})
            self.assertEqual(status, 200, out)
            self.assertEqual(self.record(rec)["note"], note)
            self.assertNotIn("closed_by", self.record(rec))
        item = self.paste("Tile delivered to the garage", self.fay)
        for kind in ("note", "ticket:delivery", "conversation"):
            self.assertEqual(self.file(item, kind)[0], 200)
            self.assertTrue(self.shown(f"/api/jobs/{self.job}", "Tile delivered to the garage"), kind)
            self.assertEqual(self.post(f"/api/inbox/{item}/undo")[0], 200)
        # A waiting item whose words read as a contract is still theirs to file as a note.
        self.assertEqual(self.file(self.paste("Contract drawings changed on A101", self.fay), "note")[0], 200)
        self.assertTrue(self.shown(f"/api/jobs/{self.job}", "Contract drawings changed on A101"))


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
