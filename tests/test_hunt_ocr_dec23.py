"""The Dec 23 hunt in the background reader's queue (ocr.py) and the photos it reads first
(day_pages.py): one company's damaged or busy queue never stops another's, nothing waiting is
dropped, and a photographed payroll page is closed like any payroll file."""

import http.client
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import alerts
import backup
import billing
import day_pages
import ocr
import server
from ocr_help import SCAN
from test_day_pages import DayPage
from test_ocr import OcrCase


class OneQueueNeverStopsAnother(OcrCase):
    def test_a_queue_of_bytes_that_arent_text_is_set_aside_and_the_rest_is_read(self):
        for damage in (b"\xff\xfe\x00garbage", b"[" * 200_000,
                       b'{"jobs": [{"file_id": "file-0123456789abcdef", "ext": ".pdf", "state": "waiting", "attempts": "many"}]}'):
            self.queued(company="co-a")
            meta = self.queued(company="co-b")
            (self.root / "uploads" / "co-a" / ocr.QUEUE_NAME).write_bytes(damage)
            with mock.patch.object(alerts, "notify") as notify:
                ocr._PENDING.clear()
                ocr._rescan()
                ocr.run_waiting()
            self.assertEqual((self.entry(meta, "co-b")["state"], notify.call_count, ocr.queue("co-a")), ("read", 1, []), damage[:20])

    def test_a_queue_that_cant_be_opened_just_now_is_not_emptied(self):
        first, second = self.queued(), self.store("second.pdf")
        real = Path.read_text

        def busy(path, *a, **kw):
            if path.name == ocr.QUEUE_NAME:
                raise OSError(24, "Too many open files")
            return real(path, *a, **kw)

        with mock.patch.object(Path, "read_text", busy), mock.patch.object(ocr, "_log"):
            self.assertFalse(ocr.enqueue("co-a", second))
            self.assertEqual(ocr.look("co-a", first["id"])["state"], "waiting", "not known, so not unread")
            ocr._rescan()
            self.assertEqual(ocr.run_waiting(), 0)
        self.assertEqual([j["file_id"] for j in ocr.queue("co-a")], [first["id"]])
        ocr._rescan()
        self.assertEqual(ocr.run_waiting(), 1)

    def test_the_status_command_leaves_a_file_being_read_alone(self):
        meta = self.queued()
        ocr._take()
        ocr._PENDING.clear()
        with mock.patch.object(ocr, "_NOW", None), redirect_stdout(io.StringIO()) as out:   # another process: it reads nothing itself
            ocr.main(["ocr.py", "status"])
        ocr._NOW = None
        self.assertIn("co-a: 1 waiting", out.getvalue())
        self.assertEqual(self.entry(meta)["state"], "reading")

    def test_an_entry_is_read_from_its_own_companys_folder(self):
        meta = self.queued(company="co-a")
        other = self.store(company="co-b")
        path = self.root / "uploads" / "co-a" / ocr.QUEUE_NAME
        path.write_text(json.dumps({"jobs": [{"file_id": other["id"], "company_id": "co-b", "ext": ".pdf", "state": "waiting"}]}))
        ocr.run_waiting()
        self.assertEqual(ocr.text_for("co-b", other["id"]), "")
        self.assertTrue(meta)


class TakingTurns(OcrCase):
    def order(self):
        got = []
        real = ocr._read
        with mock.patch.object(ocr, "_read", lambda job, stop=None: (got.append(job["file_id"]), real(job, stop))):
            ocr.run_waiting()
        return got

    def put(self, company, first=False):
        meta = self.store(company=company)
        self.assertTrue(ocr.enqueue(company, meta, first=first))
        return meta["id"]

    def setUp(self):
        super().setUp()
        ocr._SERVED.clear()
        ocr._ROW[0] = 0

    def test_companies_take_turns(self):
        many = [self.put("co-a") for _ in range(4)]
        one = self.put("co-b")
        self.assertEqual(self.order(), [many[0], one, *many[1:]])

    def test_photos_go_first_in_turns_and_files_still_get_theirs(self):
        scan = self.put("co-c")
        many = [self.put("co-a", first=True) for _ in range(8)]
        one = self.put("co-b", first=True)
        self.assertEqual([ocr.look("co-a", many[0])["ahead"], ocr.look("co-a", many[7])["ahead"], ocr.look("co-b", one)["ahead"]], [0, 8, 1])
        got = self.order()
        self.assertEqual(got[:3], [many[0], one, many[1]])
        self.assertEqual(got.index(scan), ocr.PHOTOS_IN_A_ROW)
        self.assertEqual(len(got), 10)

    def test_files_queued_in_the_same_millisecond_still_count_as_ahead(self):
        many = [self.put("co-a", first=True) for _ in range(3)]
        with ocr._locked("co-a") as path:
            jobs = ocr._load(path)
            for job in jobs:
                job["queued_at"] = "2026-12-23T08:00:00.000+00:00"
            self.assertTrue(ocr._save(path, jobs))
        self.assertEqual([ocr.look("co-a", f)["ahead"] for f in many], [0, 1, 2])
        self.assertEqual(self.order(), many)


class PhotosOfPages(DayPage):
    def fetch(self, path, cookie):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("GET", path, headers={"Cookie": cookie})
        return conn.getresponse().status

    def test_a_page_filed_as_payroll_or_a_time_sheet_is_closed_like_one(self):
        opened = lambda cookie: self.fetch(f"/api/files/{file_id}", cookie)
        for body in ({"section": "other", "row": 0, "kind": "payroll", "label": "Certified payroll"}, {"section": "time_sheets", "row": 0, "who": "Al", "hours": "8"}):
            file_id = self.sent()
            ocr.run_waiting()
            self.assertEqual(self.save(pages=[{"file_id": file_id, "as": "diary"}])[0], 200)
            rec = next(r for r in self.state()["jobs"][0]["records"] if file_id in (r.get("file_ids") or []))
            self.assertEqual(opened(self.bob), 200, "a diary page is anyone's")
            daily = self.state()["daily_records"][-1]["id"]
            status, got = self.post(f"/api/jobs/{self.job_id}/daily-record-edit/{daily}", {"notes": "x", "entries": [{**body, "record_id": rec["id"]}]})
            self.assertEqual(status, 200, got)
            self.assertEqual(opened(self.bob), 403, body["section"])
            self.assertEqual(opened(self.ann), 200)
            # Someone who can't open it can't make it a kind they can.
            status, got = self.post(f"/api/jobs/{self.job_id}/edit-record/{rec['id']}", {"label": "A note", "kind": "note"}, cookie=self.bob)
            self.assertEqual((status, "See payroll" in got["error"]), (409, True), got)
            status, _ = self.post(f"/api/jobs/{self.job_id}/daily-record-edit/{daily}", {"notes": "x", "entries": [{"section": "other", "row": 0, "kind": "note", "label": "A note", "record_id": rec["id"]}]}, cookie=self.bob)
            self.assertEqual((status, opened(self.bob)), (409, 403))
            self.assertEqual(self.post(f"/api/jobs/{self.job_id}/edit-record/{rec['id']}", {"label": "Renamed", "kind": "payroll"}, cookie=self.bob)[0], 200, "its label is still anyone's")

    def test_a_read_only_company_can_send_none_and_what_it_left_still_goes(self):
        held = self.sent()
        before = self.on_disk()
        with mock.patch.object(billing, "read_only_why", lambda state: "the trial ended"):
            for path, kw in (("/api/import/file?day_page=1", {"raw": b"x", "headers": {"X-Filename": "a.png"}}), ("/api/import/field/file", {"raw": b"x", "headers": {"X-Filename": "a.csv"}}),
                             ("/api/import/field/apply", {}), ("/api/import/field/undo", {})):
                res, got = self.request("POST", path, *([] if kw else [{"id": "x"}]), cookie=self.ann, **kw)
                self.assertIn(res.status, (402, 403, 409), (path, got))
                self.assertIn("read-only", got["error"], path)
            self.assertEqual(self.on_disk(), before)
            self.age_all()
            day_pages.run(server.SITE)
        self.assertEqual((self.on_disk(), held in json.dumps(self.state())), ([], False))

    def age_all(self):
        with server.company_lock(self.company):
            state = server.load_company(self.company)
            for e in state["day_pages"]:
                e["at"] = "2020-01-01T00:00:00+00:00"
            server.save_company(self.company, state)

    def test_one_company_that_cant_be_saved_doesnt_keep_the_others_photos(self):
        self.sent()
        self.age_all()
        real = server.SITE.mutate

        class Site:
            deleted = staticmethod(lambda: set())
            company_ids = staticmethod(lambda: ["co-broken", self.company])
            read = staticmethod(lambda cid: {"day_pages": [{"user_id": "u", "at": "2020", "file": {}}]} if cid == "co-broken" else server.SITE.read(cid))

            @staticmethod
            def mutate(cid, fn):
                if cid == "co-broken":
                    raise OSError("disk")
                return real(cid, fn)

        with self.assertRaises(RuntimeError):   # said once the rest is done: the hourly loop alerts
            day_pages.run(Site)
        self.assertEqual(self.on_disk(), [])

    def test_backup_and_restore_bring_a_waiting_photo_back_for_its_sender_and_it_still_goes(self):
        held = self.sent()
        ocr.run_waiting()
        with server.company_lock(self.company):
            made = backup.make_backup(uploads=True)
        self.assertEqual(self.request("POST", f"/api/day-pages/{held}/remove", {}, cookie=self.ann)[0].status, 200)
        report, problems = backup.drill(made)
        self.assertEqual(problems, [])
        with backup.open_archive(made) as tar:
            names = {Path(n).name for n in tar.getnames()}
        self.assertLessEqual({f"{held}.png", f"{held}.ocr.json"}, names)

    def test_a_photo_taken_off_while_a_backup_runs_doesnt_fail_it(self):
        import tarfile
        held = self.sent()
        real = tarfile.TarFile.add

        def add(tar, name, *a, **kw):
            if held in str(name):
                Path(name).unlink()
            return real(tar, name, *a, **kw)

        with mock.patch.object(tarfile.TarFile, "add", add):
            made = backup.make_backup(uploads=True)
        with backup.open_archive(made) as tar:
            self.assertTrue(tar.getnames())


if __name__ == "__main__":
    unittest.main()
